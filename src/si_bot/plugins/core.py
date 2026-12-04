"""Core utility commands: /help and /status."""

from __future__ import annotations

import platform
import time

from si_bot.framework import BotRouter, CommandContext
from si_bot.render import render_help_card, render_status_card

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


def register_core_plugin(router: BotRouter) -> None:
    """Register core help and protocol status commands."""

    @router.command(
        "help",
        aliases=("帮助", "菜单", "指令"),
        usage="/帮助",
        summary="查看终末地协议终端所有可用指令",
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
        summary="查看机器人与 NAS 运行状态面板",
        category="系统核心",
    )
    async def cmd_status(ctx: CommandContext) -> None:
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
