"""Core utility commands: /help and /status."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import platform
import time
from typing import Any

from si_bot.config import Settings
from si_bot.framework import BotRouter, CommandContext, DailyScheduler
from si_bot.render import render_help_card, render_status_card

logger = logging.getLogger(__name__)
_START_TIME = time.monotonic()


def _format_uptime(seconds: float) -> str:
    mins, sec = divmod(int(seconds), 60)
    hrs, mins = divmod(mins, 60)
    days, hrs = divmod(hrs, 24)
    if days > 0:
        return f"{days}d {hrs}h {mins}m"
    if hrs > 0:
        return f"{hrs}h {mins}m"
    return f"{mins}m {sec}s"


def _read_rss_mb() -> str:
    try:
        with open("/proc/self/status", encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("VmRSS:"):
                    kb = int(line.split()[1])
                    return f"{kb / 1024:.1f} MB"
    except OSError:
        pass
    return "轻量运行中"


def _require_super_admin(ctx: CommandContext) -> str | None:
    admins = ctx.settings.admin_openid_set
    if not admins:
        return "权限不足：请先发送 /我的ID 获取 OpenID，并填入 docker-compose.yml 的 BOT_ADMIN_OPENIDS。"
    if ctx.event.user_openid not in admins:
        return "权限不足：仅超级管理员可执行该指令。"
    return None


async def sync_external_data(
    services: dict[str, Any],
    settings: Settings,
    *,
    lock: asyncio.Lock | None = None,
) -> tuple[bool, list[str]]:
    """Sync EndfieldData tables and EFSIM puzzle presets with optional concurrency lock."""
    guard = lock if lock is not None else contextlib.nullcontext()
    async with guard:
        session = services["http_session"]
        gamedata = services["gamedata"]
        puzzle = services["puzzle"]
        planner = services["planner"]

        all_ok = True
        lines: list[str] = ["数据同步结果："]
        try:
            gd_stats = await gamedata.sync_from_github(
                session, settings.endfield_data_api_base
            )
            added_recipes = planner.merge_recipes(gamedata.get_synced_recipes())
            lines.append(
                f"• EndfieldData 成功：干员 {gd_stats['operators']} | 武器 {gd_stats['weapons']} "
                f"| 套装 {gd_stats['equip_suits']} | 物品 {gd_stats['items']} "
                f"| 淤积点 {gd_stats['essence_zones']} | 新增配方 {added_recipes}"
            )
        except Exception as exc:
            all_ok = False
            logger.exception("EndfieldData sync failed")
            detail = str(exc) or type(exc).__name__
            lines.append(f"• EndfieldData 同步失败（保留现有数据）：{detail}")

        try:
            puzzle_cnt = await puzzle.sync_from_github(session, settings.efsim_api_base)
            lines.append(f"• EFSIM 拼图预设成功：{puzzle_cnt} 条")
        except Exception as exc:
            all_ok = False
            logger.exception("EFSIM sync failed")
            detail = str(exc) or type(exc).__name__
            lines.append(f"• EFSIM 同步失败（保留现有数据）：{detail}")

        return all_ok, lines


def register_core_plugin(
    router: BotRouter,
    scheduler: DailyScheduler | None = None,
) -> None:
    """Register core help, status, manual/scheduled data sync commands."""
    sync_lock = asyncio.Lock()

    if scheduler is not None and router.settings.auto_sync_gamedata:

        async def _scheduled_sync_job() -> None:
            if sync_lock.locked():
                logger.info("Game data sync already in progress, skipping scheduled run")
                return
            required_keys = ("http_session", "gamedata", "puzzle", "planner")
            if not all(router.services.get(k) is not None for k in required_keys):
                return
            all_ok, lines = await sync_external_data(
                router.services, router.settings, lock=sync_lock
            )
            summary = " | ".join(lines[1:])
            if all_ok:
                logger.info("Auto data sync finished: %s", summary)
            else:
                logger.warning("Auto data sync finished with errors: %s", summary)

        async def _startup_sync_if_needed() -> None:
            gamedata = router.services.get("gamedata")
            if gamedata is None:
                return
            if not gamedata.needs_sync(router.settings.gamedata_sync_max_age_hours):
                logger.info(
                    "Game data cache is fresh, skipping startup sync (next daily sync %02d:%02d)",
                    router.settings.gamedata_sync_cron_hour,
                    router.settings.gamedata_sync_cron_minute,
                )
                return
            logger.info(
                "Game data cache is missing, stale, or outdated; running background startup sync..."
            )
            await _scheduled_sync_job()

        scheduler.add_daily_job(
            "gamedata_auto_sync",
            router.settings.gamedata_sync_cron_hour,
            router.settings.gamedata_sync_cron_minute,
            _scheduled_sync_job,
        )
        scheduler.add_startup_job(
            "gamedata_startup_sync",
            _startup_sync_if_needed,
            delay_sec=10.0,
        )

    @router.command(
        "help",
        aliases=("帮助", "菜单", "指令"),
        usage="/帮助",
        summary="查看源源庄菜单所有可用指令",
        category="系统核心",
    )
    async def cmd_help(ctx: CommandContext) -> None:
        sections = router.get_help_sections()
        img = render_help_card(sections)
        await ctx.reply_image(img)

    @router.command(
        "status",
        aliases=("状态", "协议核心"),
        usage="/状态",
        summary="查看机器人与 NAS 运行状态面板（仅超管）",
        category="系统核心",
    )
    async def cmd_status(ctx: CommandContext) -> None:
        if err := _require_super_admin(ctx):
            await ctx.reply_text(err)
            return
        db_stats = await ctx.db.get_stats()
        ai_svc = ctx.services.get("ai_wiki")
        llm_status = ctx.settings.llm_model if getattr(ai_svc, "enabled", False) else "未配置"
        mcp_status = (
            "已配置" if getattr(getattr(ai_svc, "mcp", None), "enabled", False) else "未连接"
        )
        img = render_status_card(
            {
                "uptime": _format_uptime(time.monotonic() - _START_TIME),
                "platform": f"{platform.system()} {platform.machine()}",
                "python": platform.python_version(),
                "memory": _read_rss_mb(),
                "llm_status": llm_status,
                "mcp_status": mcp_status,
                **db_stats,
            }
        )
        await ctx.reply_image(img)

    @router.command(
        "update_data",
        aliases=("数据更新", "同步数据", "更新数据"),
        usage="/数据更新",
        summary="从 EndfieldData 与 EFSIM 同步最新游戏与拼图数据（仅超管）",
        category="系统核心",
    )
    async def cmd_update_data(ctx: CommandContext) -> None:
        if err := _require_super_admin(ctx):
            await ctx.reply_text(err)
            return

        await ctx.reply_text("正在从 GitHub 同步 EndfieldData 游戏表与 EFSIM 拼图预设，请稍候...")
        _, lines = await sync_external_data(ctx.services, ctx.settings, lock=sync_lock)
        await ctx.reply_text("\n".join(lines))

    @router.command(
        "whoami",
        aliases=("我的id", "openid", "myid"),
        usage="/我的ID",
        summary="查看当前账号的 OpenID（用于管理员配置）",
        category="系统核心",
    )
    async def cmd_whoami(ctx: CommandContext) -> None:
        lines = [f"你的 OpenID: {ctx.event.user_openid}"]
        if ctx.event.group_openid:
            lines.append(f"当前群 OpenID: {ctx.event.group_openid}")
        lines.append(
            "提示：可将你的 OpenID 填入 docker-compose.yml 的 BOT_ADMIN_OPENIDS，"
            "或通过 /群管理 添加管理 <OpenID> 授权。"
        )
        await ctx.reply_text("\n".join(lines))
