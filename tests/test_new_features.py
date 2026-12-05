"""Tests for gacha simulator, global stats, news/calendar, Skland subsystems, and group admin."""

from __future__ import annotations

import asyncio
import io
import random
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import aiohttp
from aiohttp import test_utils, web
from PIL import Image

from si_bot.config import Settings, proxy_for_url
from si_bot.db import Database
from si_bot.framework import BotRouter, CommandContext, DailyScheduler
from si_bot.integrations.gacha import simulate_pulls
from si_bot.integrations.gamedata import EndfieldDataStore
from si_bot.integrations.news import (
    EndfieldNewsClient,
    parse_official_calendar_urls,
)
from si_bot.integrations.production import ProductionPlanner
from si_bot.integrations.puzzle import PuzzleStore
from si_bot.integrations.skland import SklandClient
from si_bot.plugins.core import register_core_plugin
from si_bot.plugins.news_plugin import register_news_plugin
from si_bot.qq import MessageEvent, QQRestClient
from si_bot.qq.api import _compress_image_if_needed


def test_gacha_simulator_80_and_120_guarantees() -> None:
    # At pity_6 = 79, the 80th pull MUST yield a 6-star
    res, st = simulate_pulls(
        1,
        {"pity_6": 79, "pity_5": 0, "up_counter": 79, "got_up": 0, "total_pulls": 79, "six_count": 0},
        rng=random.Random(42),
    )
    assert res[0]["rarity"] == 6
    assert st["pity_6"] == 0
    assert st["six_count"] == 1

    # At up_counter = 119 with got_up = 0, the 120th pull MUST yield the featured UP 6-star
    res2, st2 = simulate_pulls(
        1,
        {"pity_6": 10, "pity_5": 0, "up_counter": 119, "got_up": 0, "total_pulls": 119, "six_count": 1},
        rng=random.Random(99),
    )
    assert res2[0]["rarity"] == 6
    assert res2[0]["is_up"] is True
    assert st2["got_up"] == 1


async def test_global_gacha_stats_and_sim_persistence(tmp_path: Path) -> None:
    db = Database(tmp_path / "sim.db")
    await db.connect()
    try:
        await db.insert_gacha_records(
            "U1",
            "G1",
            [
                {"pool_type": "special", "seq_id": "1", "char_name": "莱万汀", "rarity": 6},
                {"pool_type": "special", "seq_id": "2", "char_name": "陈千语", "rarity": 5},
            ],
        )
        await db.insert_gacha_records(
            "U2",
            "G1",
            [{"pool_type": "special", "seq_id": "1", "char_name": "莱万汀", "rarity": 6}],
        )
        gstats = await db.get_global_gacha_stats()
        assert gstats["users"] == 2
        assert gstats["total"] == 3
        assert gstats["six_count"] == 2
        assert gstats["top_six"][0]["char_name"] == "莱万汀"

        await db.save_gacha_sim_state("U1", {"pity_6": 12, "pity_5": 2, "up_counter": 12, "got_up": 0, "total_pulls": 12, "six_count": 0})
        st = await db.get_gacha_sim_state("U1")
        assert st["pity_6"] == 12
        await db.reset_gacha_sim_state("U1")
        st_reset = await db.get_gacha_sim_state("U1")
        assert st_reset["total_pulls"] == 0
    finally:
        await db.close()


async def test_skland_parses_spaceship_domains_monuments_crisis() -> None:
    async def handle_card(_req: web.Request) -> web.Response:
        return web.json_response(
            {
                "code": 0,
                "data": {
                    "detail": {
                        "base": {"name": "佩丽卡", "level": 50, "roleId": "1001"},
                        "dungeon": {"curStamina": 120, "maxStamina": 240, "maxTs": 0},
                        "spaceShip": {
                            "controlCenterLevel": 4,
                            "rooms": [{"name": "制造舱", "level": 3, "chars": ["a", "b"], "status": "运转中"}],
                        },
                        "domain": [{"name": "四号谷地", "level": 5, "exploration": "92%", "depotLevel": 4}],
                        "shadowMonument": [{"name": "影拓丰碑·一", "stage": "EX-4", "score": 8800, "cleared": True, "stars": 3}],
                        "crisis": [{"seasonName": "第一赛季", "maxScore": 24, "rank": "SSS", "tagsCount": 8, "tasksDone": 5, "tasksTotal": 5}],
                    }
                },
            }
        )

    app = web.Application()
    app.router.add_get("/api/v1/game/endfield/card/detail", handle_card)
    async with test_utils.TestServer(app) as server:
        async with aiohttp.ClientSession() as session:
            client = SklandClient(session)
            client.ZONAI_BASE = str(server.make_url(""))  # type: ignore[misc]
            card = await client.get_endfield_card("C", "S", role_id="1001", server_id="1")

    assert card["spaceship"]["control_level"] == 4
    assert card["spaceship"]["total_staff"] == 2
    assert card["domains"][0]["name"] == "四号谷地"
    assert card["monuments"][0]["cleared"] is True
    assert card["crisis"][0]["max_score"] == 24


async def test_news_and_group_module_toggle_blocking(tmp_path: Path) -> None:
    async def handle_news(_req: web.Request) -> web.Response:
        return web.json_response(
            {
                "data": {
                    "list": [
                        {
                            "title": "版本维护公告",
                            "tabName": "公告",
                            "publishTime": "2026-12-04",
                            "content": "<p>维护补偿折金票x300</p>",
                        }
                    ]
                }
            }
        )

    app = web.Application()
    app.router.add_get("/announcements", handle_news)
    store = EndfieldDataStore(tmp_path / "cache")
    async with test_utils.TestServer(app) as server:
        async with aiohttp.ClientSession() as session:
            client = EndfieldNewsClient(
                session, store, str(server.make_url("/announcements"))
            )
            items = await client.fetch_announcements()
            cal = await client.fetch_calendar()
    assert items[0]["title"] == "版本维护公告"
    assert "折金票x300" in items[0]["content"]
    assert len(cal) >= 1

    db = Database(tmp_path / "grp.db")
    await db.connect()
    try:
        api = AsyncMock(spec=QQRestClient)
        api.send_text = AsyncMock(return_value={})
        router = BotRouter(api=api, db=db, settings=Settings(DB_PATH=tmp_path / "grp.db"))

        called = False

        @router.command("weapon_wiki", aliases=("武器查询",), category="游戏百科")
        async def cmd_w(_ctx: CommandContext) -> None:
            nonlocal called
            called = True

        await db.update_group_settings("G1", disabled_categories=["游戏百科"])
        ev = MessageEvent.from_dispatch(
            "GROUP_AT_MESSAGE_CREATE",
            {"id": "m1", "content": "/武器查询 宏愿", "group_openid": "G1", "author": {"member_openid": "U1"}},
        )
        assert ev is not None
        await router.handle_event(ev)
        assert called is False
        assert "已关闭" in api.send_text.await_args.args[2]
    finally:
        await db.close()


def test_empty_nas_data_volume_falls_back_to_bundled_defaults(tmp_path: Path) -> None:
    empty_data = tmp_path / "empty_nas_data"
    empty_data.mkdir()

    planner = ProductionPlanner(empty_data / "recipes.json")
    assert "初级源石电池" in planner.recipes

    store = EndfieldDataStore(empty_data / "cache")
    assert store.find_operator("莱万汀") is not None

    puzzle = PuzzleStore(empty_data / "cache")
    assert puzzle.find_preset("V40001-1") is not None


async def test_whoami_command_returns_openids(tmp_path: Path) -> None:
    db = Database(tmp_path / "whoami.db")
    await db.connect()
    try:
        api = AsyncMock(spec=QQRestClient)
        api.send_text = AsyncMock(return_value={})
        router = BotRouter(api=api, db=db, settings=Settings(DB_PATH=tmp_path / "whoami.db"))
        register_core_plugin(router)

        ev = MessageEvent.from_dispatch(
            "GROUP_AT_MESSAGE_CREATE",
            {
                "id": "m_id",
                "content": "/我的ID",
                "group_openid": "GRP_OPEN_XYZ",
                "author": {"member_openid": "USR_OPEN_123"},
            },
        )
        assert ev is not None
        await router.handle_event(ev)

        reply = api.send_text.await_args.args[2]
        assert "USR_OPEN_123" in reply
        assert "GRP_OPEN_XYZ" in reply
    finally:
        await db.close()


def test_overseas_proxy_routing_keeps_qq_skland_cn_and_lan_direct() -> None:
    proxy = "http://192.168.1.2:7890"
    # Overseas targets must use proxy
    assert proxy_for_url("https://api.github.com/repos/rmxlinux/EndfieldData", proxy) == proxy
    assert proxy_for_url("https://raw.githubusercontent.com/foo/bar", proxy) == proxy
    assert proxy_for_url("https://api.openai.com/v1/chat/completions", proxy) == proxy
    assert proxy_for_url("https://ef-webview.gryphline.com/api/record/char", proxy) == proxy

    # QQ, Skland, Hypergryph CN, CN LLMs, and LAN/Docker hosts must always bypass proxy
    assert proxy_for_url("https://bots.qq.com/app/getAppAccessToken", proxy) is None
    assert proxy_for_url("https://api.sgroup.qq.com/gateway", proxy) is None
    assert proxy_for_url("https://zonai.skland.com/api/v1/game/endfield/attendance", proxy) is None
    assert proxy_for_url("https://as.hypergryph.com/general/v1/gen_scan/login", proxy) is None
    assert proxy_for_url("https://ef-webview.hypergryph.com/api/record/char", proxy) is None
    assert proxy_for_url("https://api.deepseek.com/v1/chat/completions", proxy) is None
    assert proxy_for_url("http://endfield-mcp:3000/mcp", proxy) is None
    assert proxy_for_url("http://192.168.1.10:8080/ocr", proxy) is None
    assert proxy_for_url("http://127.0.0.1:8000/test", proxy) is None

    # Custom extra direct domains also bypass
    assert (
        proxy_for_url(
            "https://llm.custom-domain.io/v1/chat/completions",
            proxy,
            extra_direct=("custom-domain.io",),
        )
        is None
    )
    assert proxy_for_url("https://api.github.com/repos/x", "") is None


async def test_status_and_update_data_require_super_admin(tmp_path: Path) -> None:
    db = Database(tmp_path / "admin_only.db")
    await db.connect()
    try:
        api = AsyncMock(spec=QQRestClient)
        api.send_text = AsyncMock(return_value={})
        api.send_image = AsyncMock(return_value={})

        # 1. Empty BOT_ADMIN_OPENIDS rejects both commands
        router_no_admin = BotRouter(
            api=api,
            db=db,
            settings=Settings(DB_PATH=tmp_path / "admin_only.db", BOT_ADMIN_OPENIDS=""),
        )
        register_core_plugin(router_no_admin)
        for cmd in ("/状态", "/数据更新"):
            ev = MessageEvent.from_dispatch(
                "GROUP_AT_MESSAGE_CREATE",
                {"id": f"m_{cmd}", "content": cmd, "group_openid": "G1", "author": {"member_openid": "U_NORMAL"}},
            )
            assert ev is not None
            await router_no_admin.handle_event(ev)
        assert api.send_image.await_count == 0
        assert api.send_text.await_count == 2
        assert "权限不足" in api.send_text.await_args.args[2]

        # 2. Configured BOT_ADMIN_OPENIDS rejects non-admin and allows super admin
        api.send_text.reset_mock()
        api.send_image.reset_mock()
        router_with_admin = BotRouter(
            api=api,
            db=db,
            settings=Settings(DB_PATH=tmp_path / "admin_only.db", BOT_ADMIN_OPENIDS="U_SUPER"),
        )
        register_core_plugin(router_with_admin)

        ev_non = MessageEvent.from_dispatch(
            "GROUP_AT_MESSAGE_CREATE",
            {"id": "m_non", "content": "/数据更新", "group_openid": "G1", "author": {"member_openid": "U_NORMAL"}},
        )
        assert ev_non is not None
        await router_with_admin.handle_event(ev_non)
        assert "仅超级管理员" in api.send_text.await_args.args[2]

        ev_super = MessageEvent.from_dispatch(
            "GROUP_AT_MESSAGE_CREATE",
            {"id": "m_sup", "content": "/状态", "group_openid": "G1", "author": {"member_openid": "U_SUPER"}},
        )
        assert ev_super is not None
        await router_with_admin.handle_event(ev_super)
        assert api.send_image.await_count == 1
    finally:
        await db.close()


def _make_solid_image(size: tuple[int, int], color: tuple[int, int, int], fmt: str) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format=fmt)
    return buf.getvalue()


async def test_official_calendar_parse_stitch_and_cache(tmp_path: Path) -> None:
    title_bytes = _make_solid_image((1000, 200), (240, 200, 30), "PNG")
    timeline_bytes = _make_solid_image((1000, 40), (220, 220, 220), "PNG")
    content_bytes = _make_solid_image((960, 600), (250, 250, 250), "JPEG")

    html_hits = 0
    img_hits = 0
    fail_site = False

    async def handle_site(_req: web.Request) -> web.Response:
        nonlocal html_hits
        if fail_site:
            return web.Response(status=500, text="server error")
        html_hits += 1
        body = (
            '<html><body><div id="calendar">'
            '<img class="t" src="/static/title.png" alt="calendar.title"/>'
            '<img alt="calendar.timeline" src="/static/timeline.png"/>'
            '<img src="/static/content.jpg" alt="calendar.content"/>'
            "</div></body></html>"
        )
        return web.Response(text=body, content_type="text/html")

    async def handle_title(_req: web.Request) -> web.Response:
        nonlocal img_hits
        img_hits += 1
        return web.Response(body=title_bytes, content_type="image/png")

    async def handle_timeline(_req: web.Request) -> web.Response:
        nonlocal img_hits
        img_hits += 1
        return web.Response(body=timeline_bytes, content_type="image/png")

    async def handle_content(_req: web.Request) -> web.Response:
        nonlocal img_hits
        img_hits += 1
        return web.Response(body=content_bytes, content_type="image/jpeg")

    parsed = parse_official_calendar_urls(
        '<img alt="calendar.content" src="/a/c.jpg"><img src="/a/t.png" alt="calendar.title">',
        "https://endfield.hypergryph.com/",
    )
    assert parsed["content"] == "https://endfield.hypergryph.com/a/c.jpg"
    assert parsed["title"] == "https://endfield.hypergryph.com/a/t.png"

    app = web.Application()
    app.router.add_get("/", handle_site)
    app.router.add_get("/static/title.png", handle_title)
    app.router.add_get("/static/timeline.png", handle_timeline)
    app.router.add_get("/static/content.jpg", handle_content)

    cache_dir = tmp_path / "cache"
    store = EndfieldDataStore(cache_dir)
    db = Database(tmp_path / "cal.db")
    await db.connect()
    try:
        async with test_utils.TestServer(app) as server:
            site_url = str(server.make_url("/"))
            async with aiohttp.ClientSession() as session:
                client = EndfieldNewsClient(
                    session,
                    store,
                    "",
                    cache_dir=cache_dir,
                    official_site_url=site_url,
                )
                img1 = await client.fetch_official_calendar_image()
                assert img1 is not None
                with Image.open(io.BytesIO(img1)) as out:
                    assert out.format == "JPEG"
                    # 192 (title scaled 1000->960) + 40 (timeline) + 600 (content) + 44 (footer)
                    assert out.size == (960, 876)
                assert (cache_dir / "official_calendar.jpg").is_file()
                assert (cache_dir / "official_calendar_meta.json").is_file()
                assert html_hits == 1
                assert img_hits == 3

                _, eff_name = _compress_image_if_needed(img1, "card.png")
                assert eff_name == "card.jpg"

                # Within TTL -> neither HTML nor images fetched
                img2 = await client.fetch_official_calendar_image()
                assert img2 == img1
                assert html_hits == 1
                assert img_hits == 3

                # Expire TTL with same URLs -> HTML checked, image downloads skipped
                client._cached_calendar_at = None
                img3 = await client.fetch_official_calendar_image()
                assert img3 == img1
                assert html_hits == 2
                assert img_hits == 3

                # /日历查询 sends official image via router
                api = AsyncMock(spec=QQRestClient)
                api.send_image = AsyncMock(return_value={})
                api.send_text = AsyncMock(return_value={})
                router = BotRouter(
                    api=api,
                    db=db,
                    settings=Settings(DB_PATH=tmp_path / "cal.db"),
                    services={"news": client},
                )
                register_news_plugin(router)

                ev = MessageEvent.from_dispatch(
                    "GROUP_AT_MESSAGE_CREATE",
                    {
                        "id": "m_cal",
                        "content": "/日历查询",
                        "group_openid": "G1",
                        "author": {"member_openid": "U1"},
                    },
                )
                assert ev is not None
                await router.handle_event(ev)
                assert api.send_image.await_count == 1
                assert api.send_image.await_args.args[2] == img1

                # Fresh client when official site fails (HTTP 500) -> fallback to rendered PNG card
                fail_site = True
                cold_client = EndfieldNewsClient(
                    session,
                    store,
                    "",
                    cache_dir=tmp_path / "empty_cache",
                    official_site_url=site_url,
                )
                assert await cold_client.fetch_official_calendar_image() is None

                api.send_image.reset_mock()
                router.services["news"] = cold_client
                ev2 = MessageEvent.from_dispatch(
                    "GROUP_AT_MESSAGE_CREATE",
                    {
                        "id": "m_cal_fb",
                        "content": "/日历查询",
                        "group_openid": "G1",
                        "author": {"member_openid": "U1"},
                    },
                )
                assert ev2 is not None
                await router.handle_event(ev2)
                assert api.send_image.await_count == 1
                fallback_bytes = api.send_image.await_args.args[2]
                assert fallback_bytes.startswith(b"\x89PNG")
    finally:
        await db.close()


async def test_scheduled_gamedata_auto_sync_registration_and_execution(tmp_path: Path) -> None:
    # 1. Disabled auto sync registers no jobs
    db = Database(tmp_path / "sync_cfg.db")
    await db.connect()
    try:
        api = AsyncMock(spec=QQRestClient)
        scheduler_off = DailyScheduler("Asia/Shanghai")
        router_off = BotRouter(
            api=api,
            db=db,
            settings=Settings(DB_PATH=tmp_path / "sync_cfg.db", AUTO_SYNC_GAMEDATA=False),
        )
        register_core_plugin(router_off, scheduler_off)
        assert scheduler_off._jobs == []
        assert scheduler_off._startup_jobs == []

        # 2. Enabled auto sync registers daily cron & startup catch-up job
        gamedata = MagicMock()
        gamedata.needs_sync.return_value = True
        gamedata.sync_from_github = AsyncMock(
            return_value={
                "operators": 20,
                "weapons": 40,
                "equip_suits": 10,
                "items": 100,
                "essence_zones": 14,
            }
        )
        gamedata.get_synced_recipes.return_value = {"recipes": []}

        puzzle = MagicMock()
        puzzle.sync_from_github = AsyncMock(return_value=12)

        planner = MagicMock()
        planner.merge_recipes.return_value = 3

        scheduler_on = DailyScheduler("Asia/Shanghai")
        router_on = BotRouter(
            api=api,
            db=db,
            settings=Settings(
                DB_PATH=tmp_path / "sync_cfg.db",
                AUTO_SYNC_GAMEDATA=True,
                GAMEDATA_SYNC_CRON_HOUR=4,
                GAMEDATA_SYNC_CRON_MINUTE=45,
            ),
            services={
                "http_session": object(),
                "gamedata": gamedata,
                "puzzle": puzzle,
                "planner": planner,
            },
        )
        register_core_plugin(router_on, scheduler_on)
        assert len(scheduler_on._jobs) == 1
        assert scheduler_on._jobs[0][:3] == ("gamedata_auto_sync", 4, 45)
        assert len(scheduler_on._startup_jobs) == 1
        assert scheduler_on._startup_jobs[0][0] == "gamedata_startup_sync"

        # Verify startup job execution via DailyScheduler.add_startup_job
        ran = asyncio.Event()
        startup_cb = scheduler_on._startup_jobs[0][2]

        async def _wrapped_startup() -> None:
            await startup_cb()
            ran.set()

        test_sched = DailyScheduler("Asia/Shanghai")
        test_sched.add_startup_job("fast_test_sync", _wrapped_startup, delay_sec=0.01)
        test_sched.start()
        try:
            await asyncio.wait_for(ran.wait(), timeout=2.0)
        finally:
            await test_sched.stop()

        gamedata.needs_sync.assert_called_once()
        gamedata.sync_from_github.assert_awaited_once()
        planner.merge_recipes.assert_called_once()
        puzzle.sync_from_github.assert_awaited_once()

        # Verify stopping before delay prevents startup job execution
        cancelled_calls = 0

        async def _never_run() -> None:
            nonlocal cancelled_calls
            cancelled_calls += 1

        cancel_sched = DailyScheduler("Asia/Shanghai")
        cancel_sched.add_startup_job("cancel_me", _never_run, delay_sec=5.0)
        cancel_sched.start()
        await cancel_sched.stop()
        assert cancelled_calls == 0
    finally:
        await db.close()
