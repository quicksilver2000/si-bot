"""Gacha plugin: sync Endfield headhunting records, analysis card, and group luck leaderboard."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from si_bot.framework import BotRouter, CommandContext
from si_bot.integrations import (
    CHAR_POOL_TYPES,
    EndfieldGachaClient,
    GachaAuthError,
    SklandClient,
    SklandError,
    WarfarinWikiClient,
    analyze_pulls,
    is_weapon_pool,
    resolve_pool_filter,
    simulate_pulls,
)
from si_bot.render import (
    render_gacha_card,
    render_gacha_sim_card,
    render_global_gacha_card,
    render_leaderboard_card,
    render_qr_card,
)

logger = logging.getLogger(__name__)

_ACTIVE_GACHA_QR_TASKS: dict[str, asyncio.Task[None]] = {}
_QR_POLL_INTERVAL = 3.0
_QR_POLL_ATTEMPTS = 60  # 60 * 3s = 180s (3 minutes)
_PENDING_SCAN_STATUSES = frozenset({0, 1, 100, 101})
_QR_KEYWORDS = frozenset({"扫码", "qr", "scan", "重新扫码", "重扫"})


async def _build_pool_meta(
    ctx: CommandContext,
    rows: list[dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Combine synced EndfieldData gacha pool metadata with live `/api/content` fallback."""
    gamedata = ctx.services.get("gamedata")
    meta: dict[str, dict[str, Any]] = (
        dict(gamedata.get_gacha_pools()) if gamedata is not None else {}
    )
    gacha_client: EndfieldGachaClient | None = ctx.services.get("gacha")  # type: ignore[assignment]
    if gacha_client is None or not hasattr(gacha_client, "fetch_pool_metadata"):
        return meta

    missing_pids: list[str] = []
    seen_missing: set[str] = set()
    for row in rows:
        pid = str(row.get("pool_id") or "").strip()
        if not pid or pid in seen_missing:
            continue
        existing = meta.get(pid)
        if not existing or not (existing.get("up_ids") or existing.get("up_names")):
            seen_missing.add(pid)
            missing_pids.append(pid)

    if missing_pids:
        sem = asyncio.Semaphore(4)

        async def _fetch_one(pid: str) -> tuple[str, dict[str, Any] | None]:
            async with sem:
                return pid, await gacha_client.fetch_pool_metadata(pid)

        for pid, fetched in await asyncio.gather(*(_fetch_one(p) for p in missing_pids[:6])):
            if fetched:
                meta[pid] = fetched
    return meta


async def _fetch_gacha_icons(
    ctx: CommandContext,
    six_stars: list[dict[str, Any]],
) -> dict[str, bytes]:
    """Fetch operator avatars & weapon icons for 6-star gacha results."""
    warfarin: WarfarinWikiClient | None = ctx.services.get("warfarin")  # type: ignore[assignment]
    if warfarin is None or not six_stars:
        return {}

    seen: set[tuple[bool, str, str]] = set()
    targets: list[tuple[bool, str, str]] = []
    for item in six_stars:
        cid = str(item.get("char_id") or "").strip()
        cname = str(item.get("char_name") or "").strip()
        wpn = bool(item.get("is_weapon", False))
        key = (wpn, cid, cname)
        if key not in seen and (cid or cname):
            seen.add(key)
            targets.append(key)

    sem = asyncio.Semaphore(8)

    async def _one(wpn: bool, cid: str, cname: str) -> tuple[str, str, bytes | None]:
        async with sem:
            try:
                if wpn:
                    data = await warfarin.fetch_weapon_icon(weapon_id=cid, weapon_name=cname)
                else:
                    data = await warfarin.fetch_operator_icon(char_id=cid, char_name=cname)
                return cid, cname, data
            except Exception:
                return cid, cname, None

    icons: dict[str, bytes] = {}
    results = await asyncio.gather(*(_one(w, c, n) for w, c, n in targets))
    for cid, cname, data in results:
        if data:
            if cid:
                icons[cid] = data
            if cname:
                icons[cname] = data
    return icons


async def _save_and_reply_gacha(
    ctx: CommandContext,
    records: list[dict[str, Any]],
    *,
    nickname_hint: str = "",
) -> None:
    inserted = await ctx.db.insert_gacha_records(
        ctx.event.user_openid,
        ctx.event.group_openid,
        records,
    )
    all_rows = await ctx.db.get_gacha_records(ctx.event.user_openid)
    pool_meta = await _build_pool_meta(ctx, all_rows)
    stats = analyze_pulls(all_rows, pool_meta=pool_meta)
    acct = await ctx.db.get_skland_account(ctx.event.user_openid)
    nickname = (acct["nickname"] if acct else "") or nickname_hint or ctx.event.user_openid[:8]
    icons = await _fetch_gacha_icons(ctx, stats.get("six_stars") or [])
    png = render_gacha_card(
        nickname,
        stats,
        scope_label="全卡池总览",
        icons=icons,
    )
    char_cnt = sum(1 for r in all_rows if not is_weapon_pool(str(r.get("pool_type") or "")))
    wpn_cnt = len(all_rows) - char_cnt
    await ctx.reply_image(
        png,
        caption=f"同步完成！新增 {inserted} 条记录，累计 {len(all_rows)} 抽（角色 {char_cnt} / 武器 {wpn_cnt}）。",
    )


async def _try_refresh_skland_binding(
    ctx: CommandContext,
    skland: SklandClient,
    hg_token: str,
) -> None:
    """Persist or refresh Skland binding after a successful QR scan (best-effort)."""
    try:
        existing = await ctx.db.get_skland_account(ctx.event.user_openid)
        keep_auto_signin = bool(existing.get("auto_signin", 1)) if existing else True
        cred, sign_token = await skland.exchange_token_to_cred(hg_token)
        binding = await skland.get_endfield_binding(cred, sign_token)
        await ctx.db.upsert_skland_account(
            user_openid=ctx.event.user_openid,
            hg_token=hg_token,
            cred=cred,
            sign_token=sign_token,
            role_id=binding["role_id"],
            server_id=binding["server_id"],
            nickname=binding["nickname"],
            auto_signin=keep_auto_signin,
        )
    except Exception as exc:
        logger.warning("Skland binding refresh skipped during gacha QR sync: %s", exc)


async def _start_gacha_qr_sync(ctx: CommandContext, client: EndfieldGachaClient) -> None:
    skland: SklandClient | None = ctx.services.get("skland")  # type: ignore[assignment]
    if skland is None:
        await ctx.reply_text("扫码服务未就绪，请暂用 /抽卡同步 <抽卡链接或 u8_token>。")
        return

    old_task = _ACTIVE_GACHA_QR_TASKS.pop(ctx.event.user_openid, None)
    if old_task and not old_task.done():
        old_task.cancel()

    try:
        scan_id, scan_url = await skland.create_scan_login()
    except SklandError as exc:
        await ctx.reply_text(f"获取扫码二维码失败：{exc}")
        return

    qr_png = render_qr_card(
        scan_url,
        "终末地寻访记录扫码同步",
        "请使用 森空岛 / 终末地 / 云·终末地 APP 扫码确认授权（3 分钟内有效，请勿转发他人）",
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
                    await _try_refresh_skland_binding(ctx, skland, hg_token)
                    auth_info, records = await client.sync_all_pools_by_hg_token(hg_token)
                    if not records:
                        await ctx.reply_text(
                            "扫码成功！但未查询到寻访记录（可能尚未抽卡或已超出官方记录保留期）。"
                        )
                        return
                    await _save_and_reply_gacha(
                        ctx,
                        records,
                        nickname_hint=auth_info.get("nickname", ""),
                    )
                    return
                if status in _PENDING_SCAN_STATUSES:
                    consecutive_errors = 0
                    continue
                if status == -1:
                    consecutive_errors += 1
                    if consecutive_errors < 3:
                        continue
                    await ctx.reply_text("扫码状态查询连续超时，请稍后重新发送 /抽卡同步 扫码。")
                    return
                detail = msg or f"状态码 {status}"
                await ctx.reply_text(
                    f"扫码二维码已过期或被取消（{detail}），请重新发送 /抽卡同步 扫码。"
                )
                return
            await ctx.reply_text("扫码超时（3 分钟内未确认），请重新发送 /抽卡同步 扫码。")
        except asyncio.CancelledError:
            return
        except Exception as exc:
            logger.warning("Gacha QR poll failed: %s", exc)
            await ctx.reply_text(f"扫码同步寻访记录失败：{exc}")
        finally:
            if _ACTIVE_GACHA_QR_TASKS.get(ctx.event.user_openid) is asyncio.current_task():
                _ACTIVE_GACHA_QR_TASKS.pop(ctx.event.user_openid, None)

    _ACTIVE_GACHA_QR_TASKS[ctx.event.user_openid] = asyncio.create_task(_poll_qr())


def register_gacha_plugin(router: BotRouter) -> None:
    """Register gacha sync, analysis, and group leaderboard commands."""

    @router.command(
        "gacha_sync",
        aliases=("抽卡同步", "同步抽卡", "抽卡扫码", "扫码抽卡"),
        usage="/抽卡同步 [扫码|链接或Token]",
        summary="扫码/免扫码同步终末地寻访记录（支持直接扫码或粘贴链接）",
        category="寻访分析",
    )
    async def cmd_gacha_sync(ctx: CommandContext) -> None:
        client: EndfieldGachaClient = ctx.services["gacha"]
        raw = ctx.raw_args.strip()

        if raw.lower() in _QR_KEYWORDS:
            await _start_gacha_qr_sync(ctx, client)
            return

        if not raw:
            acct = await ctx.db.get_skland_account(ctx.event.user_openid)
            if acct and acct.get("hg_token"):
                await ctx.reply_text("已检测到绑定账号，正在自动同步寻访记录，请稍候...")
                try:
                    auth_info, records = await client.sync_all_pools_by_hg_token(
                        str(acct["hg_token"]),
                        role_id=str(acct.get("role_id") or ""),
                    )
                except GachaAuthError:
                    await ctx.reply_text(
                        "已绑定的通行证凭证已过期或失效，正在为你生成新的扫码二维码..."
                    )
                    await _start_gacha_qr_sync(ctx, client)
                    return
                except Exception as exc:
                    await ctx.reply_text(f"抽卡记录拉取失败：{exc}")
                    return

                if not records:
                    await ctx.reply_text("未查询到任何寻访记录，请确认游戏内已有寻访历史。")
                    return
                await _save_and_reply_gacha(
                    ctx,
                    records,
                    nickname_hint=auth_info.get("nickname", ""),
                )
                return

            await _start_gacha_qr_sync(ctx, client)
            return

        try:
            records = await client.sync_all_pools(raw)
        except Exception as exc:
            await ctx.reply_text(f"抽卡记录拉取失败：{exc}")
            return

        if not records:
            await ctx.reply_text("未查询到任何寻访记录，请检查 Token 是否有效。")
            return

        await _save_and_reply_gacha(ctx, records)

    @router.command(
        "gacha",
        aliases=("抽卡分析", "寻访分析", "抽卡"),
        usage="/寻访分析 [限定|常驻|新手|武器|重构|全部]",
        summary="查看寻访统计卡片（带头像/图标，支持按卡池筛选）",
        category="寻访分析",
    )
    async def cmd_gacha(ctx: CommandContext) -> None:
        raw = ctx.raw_args.strip()
        parsed = resolve_pool_filter(raw)
        if parsed is None:
            await ctx.reply_text(
                "未识别的卡池名称，支持：总览 / 限定 / 常驻 / 新手 / 武器 / 重构 / 附加 / 角色 / 全部\n"
                "示例：/寻访分析 武器  或  /寻访分析 常驻"
            )
            return
        scope_label, pool_types = parsed
        show_all = raw.lower() in {"全部", "all"}

        rows = await ctx.db.get_gacha_records(ctx.event.user_openid, pool_types=pool_types)
        if not rows:
            if pool_types is not None:
                await ctx.reply_text(
                    f"暂无「{scope_label}」记录（可能尚未抽过或已超过官方保留期，可发送 /抽卡同步 刷新）。"
                )
            else:
                await ctx.reply_text(
                    "暂无抽卡记录，请先发送 /抽卡同步（支持直接扫码或传入链接）。"
                )
            return

        pool_meta = await _build_pool_meta(ctx, rows)
        stats = analyze_pulls(rows, pool_meta=pool_meta)
        acct = await ctx.db.get_skland_account(ctx.event.user_openid)
        nickname = (acct["nickname"] if acct else "") or ctx.event.user_openid[:8]
        icons = await _fetch_gacha_icons(ctx, stats.get("six_stars") or [])
        png = render_gacha_card(
            nickname,
            stats,
            scope_label=scope_label,
            icons=icons,
            show_all=show_all,
        )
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

        char_pools = tuple(CHAR_POOL_TYPES.keys())
        users = await ctx.db.get_group_gacha_users(ctx.event.group_openid)
        entries: list[dict[str, object]] = []
        for u in users:
            rows = await ctx.db.get_gacha_records(u["user_openid"], pool_types=char_pools)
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
        summary="查看源源庄全服匿名汇总寻访统计",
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
