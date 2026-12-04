"""Application entrypoint for si-bot."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import signal
from dataclasses import dataclass

import aiohttp

from si_bot.config import Settings
from si_bot.db import Database
from si_bot.framework import BotRouter, DailyScheduler
from si_bot.integrations import (
    AiWikiService,
    EndfieldDataStore,
    EndfieldGachaClient,
    EndfieldNewsClient,
    OcrClient,
    ProductionPlanner,
    PuzzleStore,
    SklandClient,
    WarfarinWikiClient,
)
from si_bot.plugins import register_all_plugins
from si_bot.qq import QQGatewayClient, QQRestClient, QQTokenManager, sync_menu_and_panels


@dataclass
class BotApplication:
    """Container holding lifecycle components for si-bot."""

    settings: Settings
    db: Database
    session: aiohttp.ClientSession
    rest: QQRestClient
    gateway: QQGatewayClient
    router: BotRouter
    scheduler: DailyScheduler

    async def start(self) -> None:
        await self.db.connect()
        self.scheduler.start()
        if self.settings.auto_sync_menu_panel:
            await sync_menu_and_panels(self.rest)
        await self.gateway.run_forever()

    async def close(self) -> None:
        await self.gateway.stop()
        await self.scheduler.stop()
        await self.db.close()
        await self.session.close()


async def build_app(settings: Settings | None = None) -> BotApplication:
    """Construct and wire all services, plugins, and gateway clients."""
    cfg = settings or Settings()
    session = aiohttp.ClientSession(trust_env=False)
    db = Database(cfg.db_path)

    token_mgr = QQTokenManager(
        session=session,
        app_id=cfg.qq_app_id,
        client_secret=cfg.qq_client_secret,
        auth_url=cfg.qq_auth_url,
    )
    rest = QQRestClient(session=session, token_manager=token_mgr, api_base=cfg.qq_api_base)

    proxy_url = cfg.effective_overseas_proxy
    direct_domains = cfg.direct_domain_list

    planner = ProductionPlanner(cfg.recipes_path)
    gamedata = EndfieldDataStore(
        cfg.cache_dir,
        proxy_url=proxy_url,
        direct_domains=direct_domains,
    )
    planner.merge_recipes(gamedata.get_synced_recipes())
    puzzle = PuzzleStore(
        cfg.cache_dir,
        proxy_url=proxy_url,
        direct_domains=direct_domains,
    )
    news = EndfieldNewsClient(
        session=session,
        gamedata=gamedata,
        announcement_url=cfg.announcement_api_url,
        tz_name=cfg.tz,
        cache_dir=cfg.cache_dir,
    )
    warfarin = WarfarinWikiClient(
        session=session,
        cache_dir=cfg.cache_dir,
        proxy_url=proxy_url,
        direct_domains=direct_domains,
    )
    services = {
        "http_session": session,
        "skland": SklandClient(session),
        "gacha": EndfieldGachaClient(
            session,
            proxy_url=proxy_url,
            direct_domains=direct_domains,
        ),
        "planner": planner,
        "gamedata": gamedata,
        "warfarin": warfarin,
        "puzzle": puzzle,
        "news": news,
        "ocr": OcrClient(session, cfg.ocr_api_url),
        "ai_wiki": AiWikiService(
            session=session,
            planner=planner,
            llm_base_url=cfg.llm_base_url,
            llm_api_key=cfg.llm_api_key,
            llm_model=cfg.llm_model,
            mcp_url=cfg.endfield_mcp_url,
            proxy_url=proxy_url,
            direct_domains=direct_domains,
        ),
    }

    router = BotRouter(api=rest, db=db, settings=cfg, services=services)
    scheduler = DailyScheduler(tz_name=cfg.tz)
    register_all_plugins(router, scheduler)

    gateway = QQGatewayClient(
        session=session,
        token_manager=token_mgr,
        rest_client=rest,
        on_message=router.handle_event,
    )
    return BotApplication(
        settings=cfg,
        db=db,
        session=session,
        rest=rest,
        gateway=gateway,
        router=router,
        scheduler=scheduler,
    )


async def _run() -> None:
    cfg = Settings()
    logging.basicConfig(
        level=getattr(logging, cfg.log_level.upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    app = await build_app(cfg)
    loop = asyncio.get_running_loop()
    stop_event = asyncio.Event()

    for sig in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(NotImplementedError):
            loop.add_signal_handler(sig, stop_event.set)

    runner = asyncio.create_task(app.start())
    stopper = asyncio.create_task(stop_event.wait())
    try:
        done, _ = await asyncio.wait(
            {runner, stopper},
            return_when=asyncio.FIRST_COMPLETED,
        )
        if runner in done and runner.exception() is not None:
            raise runner.exception()  # type: ignore[misc]
    finally:
        stopper.cancel()
        await app.close()
        if not runner.done():
            runner.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await runner


def main() -> None:
    """CLI entrypoint."""
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(_run())


if __name__ == "__main__":
    main()
