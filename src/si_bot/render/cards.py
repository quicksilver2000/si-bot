"""Card renderers returning PNG bytes for all bot features."""

from __future__ import annotations

import io
from typing import TYPE_CHECKING, Any

import qrcode
from PIL import Image, ImageDraw, ImageOps

from .theme import (
    BORDER,
    CYAN,
    GREEN,
    MUTED,
    ORANGE,
    PANEL,
    PANEL_ALT,
    PURPLE,
    RARITY_COLORS,
    RED,
    TEXT,
    YELLOW,
    create_canvas,
    draw_footer,
    draw_header,
    draw_panel,
    draw_progress_bar,
    get_font,
    image_to_png_bytes,
    wrap_text,
    wrap_text_px,
)

if TYPE_CHECKING:
    from si_bot.framework.router import CommandMeta


def _hex_to_rgb(color_hex: str, default: tuple[int, int, int] = CYAN) -> tuple[int, int, int]:
    s = color_hex.strip().lstrip("#")
    if len(s) == 6:
        try:
            return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
        except ValueError:
            return default
    return default


def render_help_card(sections: dict[str, list[CommandMeta]]) -> bytes:
    """Render all bot commands in a crisp 2-column layout with pixel-accurate wrapping."""
    width = 1360
    col_w = (width - 64) // 2
    font_cat = get_font(19)
    font_cmd = get_font(16)
    font_desc = get_font(15)

    desc_x_offset = 286
    usage_max_w = 256
    desc_max_w = col_w - desc_x_offset - 18
    stacked_desc_max_w = col_w - 54
    line_h = 22

    # Pre-measure every category & row using a scratch draw context
    scratch_img = Image.new("RGB", (10, 10))
    scratch_draw = ImageDraw.Draw(scratch_img)

    measured_cats: list[tuple[str, list[dict[str, Any]], int]] = []
    for cat, cmds in sections.items():
        rows: list[dict[str, Any]] = []
        content_h = 0
        for meta in cmds:
            usage_w = scratch_draw.textlength(meta.usage, font=font_cmd)
            if usage_w <= usage_max_w:
                desc_lines = wrap_text_px(scratch_draw, meta.summary, font_desc, desc_max_w)
                row_h = max(30, len(desc_lines) * line_h + 8)
                rows.append(
                    {
                        "stacked": False,
                        "usage": meta.usage,
                        "desc_lines": desc_lines,
                        "height": row_h,
                    }
                )
            else:
                desc_lines = wrap_text_px(
                    scratch_draw, meta.summary, font_desc, stacked_desc_max_w
                )
                row_h = 24 + len(desc_lines) * line_h + 10
                rows.append(
                    {
                        "stacked": True,
                        "usage": meta.usage,
                        "desc_lines": desc_lines,
                        "height": row_h,
                    }
                )
            content_h += row_h
        box_h = 46 + content_h + 12
        measured_cats.append((cat, rows, box_h))

    col_heights = [0, 0]
    col_items: list[list[tuple[str, list[dict[str, Any]], int]]] = [[], []]
    for cat, rows, box_h in measured_cats:
        target_col = 0 if col_heights[0] <= col_heights[1] else 1
        col_items[target_col].append((cat, rows, box_h))
        col_heights[target_col] += box_h + 14

    height = max(560, 150 + max(col_heights, default=0))
    img, draw = create_canvas(width, height)
    y_start = draw_header(draw, width, "源源庄菜单 // 指令总览")

    for col_idx in range(2):
        x0 = 24 + col_idx * (col_w + 16)
        y = y_start
        for category, rows, box_h in col_items[col_idx]:
            draw_panel(draw, (x0, y, x0 + col_w, y + box_h), accent=YELLOW)
            draw.text((x0 + 16, y + 10), f"[ {category} ]", font=font_cat, fill=YELLOW)
            cy = y + 42
            for row in rows:
                draw.text((x0 + 18, cy), row["usage"], font=font_cmd, fill=CYAN)
                if row["stacked"]:
                    dy = cy + 24
                    for line in row["desc_lines"]:
                        draw.text((x0 + 36, dy), line, font=font_desc, fill=TEXT)
                        dy += line_h
                else:
                    dy = cy + 1
                    for line in row["desc_lines"]:
                        draw.text((x0 + desc_x_offset, dy), line, font=font_desc, fill=TEXT)
                        dy += line_h
                cy += row["height"]
            y += box_h + 14

    draw_footer(
        draw,
        width,
        height,
        "提示: 群聊请 @机器人 后发送指令 | 发送 /数据更新 同步最新游戏与拼图库（超管）",
    )
    return image_to_png_bytes(img)


def render_status_card(stats: dict[str, Any]) -> bytes:
    """Render an Endfield 'Protocol Core' bot & NAS runtime status panel."""
    width = 840
    height = 500
    img, draw = create_canvas(width, height)
    y = draw_header(draw, width, "协议核心运行状态 // PROTOCOL CORE")

    items = [
        ("运行时长", str(stats.get("uptime", "0m")), YELLOW),
        ("系统架构", str(stats.get("platform", "unknown")), CYAN),
        ("Python", str(stats.get("python", "3.12")), TEXT),
        ("内存占用", str(stats.get("memory", "N/A")), GREEN),
        ("绑定账号数", str(stats.get("accounts", 0)), YELLOW),
        ("抽卡记录数", str(stats.get("gacha_records", 0)), ORANGE),
        ("今日物价条数", str(stats.get("market_prices", 0)), CYAN),
        ("群蓝图总数", str(stats.get("blueprints", 0)), GREEN),
        ("AI 百科服务", str(stats.get("llm_status", "未配置")), TEXT),
        ("Endfield-MCP", str(stats.get("mcp_status", "未连接")), CYAN),
    ]

    col_w = (width - 64) // 2
    row_h = 62
    for idx, (label, value, color) in enumerate(items):
        col = idx % 2
        row = idx // 2
        x0 = 24 + col * (col_w + 16)
        y0 = y + row * (row_h + 10)
        draw_panel(draw, (x0, y0, x0 + col_w, y0 + row_h), accent=color)
        draw.text((x0 + 18, y0 + 10), label, font=get_font(15), fill=MUTED)
        draw.text((x0 + 18, y0 + 30), value[:34], font=get_font(20), fill=color)

    draw_footer(draw, width, height, "SI-BOT // QQ OFFICIAL API V2 WEBSOCKET")
    return image_to_png_bytes(img)


def render_qr_card(qr_url: str, title: str, subtitle: str) -> bytes:
    """Render a styled QR code card (avoids sending raw URLs in QQ group text)."""
    width = 620
    height = 680
    img, draw = create_canvas(width, height)
    y = draw_header(draw, width, title)

    qr = qrcode.QRCode(border=2, box_size=8)
    qr.add_data(qr_url)
    qr.make(fit=True)
    qr_img = qr.make_image(fill_color="black", back_color="white").convert("RGB")
    qr_size = 360
    qr_img = qr_img.resize((qr_size, qr_size), Image.Resampling.NEAREST)

    box_x0 = (width - qr_size - 28) // 2
    box_y0 = y + 20
    draw_panel(
        draw,
        (box_x0, box_y0, box_x0 + qr_size + 28, box_y0 + qr_size + 28),
        fill=(255, 255, 255),
        outline=YELLOW,
    )
    img.paste(qr_img, (box_x0 + 14, box_y0 + 14))

    ty = box_y0 + qr_size + 48
    for line in wrap_text(subtitle, max_chars=28):
        draw.text((40, ty), line, font=get_font(20), fill=TEXT)
        ty += 30

    draw_footer(draw, width, height, "请使用森空岛 APP / 鹰角通行证扫码授权，切勿泄露二维码")
    return image_to_png_bytes(img)


def render_note_card(
    nickname: str,
    role_id: str,
    stamina: int,
    max_stamina: int,
    recover_text: str,
    extra_items: list[tuple[str, str]],
) -> bytes:
    """Render Endfield stamina & daily note card."""
    width = 760
    extra_rows = max(1, (len(extra_items) + 1) // 2)
    height = 330 + extra_rows * 68
    img, draw = create_canvas(width, height)
    y = draw_header(draw, width, f"实时便签 // {nickname}")

    # Stamina block
    draw_panel(draw, (24, y, width - 24, y + 135), accent=YELLOW)
    draw.text((44, y + 14), f"UID: {role_id or '未知'}", font=get_font(16), fill=MUTED)
    ratio = stamina / max(max_stamina, 1)
    stamina_color = RED if ratio >= 0.95 else YELLOW
    draw.text((44, y + 40), f"理智  {stamina} / {max_stamina}", font=get_font(30), fill=stamina_color)
    draw.text((width - 280, y + 48), recover_text[:24], font=get_font(18), fill=CYAN)
    draw_progress_bar(draw, (44, y + 92, width - 44, y + 114), ratio, bar_color=stamina_color)
    y += 152

    col_w = (width - 64) // 2
    for idx, (label, val) in enumerate(extra_items):
        col = idx % 2
        row = idx // 2
        x0 = 24 + col * (col_w + 16)
        y0 = y + row * 68
        draw_panel(draw, (x0, y0, x0 + col_w, y0 + 58), accent=CYAN)
        draw.text((x0 + 16, y0 + 8), label, font=get_font(14), fill=MUTED)
        draw.text((x0 + 16, y0 + 28), val[:28], font=get_font(19), fill=TEXT)

    draw_footer(draw, width, height)
    return image_to_png_bytes(img)


def render_profile_card(
    nickname: str,
    level: str,
    chars: list[dict[str, Any]],
    *,
    avatars: dict[str, bytes] | None = None,
    filter_label: str = "",
    total_count: int | None = None,
    six_count: int | None = None,
    five_count: int | None = None,
) -> bytes:
    """Render Endfield operator showcase card (no 12-op limit, with avatar thumbnails)."""
    width = 1080
    shown = chars
    has_summary = bool(filter_label or total_count is not None)
    summary_h = 42 if has_summary else 0
    rows = max(1, (len(shown) + 2) // 3)
    card_h = 122
    row_gap = 12
    height = 174 + summary_h + rows * (card_h + row_gap)
    img, draw = create_canvas(width, height)
    y = draw_header(draw, width, f"干员档案面板 // {nickname} (Lv.{level})")

    if has_summary:
        draw_panel(draw, (24, y, width - 24, y + 34), fill=PANEL_ALT, accent=CYAN)
        view_part = f"当前视图：{filter_label}（{len(shown)} 名）" if filter_label else f"当前展示：{len(shown)} 名"
        counts_part = ""
        if total_count is not None:
            six_n = six_count if six_count is not None else 0
            five_n = five_count if five_count is not None else 0
            counts_part = f"总计 {total_count} 名干员（6★ {six_n} / 5★ {five_n}）"
        draw.text((40, y + 9), view_part, font=get_font(15), fill=TEXT)
        if counts_part:
            draw.text((width - 40, y + 9), counts_part, font=get_font(15), fill=YELLOW, anchor="rt")
        y += summary_h

    if not shown:
        draw_panel(draw, (24, y, width - 24, y + 110), accent=CYAN)
        draw.text((44, y + 40), "暂无可展示的干员数据（可能角色尚未同步至森空岛）", font=get_font(20), fill=MUTED)
        draw_footer(draw, width, height)
        return image_to_png_bytes(img)

    col_w = (width - 48 - 32) // 3
    avatar_map = avatars or {}
    text_max_w = col_w - 118
    for idx, ch in enumerate(shown):
        col = idx % 3
        row = idx // 3
        x0 = 24 + col * (col_w + 16)
        y0 = y + row * (card_h + row_gap)
        rarity = int(ch.get("rarity", 5) or 5)
        r_color = RARITY_COLORS.get(rarity, CYAN)
        draw_panel(draw, (x0, y0, x0 + col_w, y0 + card_h), accent=r_color)

        # Left portrait/avatar slot (86 x 102)
        ax0, ay0, ax1, ay1 = x0 + 10, y0 + 10, x0 + 96, y0 + card_h - 10
        draw.rectangle((ax0, ay0, ax1, ay1), fill=PANEL_ALT, outline=r_color, width=1)
        av_url = str(ch.get("avatar_url") or "")
        av_bytes = avatar_map.get(av_url) or avatar_map.get(str(ch.get("name") or ""))
        pasted = False
        if av_bytes:
            try:
                with Image.open(io.BytesIO(av_bytes)) as av_raw:
                    fitted = ImageOps.fit(
                        av_raw.convert("RGBA"),
                        (ax1 - ax0 - 2, ay1 - ay0 - 2),
                        method=Image.Resampling.LANCZOS,
                        centering=(0.5, 0.2),
                    )
                    img.paste(fitted, (ax0 + 1, ay0 + 1), fitted)
                    pasted = True
            except Exception:
                pasted = False

        name = str(ch.get("name", "未知干员"))
        if not pasted:
            initial = (name[:1] or "?").upper()
            draw.text(
                ((ax0 + ax1) // 2, (ay0 + ay1) // 2),
                initial,
                font=get_font(34),
                fill=r_color,
                anchor="mm",
            )

        tx = x0 + 108
        lv = ch.get("level", "?")
        potential = int(ch.get("potential", 0) or 0)
        evolve = int(ch.get("evolve_phase", 0) or 0)
        weapon = str(ch.get("weapon", "-"))
        w_lv = int(ch.get("weapon_level", 0) or 0)

        name_line = wrap_text_px(draw, name, get_font(20), text_max_w)[0]
        draw.text((tx, y0 + 10), name_line, font=get_font(20), fill=TEXT)
        draw.text(
            (tx, y0 + 38),
            f"{'★' * min(rarity, 6)}  Lv.{lv}",
            font=get_font(15),
            fill=r_color,
        )

        meta_parts: list[str] = []
        if evolve > 0:
            meta_parts.append(f"精{evolve}")
        meta_parts.append(f"潜能{potential}")
        ep = "/".join(p for p in (str(ch.get("element") or ""), str(ch.get("profession") or "")) if p)
        if ep:
            meta_parts.append(ep)
        meta_line = wrap_text_px(draw, " · ".join(meta_parts), get_font(14), text_max_w)[0]
        draw.text((tx, y0 + 64), meta_line, font=get_font(14), fill=CYAN)

        wpn_txt = f"武器: {weapon}" + (f" Lv.{w_lv}" if w_lv > 0 else "")
        wpn_line = wrap_text_px(draw, wpn_txt, get_font(14), text_max_w)[0]
        draw.text((tx, y0 + 90), wpn_line, font=get_font(14), fill=MUTED)

    footer_msg = (
        f"共展示 {len(shown)} 名干员 | 发送 /面板 5星 或 /面板 全部 查看更多"
        if total_count is not None
        else f"共展示 {len(shown)} 名干员"
    )
    draw_footer(draw, width, height, footer_msg)
    return image_to_png_bytes(img)


def render_gacha_card(
    nickname: str,
    stats: dict[str, Any],
    *,
    scope_label: str = "全卡池总览",
    icons: dict[str, bytes] | None = None,
    show_all: bool = False,
) -> bytes:
    """Render upgraded gacha pull summary card with pool breakdown and operator/weapon icons."""
    width = 960
    six_stars: list[dict[str, Any]] = list(stats.get("six_stars") or [])
    reversed_six = six_stars[::-1]
    shown_six = reversed_six if show_all else reversed_six[:20]
    pool_summaries: list[dict[str, Any]] = list(stats.get("pool_summaries") or [])

    has_banner_line = any(
        bool(ps.get("latest_banner_name")) and int(ps.get("big_pity_max", 0) or 0) > 0
        for ps in pool_summaries
    )
    pool_rows = (len(pool_summaries) + 1) // 2 if pool_summaries else 0
    pool_card_h = 98 if has_banner_line else 80
    pool_gap = 10
    pool_panel_h = (52 + pool_rows * (pool_card_h + pool_gap) + 6) if pool_summaries else 0
    pool_panel_gap = 16 if pool_summaries else 0

    six_row_h = 60
    six_box_h = max(136, 56 + len(shown_six) * six_row_h + 10)
    height = max(460, 148 + 96 + pool_panel_h + pool_panel_gap + six_box_h + 62)

    img, draw = create_canvas(width, height)
    y = draw_header(draw, width, f"寻访记录分析 // {nickname}")

    # Scope pill on header right
    scope_txt = scope_label[:16]
    if scope_txt:
        font_scope = get_font(14)
        sb = draw.textbbox((0, 0), scope_txt, font=font_scope)
        sw = (sb[2] - sb[0]) + 22
        sx1 = width - 24
        sx0 = sx1 - sw
        draw.rectangle([(sx0, 82), (sx1, 108)], fill=PANEL_ALT, outline=YELLOW, width=1)
        draw.text(((sx0 + sx1) // 2, 95), scope_txt, font=font_scope, fill=YELLOW, anchor="mm")

    total = int(stats.get("total", 0) or 0)
    free_count = int(stats.get("free_count", 0) or 0)
    six_count = int(stats.get("six_count", 0) or 0)
    avg_six = float(stats.get("avg_six", 0.0) or 0.0)
    pity = int(stats.get("current_pity", 0) or 0)
    max_pity = int(stats.get("max_pity", 80) or 80)
    win_rate = stats.get("win_rate")
    win_count = int(stats.get("win_count", 0) or 0)
    win_total = int(stats.get("win_total", 0) or 0)
    rank_label = str(stats.get("luck_label", "平稳"))
    eval_color = GREEN if rank_label in {"欧皇降临", "小欧"} else (YELLOW if rank_label in {"平稳", "蓄力中"} else RED)

    eval_sub = (
        f"不歪率 {float(win_rate):.0f}% ({win_count}/{win_total})"
        if win_total > 0 and win_rate is not None
        else scope_txt[:10]
    )
    six_rate = (six_count / total * 100.0) if total else 0.0
    metrics = [
        ("总寻访数", f"{total} 抽", f"含免费 {free_count} 抽" if free_count else "全部计数", TEXT),
        ("六星总数", f"{six_count} 金", f"综合率 {six_rate:.2f}%" if total else "-", ORANGE),
        ("平均出金", f"{avg_six:.1f} 抽" if avg_six > 0 else "-", "仅统计计保底抽", YELLOW),
        ("当前垫抽", f"{pity}/{max_pity}", "距小保底水位", CYAN),
        ("综合评价", rank_label, eval_sub, eval_color),
    ]
    card_w = (width - 48 - 4 * 12) // 5
    for idx, (label, val, sub, color) in enumerate(metrics):
        x0 = 24 + idx * (card_w + 12)
        draw_panel(draw, (x0, y, x0 + card_w, y + 92), accent=color)
        draw.text((x0 + 14, y + 10), label, font=get_font(13), fill=MUTED)
        draw.text((x0 + 14, y + 32), val[:11], font=get_font(21), fill=color)
        draw.text((x0 + 14, y + 66), sub[:16], font=get_font(12), fill=MUTED)
    y += 108

    # Pool breakdown grid
    if pool_summaries:
        draw_panel(draw, (24, y, width - 24, y + pool_panel_h), accent=CYAN)
        draw.text((42, y + 12), "各卡池统计概览", font=get_font(18), fill=CYAN)
        sub_w = (width - 80 - 14) // 2
        for idx, ps in enumerate(pool_summaries):
            col = idx % 2
            row = idx // 2
            px0 = 40 + col * (sub_w + 14)
            py0 = y + 46 + row * (pool_card_h + pool_gap)
            is_wpn = bool(ps.get("is_weapon", False))
            p_type = str(ps.get("pool_type") or "")
            if is_wpn:
                accent = PURPLE
            elif "Special" in p_type or "Rerun" in p_type or "Joint" in p_type:
                accent = ORANGE
            else:
                accent = CYAN

            draw.rectangle([(px0, py0), (px0 + sub_w, py0 + pool_card_h)], fill=PANEL_ALT, outline=BORDER, width=1)
            draw.rectangle([(px0, py0), (px0 + 4, py0 + pool_card_h)], fill=accent)

            p_label = str(ps.get("pool_label") or p_type)
            p_total = int(ps.get("total", 0) or 0)
            p_free = int(ps.get("free_count", 0) or 0)
            p_six = int(ps.get("six_count", 0) or 0)
            p_avg = float(ps.get("avg_six", 0.0) or 0.0)
            p_cur = int(ps.get("current_pity", 0) or 0)
            p_max = max(1, int(ps.get("max_pity", 80) or 80))

            draw.text((px0 + 14, py0 + 10), p_label[:12], font=get_font(16), fill=TEXT)
            summary_stat = f"{p_total} 抽" + (f"(免{p_free})" if p_free else "") + f" · {p_six} 金"
            draw.text((px0 + 150, py0 + 12), summary_stat, font=get_font(14), fill=MUTED)
            avg_txt = f"均 {p_avg:.1f} 抽" if p_avg > 0 else "暂未出金"
            draw.text((px0 + sub_w - 14, py0 + 11), avg_txt, font=get_font(14), fill=accent, anchor="rt")

            bar_y0 = py0 + 42
            draw.text((px0 + 14, bar_y0 - 2), f"已垫 {p_cur}/{p_max}", font=get_font(13), fill=CYAN)
            p_ratio = min(p_cur / p_max, 1.0)
            p_bar_color = GREEN if p_ratio <= 0.5 else (YELLOW if p_ratio <= 0.8 else RED)
            draw_progress_bar(draw, (px0 + 126, bar_y0, px0 + sub_w - 14, bar_y0 + 15), p_ratio, bar_color=p_bar_color)

            b_name = str(ps.get("latest_banner_name") or "").strip()
            big_max = int(ps.get("big_pity_max", 0) or 0)
            if has_banner_line and b_name and big_max > 0:
                b_pulls = int(ps.get("latest_banner_pulls", 0) or 0)
                if ps.get("latest_banner_got_up"):
                    b_line = f"当期「{b_name}」已出UP · 本期 {b_pulls} 抽"
                    b_color = GREEN
                else:
                    b_line = f"当期「{b_name}」大保底进度 {b_pulls}/{big_max}"
                    b_color = YELLOW if b_pulls / big_max >= 0.75 else MUTED
                b_disp = wrap_text_px(draw, b_line, get_font(12), sub_w - 28)[0]
                draw.text((px0 + 14, py0 + 68), b_disp, font=get_font(12), fill=b_color)

        y += pool_panel_h + pool_panel_gap

    # Six-star history with icons
    draw_panel(draw, (24, y, width - 24, y + six_box_h), accent=ORANGE)
    if six_stars:
        sec_title = f"六星出货记录（展示 {len(shown_six)} / {len(six_stars)} 金）"
    else:
        sec_title = "六星出货记录"
    draw.text((42, y + 14), sec_title, font=get_font(18), fill=ORANGE)

    icon_map = icons or {}
    ry = y + 48
    if not shown_six:
        draw.text((42, ry + 16), "该筛选范围暂无六星记录，继续加油！", font=get_font(18), fill=MUTED)
    else:
        for idx, item in enumerate(shown_six):
            if idx % 2 == 1:
                draw.rectangle([(30, ry), (width - 30, ry + six_row_h - 4)], fill=PANEL_ALT)
            cid = str(item.get("char_id") or "")
            name = str(item.get("char_name") or "未知")
            pool = str(item.get("pool_label") or "")
            p_name = str(item.get("pool_name") or "")
            cost = int(item.get("cost", 0) or 0)
            is_free = bool(item.get("is_free", False))
            is_wpn = bool(item.get("is_weapon", False))
            pity_tag = str(item.get("pity_tag") or "").strip()
            banner_pull = int(item.get("banner_pull", 0) or 0)
            big_pity_max = int(item.get("big_pity_max", 0) or 0)
            item_max = max(1, int(item.get("max_pity", 80) or 80))

            # Left 46x46 icon slot
            ix0, iy0 = 40, ry + 5
            ix1, iy1 = ix0 + 46, iy0 + 46
            frame_color = PURPLE if is_wpn else ORANGE
            draw.rectangle([(ix0, iy0), (ix1, iy1)], fill=PANEL, outline=frame_color, width=1)
            raw_icon = icon_map.get(cid) or icon_map.get(name)
            pasted = False
            if raw_icon:
                if is_wpn:
                    pasted = _paste_contained_image(img, raw_icon, (ix0 + 2, iy0 + 2, ix1 - 2, iy1 - 2))
                else:
                    try:
                        with Image.open(io.BytesIO(raw_icon)) as av_raw:
                            fitted = ImageOps.fit(
                                av_raw.convert("RGBA"),
                                (42, 42),
                                method=Image.Resampling.LANCZOS,
                                centering=(0.5, 0.25),
                            )
                            img.paste(fitted, (ix0 + 2, iy0 + 2), fitted)
                            pasted = True
                    except Exception:
                        pasted = False
            if not pasted:
                draw.text(
                    ((ix0 + ix1) // 2, (iy0 + iy1) // 2),
                    (name[:1] or "?").upper(),
                    font=get_font(20),
                    fill=frame_color,
                    anchor="mm",
                )

            # Title + outcome/pool pills
            name_disp = wrap_text_px(draw, name, get_font(17), 210)[0]
            draw.text((98, ry + 6), name_disp, font=get_font(17), fill=TEXT)
            nb = draw.textbbox((98, ry + 6), name_disp, font=get_font(17))
            bx = nb[2] + 8
            font_tag = get_font(11)
            pills: list[tuple[str, tuple[int, int, int]]] = []
            if pity_tag:
                if pity_tag == "不歪":
                    pills.append((pity_tag, GREEN))
                elif pity_tag == "歪":
                    pills.append((pity_tag, RED))
                elif pity_tag == "大保底":
                    pills.append((pity_tag, ORANGE))
                else:
                    pills.append((pity_tag, YELLOW))
            if is_wpn:
                pills.append(("武器", PURPLE))
            if is_free:
                pills.append(("免费", CYAN))
            for t_txt, t_color in pills:
                tb = draw.textbbox((0, 0), t_txt, font=font_tag)
                pw = (tb[2] - tb[0]) + 14
                if bx + pw <= 448:
                    draw.rectangle([(bx, ry + 8), (bx + pw, ry + 26)], fill=PANEL, outline=t_color, width=1)
                    draw.text((bx + pw // 2, ry + 17), t_txt, font=font_tag, fill=t_color, anchor="mm")
                    bx += pw + 6

            sub_parts = [p for p in (pool, p_name if p_name and p_name != pool else "") if p]
            if banner_pull > 0 and big_pity_max > 0:
                sub_parts.append(f"本期第{banner_pull}抽")
            sub_line = wrap_text_px(draw, " · ".join(sub_parts), get_font(13), 348)[0]
            draw.text((98, ry + 32), sub_line, font=get_font(13), fill=CYAN if p_name else MUTED)

            if is_free:
                draw_progress_bar(draw, (460, ry + 20, 800, ry + 36), 0.0, bar_color=CYAN)
                draw.text((818, ry + 16), "免费出金", font=get_font(16), fill=CYAN)
            else:
                ratio = min(cost / item_max, 1.0)
                bar_color = GREEN if ratio <= 0.5 else (YELLOW if ratio <= 0.8 else RED)
                draw_progress_bar(draw, (460, ry + 20, 800, ry + 36), ratio, bar_color=bar_color)
                draw.text((818, ry + 16), f"{cost} 抽", font=get_font(17), fill=bar_color)

            ry += six_row_h

    draw_footer(draw, width, height, "发送 /寻访分析 限定|常驻|新手|武器|重构|全部 可按卡池筛选查看")
    return image_to_png_bytes(img)


def render_leaderboard_card(entries: list[dict[str, Any]]) -> bytes:
    """Render group gacha luck leaderboard."""
    width = 820
    shown = entries[:12]
    height = max(360, 180 + len(shown) * 44)
    img, draw = create_canvas(width, height)
    y = draw_header(draw, width, "本群欧非榜 // 平均出金排行")

    draw_panel(draw, (24, y, width - 24, height - 56), accent=YELLOW)
    if not shown:
        draw.text((44, y + 40), "本群暂无已同步的抽卡数据，请先使用 /抽卡同步", font=get_font(19), fill=MUTED)
        draw_footer(draw, width, height)
        return image_to_png_bytes(img)

    ry = y + 16
    for idx, entry in enumerate(shown, start=1):
        row_bg = PANEL_ALT if idx % 2 == 1 else PANEL
        draw.rectangle([(30, ry), (width - 30, ry + 38)], fill=row_bg)
        color = YELLOW if idx == 1 else (CYAN if idx <= 3 else TEXT)
        draw.text((44, ry + 8), f"#{idx}", font=get_font(18), fill=color)
        draw.text((100, ry + 8), str(entry["nickname"])[:14], font=get_font(18), fill=TEXT)
        draw.text((340, ry + 8), f"总 {entry['total']} 抽", font=get_font(17), fill=MUTED)
        draw.text((480, ry + 8), f"六星 {entry['six_count']}", font=get_font(17), fill=ORANGE)
        avg = entry["avg_six"]
        avg_str = f"均 {avg:.1f} 抽" if entry["six_count"] else "尚未出金"
        draw.text((620, ry + 8), avg_str, font=get_font(18), fill=color)
        ry += 42

    draw_footer(draw, width, height, "按六星平均抽数由低到高排序（至少 1 个六星上榜优先）")
    return image_to_png_bytes(img)


def render_market_card(trade_date: str, summary: list[dict[str, Any]]) -> bytes:
    """Render daily group market trading spread board."""
    width = 880
    shown = summary[:14]
    height = max(380, 190 + len(shown) * 52)
    img, draw = create_canvas(width, height)
    y = draw_header(draw, width, f"跑商拼车物价榜 // {trade_date}")

    draw_panel(draw, (24, y, width - 24, height - 56), accent=CYAN)
    if not shown:
        draw.text((44, y + 40), "今日暂无物价申报。发送 /报物价 <商品> <价格> 参与拼车！", font=get_font(19), fill=MUTED)
        draw_footer(draw, width, height)
        return image_to_png_bytes(img)

    ry = y + 16
    for idx, row in enumerate(shown):
        row_bg = PANEL_ALT if idx % 2 == 0 else PANEL
        draw.rectangle([(30, ry), (width - 30, ry + 44)], fill=row_bg)
        draw.text((44, ry + 10), str(row["item_name"])[:12], font=get_font(19), fill=YELLOW)
        best_sell = row["max_entry"]
        best_buy = row["min_entry"]
        sell_txt = f"最高卖: {best_sell['price']} ({best_sell['nickname'][:8]})"
        buy_txt = f"最低买: {best_buy['price']} ({best_buy['nickname'][:8]})"
        spread = int(best_sell["price"]) - int(best_buy["price"])
        draw.text((230, ry + 12), sell_txt, font=get_font(16), fill=GREEN)
        draw.text((490, ry + 12), buy_txt, font=get_font(16), fill=CYAN)
        draw.text((740, ry + 11), f"+{spread}", font=get_font(17), fill=ORANGE if spread > 0 else MUTED)
        ry += 48

    draw_footer(draw, width, height, "提示: 找「最高卖」群友出货，找「最低买」群友进货")
    return image_to_png_bytes(img)


def _fmt_prod_rate(val: float) -> str:
    if abs(val - round(val)) < 1e-3:
        return str(int(round(val)))
    return f"{val:.2f}".rstrip("0").rstrip(".")


def _truncate_px(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: Any,
    max_width: int,
) -> str:
    if draw.textlength(text, font=font) <= max_width:
        return text
    out = ""
    for ch in text:
        if draw.textlength(out + ch + "...", font=font) > max_width:
            break
        out += ch
    return (out + "...") if out else text[:1]


def _draw_icon_or_monogram(
    img: Image.Image,
    draw: ImageDraw.ImageDraw,
    box: tuple[int, int, int, int],
    icon_bytes: bytes | None,
    label: str,
    accent: tuple[int, int, int],
    *,
    bg: tuple[int, int, int] = (18, 22, 29),
    font_size: int = 14,
) -> None:
    x0, y0, x1, y1 = box
    draw.rectangle([(x0, y0), (x1, y1)], fill=bg, outline=BORDER, width=1)
    if icon_bytes and _paste_contained_image(img, icon_bytes, (x0 + 2, y0 + 2, x1 - 2, y1 - 2)):
        return
    tag = (label.strip() or "?")[:2]
    f = get_font(font_size)
    draw.text(((x0 + x1) // 2, (y0 + y1) // 2), tag, font=f, fill=accent, anchor="mm")


def _ensure_production_graph(
    target_item: str,
    target_rate: float,
    plan: dict[str, Any],
) -> dict[str, Any]:
    existing = plan.get("graph")
    if isinstance(existing, dict) and existing.get("nodes") and existing.get("layers"):
        return existing

    machines = list(plan.get("machines") or [])
    raw_inputs = list(plan.get("raw_inputs") or [])
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    layer0: list[str] = []
    layer1: list[str] = []

    target_machine = next((m for m in machines if m.get("item") == target_item), None)
    for raw in raw_inputs:
        r_name = str(raw.get("item") or "")
        if not r_name or r_name == target_item:
            continue
        r_rate = float(raw.get("rate", 0.0) or 0.0)
        nodes.append(
            {
                "item": r_name,
                "rate": r_rate,
                "kind": "raw",
                "machine": "",
                "exact": 0.0,
                "count": 0,
                "power": 0,
                "has_cycle": False,
            }
        )
        layer0.append(r_name)
        edges.append({"from": r_name, "to": target_item, "rate": r_rate})

    nodes.append(
        {
            "item": target_item,
            "rate": float(target_rate),
            "kind": "target",
            "machine": str((target_machine or {}).get("machine") or ""),
            "exact": float((target_machine or {}).get("exact") or 0.0),
            "count": int((target_machine or {}).get("count") or 0),
            "power": int((target_machine or {}).get("power") or 0),
            "has_cycle": False,
        }
    )
    layer1.append(target_item)
    layers = [layer0, layer1] if layer0 else [layer1]
    return {"nodes": nodes, "edges": edges, "layers": layers}


def render_production_card(
    target_item: str,
    target_rate: float,
    plan: dict[str, Any],
    *,
    item_icons: dict[str, bytes] | None = None,
    machine_icons: dict[str, bytes] | None = None,
) -> bytes:
    """Render Endfield AIC factory visual flowchart, KPI metrics, and icon lists."""
    item_icon_map = item_icons or {}
    machine_icon_map = machine_icons or {}

    machines: list[dict[str, Any]] = list(plan.get("machines") or [])
    raw_inputs: list[dict[str, Any]] = list(plan.get("raw_inputs") or [])
    total_power = int(plan.get("total_power", 0) or 0)
    total_machine_count = sum(int(m.get("count", 0) or 0) for m in machines)

    graph = _ensure_production_graph(target_item, target_rate, plan)
    nodes_by_name: dict[str, dict[str, Any]] = {
        str(n["item"]): n for n in (graph.get("nodes") or []) if n.get("item")
    }
    edges: list[dict[str, Any]] = [
        e
        for e in (graph.get("edges") or [])
        if e.get("from") in nodes_by_name and e.get("to") in nodes_by_name
    ]
    layers: list[list[str]] = [
        [name for name in col if name in nodes_by_name]
        for col in (graph.get("layers") or [])
        if any(name in nodes_by_name for name in col)
    ]
    if not layers and nodes_by_name:
        layers = [list(nodes_by_name.keys())]

    num_cols = max(1, len(layers))
    max_rows = max((len(col) for col in layers), default=1)

    in_edges: dict[str, list[dict[str, Any]]] = {}
    out_edges: dict[str, list[dict[str, Any]]] = {}
    col_of: dict[str, int] = {}
    for c_idx, col in enumerate(layers):
        for n_name in col:
            col_of[n_name] = c_idx
    for e in edges:
        out_edges.setdefault(str(e["from"]), []).append(e)
        in_edges.setdefault(str(e["to"]), []).append(e)

    max_deg = max(
        [len(in_edges.get(n, [])) for n in nodes_by_name]
        + [len(out_edges.get(n, [])) for n in nodes_by_name]
        + [1]
    )

    has_gas_drive = any(float(n.get("gas_drive_rate") or 0) > 0 for n in nodes_by_name.values())
    node_w = 218 if num_cols <= 4 else (208 if num_cols == 5 else 204)
    node_h = max(122 if has_gas_drive else 106, 44 + max_deg * 18)
    col_gap = 86 if num_cols <= 5 else 76
    row_gap = 20

    skip_edges = [e for e in edges if col_of.get(e["to"], 0) - col_of.get(e["from"], 0) > 1]
    top_bus_pad = 16 + len(skip_edges) * 18 if skip_edges else 0

    diag_pad_x = 24
    diag_inner_w = num_cols * node_w + max(0, num_cols - 1) * col_gap + diag_pad_x * 2
    width = max(1100, diag_inner_w + 48)
    # Re-center diagram horizontally inside canvas panel
    content_span_w = num_cols * node_w + max(0, num_cols - 1) * col_gap
    diag_start_x = (width - content_span_w) // 2

    formation_notes: list[str] = [str(x) for x in (plan.get("formation_notes") or []) if x][:3]
    notes_h = (10 + len(formation_notes) * 20) if formation_notes else 0
    diag_body_h = max(170, max_rows * node_h + max(0, max_rows - 1) * row_gap + 40 + top_bus_pad)
    diag_panel_h = 54 + diag_body_h + notes_h + 16

    kpi_h = 74
    row_h = 52
    list_rows = max(len(machines), len(raw_inputs), 1)
    bottom_h = 56 + list_rows * row_h + 14

    header_h = 92
    height = header_h + 16 + kpi_h + 16 + diag_panel_h + 16 + bottom_h + 54

    img, draw = create_canvas(width, height)

    # Custom header with target item icon & output pill
    draw.rectangle([(0, 0), (width, header_h)], fill=PANEL)
    draw.rectangle([(0, 0), (10, header_h)], fill=YELLOW)
    draw.line([(0, header_h), (width, header_h)], fill=YELLOW, width=2)

    target_icon = item_icon_map.get(target_item)
    title_x = 28
    if target_icon:
        _draw_icon_or_monogram(
            img,
            draw,
            (26, 19, 80, 73),
            target_icon,
            target_item,
            YELLOW,
            bg=(15, 18, 24),
        )
        draw.rectangle([(26, 19), (80, 73)], outline=YELLOW, width=1)
        title_x = 96

    draw.text((title_x, 15), "YUANYUANZHUANG // AIC 产线配平终端", font=get_font(14), fill=YELLOW)
    draw.text((title_x, 40), f"合成工艺总览 · {target_item}", font=get_font(27), fill=TEXT)

    # Top-right industrial stripes + rate badge
    for idx in range(5):
        sx0 = width - 40 - idx * 18
        draw.polygon(
            [(sx0, 14), (sx0 + 10, 14), (sx0 - 4, 30), (sx0 - 14, 30)],
            fill=YELLOW if idx % 2 == 0 else BORDER,
        )
    rate_badge = f"目标产出  {_fmt_prod_rate(target_rate)} /min"
    badge_font = get_font(15)
    badge_w = int(draw.textlength(rate_badge, font=badge_font)) + 26
    draw.rectangle([(width - 28 - badge_w, 44), (width - 28, 74)], fill=PANEL_ALT, outline=YELLOW, width=1)
    draw.text(
        (width - 28 - badge_w // 2, 59),
        rate_badge,
        font=badge_font,
        fill=YELLOW,
        anchor="mm",
    )

    y = header_h + 16

    # Top 4 KPI summary cards
    kpis = [
        ("目标产量", f"{_fmt_prod_rate(target_rate)} /min", YELLOW),
        ("设备总数", f"{total_machine_count} 台", ORANGE),
        ("预估总功耗", f"{total_power} kW", CYAN),
        ("基础输入", f"{len(raw_inputs)} 种", GREEN),
    ]
    kpi_gap = 14
    kpi_w = (width - 48 - kpi_gap * 3) // 4
    for idx, (k_label, k_val, k_color) in enumerate(kpis):
        kx0 = 24 + idx * (kpi_w + kpi_gap)
        draw_panel(draw, (kx0, y, kx0 + kpi_w, y + kpi_h), accent=k_color)
        draw.text((kx0 + 18, y + 12), k_label, font=get_font(14), fill=MUTED)
        draw.text((kx0 + 18, y + 36), k_val, font=get_font(23), fill=k_color)
    y += kpi_h + 16

    # Main visual flowchart / block diagram panel
    has_cycle = any(bool(n.get("has_cycle")) or n.get("kind") == "cycle" for n in nodes_by_name.values())
    has_env = any(bool(n.get("env_label")) or int(n.get("gas_env") or 0) > 0 for n in nodes_by_name.values())
    draw_panel(draw, (24, y, width - 24, y + diag_panel_h), accent=GREEN)
    draw.text((42, y + 14), "生产工艺流程图 // AIC 产线框图", font=get_font(18), fill=GREEN)

    # Legend pills on flowchart header right
    legend_items: list[tuple[str, tuple[int, int, int]]] = [
        ("基础原料", CYAN),
        ("中间加工", YELLOW),
        ("目标产物", GREEN),
    ]
    if has_env:
        env_labels_used = {
            str(n.get("env_label") or "") for n in nodes_by_name.values() if n.get("env_label")
        }
        env_legend_txt = (
            "特定气体环境"
            if len(env_labels_used) > 1
            else next(iter(env_labels_used), "稳定环境")
        )
        legend_items.append((env_legend_txt, PURPLE))
    if has_cycle:
        legend_items.append(("循环截断", RED))
    lx = width - 42
    legend_font = get_font(12)
    for l_text, l_col in reversed(legend_items):
        lw = int(draw.textlength(l_text, font=legend_font)) + 26
        lx0 = lx - lw
        draw.rectangle([(lx0, y + 14), (lx, y + 36)], fill=PANEL_ALT, outline=BORDER, width=1)
        draw.rectangle([(lx0 + 8, y + 20), (lx0 + 16, y + 30)], fill=l_col)
        draw.text((lx0 + 21, y + 25), l_text, font=legend_font, fill=TEXT, anchor="lm")
        lx = lx0 - 10

    # Inner dark blueprint viewport
    vp_x0, vp_y0 = 38, y + 48
    vp_x1, vp_y1 = width - 38, y + diag_panel_h - 14 - notes_h
    draw.rectangle([(vp_x0, vp_y0), (vp_x1, vp_y1)], fill=(15, 18, 24), outline=(36, 42, 52), width=1)
    for gx in range(vp_x0 + 24, vp_x1, 32):
        for gy in range(vp_y0 + 24, vp_y1, 32):
            draw.point((gx, gy), fill=(36, 44, 56))

    # Position every node box inside its column, vertically centered in viewport
    node_boxes: dict[str, tuple[int, int, int, int]] = {}
    avail_h = (vp_y1 - vp_y0) - top_bus_pad
    for c_idx, col in enumerate(layers):
        nx0 = diag_start_x + c_idx * (node_w + col_gap)
        col_h = len(col) * node_h + max(0, len(col) - 1) * row_gap
        start_ny = vp_y0 + top_bus_pad + max(16, (avail_h - col_h) // 2)
        for r_idx, n_name in enumerate(col):
            ny0 = start_ny + r_idx * (node_h + row_gap)
            node_boxes[n_name] = (nx0, ny0, nx0 + node_w, ny0 + node_h)

    # Sort edges consistently for clean vertical port distribution
    row_rank: dict[str, int] = {
        n_name: r_idx for col in layers for r_idx, n_name in enumerate(col)
    }

    def _port_offsets(count: int, height_px: int) -> list[int]:
        if count <= 1:
            return [height_px // 2]
        usable = max(24, height_px - 32)
        step = usable / (count - 1)
        top = (height_px - usable) / 2
        return [int(round(top + i * step)) for i in range(count)]

    out_ports: dict[tuple[str, str], tuple[int, int]] = {}
    for src_name, elist in out_edges.items():
        if src_name not in node_boxes:
            continue
        x0, y0, x1, y1 = node_boxes[src_name]
        ordered = sorted(elist, key=lambda e: row_rank.get(str(e["to"]), 0))
        offsets = _port_offsets(len(ordered), y1 - y0)
        for e, off in zip(ordered, offsets, strict=True):
            out_ports[(src_name, str(e["to"]))] = (x1, y0 + off)

    in_ports: dict[tuple[str, str], tuple[int, int]] = {}
    for dst_name, elist in in_edges.items():
        if dst_name not in node_boxes:
            continue
        x0, y0, x1, y1 = node_boxes[dst_name]
        ordered = sorted(elist, key=lambda e: row_rank.get(str(e["from"]), 0))
        offsets = _port_offsets(len(ordered), y1 - y0)
        for e, off in zip(ordered, offsets, strict=True):
            in_ports[(str(e["from"]), dst_name)] = (x0, y0 + off)

    # Pass 1: Draw orthogonal pipes, arrowheads, and rate pills
    pill_font = get_font(11)
    edge_labels_to_draw: list[tuple[int, int, str, tuple[int, int, int]]] = []
    skip_lane_idx = 0
    adj_trunk_idx: dict[int, int] = {}

    for e in edges:
        src_name = str(e["from"])
        dst_name = str(e["to"])
        if src_name not in node_boxes or dst_name not in node_boxes:
            continue
        sx, sy = out_ports.get((src_name, dst_name), (node_boxes[src_name][2], (node_boxes[src_name][1] + node_boxes[src_name][3]) // 2))
        dx, dy = in_ports.get((src_name, dst_name), (node_boxes[dst_name][0], (node_boxes[dst_name][1] + node_boxes[dst_name][3]) // 2))

        src_kind = str(nodes_by_name[src_name].get("kind") or "crafted")
        pipe_col = (
            CYAN
            if src_kind == "raw"
            else (RED if src_kind == "cycle" or nodes_by_name[src_name].get("has_cycle") else YELLOW)
        )
        pipe_dim = tuple(max(40, int(c * 0.78)) for c in pipe_col)

        c_src = col_of.get(src_name, 0)
        c_dst = col_of.get(dst_name, 0)
        if c_dst == c_src + 1:
            t_idx = adj_trunk_idx.get(c_src, 0)
            adj_trunk_idx[c_src] = t_idx + 1
            trunk_x = sx + 14 + (t_idx % 4) * 5
            pts = [(sx, sy), (trunk_x, sy), (trunk_x, dy), (dx - 8, dy)]
            draw.line(pts, fill=pipe_dim, width=2)
            pill_cx = dx - 32
            pill_cy = dy
        elif c_dst > c_src + 1:
            lane_y = vp_y0 + 14 + skip_lane_idx * 18
            skip_lane_idx += 1
            tap_x1 = sx + 14 + (skip_lane_idx % 3) * 4
            tap_x2 = dx - 52
            pts = [(sx, sy), (tap_x1, sy), (tap_x1, lane_y), (tap_x2, lane_y), (tap_x2, dy), (dx - 8, dy)]
            draw.line(pts, fill=pipe_dim, width=2)
            pill_cx = dx - 30
            pill_cy = dy
        else:
            # Backward / cycle feedback route via bottom
            bus_y = vp_y1 - 12
            pts = [(sx, sy), (sx + 12, sy), (sx + 12, bus_y), (dx - 14, bus_y), (dx - 14, dy), (dx - 8, dy)]
            draw.line(pts, fill=RED, width=2)
            pill_cx = dx - 30
            pill_cy = dy

        # Source port dot & destination arrowhead
        draw.ellipse([(sx - 3, sy - 3), (sx + 3, sy + 3)], fill=pipe_col)
        draw.polygon([(dx - 2, dy), (dx - 9, dy - 4), (dx - 9, dy + 4)], fill=pipe_col)

        rate_txt = f"{_fmt_prod_rate(float(e.get('rate', 0.0) or 0.0))}/m"
        edge_labels_to_draw.append((pill_cx, pill_cy, rate_txt, pipe_col))

    # Draw edge flow pills after lines so text is crisp
    for px, py, rate_txt, pcol in edge_labels_to_draw:
        tw = int(draw.textlength(rate_txt, font=pill_font))
        pw = tw + 10
        rx0 = px - pw // 2
        ry0 = py - 8
        draw.rectangle([(rx0, ry0), (rx0 + pw, ry0 + 16)], fill=(20, 24, 32), outline=BORDER, width=1)
        draw.text((px, py), rate_txt, font=pill_font, fill=pcol, anchor="mm")

    # Pass 2: Draw framed node boxes with item + machine icons
    for n_name, box in node_boxes.items():
        node = nodes_by_name[n_name]
        nx0, ny0, nx1, ny1 = box
        kind = str(node.get("kind") or "crafted")
        if kind == "target":
            accent = GREEN
        elif kind == "raw":
            accent = CYAN
        elif kind == "cycle" or node.get("has_cycle"):
            accent = RED
        else:
            accent = YELLOW

        draw.rectangle([(nx0, ny0), (nx1, ny1)], fill=PANEL, outline=(52, 60, 74), width=1)
        draw.rectangle([(nx0, ny0), (nx0 + 4, ny1)], fill=accent)

        # Item icon + name + rate
        _draw_icon_or_monogram(
            img,
            draw,
            (nx0 + 12, ny0 + 10, nx0 + 54, ny0 + 52),
            item_icon_map.get(n_name),
            n_name,
            accent,
            font_size=13,
        )
        title_font = get_font(15)
        avail_text_w = (nx1 - nx0) - 68
        disp_name = _truncate_px(draw, n_name, title_font, avail_text_w)
        draw.text((nx0 + 62, ny0 + 11), disp_name, font=title_font, fill=TEXT)
        env_label = str(node.get("env_label") or "").strip()
        formation = str(node.get("formation_badge") or node.get("formation") or "").strip()
        rate_str = (
            f"{_fmt_prod_rate(float(node.get('rate', 0.0) or 0.0))}/m"
            if (env_label or formation)
            else f"{_fmt_prod_rate(float(node.get('rate', 0.0) or 0.0))} /min"
        )
        rate_font = get_font(13)
        draw.text((nx0 + 62, ny0 + 34), rate_str, font=rate_font, fill=accent)
        if env_label or formation:
            rw = int(draw.textlength(rate_str, font=rate_font))
            efont = get_font(10)
            bx = nx0 + 62 + rw + 6
            for tag_txt, tag_col, tag_bg in (
                (env_label, PURPLE, (38, 28, 56)),
                (formation, CYAN, (18, 34, 46)),
            ):
                if not tag_txt:
                    continue
                ew = int(draw.textlength(tag_txt, font=efont)) + 10
                if bx + ew <= nx1 - 8:
                    draw.rectangle([(bx, ny0 + 33), (bx + ew, ny0 + 49)], fill=tag_bg, outline=tag_col, width=1)
                    draw.text((bx + ew // 2, ny0 + 41), tag_txt, font=efont, fill=tag_col, anchor="mm")
                    bx += ew + 4

        # Horizontal divider
        div_y = ny0 + 61
        draw.line([(nx0 + 10, div_y), (nx1 - 10, div_y)], fill=(40, 46, 58), width=1)

        # Bottom strip: machine icon + count OR raw/cycle badge
        m_name = str(node.get("machine") or "")
        if m_name:
            _draw_icon_or_monogram(
                img,
                draw,
                (nx0 + 12, div_y + 7, nx0 + 38, div_y + 33),
                machine_icon_map.get(m_name),
                m_name,
                YELLOW,
                font_size=10,
            )
            exact_val = float(node.get("exact", 0.0) or 0.0)
            count_val = int(node.get("count", 0) or 0)
            is_shared = bool(node.get("shared_machine"))
            cnt_txt = f"共用{count_val}台" if is_shared else f"×{count_val}台"
            cnt_font = get_font(12)
            cw = int(draw.textlength(cnt_txt, font=cnt_font)) + 12
            draw.rectangle(
                [(nx1 - 10 - cw, div_y + 9), (nx1 - 10, div_y + 31)],
                fill=PANEL_ALT,
                outline=accent,
                width=1,
            )
            draw.text((nx1 - 10 - cw // 2, div_y + 20), cnt_txt, font=cnt_font, fill=accent, anchor="mm")

            m_max_w = (nx1 - 16 - cw) - (nx0 + 44)
            m_label = (
                f"{m_name} ({_fmt_prod_rate(exact_val)})"
                if (not is_shared) and abs(exact_val - count_val) > 0.01 and exact_val > 0
                else m_name
            )
            m_disp = _truncate_px(draw, m_label, get_font(12), max(40, m_max_w))
            draw.text((nx0 + 44, div_y + 13), m_disp, font=get_font(12), fill=TEXT)

            gas_drv = float(node.get("gas_drive_rate") or 0.0)
            if gas_drv > 0:
                gas_item = str(node.get("gas_drive_item") or "息壤气")
                drv_txt = (
                    f"气驱: {gas_item} 共{_fmt_prod_rate(gas_drv)}/m"
                    if is_shared
                    else f"气驱: {gas_item} {_fmt_prod_rate(gas_drv)}/m"
                )
                drv_box_y0 = div_y + 37
                draw.rectangle(
                    [(nx0 + 12, drv_box_y0), (nx1 - 10, drv_box_y0 + 18)],
                    fill=(18, 34, 46),
                    outline=(36, 98, 128),
                    width=1,
                )
                draw.text(
                    (nx0 + 18, drv_box_y0 + 9),
                    _truncate_px(draw, drv_txt, get_font(11), (nx1 - nx0) - 34),
                    font=get_font(11),
                    fill=CYAN,
                    anchor="lm",
                )
        elif kind == "cycle" or node.get("has_cycle"):
            draw.rectangle([(nx0 + 12, div_y + 9), (nx0 + 104, div_y + 31)], fill=(46, 22, 26), outline=RED, width=1)
            draw.text((nx0 + 58, div_y + 20), "循环配方截断", font=get_font(12), fill=RED, anchor="mm")
        else:
            raw_badge = str(node.get("source_tag") or "基础原料输入")
            badge_w_px = max(84, int(draw.textlength(raw_badge, font=get_font(12))) + 20)
            draw.rectangle([(nx0 + 12, div_y + 9), (nx0 + 12 + badge_w_px, div_y + 31)], fill=(18, 34, 46), outline=CYAN, width=1)
            draw.text((nx0 + 12 + badge_w_px // 2, div_y + 20), raw_badge, font=get_font(12), fill=CYAN, anchor="mm")

    if formation_notes:
        ny_note = vp_y1 + 8
        note_font = get_font(12)
        for note in formation_notes:
            draw.text((vp_x0 + 6, ny_note), f"◆ {note}", font=note_font, fill=MUTED)
            ny_note += 20

    y += diag_panel_h + 16

    # Bottom 2-column visual icon lists: Machines vs Raw Inputs
    half_w = (width - 64) // 2
    draw_panel(draw, (24, y, 24 + half_w, y + bottom_h), accent=YELLOW)
    draw.text((42, y + 14), f"所需生产设备清单 · 总功耗 {total_power} kW", font=get_font(17), fill=YELLOW)

    my = y + 50
    if not machines:
        draw.text((42, my + 10), "无需额外加工设备", font=get_font(15), fill=MUTED)
    else:
        for idx, m in enumerate(machines):
            row_x0, row_x1 = 36, 12 + half_w
            if idx % 2 == 1:
                draw.rectangle([(row_x0, my), (row_x1, my + row_h - 4)], fill=PANEL_ALT)
            m_name = str(m.get("machine") or "")
            o_item = str(m.get("item") or "")
            m_cnt = int(m.get("count", 0) or 0)
            m_exact = float(m.get("exact", 0.0) or 0.0)
            m_pwr = int(m.get("power", 0) or 0)

            _draw_icon_or_monogram(
                img,
                draw,
                (row_x0 + 6, my + 6, row_x0 + 42, my + 42),
                machine_icon_map.get(m_name),
                m_name,
                YELLOW,
                font_size=12,
            )
            draw.text((row_x0 + 52, my + 7), m_name, font=get_font(15), fill=TEXT)
            m_env_label = str(m.get("env_label") or "").strip()
            m_form = str(m.get("formation") or "").strip()
            if m_env_label or m_form:
                mw = int(draw.textlength(m_name, font=get_font(15)))
                efont = get_font(11)
                ex0 = row_x0 + 52 + mw + 8
                for tag_txt, tag_col, tag_bg in (
                    (m_env_label, PURPLE, (38, 28, 56)),
                    (m_form, CYAN, (18, 34, 46)),
                ):
                    if not tag_txt:
                        continue
                    ew = int(draw.textlength(tag_txt, font=efont)) + 12
                    draw.rectangle([(ex0, my + 6), (ex0 + ew, my + 24)], fill=tag_bg, outline=tag_col, width=1)
                    draw.text((ex0 + ew // 2, my + 15), tag_txt, font=efont, fill=tag_col, anchor="mm")
                    ex0 += ew + 6
            m_gas = float(m.get("gas_rate", 0.0) or 0.0)
            m_shared = bool(m.get("shared"))
            m_sub = (
                f"×{m_cnt} 台 (双面共用投影)"
                if m_shared
                else f"×{m_cnt} 台 (精确 {m_exact:.2f})"
            )
            draw.text((row_x0 + 52, my + 28), m_sub, font=get_font(12), fill=YELLOW)

            # Right side: output item icon + name + power/gas
            if m_gas > 0:
                pwr_txt = f"气驱 {_fmt_prod_rate(m_gas)}/m"
                pwr_col = CYAN
            elif m_pwr == 0 and m_form:
                pwr_txt = "气驱 0 kW"
                pwr_col = CYAN
            else:
                pwr_txt = f"{m_pwr} kW"
                pwr_col = ORANGE
            draw.text((row_x1 - 10, my + 24), pwr_txt, font=get_font(14), fill=pwr_col, anchor="rm")
            pwr_w = int(draw.textlength(pwr_txt, font=get_font(14)))
            item_chip_right = row_x1 - 22 - pwr_w
            out_disp = _truncate_px(draw, o_item, get_font(14), max(70, item_chip_right - (row_x0 + 215)))
            out_w = int(draw.textlength(out_disp, font=get_font(14)))
            draw.text((item_chip_right, my + 24), out_disp, font=get_font(14), fill=MUTED, anchor="rm")
            out_icon = item_icon_map.get(o_item) or item_icon_map.get(o_item.split(" / ")[0])
            _draw_icon_or_monogram(
                img,
                draw,
                (item_chip_right - out_w - 30, my + 12, item_chip_right - out_w - 6, my + 36),
                out_icon,
                o_item,
                GREEN,
                font_size=10,
            )
            my += row_h

    rx0 = 40 + half_w
    draw_panel(draw, (rx0, y, width - 24, y + bottom_h), accent=CYAN)
    draw.text((rx0 + 18, y + 14), "原始矿产 / 基础输入清单", font=get_font(17), fill=CYAN)

    iy = y + 50
    if not raw_inputs:
        draw.text((rx0 + 18, iy + 10), "无额外基础原料输入", font=get_font(15), fill=MUTED)
    else:
        for idx, raw in enumerate(raw_inputs):
            row_x0, row_x1 = rx0 + 12, width - 36
            if idx % 2 == 1:
                draw.rectangle([(row_x0, iy), (row_x1, iy + row_h - 4)], fill=PANEL_ALT)
            r_name = str(raw.get("item") or "")
            r_rate = float(raw.get("rate", 0.0) or 0.0)
            r_ing = float(raw.get("ingredient_rate", 0.0) or 0.0)
            r_drv = float(raw.get("drive_rate", 0.0) or 0.0)
            _draw_icon_or_monogram(
                img,
                draw,
                (row_x0 + 6, iy + 6, row_x0 + 42, iy + 42),
                item_icon_map.get(r_name),
                r_name,
                CYAN,
                font_size=12,
            )
            r_src = str(raw.get("source_tag") or "").strip()
            if r_drv > 0:
                draw.text((row_x0 + 52, iy + 7), r_name, font=get_font(15), fill=TEXT)
                if r_src:
                    rw = int(draw.textlength(r_name, font=get_font(15)))
                    sfont = get_font(11)
                    sw = int(draw.textlength(r_src, font=sfont)) + 12
                    sx0 = row_x0 + 52 + rw + 8
                    draw.rectangle([(sx0, iy + 6), (sx0 + sw, iy + 24)], fill=(18, 34, 46), outline=CYAN, width=1)
                    draw.text((sx0 + sw // 2, iy + 15), r_src, font=sfont, fill=CYAN, anchor="mm")
                sub_raw = (
                    f"原料 {_fmt_prod_rate(r_ing)}/m + 设备气驱 {_fmt_prod_rate(r_drv)}/m"
                    if r_ing > 0
                    else f"明晦炉气驱 {_fmt_prod_rate(r_drv)}/m"
                )
                draw.text((row_x0 + 52, iy + 28), sub_raw, font=get_font(12), fill=CYAN)
            else:
                draw.text((row_x0 + 52, iy + 24), r_name, font=get_font(15), fill=TEXT, anchor="lm")
                if r_src:
                    rw = int(draw.textlength(r_name, font=get_font(15)))
                    sfont = get_font(11)
                    sw = int(draw.textlength(r_src, font=sfont)) + 12
                    sx0 = row_x0 + 52 + rw + 8
                    draw.rectangle([(sx0, iy + 15), (sx0 + sw, iy + 33)], fill=(18, 34, 46), outline=CYAN, width=1)
                    draw.text((sx0 + sw // 2, iy + 24), r_src, font=sfont, fill=CYAN, anchor="mm")
            draw.text((row_x1 - 10, iy + 24), f"{r_rate:.2f} /min", font=get_font(16), fill=CYAN, anchor="rm")
            iy += row_h

    draw_footer(draw, width, height, "数据来源: EndfieldData + 华法琳Wiki · 已优先选用当前版本最高效合成工艺 | 用法: /合成查询 <物品> [速率] [1-4阶]")
    return image_to_png_bytes(img)


def _paste_contained_image(
    canvas: Image.Image,
    image_bytes: bytes | None,
    box: tuple[int, int, int, int],
    *,
    align_bottom: bool = False,
) -> bool:
    """Decode bytes (PNG/WebP/JPG) and alpha-composite fitted inside `box`."""
    if not image_bytes:
        return False
    try:
        x0, y0, x1, y1 = box
        bw = max(1, x1 - x0)
        bh = max(1, y1 - y0)
        with Image.open(io.BytesIO(image_bytes)) as src:
            rgba = src.convert("RGBA")
            fitted = ImageOps.contain(rgba, (bw, bh), Image.Resampling.LANCZOS)
            px = x0 + (bw - fitted.width) // 2
            py = (y1 - fitted.height) if align_bottom else (y0 + (bh - fitted.height) // 2)
            canvas.paste(fitted, (px, py), fitted)
        return True
    except Exception:
        return False


def render_operator_wiki_card(
    op: dict[str, Any],
    portrait_bytes: bytes | None = None,
) -> bytes:
    """Render rich Endfield operator wiki card with portrait, skills, talents, and potentials."""
    width = 1180
    rarity = int(op.get("rarity", 5) or 5)
    r_color = RARITY_COLORS.get(rarity, CYAN)

    font_sec = get_font(18)
    font_sub = get_font(16)
    font_body = get_font(14)

    scratch = ImageDraw.Draw(Image.new("RGB", (10, 10)))

    # 1. Pre-measure skills section (full width)
    skills: list[dict[str, str]] = op.get("skills") or []
    skill_blocks: list[dict[str, Any]] = []
    skill_max_w = width - 84
    for sk in skills[:4]:
        desc_lines = wrap_text_px(scratch, str(sk.get("desc") or "-"), font_body, skill_max_w)[:6]
        bh = 44 + len(desc_lines) * 20 + 10
        skill_blocks.append({**sk, "lines": desc_lines, "height": bh})
    skills_total_h = sum(b["height"] + 10 for b in skill_blocks)

    # 2. Pre-measure bottom 2-column section
    col_w = (width - 64) // 2
    col_text_w = col_w - 44

    talents: list[dict[str, str]] = op.get("talents") or []
    talent_rows: list[tuple[str, list[str]]] = []
    tal_h = 46
    for t in talents[:4]:
        lines = wrap_text_px(scratch, str(t.get("desc") or "-"), font_body, col_text_w)[:4]
        talent_rows.append((str(t.get("name", "")), lines))
        tal_h += 24 + len(lines) * 20 + 8
    if not talent_rows:
        tal_h += 28

    ss_skills: list[dict[str, str]] = op.get("spaceship_skills") or []
    ss_rows: list[tuple[str, list[str]]] = []
    ss_h = 46
    for s in ss_skills[:4]:
        lines = wrap_text_px(scratch, str(s.get("desc") or "-"), font_body, col_text_w)[:3]
        ss_rows.append((str(s.get("name", "")), lines))
        ss_h += 22 + len(lines) * 20 + 6

    partners: list[str] = op.get("combo_partners") or []
    partners_str = "、".join(partners[:8])
    partner_lines = (
        wrap_text_px(scratch, f"连携伙伴：{partners_str}", font_body, col_text_w)[:2]
        if partners
        else []
    )
    partner_h = (36 + len(partner_lines) * 20 + 10) if partner_lines else 0

    bio_text = str(op.get("desc") or "").strip()
    bio_lines = wrap_text_px(scratch, bio_text or "暂无干员档案描述。", font_body, col_text_w)[:8]
    bio_h = 46 + len(bio_lines) * 20 + 10

    left_col_h = (
        tal_h
        + 12
        + (ss_h + 12 if ss_rows else 0)
        + (partner_h + 12 if partner_h else 0)
        + bio_h
    )

    potentials: list[dict[str, Any]] = op.get("potentials") or []
    pot_rows: list[tuple[str, list[str]]] = []
    pot_h = 46
    for p in potentials[:5]:
        lines = wrap_text_px(scratch, str(p.get("desc") or "-"), font_body, col_text_w)[:4]
        pot_rows.append((f"潜能 {p.get('level', '')} · {p.get('name', '')}", lines))
        pot_h += 24 + len(lines) * 20 + 8
    if not pot_rows:
        pot_h += 28

    hero_h = 340
    bottom_h = max(left_col_h, pot_h)
    height = 104 + hero_h + 18 + (34 + skills_total_h + 8 if skill_blocks else 0) + bottom_h + 66

    img, draw = create_canvas(width, height)
    eng = f" ({op['eng_name']})" if op.get("eng_name") else ""
    y = draw_header(draw, width, f"干员档案 // {op.get('name', '未知干员')}{eng}")

    # Hero Left (Info + Max Stats) & Hero Right (Portrait Showcase)
    portrait_w = 350
    info_w = width - 48 - portrait_w - 16
    draw_panel(draw, (24, y, 24 + info_w, y + hero_h), accent=r_color)

    elem = str(op.get("element") or "-")
    prof = str(op.get("profession") or "-")
    wtype = str(op.get("weapon_type") or "-")
    draw.text(
        (44, y + 14),
        f"{'★' * min(rarity, 6)}   {prof} · {elem} · {wtype}",
        font=get_font(22),
        fill=r_color,
    )

    main_attr = str(op.get("main_attr") or "-")
    sub_attr = str(op.get("sub_attr") or "-")
    dept = str(op.get("department") or "终末地工业")
    cv = str(op.get("cv_name") or "-")
    banner = str(op.get("banner_name") or "")
    meta_1 = f"主/副属性: {main_attr} / {sub_attr}   |   阵营: {dept}"
    meta_2 = f"配音: {cv}" + (f"   |   限定卡池: {banner}" if banner else "")
    tags_str = " / ".join(op.get("tags") or []) or "通用定位"
    draw.text((44, y + 52), meta_1[:56], font=get_font(16), fill=TEXT)
    draw.text((44, y + 78), meta_2[:56], font=get_font(15), fill=MUTED)
    draw.text((44, y + 104), f"定位标签: {tags_str}"[:54], font=get_font(15), fill=CYAN)

    # 6-cell Lv.90 Max Stats Strip
    ms = op.get("max_stats") or {}
    stat_lv = ms.get("level")
    stat_title = f"满级属性参考 (Lv.{stat_lv})" if stat_lv else "基础属性参考"
    draw.text((44, y + 142), stat_title, font=get_font(16), fill=YELLOW)

    stat_cells = [
        ("生命", ms.get("hp") or op.get("base_hp", "-"), GREEN),
        ("攻击", ms.get("atk") or op.get("base_atk", "-"), ORANGE),
        ("力量", ms.get("str") or "-", RED),
        ("敏捷", ms.get("agi") or "-", CYAN),
        ("智识", ms.get("wisd") or "-", YELLOW),
        ("意志", ms.get("will") or "-", TEXT),
    ]
    cell_gap = 10
    cell_w = (info_w - 40 - cell_gap * 5) // 6
    sy = y + 172
    for idx, (lbl, val, col) in enumerate(stat_cells):
        cx0 = 44 + idx * (cell_w + cell_gap)
        draw_panel(draw, (cx0, sy, cx0 + cell_w, sy + 72), fill=PANEL_ALT, accent=col)
        draw.text((cx0 + 12, sy + 10), lbl, font=get_font(13), fill=MUTED)
        draw.text((cx0 + 12, sy + 34), str(val), font=get_font(20), fill=col)

    # Quick highlight footer inside hero
    draw.text(
        (44, y + 266),
        "提示: 技能与天赋数值已按满级词条参数解析替换",
        font=get_font(14),
        fill=MUTED,
    )

    # Portrait Showcase Box
    px0 = 24 + info_w + 16
    draw_panel(draw, (px0, y, width - 24, y + hero_h), fill=PANEL_ALT, accent=YELLOW)
    has_portrait = _paste_contained_image(
        img,
        portrait_bytes,
        (px0 + 8, y + 8, width - 32, y + hero_h - 8),
        align_bottom=True,
    )
    if not has_portrait:
        draw.text((px0 + 95, y + hero_h // 2 - 12), "暂无角色立绘", font=get_font(18), fill=MUTED)

    y += hero_h + 18

    # Combat Skills
    if skill_blocks:
        draw.text((28, y), "战斗技能 // COMBAT SKILLS", font=font_sec, fill=YELLOW)
        y += 30
        kind_colors = {"普攻": TEXT, "战技": CYAN, "连携技": GREEN, "终结技": ORANGE}
        for b in skill_blocks:
            k_col = kind_colors.get(b["kind"], CYAN)
            bh = b["height"]
            draw_panel(draw, (24, y, width - 24, y + bh), accent=k_col)
            draw.text((42, y + 10), f"[{b['kind']}] {b['name']}", font=font_sub, fill=k_col)
            dy = y + 38
            for line in b["lines"]:
                draw.text((42, dy), line, font=font_body, fill=TEXT)
                dy += 20
            y += bh + 10
        y += 8

    # Bottom 2 Columns: Left (Talents, Spaceship, Partners, Bio) | Right (Potentials)
    lx0 = 24
    rx0 = 24 + col_w + 16

    # Left: Talents
    ly = y
    draw_panel(draw, (lx0, ly, lx0 + col_w, ly + tal_h), accent=GREEN)
    draw.text((lx0 + 18, ly + 12), "核心天赋 // TALENTS", font=font_sec, fill=GREEN)
    ty = ly + 42
    if not talent_rows:
        draw.text((lx0 + 18, ty), "暂无天赋词条（可同步最新 Wiki）", font=font_body, fill=MUTED)
    else:
        for tname, tlines in talent_rows:
            draw.text((lx0 + 18, ty), f"◆ {tname}", font=font_sub, fill=YELLOW)
            ty += 24
            for ln in tlines:
                draw.text((lx0 + 28, ty), ln, font=font_body, fill=TEXT)
                ty += 20
            ty += 8
    ly += tal_h + 12

    # Left: Spaceship Skills
    if ss_rows:
        draw_panel(draw, (lx0, ly, lx0 + col_w, ly + ss_h), accent=CYAN)
        draw.text((lx0 + 18, ly + 12), "帝江号基建技能", font=font_sec, fill=CYAN)
        sy2 = ly + 42
        for sname, slines in ss_rows:
            draw.text((lx0 + 18, sy2), f"◆ {sname}", font=font_sub, fill=CYAN)
            sy2 += 22
            for ln in slines:
                draw.text((lx0 + 28, sy2), ln, font=font_body, fill=TEXT)
                sy2 += 20
            sy2 += 6
        ly += ss_h + 12

    # Left: Combo Partners
    if partner_lines:
        draw_panel(draw, (lx0, ly, lx0 + col_w, ly + partner_h), accent=ORANGE)
        draw.text((lx0 + 18, ly + 10), "推荐连携干员", font=font_sub, fill=ORANGE)
        py2 = ly + 36
        for ln in partner_lines:
            draw.text((lx0 + 18, py2), ln, font=font_body, fill=TEXT)
            py2 += 20
        ly += partner_h + 12

    # Left: Bio
    draw_panel(draw, (lx0, ly, lx0 + col_w, ly + bio_h), accent=YELLOW)
    draw.text((lx0 + 18, ly + 12), "基础档案 // PROFILE", font=font_sec, fill=YELLOW)
    by2 = ly + 42
    for ln in bio_lines:
        draw.text((lx0 + 18, by2), ln, font=font_body, fill=TEXT)
        by2 += 20

    # Right: Potentials 1..5
    draw_panel(draw, (rx0, y, rx0 + col_w, y + pot_h), accent=ORANGE)
    draw.text((rx0 + 18, y + 12), "潜能提升 // POTENTIALS", font=font_sec, fill=ORANGE)
    py3 = y + 42
    if not pot_rows:
        draw.text((rx0 + 18, py3), "暂无潜能详细数据", font=font_body, fill=MUTED)
    else:
        for pname, plines in pot_rows:
            draw.text((rx0 + 18, py3), pname, font=font_sub, fill=ORANGE)
            py3 += 24
            for ln in plines:
                draw.text((rx0 + 28, py3), ln, font=font_body, fill=TEXT)
                py3 += 20
            py3 += 8

    source_label = str(op.get("source") or "EndfieldData")
    draw_footer(draw, width, height, f"ID: {op.get('id', '')} | 数据来源: {source_label}")
    return image_to_png_bytes(img)


def render_weapon_card(
    weapon: dict[str, Any],
    essence_info: dict[str, Any] | None = None,
    icon_bytes: bytes | None = None,
) -> bytes:
    """Render weapon detail, passive skills, icon, and essence farming zones card."""
    width = 920
    scratch = ImageDraw.Draw(Image.new("RGB", (10, 10)))
    font_body = get_font(15)

    desc_lines = wrap_text_px(
        scratch, str(weapon.get("desc") or "暂无武器描述。"), font_body, width - 90
    )[:4]
    skills: list[dict[str, str]] = weapon.get("skills") or []
    skill_rows: list[tuple[str, list[str]]] = []
    skills_h = 0
    if skills:
        skills_h = 48
        for sk in skills[:4]:
            slines = wrap_text_px(scratch, str(sk.get("desc") or "-"), font_body, width - 104)[:3]
            skill_rows.append((str(sk.get("name", "")), slines))
            skills_h += 24 + len(slines) * 20 + 6

    zones = (essence_info or {}).get("zones") or []
    hero_h = 136
    desc_h = 48 + len(desc_lines) * 22
    zone_h = 52 + max(1, len(zones)) * 52
    height = (
        104
        + hero_h
        + 14
        + desc_h
        + 14
        + (skills_h + 14 if skill_rows else 0)
        + zone_h
        + 60
    )

    img, draw = create_canvas(width, height)
    rarity = int(weapon.get("rarity", 5) or 5)
    r_color = RARITY_COLORS.get(rarity, CYAN)
    y = draw_header(draw, width, f"武器档案 // {weapon.get('name', '未知武器')}")

    icon_box_w = 136 if icon_bytes else 0
    info_right = width - 24 - (icon_box_w + 12 if icon_bytes else 0)
    draw_panel(draw, (24, y, info_right, y + hero_h), accent=r_color)
    draw.text(
        (44, y + 16),
        f"{'★' * min(rarity, 6)}  {weapon.get('weapon_type', '-')}  |  最大等级 Lv.{weapon.get('max_lv', 90)}",
        font=get_font(21),
        fill=r_color,
    )
    tag_names = (
        " + ".join(t["name"] for t in ((essence_info or {}).get("tags") or []))
        or "暂无基质词条数据"
    )
    draw.text((44, y + 54), f"适配基质词条：{tag_names}", font=get_font(17), fill=YELLOW)
    draw.text((44, y + 88), f"武器编号：{weapon.get('id', '-')}", font=get_font(15), fill=MUTED)

    if icon_bytes:
        ix0 = info_right + 12
        draw_panel(draw, (ix0, y, width - 24, y + hero_h), fill=PANEL_ALT, accent=YELLOW)
        _paste_contained_image(img, icon_bytes, (ix0 + 10, y + 10, width - 34, y + hero_h - 10))
    y += hero_h + 14

    draw_panel(draw, (24, y, width - 24, y + desc_h), accent=CYAN)
    draw.text((42, y + 10), "武器说明", font=get_font(17), fill=CYAN)
    dy = y + 38
    for line in desc_lines:
        draw.text((42, dy), line, font=font_body, fill=TEXT)
        dy += 22
    y += desc_h + 14

    if skill_rows:
        draw_panel(draw, (24, y, width - 24, y + skills_h), accent=YELLOW)
        draw.text((42, y + 12), "武器词条与技能效果（满级参考）", font=get_font(18), fill=YELLOW)
        sy = y + 42
        for sname, slines in skill_rows:
            draw.text((42, sy), f"◆ {sname}", font=get_font(16), fill=ORANGE)
            sy += 24
            for ln in slines:
                draw.text((54, sy), ln, font=font_body, fill=TEXT)
                sy += 20
            sy += 6
        y += skills_h + 14

    draw_panel(draw, (24, y, width - 24, y + zone_h), accent=GREEN)
    draw.text((42, y + 12), "推荐基质刷取点（含同副产物武器）", font=get_font(18), fill=GREEN)
    zy = y + 44
    if not zones:
        draw.text((42, zy), "暂无匹配的能量淤积点记录", font=get_font(16), fill=MUTED)
    else:
        for z in zones[:5]:
            co = "、".join(z.get("co_weapons") or []) or "无其他同区武器"
            draw.text((42, zy), f"◆ {z['zone_name']}", font=get_font(17), fill=YELLOW)
            draw.text((42, zy + 22), f"  可顺带刷取: {co[:48]}", font=get_font(14), fill=MUTED)
            zy += 50

    source_label = str(weapon.get("source") or "EndfieldData")
    draw_footer(
        draw,
        width,
        height,
        f"数据来源: {source_label} & EndfieldData | 发送 /基质查询 {weapon.get('name', '')} 查详情",
    )
    return image_to_png_bytes(img)


def render_equip_card(suit: dict[str, Any]) -> bytes:
    """Render equipment suit bonus & pieces card."""
    width = 840
    pieces: list[str] = suit.get("pieces") or []
    bonus_lines = wrap_text(str(suit.get("bonus_desc") or "暂无套装效果说明。"), max_chars=36)[:5]
    height = 300 + max(1, len(pieces)) * 32 + len(bonus_lines) * 28
    img, draw = create_canvas(width, height)
    y = draw_header(draw, width, f"装备套装 // {suit.get('name', '未知套装')}")

    bonus_h = 54 + len(bonus_lines) * 28
    draw_panel(draw, (24, y, width - 24, y + bonus_h), accent=YELLOW)
    draw.text((42, y + 12), "套装效果", font=get_font(18), fill=YELLOW)
    by = y + 44
    for line in bonus_lines:
        draw.text((42, by), line, font=get_font(17), fill=TEXT)
        by += 28
    y += bonus_h + 16

    piece_h = 54 + max(1, len(pieces)) * 32
    draw_panel(draw, (24, y, width - 24, y + piece_h), accent=CYAN)
    draw.text((42, y + 12), "包含部位", font=get_font(18), fill=CYAN)
    py = y + 44
    if not pieces:
        draw.text((42, py), "暂无部位列表", font=get_font(16), fill=MUTED)
    else:
        for p in pieces:
            draw.text((42, py), f"◆ {p}", font=get_font(17), fill=TEXT)
            py += 32

    draw_footer(draw, width, height, f"套装 ID: {suit.get('id', '')}")
    return image_to_png_bytes(img)


def render_item_card(item: dict[str, Any], recipe: dict[str, Any] | None = None) -> bytes:
    """Render item lookup & optional crafting recipe card."""
    width = 840
    desc_lines = wrap_text(str(item.get("desc") or "暂无物品描述。"), max_chars=36)[:5]
    height = 340 + len(desc_lines) * 28 + (90 if recipe else 0)
    img, draw = create_canvas(width, height)
    rarity = int(item.get("rarity", 2) or 2)
    r_color = RARITY_COLORS.get(rarity, CYAN)
    y = draw_header(draw, width, f"物品档案 // {item.get('name', '未知物品')}")

    draw_panel(draw, (24, y, width - 24, y + 66), accent=r_color)
    draw.text((42, y + 20), f"类型: {item.get('item_type', '道具')}   |   稀有度: {'★' * min(rarity, 6)}", font=get_font(19), fill=r_color)
    y += 82

    desc_h = 54 + len(desc_lines) * 28
    draw_panel(draw, (24, y, width - 24, y + desc_h), accent=YELLOW)
    draw.text((42, y + 12), "物品说明", font=get_font(18), fill=YELLOW)
    dy = y + 44
    for line in desc_lines:
        draw.text((42, dy), line, font=get_font(17), fill=TEXT)
        dy += 28
    y += desc_h + 16

    if recipe:
        inputs_str = " + ".join(f"{k}x{v}" for k, v in (recipe.get("inputs") or {}).items())
        draw_panel(draw, (24, y, width - 24, y + 78), accent=GREEN)
        draw.text((42, y + 12), f"关联配方 ({recipe.get('machine', '制造机')} · {recipe.get('time_sec', 2)}s)", font=get_font(17), fill=GREEN)
        draw.text((42, y + 42), f"{inputs_str} -> {recipe['output']}x{recipe.get('output_qty', 1)}"[:56], font=get_font(16), fill=TEXT)

    draw_footer(draw, width, height, f"ID: {item.get('id', '')}")
    return image_to_png_bytes(img)


def render_essence_card(info: dict[str, Any]) -> bytes:
    """Render dedicated weapon essence farming points card."""
    width = 860
    zones: list[dict[str, Any]] = info.get("zones") or []
    height = 290 + max(1, len(zones)) * 62
    img, draw = create_canvas(width, height)
    y = draw_header(draw, width, f"基质刷取指南 // {info.get('query', '')}")

    tag_names = " + ".join(t["name"] for t in (info.get("tags") or []))
    draw_panel(draw, (24, y, width - 24, y + 66), accent=YELLOW)
    draw.text((42, y + 20), f"目标词条组合：{tag_names}", font=get_font(19), fill=YELLOW)
    y += 84

    box_h = 54 + max(1, len(zones)) * 60
    draw_panel(draw, (24, y, width - 24, y + box_h), accent=GREEN)
    draw.text((42, y + 12), f"匹配淤积点（共 {len(zones)} 处）", font=get_font(18), fill=GREEN)
    zy = y + 44
    if not zones:
        draw.text((42, zy + 8), "未找到同时包含全部目标词条的淤积点，请尝试只查核心词条或同步最新数据。", font=get_font(16), fill=MUTED)
    else:
        for z in zones[:6]:
            co = "、".join(z.get("co_weapons") or []) or "无"
            draw.text((42, zy), f"▶ {z['zone_name']}", font=get_font(18), fill=CYAN)
            draw.text((42, zy + 25), f"  同区可刷副产物武器: {co[:46]}", font=get_font(15), fill=TEXT)
            zy += 58

    draw_footer(draw, width, height, "数据来源: EndfieldData GemTagKeyToWeapon & WorldEnergyPointGroup")
    return image_to_png_bytes(img)


def render_puzzle_card(puzzle_name: str, solution: dict[str, Any]) -> bytes:
    """Render Endfield circuit-repair puzzle solution grid and piece legend."""
    n = int(solution.get("n", 3))
    m = int(solution.get("m", 3))
    grid: list[list[int]] = solution.get("grid") or []
    placements: list[dict[str, Any]] = solution.get("placements") or []
    row1: list[int] = solution.get("row1") or []
    col1: list[int] = solution.get("col1") or []

    cell = 66 if max(n, m) <= 5 else 54
    grid_w = m * cell
    grid_h = n * cell
    legend_h = max(140, 56 + len(placements) * 28)
    width = max(760, grid_w + 380)
    height = max(210 + grid_h + 70, 170 + legend_h + 70)

    img, draw = create_canvas(width, height)
    y = draw_header(draw, width, f"电路修复拼图解答 // {puzzle_name}")

    gx0 = 54
    gy0 = y + 40
    # Draw col targets on top
    for c in range(m):
        val = str(col1[c]) if c < len(col1) else ""
        draw.text((gx0 + c * cell + cell // 2 - 6, gy0 - 28), val, font=get_font(18), fill=YELLOW)
    # Draw row targets on left
    for r in range(n):
        val = str(row1[r]) if r < len(row1) else ""
        draw.text((gx0 - 28, gy0 + r * cell + cell // 2 - 10), val, font=get_font(18), fill=YELLOW)

    color_map = {int(p["index"]): _hex_to_rgb(str(p.get("color", "#38bdf8"))) for p in placements}
    for r in range(n):
        for c in range(m):
            val = grid[r][c] if r < len(grid) and c < len(grid[r]) else 0
            x0 = gx0 + c * cell
            y0 = gy0 + r * cell
            if val == -1:
                fill = (55, 28, 32)
                txt = "X"
                txt_col = RED
            elif val == 0:
                fill = PANEL
                txt = ""
                txt_col = MUTED
            else:
                fill = color_map.get(val, CYAN)
                txt = str(val)
                txt_col = (15, 18, 24)
            draw.rectangle([(x0, y0), (x0 + cell - 2, y0 + cell - 2)], fill=fill, outline=BORDER, width=2)
            if txt:
                draw.text((x0 + cell // 2 - 7, y0 + cell // 2 - 11), txt, font=get_font(20), fill=txt_col)

    # Legend panel on right
    lx0 = gx0 + grid_w + 36
    draw_panel(draw, (lx0, y + 10, width - 24, y + 10 + legend_h), accent=CYAN)
    draw.text((lx0 + 16, y + 22), f"组件摆法 ({n}x{m})", font=get_font(18), fill=CYAN)
    ly = y + 54
    for p in placements:
        rgb = _hex_to_rgb(str(p.get("color", "#38bdf8")))
        draw.rectangle([(lx0 + 18, ly + 4), (lx0 + 36, ly + 22)], fill=rgb)
        tag = f"T{p.get('type', 1)}"
        draw.text((lx0 + 46, ly + 1), f"#{p['index']} [{tag}] {p['name']}", font=get_font(16), fill=TEXT)
        ly += 28

    draw_footer(draw, width, height, "数字编号对应同一块拼图组件，X 为禁用/障碍格；算法兼容 EFSIM")
    return image_to_png_bytes(img)


def _format_wan(num: int) -> str:
    if num >= 10000:
        val = num / 10000.0
        return f"{val:.1f}万".replace(".0万", "万")
    return str(num)


def _format_strength_pct(ps: Any) -> int:
    val = float(ps)
    return int(round(val / 100.0)) if val > 100.0 else int(round(val))


def render_spaceship_card(
    nickname: str,
    spaceship: dict[str, Any],
    *,
    avatars: dict[str, bytes] | None = None,
) -> bytes:
    """Render Dijiang spaceship rooms and ALL stationed staff cleanly without overflow."""
    width = 940
    rooms: list[dict[str, Any]] = (spaceship.get("rooms") or [])[:12]
    room_heights: list[int] = []
    for rm in rooms:
        staff = rm.get("staff") or []
        if staff:
            staff_rows = (len(staff) + 2) // 3
            room_heights.append(48 + staff_rows * 56 + 6)
        else:
            room_heights.append(66)
    body_h = sum(h + 12 for h in room_heights) if rooms else 120
    height = 104 + 84 + body_h + 50
    img, draw = create_canvas(width, height)
    y = draw_header(draw, width, f"帝江号建设情报 // {nickname}")

    draw_panel(draw, (24, y, width - 24, y + 68), accent=YELLOW)
    draw.text(
        (42, y + 22),
        f"总控中枢 Lv.{spaceship.get('control_level', 1)}   |   舱室数: {len(rooms)}   |   驻守干员: {spaceship.get('total_staff', 0)} 人",
        font=get_font(19),
        fill=YELLOW,
    )
    y += 84

    if not rooms:
        draw_panel(draw, (24, y, width - 24, y + 104), accent=CYAN)
        draw.text(
            (42, y + 38),
            f"概览状态：{spaceship.get('summary', '暂无详细舱室数据')}",
            font=get_font(17),
            fill=MUTED,
        )
        draw_footer(draw, width, height)
        return image_to_png_bytes(img)

    avatar_map = avatars or {}
    chip_gap = 10
    chip_w = (width - 84 - chip_gap * 2) // 3
    for rm, room_h in zip(rooms, room_heights, strict=True):
        staff: list[dict[str, Any]] = [
            m if isinstance(m, dict) else {"name": str(m)} for m in (rm.get("staff") or [])
        ]
        rm_name = str(rm.get("name") or "舱室")
        is_hub = "总控" in rm_name or "中枢" in rm_name
        accent = YELLOW if is_hub else (CYAN if staff else MUTED)
        draw_panel(draw, (24, y, width - 24, y + room_h), accent=accent)

        draw.text(
            (42, y + 12),
            f"{rm_name}   Lv.{rm.get('level', 1)}",
            font=get_font(19),
            fill=YELLOW if is_hub else TEXT,
        )
        status_str = str(
            rm.get("status")
            or ("运转中" if rm.get("staff_count", 0) else ("展示中" if "展示" in rm_name else "空闲中"))
        )
        status_col = GREEN if rm.get("staff_count", 0) else MUTED
        draw.text(
            (width - 42, y + 14),
            f"驻守 {rm.get('staff_count', len(staff))} 人  ·  {status_str}",
            font=get_font(15),
            fill=status_col,
            anchor="rt",
        )

        if staff:
            for idx, member in enumerate(staff):
                col = idx % 3
                row = idx // 3
                cx0 = 42 + col * (chip_w + chip_gap)
                cy = y + 46 + row * 56
                draw_panel(draw, (cx0, cy, cx0 + chip_w, cy + 48), fill=PANEL_ALT, outline=BORDER)

                ax0, ay0, ax1, ay1 = cx0 + 6, cy + 5, cx0 + 44, cy + 43
                draw.rectangle((ax0, ay0, ax1, ay1), fill=PANEL, outline=accent, width=1)
                av_url = str(member.get("avatar_url") or "")
                av_bytes = avatar_map.get(av_url)
                pasted = False
                if av_bytes:
                    try:
                        with Image.open(io.BytesIO(av_bytes)) as av_raw:
                            fitted = ImageOps.fit(
                                av_raw.convert("RGBA"),
                                (ax1 - ax0 - 2, ay1 - ay0 - 2),
                                method=Image.Resampling.LANCZOS,
                                centering=(0.5, 0.2),
                            )
                            img.paste(fitted, (ax0 + 1, ay0 + 1), fitted)
                            pasted = True
                    except Exception:
                        pasted = False

                m_name = str(member.get("name") or "干员")
                if not pasted:
                    draw.text(
                        ((ax0 + ax1) // 2, (ay0 + ay1) // 2),
                        (m_name[:1] or "?").upper(),
                        font=get_font(18),
                        fill=accent,
                        anchor="mm",
                    )

                tx = cx0 + 52
                tmax = chip_w - 60
                draw.text(
                    (tx, cy + 6),
                    wrap_text_px(draw, m_name, get_font(15), tmax)[0],
                    font=get_font(15),
                    fill=TEXT,
                )
                sub_parts: list[str] = []
                if member.get("physical_strength") is not None:
                    sub_parts.append(f"心情{_format_strength_pct(member['physical_strength'])}%")
                if member.get("favorability") is not None:
                    sub_parts.append(f"好感{member['favorability']}")
                sub_txt = "  ".join(sub_parts) or "值守中"
                draw.text(
                    (tx, cy + 27),
                    wrap_text_px(draw, sub_txt, get_font(12), tmax)[0],
                    font=get_font(12),
                    fill=CYAN if sub_parts else MUTED,
                )
        else:
            if not rm.get("staff_count"):
                is_showcase = "展示" in rm_name
                draw.text(
                    (42, y + 38),
                    "展示区：陈列履历 / 武器 / 奖章，不驻守干员" if is_showcase else "当前无驻守干员",
                    font=get_font(13),
                    fill=MUTED,
                )

        y += room_h + 12

    draw_footer(draw, width, height)
    return image_to_png_bytes(img)


def render_domain_card(nickname: str, domains: list[dict[str, Any]]) -> bytes:
    """Render regional domain development card (with settlements, funds, and sub-areas)."""
    has_rich = any(dm.get("areas") or dm.get("settlements") for dm in domains)
    if not has_rich:
        width = 860
        height = max(320, 210 + max(1, len(domains)) * 64)
        img, draw = create_canvas(width, height)
        y = draw_header(draw, width, f"地区建设情报 // {nickname}")
        if not domains:
            draw_panel(draw, (24, y, width - 24, y + 110), accent=CYAN)
            draw.text(
                (42, y + 40),
                "暂无地区建设数据（请确认游戏账号已在森空岛同步地区进度）",
                font=get_font(18),
                fill=MUTED,
            )
            draw_footer(draw, width, height)
            return image_to_png_bytes(img)

        for dm in domains[:8]:
            draw_panel(draw, (24, y, width - 24, y + 54), accent=YELLOW)
            draw.text((42, y + 15), f"{dm['name']}  (Lv.{dm['level']})", font=get_font(19), fill=YELLOW)
            draw.text((340, y + 16), f"调度等级 Lv.{dm['depot_level']}", font=get_font(17), fill=CYAN)
            draw.text(
                (570, y + 16),
                f"探索/节点: {dm['exploration']} / {dm['nodes_progress']}",
                font=get_font(16),
                fill=TEXT,
            )
            y += 64
        draw_footer(draw, width, height)
        return image_to_png_bytes(img)

    width = 960
    dm_heights: list[int] = []
    for dm in domains[:8]:
        areas = dm.get("areas") or []
        area_rows = (len(areas) + 1) // 2
        dm_heights.append(104 + (area_rows * 44 + 8 if area_rows else 0))

    height = 104 + sum(h + 14 for h in dm_heights) + 46
    img, draw = create_canvas(width, height)
    y = draw_header(draw, width, f"地区建设情报 // {nickname}")

    area_gap = 12
    area_w = (width - 84 - area_gap) // 2
    for dm, dm_h in zip(domains[:8], dm_heights, strict=True):
        ratio = float(dm.get("exploration_ratio", 0.0) or 0.0)
        accent = GREEN if ratio >= 0.999 else YELLOW
        draw_panel(draw, (24, y, width - 24, y + dm_h), accent=accent)

        draw.text(
            (42, y + 12),
            f"{dm['name']}   Lv.{dm['level']}",
            font=get_font(20),
            fill=YELLOW,
        )
        draw.text(
            (width - 42, y + 15),
            f"据点最高 Lv.{dm['depot_level']}   |   总探索 {dm['exploration']} ({dm['nodes_progress']})",
            font=get_font(15),
            fill=GREEN if ratio >= 0.999 else TEXT,
            anchor="rt",
        )

        draw_progress_bar(
            draw,
            (42, y + 44, 520, y + 56),
            ratio,
            bar_color=GREEN if ratio >= 0.999 else YELLOW,
        )
        funds = dm.get("funds")
        if isinstance(funds, dict) and funds.get("total"):
            f_txt = f"调度券余量: {_format_wan(int(funds['count']))} / {_format_wan(int(funds['total']))}"
            draw.text((width - 42, y + 41), f_txt, font=get_font(14), fill=MUTED, anchor="rt")

        settlements = dm.get("settlements") or []
        if settlements:
            s_str = "据点：" + "   ·   ".join(f"{s['name']} Lv.{s['level']}" for s in settlements[:4])
            draw.text(
                (42, y + 68),
                wrap_text_px(draw, s_str, get_font(14), width - 84)[0],
                font=get_font(14),
                fill=CYAN,
            )

        areas = dm.get("areas") or []
        if areas:
            ay_base = y + 98
            for idx, ar in enumerate(areas):
                col = idx % 2
                row = idx // 2
                ax0 = 42 + col * (area_w + area_gap)
                ay0 = ay_base + row * 44
                ar_ratio = float(ar.get("ratio", 0.0) or 0.0)
                ar_col = GREEN if ar_ratio >= 0.999 else CYAN
                draw_panel(draw, (ax0, ay0, ax0 + area_w, ay0 + 38), fill=PANEL_ALT, accent=ar_col)
                draw.text(
                    (ax0 + 14, ay0 + 9),
                    f"{ar['name']} ({ar['pct']})",
                    font=get_font(14),
                    fill=TEXT if ar_ratio < 0.999 else GREEN,
                )
                stat_str = f"箱{ar['chests']}  谜{ar['puzzles']}  盒{ar['blackboxes']}"
                draw.text(
                    (ax0 + area_w - 10, ay0 + 10),
                    stat_str,
                    font=get_font(12),
                    fill=MUTED,
                    anchor="rt",
                )

        y += dm_h + 14

    draw_footer(draw, width, height)
    return image_to_png_bytes(img)


_ELEM_BADGE_COLORS: dict[str, tuple[int, int, int]] = {
    "自然": GREEN,
    "电磁": YELLOW,
    "寒冷": CYAN,
    "灼热": ORANGE,
    "物理": MUTED,
}
_LADDER_ROMAN = ("I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X")


def _draw_monument_char_box(
    img: Image.Image,
    draw: ImageDraw.ImageDraw,
    box: tuple[int, int, int, int],
    ch: dict[str, Any],
    img_map: dict[str, bytes],
) -> None:
    x0, y0, x1, y1 = box
    rarity = int(ch.get("rarity", 5) or 5)
    r_col = RARITY_COLORS.get(rarity, CYAN)
    draw.rectangle(box, fill=PANEL_ALT, outline=r_col, width=2)

    av_url = str(ch.get("avatar_url") or "")
    av_bytes = img_map.get(av_url)
    if av_bytes:
        try:
            with Image.open(io.BytesIO(av_bytes)) as raw_im:
                fitted = ImageOps.fit(
                    raw_im.convert("RGBA"),
                    (x1 - x0 - 4, y1 - y0 - 4),
                    method=Image.Resampling.LANCZOS,
                    centering=(0.5, 0.2),
                )
                img.paste(fitted, (x0 + 2, y0 + 2), fitted)
        except Exception:
            pass

    elem = str(ch.get("element") or "")
    e_col = _ELEM_BADGE_COLORS.get(elem, CYAN)
    draw.rectangle((x0 + 3, y0 + 3, x0 + 16, y0 + 16), fill=(15, 18, 24), outline=e_col, width=1)
    draw.ellipse((x0 + 6, y0 + 6, x0 + 13, y0 + 13), fill=e_col)

    draw.rectangle((x0 + 2, y1 - 18, x1 - 2, y1 - 2), fill=(15, 18, 24))
    draw.text((x0 + 5, y1 - 17), f"Lv{ch.get('level', 1)}", font=get_font(12), fill=TEXT)
    pot = int(ch.get("potential", 0) or 0)
    if pot > 0:
        draw.text((x1 - 4, y1 - 16), f"潜{pot}", font=get_font(11), fill=YELLOW, anchor="rt")


def _draw_record_row(
    img: Image.Image,
    draw: ImageDraw.ImageDraw,
    y: int,
    width: int,
    *,
    title: str,
    status_lines: list[tuple[str, tuple[int, int, int]]],
    accent: tuple[int, int, int],
    chars: list[dict[str, Any]],
    img_map: dict[str, bytes],
) -> int:
    row_h = 88
    draw_panel(draw, (38, y, width - 38, y + row_h), fill=PANEL_ALT, accent=accent)

    draw.text(
        (56, y + 11),
        wrap_text_px(draw, title, get_font(18), width - 420)[0],
        font=get_font(18),
        fill=TEXT,
    )
    sy = y + 38
    for txt, col in status_lines[:2]:
        draw.text(
            (56, sy),
            wrap_text_px(draw, txt, get_font(14), width - 420)[0],
            font=get_font(14),
            fill=col,
        )
        sy += 21

    if chars:
        box_sz = 68
        gap = 10
        start_x = width - 54 - len(chars[:4]) * box_sz - max(0, len(chars[:4]) - 1) * gap
        cy0 = y + (row_h - box_sz) // 2
        for idx, ch in enumerate(chars[:4]):
            bx0 = start_x + idx * (box_sz + gap)
            _draw_monument_char_box(img, draw, (bx0, cy0, bx0 + box_sz, cy0 + box_sz), ch, img_map)
    else:
        draw.text((width - 56, y + 34), "暂无出战阵容", font=get_font(14), fill=MUTED, anchor="rt")

    return y + row_h + 10


def _measure_monument_series_height(sr: dict[str, Any]) -> int:
    h = 156 + 16  # hero banner
    if sr.get("series_type") == "stage_ladder":
        for ld in sr.get("ladders") or []:
            h += 34 + 46  # header + 8-pill bar
            recs = [st for st in (ld.get("stages") or []) if st.get("record")]
            if recs:
                h += len(recs) * 98 + 8
            else:
                h += 44
    else:
        pairs = sr.get("pairs") or []
        h += max(1, len(pairs)) * 98 + 8
    return h


def _draw_monument_series_block(
    img: Image.Image,
    draw: ImageDraw.ImageDraw,
    y: int,
    width: int,
    sr: dict[str, Any],
    img_map: dict[str, bytes],
) -> int:
    # 1. Hero Banner (156px)
    hero_h = 156
    is_act = bool(sr.get("is_active"))
    draw_panel(draw, (24, y, width - 24, y + hero_h), accent=RED if is_act else CYAN)

    # Left Poster (206 x 132)
    px0, py0, px1, py1 = 42, y + 12, 248, y + hero_h - 12
    draw.rectangle((px0, py0, px1, py1), fill=PANEL_ALT, outline=BORDER, width=1)
    pic_bytes = img_map.get(str(sr.get("pic_url") or ""))
    if pic_bytes:
        try:
            with Image.open(io.BytesIO(pic_bytes)) as raw_pic:
                fitted = ImageOps.fit(
                    raw_pic.convert("RGBA"),
                    (px1 - px0 - 2, py1 - py0 - 2),
                    method=Image.Resampling.LANCZOS,
                    centering=(0.5, 0.35),
                )
                img.paste(fitted, (px0 + 1, py0 + 1), fitted)
        except Exception:
            pic_bytes = None
    if not pic_bytes:
        draw.text(
            ((px0 + px1) // 2, (py0 + py1) // 2),
            str(sr.get("name") or "影拓丰碑"),
            font=get_font(18),
            fill=YELLOW,
            anchor="mm",
        )

    # Center Info
    mx = 268
    draw_panel(draw, (mx, y + 14, mx + 96, y + 36), fill=PANEL_ALT, outline=YELLOW)
    draw.text((mx + 48, y + 25), str(sr.get("name") or "")[:6], font=get_font(13), fill=YELLOW, anchor="mm")
    st_lbl = "进行中" if is_act else "历史系列"
    st_col = GREEN if is_act else MUTED
    draw_panel(draw, (mx + 106, y + 14, mx + 184, y + 36), fill=PANEL_ALT, outline=st_col)
    draw.text((mx + 145, y + 25), st_lbl, font=get_font(13), fill=st_col, anchor="mm")

    act_title = str(sr.get("activity_name") or sr.get("name") or "影拓丰碑")
    draw.text(
        (mx, y + 44),
        wrap_text_px(draw, act_title, get_font(23), width - mx - 230)[0],
        font=get_font(23),
        fill=TEXT,
    )
    if sr.get("date_range"):
        draw.text((mx, y + 76), f"活动时间：{sr['date_range']}", font=get_font(14), fill=MUTED)

    cleared_c = int(sr.get("cleared_count", 0) or 0)
    total_c = max(1, int(sr.get("total_count", 0) or 0))
    ratio = cleared_c / total_c
    draw_progress_bar(
        draw,
        (mx, y + 104, width - 230, y + 118),
        ratio,
        bar_color=GREEN if ratio >= 0.999 else YELLOW,
    )
    if sr.get("series_type") == "stage_ladder":
        prog_txt = f"全关卡进度：{cleared_c} / {total_c} 已通关"
    else:
        norm_c = int(sr.get("normal_cleared_count", 0) or 0)
        prog_txt = f"普通 {norm_c}/{total_c}   |   苦难 {cleared_c}/{total_c}"
    draw.text((mx, y + 125), prog_txt, font=get_font(14), fill=TEXT)

    # Right 蚀刻章 Box
    ax0, ay0, ax1, ay1 = width - 212, y + 12, width - 40, y + hero_h - 12
    ach = sr.get("achieve") or {}
    plated = bool(ach.get("plated"))
    obtained = bool(ach.get("obtained"))
    ach_col = YELLOW if plated else (GREEN if obtained else BORDER)
    draw_panel(draw, (ax0, ay0, ax1, ay1), fill=PANEL_ALT, outline=ach_col)
    draw.text((ax0 + 10, ay0 + 8), "蚀刻章", font=get_font(12), fill=MUTED)
    ach_state = "已镀层" if plated else ("已获取" if obtained else "未获取")
    draw.text((ax1 - 10, ay0 + 8), ach_state, font=get_font(12), fill=YELLOW if plated else (GREEN if obtained else MUTED), anchor="rt")

    medal_bytes = img_map.get(str(ach.get("icon_url") or ""))
    if medal_bytes:
        try:
            with Image.open(io.BytesIO(medal_bytes)) as raw_m:
                m_im = ImageOps.fit(
                    raw_m.convert("RGBA"),
                    (66, 66),
                    method=Image.Resampling.LANCZOS,
                )
                if not obtained and not plated:
                    r_ch, g_ch, b_ch, a_ch = m_im.split()
                    r_ch = r_ch.point(lambda v: int(v * 0.45))
                    g_ch = g_ch.point(lambda v: int(v * 0.45))
                    b_ch = b_ch.point(lambda v: int(v * 0.45))
                    m_im = Image.merge("RGBA", (r_ch, g_ch, b_ch, a_ch))
                img.paste(m_im, ((ax0 + ax1) // 2 - 33, ay0 + 28), m_im)
        except Exception:
            pass

    medal_name = str(ach.get("name") or "系列蚀刻章")
    draw.text(
        ((ax0 + ax1) // 2, ay1 - 16),
        wrap_text_px(draw, medal_name, get_font(12), ax1 - ax0 - 14)[0],
        font=get_font(12),
        fill=TEXT if obtained else MUTED,
        anchor="mm",
    )

    y += hero_h + 16

    # 2. Full Stage List (zero truncation)
    if sr.get("series_type") == "stage_ladder":
        for ld in sr.get("ladders") or []:
            stages = ld.get("stages") or []
            cleared_in_ld = sum(1 for st in stages if st.get("cleared"))
            draw.text((38, y + 4), f"// {ld['name']}", font=get_font(18), fill=YELLOW)
            any_unlocked = any(st.get("unlocked", True) for st in stages)
            if not any_unlocked and ld.get("open_str"):
                right_info = f"将于 {ld['open_str']} 解锁   ({cleared_in_ld}/{len(stages)})"
                right_col = ORANGE
            else:
                right_info = f"已通关 {cleared_in_ld} / {len(stages)}（关键层：III / V / VIII）"
                right_col = GREEN if cleared_in_ld == len(stages) and stages else CYAN
            draw.text((width - 38, y + 6), right_info, font=get_font(14), fill=right_col, anchor="rt")
            y += 34

            # 8 Roman stage pills across width
            n_pills = max(1, len(stages))
            gap = 8
            pill_w = (width - 76 - gap * (n_pills - 1)) // n_pills
            for idx, st in enumerate(stages):
                px_0 = 38 + idx * (pill_w + gap)
                diff = int(st.get("difficulty", idx + 1) or idx + 1)
                rom = _LADDER_ROMAN[diff - 1] if 1 <= diff <= len(_LADDER_ROMAN) else str(diff)
                is_clr = bool(st.get("cleared"))
                is_key = bool(st.get("is_key"))
                if is_clr and is_key:
                    p_fill, p_out, p_txt = (96, 34, 38), YELLOW, TEXT
                    lbl = f"{rom} *"
                elif is_clr:
                    p_fill, p_out, p_txt = (24, 62, 48), GREEN, TEXT
                    lbl = f"{rom} √"
                else:
                    p_fill, p_out, p_txt = PANEL, BORDER, MUTED
                    lbl = rom
                draw_panel(draw, (px_0, y, px_0 + pill_w, y + 36), fill=p_fill, outline=p_out)
                draw.text((px_0 + pill_w // 2, y + 18), lbl, font=get_font(15), fill=p_txt, anchor="mm")
            y += 46

            rec_stages = [st for st in stages if st.get("record")]
            if rec_stages:
                for st in rec_stages:
                    rec = st["record"]
                    lv_str = f"推荐Lv.{st['rec_level']}" if st.get("rec_level") else ""
                    dur = f"用时 {rec['pass_str']}" if rec.get("pass_str") else "已通关"
                    line1 = (f"√  {dur}" + (f"   |   {lv_str}" if lv_str else ""), YELLOW)
                    line2 = (f"记录时间：{rec['time_str']}" if rec.get("time_str") else "最佳通关阵容", MUTED)
                    y = _draw_record_row(
                        img,
                        draw,
                        y,
                        width,
                        title=str(st.get("name") or ""),
                        status_lines=[line1, line2],
                        accent=RED if st.get("is_key") else GREEN,
                        chars=rec.get("chars") or [],
                        img_map=img_map,
                    )
                y += 8
            else:
                draw_panel(draw, (38, y, width - 38, y + 36), fill=PANEL, outline=BORDER)
                msg = (
                    f"暂未到开启时间（预计 {ld['open_str']} 开放）"
                    if not any_unlocked and ld.get("open_str")
                    else "本组暂未挑战（通关关键层 III / V / VIII 后将记录阵容与用时）"
                )
                draw.text((54, y + 10), msg, font=get_font(13), fill=MUTED)
                y += 44
    else:
        for pr in sr.get("pairs") or []:
            n_ok = bool(pr.get("normal_cleared"))
            h_ok = bool(pr.get("hard_cleared"))
            n_rec = pr.get("normal_record") or {}
            h_rec = pr.get("hard_record") or {}
            n_txt = f"普通: √ {n_rec.get('pass_str', '')}".strip() if n_ok else "普通: 未通"
            h_txt = f"苦难: √ {h_rec.get('pass_str', '')}".strip() if h_ok else "苦难: 未通"
            best_rec = h_rec if (h_rec.get("chars") or h_ok) else n_rec
            time_note = best_rec.get("time_str") or ""
            lv_parts = []
            if pr.get("normal_lv"):
                lv_parts.append(f"普通Lv.{pr['normal_lv']}")
            if pr.get("hard_lv"):
                lv_parts.append(f"苦难Lv.{pr['hard_lv']}")
            sub_info = "   |   ".join(x for x in (" / ".join(lv_parts), f"记录 {time_note}" if time_note else "") if x)
            accent = GREEN if h_ok else (YELLOW if n_ok else MUTED)
            y = _draw_record_row(
                img,
                draw,
                y,
                width,
                title=str(pr.get("name") or ""),
                status_lines=[
                    (f"{n_txt}   |   {h_txt}", accent),
                    (sub_info or "暂无最快通关记录", MUTED),
                ],
                accent=accent,
                chars=best_rec.get("chars") or [],
                img_map=img_map,
            )
        y += 8
    return y


def render_monument_card(
    nickname: str,
    monuments: list[dict[str, Any]],
    *,
    series: dict[str, Any] | None = None,
    all_series: list[dict[str, Any]] | None = None,
    show_all: bool = False,
    images: dict[str, bytes] | None = None,
) -> bytes:
    """Render Shadow Monument (影拓丰碑) records card with full stage coverage and visuals."""
    if series is not None and all_series is not None:
        width = 980
        img_map = images or {}
        targets = all_series if show_all else [series]
        series_h = sum(_measure_monument_series_height(sr) for sr in targets)
        overview_rows = (len(all_series) + 2) // 3 if (not show_all and len(all_series) > 1) else 0
        overview_h = (36 + overview_rows * 48 + 12) if overview_rows else 0
        height = 104 + series_h + overview_h + 46

        img, draw = create_canvas(width, height)
        y = draw_header(draw, width, f"影拓丰碑 // {nickname}")

        for sr in targets:
            y = _draw_monument_series_block(img, draw, y, width, sr, img_map)

        if overview_rows:
            draw.text(
                (28, y + 4),
                "// 全系列进度总览（发送 /影拓丰碑 <系列名> 切换查看）",
                font=get_font(15),
                fill=CYAN,
            )
            y += 30
            col_gap = 10
            col_w = (width - 48 - col_gap * 2) // 3
            for idx, sr in enumerate(all_series):
                col = idx % 3
                row = idx // 3
                ox0 = 24 + col * (col_w + col_gap)
                oy0 = y + row * 48
                is_cur = sr.get("id") == series.get("id") and sr.get("name") == series.get("name")
                ach = sr.get("achieve") or {}
                tag = "[镀层]" if ach.get("plated") else ("[已获]" if ach.get("obtained") else "[未获]")
                out_col = YELLOW if is_cur else BORDER
                draw_panel(draw, (ox0, oy0, ox0 + col_w, oy0 + 40), fill=PANEL_ALT if is_cur else PANEL, outline=out_col)
                draw.text(
                    (ox0 + 12, oy0 + 11),
                    f"{sr.get('name', '')} {tag}",
                    font=get_font(14),
                    fill=YELLOW if is_cur else TEXT,
                )
                c_cnt = int(sr.get("cleared_count", 0) or 0)
                t_cnt = int(sr.get("total_count", 0) or 0)
                p_txt = f"{c_cnt}/{t_cnt}" if sr.get("series_type") == "stage_ladder" else f"苦难{c_cnt}/{t_cnt}"
                draw.text(
                    (ox0 + col_w - 10, oy0 + 12),
                    p_txt,
                    font=get_font(13),
                    fill=GREEN if (t_cnt and c_cnt == t_cnt) else MUTED,
                    anchor="rt",
                )

        draw_footer(
            draw,
            width,
            height,
            "数据来源: 森空岛 | 发送 /影拓丰碑 <系列名> 如 /影拓丰碑 深林呓语，或 /影拓丰碑 全部",
        )
        return image_to_png_bytes(img)

    # Legacy simple fallback
    width = 900
    rows = monuments
    is_rich = any(
        "normal_cleared" in mn or "hard_cleared" in mn or mn.get("event_name") for mn in rows
    )
    row_h = 72 if is_rich else 48
    row_step = row_h + 10
    height = max(320, 170 + max(1, len(rows)) * row_step + 44)
    img, draw = create_canvas(width, height)
    y = draw_header(draw, width, f"影拓丰碑通关记录 // {nickname}")

    if not rows:
        draw_panel(draw, (24, y, width - 24, y + 110), accent=ORANGE)
        draw.text((42, y + 40), "暂无影拓丰碑通关记录，快去挑战吧！", font=get_font(18), fill=MUTED)
        draw_footer(draw, width, height)
        return image_to_png_bytes(img)

    for mn in rows:
        hard_ok = bool(mn.get("hard_cleared"))
        norm_ok = bool(mn.get("normal_cleared"))
        cleared = bool(mn.get("cleared") or norm_ok or hard_ok)
        st_color = GREEN if (hard_ok or (cleared and not is_rich)) else (YELLOW if norm_ok else MUTED)
        draw_panel(draw, (24, y, width - 24, y + row_h), accent=st_color)

        title_prefix = f"[{mn['event_name']}] " if mn.get("event_name") else ""
        stage_suffix = "" if is_rich else f" · {mn.get('stage', '-')}"
        plated_tag = " [镀层]" if mn.get("plated") else ""
        draw.text(
            (42, y + 10),
            f"{title_prefix}{mn.get('name', '影拓丰碑')}{stage_suffix}{plated_tag}"[:42],
            font=get_font(18),
            fill=TEXT,
        )

        if "normal_cleared" in mn or "hard_cleared" in mn:
            n_txt = "普通:已通" if norm_ok else "普通:未通"
            h_txt = "苦难:已通" if hard_ok else "苦难:未通"
            draw.text((width - 42, y + 12), f"{n_txt}  |  {h_txt}", font=get_font(16), fill=st_color, anchor="rt")

            meta_parts: list[str] = []
            if mn.get("stage"):
                meta_parts.append(str(mn["stage"]))
            if mn.get("normal_ts") is not None:
                meta_parts.append(f"普通 {mn['normal_ts']}s")
            if mn.get("hard_ts") is not None:
                meta_parts.append(f"苦难 {mn['hard_ts']}s")
            if mn.get("score"):
                meta_parts.append(f"指标:{mn['score']}")
            if mn.get("team"):
                meta_parts.append(f"阵容: {' / '.join(mn['team'])}")
            draw.text(
                (42, y + 40),
                ("  |  ".join(meta_parts) or "暂无最快通关记录")[:64],
                font=get_font(15),
                fill=MUTED,
            )
        else:
            draw.text(
                (480, y + 12),
                f"评分: {mn.get('score', 0)}  ★{mn.get('stars', 0)}",
                font=get_font(17),
                fill=YELLOW,
            )
            draw.text(
                (width - 42, y + 12),
                "已通关" if cleared else "未通关",
                font=get_font(17),
                fill=st_color,
                anchor="rt",
            )
        y += row_step

    draw_footer(draw, width, height)
    return image_to_png_bytes(img)


def render_crisis_card(nickname: str, crisis: list[dict[str, Any]]) -> bytes:
    """Render Contingency Contract (危机合约) records card."""
    width = 880
    height = max(320, 210 + max(1, len(crisis)) * 78)
    img, draw = create_canvas(width, height)
    y = draw_header(draw, width, f"危机合约挑战记录 // {nickname}")

    if not crisis:
        draw_panel(draw, (24, y, width - 24, y + 110), accent=RED)
        draw.text((42, y + 40), "暂无危机合约记录（可能当前尚未开启合约赛季或未挑战）", font=get_font(18), fill=MUTED)
        draw_footer(draw, width, height)
        return image_to_png_bytes(img)

    for cc in crisis[:6]:
        draw_panel(draw, (24, y, width - 24, y + 66), accent=RED)
        stage_suffix = f" · {cc['stage_name']}" if cc.get("stage_name") else ""
        draw.text(
            (42, y + 10),
            f"{cc['season_name']}{stage_suffix}   [{cc['rank']}]",
            font=get_font(20),
            fill=YELLOW,
        )
        attempts_part = f"   |   挑战: {cc['attempts']}次" if cc.get("attempts") else ""
        draw.text(
            (42, y + 38),
            f"最高分: {cc['max_score']}   |   指标数: {cc['tags_count']}   |   任务: {cc['tasks_done']}/{cc['tasks_total']}{attempts_part}",
            font=get_font(16),
            fill=TEXT,
        )
        y += 76

    draw_footer(draw, width, height)
    return image_to_png_bytes(img)


def render_calendar_card(events: list[dict[str, Any]]) -> bytes:
    """Render Endfield active/upcoming event calendar card."""
    width = 880
    height = max(340, 200 + max(1, len(events)) * 86)
    img, draw = create_canvas(width, height)
    y = draw_header(draw, width, "终末地活动日历 // EVENT CALENDAR")

    if not events:
        draw_panel(draw, (24, y, width - 24, y + 100), accent=CYAN)
        draw.text((42, y + 36), "暂无活动日程数据", font=get_font(18), fill=MUTED)
        draw_footer(draw, width, height)
        return image_to_png_bytes(img)

    for ev in events[:8]:
        status = str(ev.get("status", "进行中"))
        col = GREEN if status == "进行中" else (YELLOW if status == "即将开启" else MUTED)
        draw_panel(draw, (24, y, width - 24, y + 74), accent=col)
        draw.text((42, y + 10), f"[{ev.get('category', '活动')}] {ev['name']}", font=get_font(19), fill=TEXT)
        draw.text((width - 210, y + 10), f"{status} · {ev.get('days_left', '')}", font=get_font(17), fill=col)
        draw.text((42, y + 38), f"{ev.get('start_date', '')} ~ {ev.get('end_date', '')}  {ev.get('note', '')[:30]}", font=get_font(14), fill=MUTED)
        draw_progress_bar(draw, (42, y + 60, width - 42, y + 68), float(ev.get("progress", 0.5)), bar_color=col)
        y += 84

    draw_footer(draw, width, height)
    return image_to_png_bytes(img)


def render_announcement_card(items: list[dict[str, Any]], detail: dict[str, Any] | None = None) -> bytes:
    """Render official Endfield announcements list or single detail card."""
    width = 880
    if detail is not None:
        lines = wrap_text(str(detail.get("content") or detail.get("summary") or ""), max_chars=40)[:18]
        height = max(380, 220 + len(lines) * 26)
        img, draw = create_canvas(width, height)
        y = draw_header(draw, width, f"官方公告详情 // {detail.get('category', '公告')}")
        draw_panel(draw, (24, y, width - 24, height - 54), accent=YELLOW)
        draw.text((42, y + 14), str(detail.get("title", ""))[:36], font=get_font(20), fill=YELLOW)
        draw.text((42, y + 44), f"发布时间: {detail.get('published_at', '近期')}", font=get_font(14), fill=MUTED)
        ty = y + 74
        for line in lines:
            draw.text((42, ty), line, font=get_font(16), fill=TEXT)
            ty += 26
        draw_footer(draw, width, height)
        return image_to_png_bytes(img)

    shown = items[:8]
    height = max(340, 200 + max(1, len(shown)) * 62)
    img, draw = create_canvas(width, height)
    y = draw_header(draw, width, "终末地官方公告列表 // BULLETINS")
    if not shown:
        draw_panel(draw, (24, y, width - 24, y + 100), accent=CYAN)
        draw.text((42, y + 38), "暂无官方公告", font=get_font(18), fill=MUTED)
        draw_footer(draw, width, height)
        return image_to_png_bytes(img)

    for it in shown:
        draw_panel(draw, (24, y, width - 24, y + 52), accent=CYAN)
        draw.text((42, y + 10), f"#{it['index']} [{it['category']}] {it['title'][:32]}", font=get_font(17), fill=TEXT)
        draw.text((width - 170, y + 12), str(it.get("published_at", "")), font=get_font(14), fill=MUTED)
        y += 60

    draw_footer(draw, width, height, "发送 /公告查询 <序号> 可查看指定公告完整内容")
    return image_to_png_bytes(img)


def render_global_gacha_card(stats: dict[str, Any]) -> bytes:
    """Render anonymized global bot-wide headhunting analytics card."""
    width = 860
    top_six: list[dict[str, Any]] = stats.get("top_six") or []
    height = max(400, 290 + max(1, len(top_six)) * 34)
    img, draw = create_canvas(width, height)
    y = draw_header(draw, width, "源源庄全服寻访分析 // GLOBAL STATS")

    metrics = [
        ("统计玩家数", f"{stats.get('users', 0)} 人", CYAN),
        ("全服总抽数", f"{stats.get('total', 0)} 抽", TEXT),
        ("全服六星数", f"{stats.get('six_count', 0)} 金", ORANGE),
        ("六星出率", f"{stats.get('six_rate', 0.0):.2f}%", YELLOW),
        ("平均出金", f"{stats.get('avg_six', 0.0):.1f} 抽" if stats.get("six_count") else "-", GREEN),
    ]
    cw = (width - 48 - 4 * 12) // 5
    for idx, (lbl, val, col) in enumerate(metrics):
        x0 = 24 + idx * (cw + 12)
        draw_panel(draw, (x0, y, x0 + cw, y + 84), accent=col)
        draw.text((x0 + 12, y + 12), lbl, font=get_font(14), fill=MUTED)
        draw.text((x0 + 12, y + 40), val[:11], font=get_font(21), fill=col)
    y += 102

    box_h = 56 + max(1, len(top_six)) * 34
    draw_panel(draw, (24, y, width - 24, y + box_h), accent=ORANGE)
    draw.text((42, y + 12), "全服热门六星出货统计", font=get_font(18), fill=ORANGE)
    ty = y + 44
    if not top_six:
        draw.text((42, ty), "暂无全服抽卡数据，欢迎大家使用 /抽卡同步 贡献样本！", font=get_font(16), fill=MUTED)
    else:
        max_cnt = max(int(t["count"]) for t in top_six)
        for row in top_six:
            cnt = int(row["count"])
            draw.text((42, ty), str(row["char_name"])[:14], font=get_font(17), fill=TEXT)
            draw_progress_bar(draw, (280, ty + 4, 720, ty + 22), cnt / max(max_cnt, 1), bar_color=ORANGE)
            draw.text((738, ty), f"{cnt} 次", font=get_font(17), fill=YELLOW)
            ty += 34

    draw_footer(draw, width, height, "数据来源于所有已使用 /抽卡同步 的匿名汇总记录")
    return image_to_png_bytes(img)


def render_gacha_sim_card(nickname: str, results: list[dict[str, Any]], state: dict[str, int]) -> bytes:
    """Render simulated headhunting 1-pull / 10-pull result card."""
    width = 860
    height = max(420, 280 + max(1, len(results)) * 34)
    img, draw = create_canvas(width, height)
    y = draw_header(draw, width, f"模拟特许寻访结果 // {nickname}")

    draw_panel(draw, (24, y, width - 24, y + 66), accent=YELLOW)
    up_status = "已出当期UP" if state.get("got_up") else f"120大保底计数 {state.get('up_counter', 0)}/120"
    draw.text(
        (42, y + 20),
        f"当前80小保底: {state.get('pity_6', 0)}/80   |   {up_status}   |   累计模拟 {state.get('total_pulls', 0)} 抽",
        font=get_font(17),
        fill=YELLOW,
    )
    y += 82

    box_h = 54 + max(1, len(results)) * 34
    draw_panel(draw, (24, y, width - 24, y + box_h), accent=CYAN)
    draw.text((42, y + 12), f"本次寻访 ({len(results)} 抽)", font=get_font(18), fill=CYAN)
    ry = y + 44
    for idx, res in enumerate(results, start=1):
        rarity = int(res.get("rarity", 4))
        col = RARITY_COLORS.get(rarity, TEXT)
        tag = " [UP!]" if res.get("is_up") else (f" ({res['cost']}抽出)" if rarity == 6 else "")
        draw.text((44, ry), f"#{idx:02d}  {'★' * rarity}  {res['name']}{tag}", font=get_font(18), fill=col)
        ry += 34

    draw_footer(draw, width, height, "概率规则: 0.8%基础 · 66抽起递增 · 80抽硬保底 · 120抽必出当期UP")
    return image_to_png_bytes(img)


def render_group_admin_card(
    group_openid: str,
    settings: dict[str, Any],
    all_categories: list[str],
) -> bytes:
    """Render per-group module toggle & admin status card."""
    width = 860
    disabled = set(settings.get("disabled_categories") or [])
    admins = settings.get("admin_openids") or []
    height = max(380, 260 + len(all_categories) * 40)
    img, draw = create_canvas(width, height)
    y = draw_header(draw, width, f"本群终端管理面板 // {group_openid[:12]}")

    draw_panel(draw, (24, y, width - 24, y + 72), accent=CYAN)
    sub_str = "已开启" if settings.get("subscribe_news") else "未开启"
    draw.text(
        (42, y + 14),
        f"公告订阅: {sub_str}   |   本群管理员数: {len(admins)}",
        font=get_font(18),
        fill=CYAN,
    )
    draw.text(
        (42, y + 42),
        "切换命令: /群管理 功能 <分类> <开|关>   |   /群管理 公告订阅 <开|关>",
        font=get_font(15),
        fill=MUTED,
    )
    y += 88

    box_h = 54 + len(all_categories) * 38
    draw_panel(draw, (24, y, width - 24, y + box_h), accent=YELLOW)
    draw.text((42, y + 12), "功能模块开关状态", font=get_font(18), fill=YELLOW)
    cy = y + 44
    for cat in all_categories:
        enabled = cat not in disabled
        col = GREEN if enabled else RED
        draw.text((44, cy), f"◆ {cat}", font=get_font(18), fill=TEXT)
        draw.text((340, cy), "已启用" if enabled else "已关闭", font=get_font(18), fill=col)
        cy += 38

    draw_footer(draw, width, height, "提示: 管理员可通过 /群管理 添加管理 <openid> 授权他人")
    return image_to_png_bytes(img)

