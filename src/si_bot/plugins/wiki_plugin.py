"""Game Wiki plugin powered by EndfieldData: operators, weapons, equip suits, items, essence."""

from __future__ import annotations

from si_bot.framework import BotRouter, CommandContext
from si_bot.integrations import EndfieldDataStore, ProductionPlanner
from si_bot.render import (
    render_equip_card,
    render_essence_card,
    render_item_card,
    render_operator_wiki_card,
    render_weapon_card,
)


def register_wiki_plugin(router: BotRouter) -> None:
    """Register EndfieldData game encyclopedia and essence lookup commands."""

    @router.command(
        "op_wiki",
        aliases=("干员查询", "干员", "op"),
        usage="/干员查询 <干员名>",
        summary="查询终末地干员基础属性、职业与定位",
        category="游戏百科",
    )
    async def cmd_operator(ctx: CommandContext) -> None:
        store: EndfieldDataStore = ctx.services["gamedata"]
        if not ctx.raw_args:
            samples = "、".join(store.list_sample_names("operators"))
            await ctx.reply_text(f"用法：/干员查询 <干员名>\n示例：{samples}")
            return
        op = store.find_operator(ctx.raw_args)
        if not op:
            await ctx.reply_text(f"未找到干员：{ctx.raw_args}（可尝试 /数据更新 同步最新词条）")
            return
        await ctx.reply_image(render_operator_wiki_card(op))

    @router.command(
        "weapon_wiki",
        aliases=("武器查询", "武器", "weapon"),
        usage="/武器查询 <武器名>",
        summary="查询武器星级详情与适配基质刷取点",
        category="游戏百科",
    )
    async def cmd_weapon(ctx: CommandContext) -> None:
        store: EndfieldDataStore = ctx.services["gamedata"]
        if not ctx.raw_args:
            samples = "、".join(store.list_sample_names("weapons"))
            await ctx.reply_text(f"用法：/武器查询 <武器名>\n示例：{samples}")
            return
        wpn = store.find_weapon(ctx.raw_args)
        if not wpn:
            await ctx.reply_text(f"未找到武器：{ctx.raw_args}（可尝试 /数据更新 同步最新词条）")
            return
        essence = store.find_weapon_essence_spots(str(wpn.get("name", ctx.raw_args)))
        await ctx.reply_image(render_weapon_card(wpn, essence))

    @router.command(
        "equip_wiki",
        aliases=("装备查询", "装备", "套装", "equip"),
        usage="/装备查询 <套装名>",
        summary="查询游戏内装备套装效果与部件列表",
        category="游戏百科",
    )
    async def cmd_equip(ctx: CommandContext) -> None:
        store: EndfieldDataStore = ctx.services["gamedata"]
        if not ctx.raw_args:
            samples = "、".join(store.list_sample_names("equip_suits"))
            await ctx.reply_text(f"用法：/装备查询 <套装名>\n示例：{samples}")
            return
        suit = store.find_equip_suit(ctx.raw_args)
        if not suit:
            await ctx.reply_text(f"未找到装备套装：{ctx.raw_args}")
            return
        await ctx.reply_image(render_equip_card(suit))

    @router.command(
        "item_wiki",
        aliases=("物品查询", "物品", "item"),
        usage="/物品查询 <物品名>",
        summary="查询游戏内物品详情及关联工业配方",
        category="游戏百科",
    )
    async def cmd_item(ctx: CommandContext) -> None:
        store: EndfieldDataStore = ctx.services["gamedata"]
        planner: ProductionPlanner = ctx.services["planner"]
        if not ctx.raw_args:
            samples = "、".join(store.list_sample_names("items"))
            await ctx.reply_text(f"用法：/物品查询 <物品名>\n示例：{samples}")
            return
        item = store.find_item(ctx.raw_args)
        if not item:
            await ctx.reply_text(f"未找到物品：{ctx.raw_args}")
            return
        recipe = planner.get_recipe(str(item.get("name", ctx.raw_args)))
        await ctx.reply_image(render_item_card(item, recipe))

    @router.command(
        "essence_wiki",
        aliases=("基质查询", "基质", "essence"),
        usage="/基质查询 <武器名或词条>",
        summary="查询武器基质刷取点及可顺带刷取的副产物武器",
        category="游戏百科",
    )
    async def cmd_essence(ctx: CommandContext) -> None:
        store: EndfieldDataStore = ctx.services["gamedata"]
        if not ctx.raw_args:
            samples = "、".join(store.list_sample_names("weapons", limit=5))
            await ctx.reply_text(
                f"用法：/基质查询 <武器名 或 词条组合>\n示例：/基质查询 宏愿  或  /基质查询 力量 攻击\n当前收录武器：{samples}"
            )
            return
        info = store.find_weapon_essence_spots(ctx.raw_args)
        if not info:
            await ctx.reply_text(f"未找到匹配的武器或基质词条：{ctx.raw_args}")
            return
        await ctx.reply_image(render_essence_card(info))
