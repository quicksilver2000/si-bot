"""Group administration plugin: per-group module toggles, news subscription, and admins."""

from __future__ import annotations

from si_bot.framework import BotRouter, CommandContext
from si_bot.render import render_group_admin_card


def register_group_admin_plugin(router: BotRouter) -> None:
    """Register /群管理 command."""

    @router.command(
        "group_admin",
        aliases=("群管理", "group_admin"),
        usage="/群管理 [子指令]",
        summary="管理本群功能模块开关、公告订阅与群管理员",
        category="群管理",
    )
    async def cmd_group_admin(ctx: CommandContext) -> None:
        if ctx.event.scene != "group":
            await ctx.reply_text("请在群聊中使用 /群管理。")
            return

        group_id = ctx.event.group_openid
        gs = await ctx.db.get_group_settings(group_id)
        all_cats = [c for c in router.list_categories() if c not in ("系统核心", "群管理")]

        if not ctx.args or ctx.args[0] in ("状态", "status"):
            await ctx.reply_image(render_group_admin_card(group_id, gs, all_cats))
            return

        # Permission check: global admin, existing group admin, or bootstrap first caller if empty
        global_admins = ctx.settings.admin_openid_set
        group_admins = set(gs["admin_openids"])
        is_allowed = (
            ctx.event.user_openid in global_admins
            or ctx.event.user_openid in group_admins
            or (not global_admins and not group_admins)
        )
        if not is_allowed:
            await ctx.reply_text("权限不足：仅机器人超级管理员或本群已授权管理员可执行修改操作。")
            return

        sub = ctx.args[0]
        if sub == "功能" and len(ctx.args) >= 3:
            cat = ctx.args[1].strip()
            action = ctx.args[2].strip().lower()
            if cat not in all_cats:
                await ctx.reply_text(f"未知分类 [{cat}]，可选分类：{'、'.join(all_cats)}")
                return
            if action not in ("开", "关", "on", "off"):
                await ctx.reply_text("用法：/群管理 功能 <分类名> <开|关>")
                return
            disabled = set(gs["disabled_categories"])
            if action in ("开", "on"):
                disabled.discard(cat)
            else:
                disabled.add(cat)
            updated = await ctx.db.update_group_settings(
                group_id, disabled_categories=sorted(disabled)
            )
            await ctx.reply_image(
                render_group_admin_card(group_id, updated, all_cats),
                caption=f"已{'启用' if action in ('开', 'on') else '关闭'} [{cat}] 模块。",
            )
            return

        if sub == "公告订阅" and len(ctx.args) >= 2:
            action = ctx.args[1].strip().lower()
            if action not in ("开", "关", "on", "off"):
                await ctx.reply_text("用法：/群管理 公告订阅 <开|关>")
                return
            enabled = action in ("开", "on")
            updated = await ctx.db.update_group_settings(group_id, subscribe_news=enabled)
            await ctx.reply_image(
                render_group_admin_card(group_id, updated, all_cats),
                caption=f"本群官方公告订阅已{'开启' if enabled else '关闭'}。",
            )
            return

        if sub in ("添加管理", "移除管理") and len(ctx.args) >= 2:
            target_id = ctx.args[1].strip()
            admins = set(gs["admin_openids"])
            if sub == "添加管理":
                admins.add(target_id)
                msg = f"已添加群管理员 {target_id[:10]}..."
            else:
                admins.discard(target_id)
                msg = f"已移除群管理员 {target_id[:10]}..."
            await ctx.db.update_group_settings(group_id, admin_openids=sorted(admins))
            await ctx.reply_text(msg)
            return

        await ctx.reply_text(
            "用法：\n"
            "/群管理 状态\n"
            "/群管理 功能 <分类> <开|关>\n"
            "/群管理 公告订阅 <开|关>\n"
            "/群管理 添加管理 <openid> | 移除管理 <openid>"
        )
