"""Industry plugin: AIC production chain calculator & group blueprint library."""

from __future__ import annotations

from si_bot.framework import BotRouter, CommandContext
from si_bot.integrations import ProductionPlanner
from si_bot.render import render_production_card


def register_industry_plugin(router: BotRouter) -> None:
    """Register AIC production line planning and blueprint sharing commands."""

    @router.command(
        "prod",
        aliases=("合成查询", "产线", "工厂", "计算"),
        usage="/合成查询 <物品> [速率]",
        summary="查询完整合成途径与AIC产线设备/功耗配平",
        category="工业产线",
    )
    async def cmd_prod(ctx: CommandContext) -> None:
        planner: ProductionPlanner = ctx.services["planner"]
        if not ctx.args:
            supported = "、".join(planner.list_items())
            await ctx.reply_text(
                f"用法：/产线 <物品名> [目标速率/min]\n当前内置物品：{supported}"
            )
            return

        item_query = ctx.args[0]
        rate = 6.0
        if len(ctx.args) >= 2:
            try:
                rate = float(ctx.args[1])
            except ValueError:
                await ctx.reply_text("产量速率必须是数字，例如：/产线 初级源石电池 12")
                return

        try:
            plan = planner.solve(item_query, rate)
        except (KeyError, ValueError) as exc:
            await ctx.reply_text(str(exc))
            return

        png = render_production_card(plan["target"], plan["rate"], plan)
        await ctx.reply_image(png)

    @router.command(
        "recipe",
        aliases=("配方",),
        usage="/配方 <物品>",
        summary="查看指定终末地工业物品的合成配方与设备",
        category="工业产线",
    )
    async def cmd_recipe(ctx: CommandContext) -> None:
        planner: ProductionPlanner = ctx.services["planner"]
        if not ctx.args:
            await ctx.reply_text(f"用法：/配方 <物品名>\n支持物品：{'、'.join(planner.list_items())}")
            return
        recipe = planner.get_recipe(ctx.args[0])
        if not recipe:
            await ctx.reply_text(f"未找到配方：{ctx.args[0]}")
            return
        inputs_str = " + ".join(f"{k}x{v}" for k, v in (recipe.get("inputs") or {}).items())
        await ctx.reply_text(
            f"[{recipe['output']}] 设备：{recipe['machine']} ({recipe['time_sec']}s/次)\n"
            f"输入：{inputs_str} -> 输出：{recipe['output']}x{recipe['output_qty']}"
        )

    @router.command(
        "bp_save",
        aliases=("蓝图存", "存蓝图"),
        usage="/蓝图存 <名称> <蓝图码> [说明]",
        summary="将好用的工厂蓝图码保存到本群蓝图库",
        category="工业产线",
    )
    async def cmd_bp_save(ctx: CommandContext) -> None:
        if len(ctx.args) < 2:
            await ctx.reply_text("用法：/蓝图存 <蓝图名称> <蓝图代码> [简短说明]")
            return
        name = ctx.args[0].strip()
        code = ctx.args[1].strip()
        desc = " ".join(ctx.args[2:]).strip()
        group_id = ctx.event.group_openid or ctx.event.user_openid
        await ctx.db.upsert_blueprint(
            group_openid=group_id,
            author_openid=ctx.event.user_openid,
            name=name,
            code=code,
            description=desc,
        )
        await ctx.reply_text(f"蓝图 [{name}] 已保存至共享库！发送 /蓝图查 {name} 可随时取用。")

    @router.command(
        "bp_find",
        aliases=("蓝图查询", "蓝图查", "查蓝图", "蓝图"),
        usage="/蓝图查询 [关键词]",
        summary="搜索指定蓝图或展示本群共享蓝图",
        category="工业产线",
    )
    async def cmd_bp_find(ctx: CommandContext) -> None:
        group_id = ctx.event.group_openid or ctx.event.user_openid
        keyword = ctx.raw_args.strip()
        rows = await ctx.db.search_blueprints(group_id, keyword=keyword, limit=5)
        if not rows:
            await ctx.reply_text("未找到匹配的蓝图。可使用 /蓝图存 <名称> <蓝图码> [说明] 添加。")
            return
        lines: list[str] = ["[本群蓝图库检索结果]"]
        for r in rows:
            desc = f" - {r['description']}" if r["description"] else ""
            lines.append(f"• {r['name']}{desc}\n  蓝图码: {r['code']}")
        await ctx.reply_text("\n".join(lines))

    @router.command(
        "bp_del",
        aliases=("蓝图删", "删蓝图"),
        usage="/蓝图删 <名称>",
        summary="从本群蓝图库删除指定蓝图",
        category="工业产线",
    )
    async def cmd_bp_del(ctx: CommandContext) -> None:
        if not ctx.args:
            await ctx.reply_text("用法：/蓝图删 <蓝图名称>")
            return
        group_id = ctx.event.group_openid or ctx.event.user_openid
        ok = await ctx.db.delete_blueprint(group_id, ctx.args[0].strip())
        if ok:
            await ctx.reply_text(f"已删除蓝图 [{ctx.args[0].strip()}]。")
        else:
            await ctx.reply_text(f"未找到名为 [{ctx.args[0].strip()}] 的蓝图。")
