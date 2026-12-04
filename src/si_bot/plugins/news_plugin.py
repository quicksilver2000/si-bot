"""News & Calendar plugin: official announcements and event schedule."""

from __future__ import annotations

from si_bot.framework import BotRouter, CommandContext
from si_bot.integrations import EndfieldNewsClient
from si_bot.render import render_announcement_card, render_calendar_card


def register_news_plugin(router: BotRouter) -> None:
    """Register /公告查询 and /日历查询 commands."""

    @router.command(
        "announcement",
        aliases=("公告查询", "公告", "news"),
        usage="/公告查询 [序号]",
        summary="查询终末地官方最新公告列表或指定公告详情",
        category="资讯与活动",
    )
    async def cmd_announcement(ctx: CommandContext) -> None:
        news: EndfieldNewsClient = ctx.services["news"]
        items = await news.fetch_announcements(limit=8)
        if ctx.args:
            try:
                idx = int(ctx.args[0])
            except ValueError:
                await ctx.reply_text("用法：/公告查询 [序号]，例如：/公告查询 1")
                return
            detail = next((it for it in items if int(it["index"]) == idx), None)
            if not detail:
                await ctx.reply_text(f"未找到序号为 {idx} 的公告，请先发送 /公告查询 查看列表。")
                return
            await ctx.reply_image(render_announcement_card(items, detail=detail))
            return

        await ctx.reply_image(render_announcement_card(items))

    @router.command(
        "calendar",
        aliases=("日历查询", "日历", "活动", "calendar"),
        usage="/日历查询 [刷新]",
        summary="获取终末地官方最新活动日历图（支持 刷新 强制更新）",
        category="资讯与活动",
    )
    async def cmd_calendar(ctx: CommandContext) -> None:
        news: EndfieldNewsClient = ctx.services["news"]
        force_refresh = bool(
            ctx.args and ctx.args[0].strip().lower() in {"刷新", "refresh", "update"}
        )
        official_img = await news.fetch_official_calendar_image(force_refresh=force_refresh)
        if official_img:
            await ctx.reply_image(official_img)
            return
        events = await news.fetch_calendar()
        await ctx.reply_image(render_calendar_card(events))
