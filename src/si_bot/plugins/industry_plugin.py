"""Industry plugin: AIC production chain calculator & group blueprint library."""

from __future__ import annotations

import asyncio
import re

from si_bot.framework import BotRouter, CommandContext
from si_bot.integrations import EndfieldDataStore, ProductionPlanner, WarfarinWikiClient
from si_bot.integrations.production import gas_env_label
from si_bot.render import render_production_card

_FORMATION_LVL_RE = re.compile(r"^(?:lv?\.?)?([1-4])[阶级]?$", re.IGNORECASE)


def register_industry_plugin(router: BotRouter) -> None:
    """Register AIC production line planning and blueprint sharing commands."""

    @router.command(
        "prod",
        aliases=("合成查询", "产线", "工厂", "计算"),
        usage="/合成查询 <物品> [速率] [1-4阶]",
        summary="查询完整合成途径与AIC产线设备/功耗/气驱配平",
        category="工业产线",
    )
    async def cmd_prod(ctx: CommandContext) -> None:
        planner: ProductionPlanner = ctx.services["planner"]
        if not ctx.args:
            supported = "、".join(planner.list_items())
            await ctx.reply_text(
                f"用法：/合成查询 <物品名> [目标速率/min] [1-4阶]\n当前内置物品：{supported}"
            )
            return

        item_query = ctx.args[0]
        rate = 6.0
        formation_level: int | None = None
        for extra in ctx.args[1:]:
            lvl_m = _FORMATION_LVL_RE.match(extra.strip())
            if lvl_m and not extra.strip().isdigit():
                formation_level = int(lvl_m.group(1))
                continue
            try:
                rate = float(extra)
            except ValueError:
                if lvl_m:
                    formation_level = int(lvl_m.group(1))
                else:
                    await ctx.reply_text(
                        "参数格式错误，示例：/合成查询 重息壤 6 4阶 或 /合成查询 初级源石电池 12"
                    )
                    return

        try:
            plan = planner.solve(item_query, rate, formation_level=formation_level)
        except (KeyError, ValueError) as exc:
            await ctx.reply_text(str(exc))
            return

        item_icons: dict[str, bytes] = {}
        machine_icons: dict[str, bytes] = {}
        warfarin: WarfarinWikiClient | None = ctx.services.get("warfarin")
        gamedata: EndfieldDataStore | None = ctx.services.get("gamedata")

        if warfarin is not None:
            graph = plan.get("graph") or {}
            item_hints: dict[str, str] = {plan["target"]: ""}
            machine_hints: dict[str, tuple[str, str]] = {}

            for n in graph.get("nodes") or []:
                iname = str(n.get("item") or "")
                iid = str(n.get("item_id") or "")
                if iname:
                    item_hints.setdefault(iname, iid)
                    if iid and not item_hints[iname]:
                        item_hints[iname] = iid
                mname = str(n.get("machine") or "")
                mid = str(n.get("machine_id") or "")
                if mname:
                    m_meta = planner.machines.get(mname) or {}
                    machine_hints.setdefault(
                        mname,
                        (str(m_meta.get("icon_id") or ""), mid or str(m_meta.get("id") or "")),
                    )

            for m in plan.get("machines") or []:
                mname = str(m.get("machine") or "")
                if mname and mname not in machine_hints:
                    m_meta = planner.machines.get(mname) or {}
                    machine_hints[mname] = (
                        str(m_meta.get("icon_id") or ""),
                        str(m_meta.get("id") or ""),
                    )
                iname = str(m.get("item") or "")
                if iname and " / " not in iname:
                    item_hints.setdefault(iname, "")

            for raw in plan.get("raw_inputs") or []:
                iname = str(raw.get("item") or "")
                if iname:
                    item_hints.setdefault(iname, "")

            if gamedata is not None:
                for iname, cur_id in list(item_hints.items()):
                    if not cur_id:
                        matched = gamedata.find_item(iname)
                        if (
                            matched
                            and str(matched.get("name") or "").strip().lower()
                            == iname.strip().lower()
                        ):
                            item_hints[iname] = str(
                                matched.get("icon_id") or matched.get("id") or ""
                            )

            item_names = list(item_hints.keys())
            machine_names = list(machine_hints.keys())
            tasks = [
                warfarin.fetch_item_icon(item_id=item_hints[name], item_name=name)
                for name in item_names
            ] + [
                warfarin.fetch_facility_icon(
                    machine_name=name,
                    icon_id=machine_hints[name][0],
                    machine_id=machine_hints[name][1],
                )
                for name in machine_names
            ]
            results = await asyncio.gather(*tasks, return_exceptions=True)
            for idx, name in enumerate(item_names):
                res = results[idx]
                if isinstance(res, bytes) and res:
                    item_icons[name] = res
            offset = len(item_names)
            for idx, name in enumerate(machine_names):
                res = results[offset + idx]
                if isinstance(res, bytes) and res:
                    machine_icons[name] = res

        png = render_production_card(
            plan["target"],
            plan["rate"],
            plan,
            item_icons=item_icons or None,
            machine_icons=machine_icons or None,
        )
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
        recipes = planner.get_all_recipes(ctx.args[0])
        if not recipes:
            await ctx.reply_text(f"未找到配方：{ctx.args[0]}")
            return
        lines: list[str] = []
        for idx, recipe in enumerate(recipes[:4]):
            inputs_str = " + ".join(
                f"{k}x{v}" for k, v in (recipe.get("inputs") or {}).items()
            )
            env_tag = gas_env_label(recipe.get("gas_env"))
            form_tag = str(recipe.get("formation") or "").strip()
            tags: list[str] = []
            if idx == 0:
                tags.append("推荐最高效")
            if env_tag:
                tags.append(env_tag)
            if form_tag:
                tags.append(form_tag)
            tag_str = f" [{' · '.join(tags)}]" if tags else ""
            lines.append(
                f"[{recipe['output']}]{tag_str} 设备：{recipe['machine']} ({recipe['time_sec']}s/次)\n"
                f"输入：{inputs_str} -> 输出：{recipe['output']}x{recipe['output_qty']}"
            )
        await ctx.reply_text("\n".join(lines))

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
