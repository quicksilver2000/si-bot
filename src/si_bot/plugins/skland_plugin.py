"""Skland plugin: QR/Token binding, daily auto-signin, stamina note, and operator card."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from typing import Any

from si_bot.config import resolve_tz
from si_bot.db import Database
from si_bot.framework import BotRouter, CommandContext, DailyScheduler
from si_bot.integrations import SklandClient, SklandError
from si_bot.render import (
    render_crisis_card,
    render_domain_card,
    render_monument_card,
    render_note_card,
    render_profile_card,
    render_qr_card,
    render_spaceship_card,
)

logger = logging.getLogger(__name__)

_ACTIVE_QR_TASKS: dict[str, asyncio.Task[None]] = {}
_QR_POLL_INTERVAL = 3.0
_QR_POLL_ATTEMPTS = 60  # 60 * 3s = 180s (3 minutes)
_PENDING_SCAN_STATUSES = frozenset({0, 1, 100, 101})


def _filter_profile_chars(
    chars: list[dict[str, Any]], raw_filter: str
) -> tuple[list[dict[str, Any]], str]:
    """Sort and filter Skland roster by rarity/keyword for `/面板`."""
    ordered = sorted(
        chars,
        key=lambda c: (
            -int(c.get("rarity") or 0),
            -int(c.get("level") or 0),
            -int(c.get("evolve_phase") or 0),
            -int(c.get("potential") or 0),
            str(c.get("name") or ""),
        ),
    )
    raw = raw_filter.strip().lower()
    if not raw or raw in {"6", "6星", "六星", "6★"}:
        six = [c for c in ordered if int(c.get("rarity") or 0) >= 6]
        if six:
            return six, "全部 6★ 干员"
        return ordered, "全部已拥有干员"
    if raw in {"5", "5星", "五星", "5★"}:
        return [c for c in ordered if int(c.get("rarity") or 0) >= 5], "全部 6★ & 5★ 干员"
    if raw in {"仅5星", "只看5星", "纯5星", "5only"}:
        return [c for c in ordered if int(c.get("rarity") or 0) == 5], "仅 5★ 干员"
    if raw in {"全部", "all", "所有", "全员"}:
        return ordered, "全部已拥有干员"
    matched = [c for c in ordered if raw in str(c.get("name") or "").lower()]
    return matched, f"筛选：{raw_filter.strip()}"


async def _fetch_avatars(
    skland: SklandClient, urls: set[str], cache_dir: Any
) -> dict[str, bytes]:
    avatars: dict[str, bytes] = {}
    if not urls:
        return avatars
    sem = asyncio.Semaphore(8)

    async def _one(u: str) -> tuple[str, bytes | None]:
        async with sem:
            return u, await skland.fetch_avatar_bytes(u, cache_dir=cache_dir)

    for u, data in await asyncio.gather(*(_one(u) for u in urls)):
        if data:
            avatars[u] = data
    return avatars


async def _bind_with_hg_token(
    db: Database,
    skland: SklandClient,
    user_openid: str,
    hg_token: str,
) -> dict[str, str]:
    cred, sign_token = await skland.exchange_token_to_cred(hg_token)
    binding = await skland.get_endfield_binding(cred, sign_token)
    await db.upsert_skland_account(
        user_openid=user_openid,
        hg_token=hg_token,
        cred=cred,
        sign_token=sign_token,
        role_id=binding["role_id"],
        server_id=binding["server_id"],
        nickname=binding["nickname"],
        auto_signin=True,
    )
    return binding


async def _with_cred_refresh(
    db: Database,
    skland: SklandClient,
    acct: dict[str, Any],
    coro_factory: Any,
) -> Any:
    """Execute a Skland call and refresh cred once if expired."""
    try:
        return await coro_factory(acct["cred"], acct["sign_token"])
    except SklandError:
        if not acct.get("hg_token"):
            raise
        cred, sign_token = await skland.exchange_token_to_cred(acct["hg_token"])
        await db.update_skland_creds(acct["user_openid"], cred, sign_token)
        return await coro_factory(cred, sign_token)


def register_skland_plugin(router: BotRouter, scheduler: DailyScheduler) -> None:
    """Register Skland Endfield commands and daily auto-signin job."""

    async def _daily_signin_job() -> None:
        skland: SklandClient | None = router.services.get("skland")  # type: ignore[assignment]
        if skland is None:
            return
        today = datetime.now(resolve_tz(router.settings.tz)).strftime("%Y-%m-%d")
        accounts = await router.db.list_auto_signin_accounts()
        ok_cnt = 0
        for acct in accounts:
            if acct.get("last_signin_date") == today:
                continue
            try:
                await _with_cred_refresh(
                    router.db,
                    skland,
                    acct,
                    lambda c, s, a=acct: skland.endfield_attendance(
                        c, s, role_id=a["role_id"], server_id=a["server_id"]
                    ),
                )
                await router.db.mark_signed_today(acct["user_openid"], today)
                ok_cnt += 1
            except Exception as exc:
                logger.warning(
                    "Auto signin failed for %s: %s", acct["user_openid"][:8], exc
                )
            await asyncio.sleep(1.0)
        logger.info("Daily Skland auto-signin finished: %d/%d succeeded", ok_cnt, len(accounts))

    scheduler.add_daily_job(
        "skland_auto_signin",
        router.settings.signin_cron_hour,
        router.settings.signin_cron_minute,
        _daily_signin_job,
    )

    @router.command(
        "bind",
        aliases=("绑定", "扫码绑定"),
        usage="/绑定 [Token]",
        summary="森空岛扫码绑定或传入通行证 Token 绑定",
        category="森空岛终端",
    )
    async def cmd_bind(ctx: CommandContext) -> None:
        skland: SklandClient = ctx.services["skland"]
        if ctx.raw_args:
            try:
                binding = await _bind_with_hg_token(
                    ctx.db, skland, ctx.event.user_openid, ctx.raw_args.strip()
                )
            except SklandError as exc:
                await ctx.reply_text(f"绑定失败：{exc}")
                return
            await ctx.reply_text(
                f"绑定成功！管理员 [{binding['nickname']}] (UID: {binding['role_id']}) 已开启每日自动签到。"
            )
            return

        # Cancel prior QR task for same user if still running
        old_task = _ACTIVE_QR_TASKS.pop(ctx.event.user_openid, None)
        if old_task and not old_task.done():
            old_task.cancel()

        try:
            scan_id, scan_url = await skland.create_scan_login()
        except SklandError as exc:
            await ctx.reply_text(f"获取扫码二维码失败：{exc}")
            return

        qr_png = render_qr_card(
            scan_url,
            "森空岛账号扫码绑定",
            "请在 3 分钟内使用森空岛 APP 扫码确认授权（请勿让他人扫你的码）",
        )
        await ctx.reply_image(qr_png)

        async def _poll_qr() -> None:
            consecutive_errors = 0
            try:
                for _ in range(_QR_POLL_ATTEMPTS):
                    await asyncio.sleep(_QR_POLL_INTERVAL)
                    status, scan_code, msg = await skland.check_scan_status(scan_id)
                    if scan_code:
                        hg_token = await skland.get_token_by_scan_code(scan_code)
                        binding = await _bind_with_hg_token(
                            ctx.db, skland, ctx.event.user_openid, hg_token
                        )
                        await ctx.reply_text(
                            f"扫码绑定成功！欢迎管理员 [{binding['nickname']}]，已默认开启每日自动签到。"
                        )
                        return
                    if status in _PENDING_SCAN_STATUSES:
                        consecutive_errors = 0
                        continue
                    if status == -1:
                        consecutive_errors += 1
                        if consecutive_errors < 3:
                            continue
                        await ctx.reply_text("扫码状态查询连续超时，请稍后重新发送 /绑定。")
                        return
                    detail = msg or f"状态码 {status}"
                    await ctx.reply_text(
                        f"绑定二维码已过期或被取消（{detail}），请重新发送 /绑定。"
                    )
                    return
                await ctx.reply_text("扫码超时（3 分钟内未确认），请重新发送 /绑定。")
            except asyncio.CancelledError:
                return
            except Exception as exc:
                logger.warning("QR poll failed: %s", exc)
                await ctx.reply_text(f"扫码绑定过程异常：{exc}")
            finally:
                if _ACTIVE_QR_TASKS.get(ctx.event.user_openid) is asyncio.current_task():
                    _ACTIVE_QR_TASKS.pop(ctx.event.user_openid, None)

        _ACTIVE_QR_TASKS[ctx.event.user_openid] = asyncio.create_task(_poll_qr())

    @router.command(
        "unbind",
        aliases=("解绑",),
        usage="/解绑",
        summary="解除当前账号的森空岛绑定信息",
        category="森空岛终端",
    )
    async def cmd_unbind(ctx: CommandContext) -> None:
        deleted = await ctx.db.delete_skland_account(ctx.event.user_openid)
        if deleted:
            await ctx.reply_text("已解除当前账号的森空岛绑定并清除本地凭证。")
        else:
            await ctx.reply_text("你尚未绑定森空岛账号。")

    @router.command(
        "signin",
        aliases=("签到",),
        usage="/签到",
        summary="立即执行一次终末地森空岛每日签到",
        category="森空岛终端",
    )
    async def cmd_signin(ctx: CommandContext) -> None:
        acct = await ctx.db.get_skland_account(ctx.event.user_openid)
        if not acct:
            await ctx.reply_text("请先发送 /绑定 完成森空岛账号绑定。")
            return
        skland: SklandClient = ctx.services["skland"]
        try:
            res = await _with_cred_refresh(
                ctx.db,
                skland,
                acct,
                lambda c, s: skland.endfield_attendance(
                    c, s, role_id=acct["role_id"], server_id=acct["server_id"]
                ),
            )
            today = datetime.now().strftime("%Y-%m-%d")
            await ctx.db.mark_signed_today(acct["user_openid"], today)
            rewards = "、".join(res["rewards"])
            await ctx.reply_text(f"[{acct['nickname']}] 终末地签到成功！获得：{rewards}")
        except SklandError as exc:
            await ctx.reply_text(f"签到失败：{exc}")

    @router.command(
        "autosign",
        aliases=("自动签到",),
        usage="/自动签到 <开|关>",
        summary="开启或关闭每日定时自动签到",
        category="森空岛终端",
    )
    async def cmd_autosign(ctx: CommandContext) -> None:
        arg = ctx.args[0] if ctx.args else ""
        if arg not in {"开", "关", "on", "off"}:
            await ctx.reply_text("用法：/自动签到 开  或  /自动签到 关")
            return
        enabled = arg in {"开", "on"}
        ok = await ctx.db.set_auto_signin(ctx.event.user_openid, enabled)
        if not ok:
            await ctx.reply_text("请先使用 /绑定 绑定森空岛账号。")
            return
        await ctx.reply_text(f"每日自动签到已{'开启' if enabled else '关闭'}。")

    @router.command(
        "skland_hub",
        aliases=("森空岛管理", "森空岛", "skland"),
        usage="/森空岛管理",
        summary="查看森空岛绑定状态、签到开关与常用操作指引",
        category="森空岛终端",
    )
    async def cmd_skland_hub(ctx: CommandContext) -> None:
        acct = await ctx.db.get_skland_account(ctx.event.user_openid)
        if not acct:
            await ctx.reply_text(
                "【森空岛账户管理】当前未绑定账号。\n"
                "• 发送 /绑定 获取扫码二维码\n"
                "• 发送 /绑定 <Token> 直接使用通行证绑定"
            )
            return
        status_txt = "已开启" if acct.get("auto_signin") else "已关闭"
        last_date = acct.get("last_signin_date") or "尚未记录"
        await ctx.reply_text(
            f"【森空岛账户管理】\n"
            f"管理员：{acct['nickname']} (UID: {acct['role_id']})\n"
            f"每日自动签到：{status_txt}（最近签到：{last_date}）\n"
            f"快捷操作：/签到 | /自动签到 开/关 | /理智查询 | /帝江号查询 | /地区查询 | /解绑"
        )

    @router.command(
        "note",
        aliases=("理智查询", "便签", "理智"),
        usage="/理智查询",
        summary="生成终末地实时理智与日常便签卡片",
        category="森空岛终端",
    )
    async def cmd_note(ctx: CommandContext) -> None:
        acct = await ctx.db.get_skland_account(ctx.event.user_openid)
        if not acct:
            await ctx.reply_text("请先发送 /绑定 完成森空岛账号绑定。")
            return
        skland: SklandClient = ctx.services["skland"]
        try:
            card_data = await _with_cred_refresh(
                ctx.db,
                skland,
                acct,
                lambda c, s: skland.get_endfield_card(
                    c, s, role_id=acct["role_id"], server_id=acct["server_id"]
                ),
            )
        except SklandError as exc:
            await ctx.reply_text(f"获取实时便签失败：{exc}")
            return

        png = render_note_card(
            nickname=card_data["nickname"],
            role_id=card_data["role_id"],
            stamina=card_data["stamina"],
            max_stamina=card_data["max_stamina"],
            recover_text=card_data["recover_text"],
            extra_items=card_data["extra_items"],
        )
        await ctx.reply_image(png)

    @router.command(
        "profile",
        aliases=("面板", "角色"),
        usage="/面板 [5星|全部|干员名]",
        summary="展示全部6星干员面板与头像（支持 5星 / 全部 筛选）",
        category="森空岛终端",
    )
    async def cmd_profile(ctx: CommandContext) -> None:
        acct = await ctx.db.get_skland_account(ctx.event.user_openid)
        if not acct:
            await ctx.reply_text("请先发送 /绑定 完成森空岛账号绑定。")
            return
        skland: SklandClient = ctx.services["skland"]
        try:
            card_data = await _with_cred_refresh(
                ctx.db,
                skland,
                acct,
                lambda c, s: skland.get_endfield_card(
                    c, s, role_id=acct["role_id"], server_id=acct["server_id"]
                ),
            )
        except SklandError as exc:
            await ctx.reply_text(f"获取干员面板失败：{exc}")
            return

        all_chars: list[dict[str, Any]] = card_data.get("chars") or []
        shown, filter_label = _filter_profile_chars(all_chars, ctx.raw_args)
        if ctx.raw_args.strip() and not shown:
            await ctx.reply_text(
                f"未在已绑定账号的干员列表中找到符合「{ctx.raw_args.strip()}」的干员。"
            )
            return

        urls = {
            str(ch.get("avatar_url") or "")
            for ch in shown
            if ch.get("avatar_url")
        }
        avatars = await _fetch_avatars(skland, urls, ctx.settings.cache_dir)

        six_count = sum(1 for c in all_chars if int(c.get("rarity") or 0) >= 6)
        five_count = sum(1 for c in all_chars if int(c.get("rarity") or 0) == 5)
        png = render_profile_card(
            nickname=card_data["nickname"],
            level=card_data["level"],
            chars=shown,
            avatars=avatars,
            filter_label=filter_label,
            total_count=len(all_chars),
            six_count=six_count,
            five_count=five_count,
        )
        await ctx.reply_image(png)

    async def _fetch_card_or_notify(ctx: CommandContext) -> dict[str, Any] | None:
        acct = await ctx.db.get_skland_account(ctx.event.user_openid)
        if not acct:
            await ctx.reply_text("请先发送 /绑定 或 /森空岛管理 完成账号绑定。")
            return None
        skland: SklandClient = ctx.services["skland"]
        try:
            return await _with_cred_refresh(
                ctx.db,
                skland,
                acct,
                lambda c, s: skland.get_endfield_card(
                    c, s, role_id=acct["role_id"], server_id=acct["server_id"]
                ),
            )
        except SklandError as exc:
            await ctx.reply_text(f"获取森空岛数据失败：{exc}")
            return None

    @router.command(
        "spaceship",
        aliases=("帝江号查询", "帝江号", "spaceship"),
        usage="/帝江号查询",
        summary="查询帝江号舱室等级与驻守干员信息",
        category="森空岛终端",
    )
    async def cmd_spaceship(ctx: CommandContext) -> None:
        data = await _fetch_card_or_notify(ctx)
        if data is None:
            return
        spaceship = data["spaceship"]
        rooms = spaceship.get("rooms") or []
        gamedata = ctx.services.get("gamedata")
        urls: set[str] = set()
        for rm in rooms:
            for member in rm.get("staff") or []:
                if not isinstance(member, dict):
                    continue
                cid = str(member.get("char_id") or "")
                if gamedata is not None and cid and str(member.get("name", "")).startswith("chr_"):
                    op = gamedata.find_operator(cid)
                    if op and op.get("name"):
                        member["name"] = str(op["name"])
                if member.get("avatar_url"):
                    urls.add(str(member["avatar_url"]))
        skland: SklandClient = ctx.services["skland"]
        avatars = await _fetch_avatars(skland, urls, ctx.settings.cache_dir)
        await ctx.reply_image(
            render_spaceship_card(data["nickname"], spaceship, avatars=avatars)
        )

    @router.command(
        "domain",
        aliases=("地区查询", "地区", "地区建设", "domain"),
        usage="/地区查询",
        summary="查询终末地各地区建设进度与调度等级",
        category="森空岛终端",
    )
    async def cmd_domain(ctx: CommandContext) -> None:
        data = await _fetch_card_or_notify(ctx)
        if data is not None:
            await ctx.reply_image(render_domain_card(data["nickname"], data["domains"]))

    async def _fetch_section_with_fallback(
        ctx: CommandContext,
        fetcher: Any,
        field: str,
        label: str,
    ) -> tuple[str, list[dict[str, Any]]] | None:
        acct = await ctx.db.get_skland_account(ctx.event.user_openid)
        if not acct:
            await ctx.reply_text("请先发送 /绑定 或 /森空岛管理 完成账号绑定。")
            return None
        skland: SklandClient = ctx.services["skland"]
        primary_exc: SklandError | None = None
        try:
            res = await _with_cred_refresh(
                ctx.db,
                skland,
                acct,
                lambda c, s: fetcher(skland, c, s, acct),
            )
            items = res.get(field) or []
            if items:
                return str(res.get("nickname") or acct["nickname"]), items
        except SklandError as exc:
            primary_exc = exc

        try:
            card = await _with_cred_refresh(
                ctx.db,
                skland,
                acct,
                lambda c, s: skland.get_endfield_card(
                    c, s, role_id=acct["role_id"], server_id=acct["server_id"]
                ),
            )
            return str(card.get("nickname") or acct["nickname"]), card.get(field) or []
        except SklandError as exc:
            await ctx.reply_text(f"获取{label}数据失败：{primary_exc or exc}")
            return None

    @router.command(
        "monument",
        aliases=("影拓丰碑", "丰碑", "monument"),
        usage="/影拓丰碑 [系列名|全部]",
        summary="查询影拓丰碑全关卡记录、蚀刻章与通关阵容",
        category="森空岛终端",
    )
    async def cmd_monument(ctx: CommandContext) -> None:
        acct = await ctx.db.get_skland_account(ctx.event.user_openid)
        if not acct:
            await ctx.reply_text("请先发送 /绑定 或 /森空岛管理 完成账号绑定。")
            return
        skland: SklandClient = ctx.services["skland"]
        primary_exc: SklandError | None = None
        res: dict[str, Any] | None = None
        try:
            res = await _with_cred_refresh(
                ctx.db,
                skland,
                acct,
                lambda c, s: skland.get_endfield_monuments(
                    c, s, role_id=acct["role_id"], server_id=acct["server_id"]
                ),
            )
            if not (res.get("series") or res.get("monuments")):
                res = None
        except SklandError as exc:
            primary_exc = exc

        if res is None:
            try:
                res = await _with_cred_refresh(
                    ctx.db,
                    skland,
                    acct,
                    lambda c, s: skland.get_endfield_card(
                        c, s, role_id=acct["role_id"], server_id=acct["server_id"]
                    ),
                )
            except SklandError as exc:
                await ctx.reply_text(f"获取影拓丰碑数据失败：{primary_exc or exc}")
                return

        nickname = str(res.get("nickname") or acct["nickname"])
        monuments = res.get("monuments") or []
        series_list: list[dict[str, Any]] = (
            res.get("series") or res.get("monument_series") or []
        )
        if not series_list:
            await ctx.reply_image(render_monument_card(nickname, monuments))
            return

        query = ctx.raw_args.strip().lower()
        show_all = query in {"全部", "all", "所有", "全系列"}
        selected: dict[str, Any]
        if not query or show_all:
            selected = next(
                (s for s in series_list if s.get("is_active")), series_list[0]
            )
        else:
            match = next(
                (
                    s
                    for s in series_list
                    if query in str(s.get("name", "")).lower()
                    or query in str(s.get("activity_name", "")).lower()
                    or any(
                        query in str(ld.get("name", "")).lower()
                        for ld in (s.get("ladders") or [])
                    )
                    or any(
                        query in str(pr.get("name", "")).lower()
                        for pr in (s.get("pairs") or [])
                    )
                ),
                None,
            )
            if match is None:
                avail = "、".join(str(s.get("name", "")) for s in series_list if s.get("name"))
                await ctx.reply_text(
                    f"未找到影拓丰碑系列「{ctx.raw_args.strip()}」。\n可选系列：{avail}"
                )
                return
            selected = match

        img_urls: set[str] = set()
        target_series = series_list if show_all else [selected]
        for sr in target_series:
            if sr.get("pic_url"):
                img_urls.add(str(sr["pic_url"]))
            ach = sr.get("achieve") or {}
            if ach.get("icon_url"):
                img_urls.add(str(ach["icon_url"]))
            for ld in sr.get("ladders") or []:
                for st in ld.get("stages") or []:
                    rec = st.get("record") or {}
                    for ch in rec.get("chars") or []:
                        if ch.get("avatar_url"):
                            img_urls.add(str(ch["avatar_url"]))
            for pr in sr.get("pairs") or []:
                for rk in ("hard_record", "normal_record"):
                    rec = pr.get(rk) or {}
                    for ch in rec.get("chars") or []:
                        if ch.get("avatar_url"):
                            img_urls.add(str(ch["avatar_url"]))

        images = await _fetch_avatars(skland, img_urls, ctx.settings.cache_dir)
        await ctx.reply_image(
            render_monument_card(
                nickname,
                monuments,
                series=selected,
                all_series=series_list,
                show_all=show_all,
                images=images,
            )
        )

    @router.command(
        "crisis",
        aliases=("危机合约", "合约", "crisis"),
        usage="/危机合约",
        summary="查询绑定账号的危机合约挑战分数与任务",
        category="森空岛终端",
    )
    async def cmd_crisis(ctx: CommandContext) -> None:
        res = await _fetch_section_with_fallback(
            ctx,
            lambda sk, c, s, a: sk.get_endfield_crisis(
                c, s, role_id=a["role_id"], server_id=a["server_id"]
            ),
            "crisis",
            "危机合约",
        )
        if res is not None:
            nickname, crisis = res
            await ctx.reply_image(render_crisis_card(nickname, crisis))
