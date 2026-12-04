"""Gacha plugin: sync Endfield headhunting records, analysis card, and group luck leaderboard."""

from __future__ import annotations

from si_bot.framework import BotRouter, CommandContext
from si_bot.integrations import EndfieldGachaClient, analyze_pulls
from si_bot.render import render_gacha_card, render_leaderboard_card


def register_gacha_plugin(router: BotRouter) -> None:
    """Register gacha sync, analysis, and group leaderboard commands."""

    @router.command(
        "gacha_sync",
        aliases=("抽卡同步", "同步抽卡"),
        usage="/抽卡同步 <Token或链接>",
        summary="从终末地抽卡记录链接/u8_token同步寻访历史",
        category="寻访分析",
    )
    async def cmd_gacha_sync(ctx: CommandContext) -> None:
        if not ctx.raw_args:
            await ctx.reply_text("用法：/抽卡同步 <游戏抽卡记录链接 或 u8_token>")
            return

        client: EndfieldGachaClient = ctx.services["gacha"]
        try:
            records = await client.sync_all_pools(ctx.raw_args)
        except Exception as exc:
            await ctx.reply_text(f"抽卡记录拉取失败：{exc}")
            return

        if not records:
            await ctx.reply_text("未查询到任何寻访记录，请检查 Token 是否有效。")
            return

        inserted = await ctx.db.insert_gacha_records(
            ctx.event.user_openid,
            ctx.event.group_openid,
            records,
        )
        all_rows = await ctx.db.get_gacha_records(ctx.event.user_openid)
        stats = analyze_pulls(all_rows)
        acct = await ctx.db.get_skland_account(ctx.event.user_openid)
        nickname = acct["nickname"] if acct else ctx.event.user_openid[:8]
        png = render_gacha_card(nickname, stats)
        await ctx.reply_image(png, caption=f"同步完成！新增 {inserted} 条记录，累计 {len(all_rows)} 抽。")

    @router.command(
        "gacha",
        aliases=("抽卡分析", "寻访分析", "抽卡"),
        usage="/抽卡分析",
        summary="查看已同步的终末地寻访统计与出金垫抽",
        category="寻访分析",
    )
    async def cmd_gacha(ctx: CommandContext) -> None:
        rows = await ctx.db.get_gacha_records(ctx.event.user_openid)
        if not rows:
            await ctx.reply_text("暂无抽卡记录，请先使用 /抽卡同步 <Token或链接>。")
            return
        stats = analyze_pulls(rows)
        acct = await ctx.db.get_skland_account(ctx.event.user_openid)
        nickname = acct["nickname"] if acct else ctx.event.user_openid[:8]
        png = render_gacha_card(nickname, stats)
        await ctx.reply_image(png)

    @router.command(
        "luck",
        aliases=("欧非榜", "抽卡排行"),
        usage="/欧非榜",
        summary="查看本群终末地抽卡平均出金欧非榜",
        category="寻访分析",
    )
    async def cmd_luck(ctx: CommandContext) -> None:
        if ctx.event.scene != "group":
            await ctx.reply_text("请在群聊中使用 /欧非榜 查看全群排行。")
            return

        users = await ctx.db.get_group_gacha_users(ctx.event.group_openid)
        entries: list[dict[str, object]] = []
        for u in users:
            rows = await ctx.db.get_gacha_records(u["user_openid"])
            stats = analyze_pulls(rows)
            entries.append(
                {
                    "nickname": u["nickname"],
                    "total": stats["total"],
                    "six_count": stats["six_count"],
                    "avg_six": stats["avg_six"],
                }
            )

        # Users with at least one 6-star ranked first by lowest average cost
        entries.sort(
            key=lambda e: (
                0 if int(e["six_count"]) > 0 else 1,
                float(e["avg_six"]) if int(e["six_count"]) > 0 else 9999.0,
                -int(e["total"]),
            )
        )
        png = render_leaderboard_card(entries)
        await ctx.reply_image(png)
