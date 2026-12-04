"""Gacha plugin: sync Endfield headhunting records, analysis card, and group luck leaderboard."""

from __future__ import annotations

from si_bot.framework import BotRouter, CommandContext
from si_bot.integrations import EndfieldGachaClient, analyze_pulls, simulate_pulls
from si_bot.render import (
    render_gacha_card,
    render_gacha_sim_card,
    render_global_gacha_card,
    render_leaderboard_card,
)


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

    @router.command(
        "global_gacha",
        aliases=("全服寻访分析", "全服抽卡", "global_gacha"),
        usage="/全服寻访分析",
        summary="查看本协议终端全服匿名汇总寻访统计",
        category="寻访分析",
    )
    async def cmd_global_gacha(ctx: CommandContext) -> None:
        stats = await ctx.db.get_global_gacha_stats()
        await ctx.reply_image(render_global_gacha_card(stats))

    @router.command(
        "gacha_sim",
        aliases=("寻访模拟", "模拟抽卡", "十连", "sim"),
        usage="/寻访模拟 [1|10|重置]",
        summary="按80小保底/120大保底规则模拟终末地寻访",
        category="寻访分析",
    )
    async def cmd_gacha_sim(ctx: CommandContext) -> None:
        arg = (ctx.args[0].strip().lower() if ctx.args else "10")
        if arg in ("重置", "reset"):
            await ctx.db.reset_gacha_sim_state(ctx.event.user_openid)
            await ctx.reply_text("已重置你的寻访模拟垫抽与大保底计数！")
            return

        count = 10
        if arg in ("1", "单抽"):
            count = 1
        elif arg in ("10", "十连"):
            count = 10

        state = await ctx.db.get_gacha_sim_state(ctx.event.user_openid)
        results, new_state = simulate_pulls(count, state)
        await ctx.db.save_gacha_sim_state(ctx.event.user_openid, new_state)

        acct = await ctx.db.get_skland_account(ctx.event.user_openid)
        nickname = acct["nickname"] if acct else ctx.event.user_openid[:8]
        await ctx.reply_image(render_gacha_sim_card(nickname, results, new_state))
