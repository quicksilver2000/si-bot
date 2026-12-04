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


def render_gacha_card(nickname: str, stats: dict[str, Any]) -> bytes:
    """Render gacha pull summary card."""
    width = 860
    six_stars: list[dict[str, Any]] = stats.get("six_stars", [])
    shown_six = six_stars[-10:][::-1]
    height = max(460, 320 + len(shown_six) * 34)
    img, draw = create_canvas(width, height)
    y = draw_header(draw, width, f"寻访记录分析 // {nickname}")

    total = int(stats.get("total", 0))
    six_count = int(stats.get("six_count", 0))
    avg_six = float(stats.get("avg_six", 0.0))
    pity = int(stats.get("current_pity", 0))
    rank_label = str(stats.get("luck_label", "平稳"))

    metrics = [
        ("总寻访数", f"{total} 抽", TEXT),
        ("六星总数", f"{six_count} 金", ORANGE),
        ("平均出金", f"{avg_six:.1f} 抽" if six_count else "-", YELLOW),
        ("当前垫抽", f"{pity} 抽", CYAN),
        ("综合评价", rank_label, GREEN if avg_six and avg_six <= 52 else YELLOW),
    ]
    card_w = (width - 48 - 4 * 12) // 5
    for idx, (label, val, color) in enumerate(metrics):
        x0 = 24 + idx * (card_w + 12)
        draw_panel(draw, (x0, y, x0 + card_w, y + 86), accent=color)
        draw.text((x0 + 14, y + 12), label, font=get_font(14), fill=MUTED)
        draw.text((x0 + 14, y + 40), val[:10], font=get_font(22), fill=color)
    y += 104

    box_h = max(140, 56 + len(shown_six) * 34)
    draw_panel(draw, (24, y, width - 24, y + box_h), accent=ORANGE)
    draw.text((42, y + 14), "近期六星出货记录", font=get_font(19), fill=ORANGE)
    ry = y + 48
    if not shown_six:
        draw.text((42, ry + 8), "暂无六星记录，继续加油！", font=get_font(18), fill=MUTED)
    else:
        for item in shown_six:
            cost = int(item.get("cost", 0))
            bar_color = GREEN if cost <= 40 else (YELLOW if cost <= 65 else RED)
            name = str(item.get("char_name", "未知"))
            pool = str(item.get("pool_label", ""))
            draw.text((44, ry), f"{name[:12]}", font=get_font(17), fill=TEXT)
            draw.text((250, ry + 2), pool[:12], font=get_font(15), fill=MUTED)
            draw_progress_bar(draw, (420, ry + 4, 710, ry + 22), min(cost / 80.0, 1.0), bar_color=bar_color)
            draw.text((728, ry), f"{cost} 抽", font=get_font(17), fill=bar_color)
            ry += 34

    draw_footer(draw, width, height)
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


def render_production_card(target_item: str, target_rate: float, plan: dict[str, Any]) -> bytes:
    """Render Endfield AIC factory production chain plan."""
    width = 900
    machines: list[dict[str, Any]] = plan.get("machines", [])
    raw_inputs: list[dict[str, Any]] = plan.get("raw_inputs", [])
    tree_lines: list[str] = plan.get("tree_lines", [])[:16]

    list_rows = max(len(machines), len(raw_inputs), 1)
    height = 240 + list_rows * 30 + max(len(tree_lines), 1) * 26 + 80
    img, draw = create_canvas(width, height)
    y = draw_header(draw, width, f"AIC 产线配平方案 // {target_item} ({target_rate:g}/min)")

    total_power = plan.get("total_power", 0)
    top_h = 46 + list_rows * 30
    half_w = (width - 64) // 2

    draw_panel(draw, (24, y, 24 + half_w, y + top_h), accent=YELLOW)
    draw.text((40, y + 10), f"所需设备 (总功耗 {total_power} kW)", font=get_font(18), fill=YELLOW)
    my = y + 40
    for m in machines:
        draw.text(
            (40, my),
            f"• {m['machine']} x{m['count']} ({m['exact']:.2f}台) [{m['item']}]",
            font=get_font(15),
            fill=TEXT,
        )
        my += 28

    rx0 = 40 + half_w
    draw_panel(draw, (rx0, y, width - 24, y + top_h), accent=CYAN)
    draw.text((rx0 + 16, y + 10), "原始矿产 / 基础输入 (/min)", font=get_font(18), fill=CYAN)
    iy = y + 40
    for raw in raw_inputs:
        draw.text((rx0 + 16, iy), f"• {raw['item']}: {raw['rate']:.2f} /min", font=get_font(16), fill=TEXT)
        iy += 28

    y += top_h + 16
    tree_h = 48 + max(len(tree_lines), 1) * 26
    draw_panel(draw, (24, y, width - 24, y + tree_h), accent=GREEN)
    draw.text((40, y + 10), "生产链路树", font=get_font(18), fill=GREEN)
    ty = y + 40
    for line in tree_lines:
        draw.text((40, ty), line[:64], font=get_font(15), fill=TEXT)
        ty += 26

    draw_footer(draw, width, height, "数据来源: data/recipes.json（可在 NAS 挂载目录自定义扩展）")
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
            draw.text((42, zy), f"• {z['zone_name']}", font=get_font(17), fill=YELLOW)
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
            draw.text((42, py), f"• {p}", font=get_font(17), fill=TEXT)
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


def render_spaceship_card(
    nickname: str,
    spaceship: dict[str, Any],
    *,
    avatars: dict[str, bytes] | None = None,
) -> bytes:
    """Render Dijiang spaceship rooms and stationed staff card cleanly without overflow."""
    width = 920
    rooms: list[dict[str, Any]] = (spaceship.get("rooms") or [])[:12]
    room_heights = [104 if (rm.get("staff") or []) else 60 for rm in rooms]
    body_h = sum(h + 12 for h in room_heights) if rooms else 120
    height = 104 + 84 + body_h + 54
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
    chip_w = (width - 84 - chip_gap * 4) // 5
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
            cy = y + 46
            for idx, member in enumerate(staff[:5]):
                cx0 = 42 + idx * (chip_w + chip_gap)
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

                tx = cx0 + 50
                tmax = chip_w - 56
                draw.text(
                    (tx, cy + 6),
                    wrap_text_px(draw, m_name, get_font(14), tmax)[0],
                    font=get_font(14),
                    fill=TEXT,
                )
                sub_parts: list[str] = []
                if member.get("physical_strength") is not None:
                    sub_parts.append(f"体{member['physical_strength']}")
                if member.get("favorability") is not None:
                    sub_parts.append(f"好{member['favorability']}")
                sub_txt = " ".join(sub_parts) or "值守中"
                draw.text(
                    (tx, cy + 26),
                    wrap_text_px(draw, sub_txt, get_font(12), tmax)[0],
                    font=get_font(12),
                    fill=CYAN if sub_parts else MUTED,
                )
        else:
            if not rm.get("staff_count"):
                is_showcase = "展示" in rm_name
                draw.text(
                    (42, y + 36),
                    "展示区：陈列履历 / 武器 / 奖章，不驻守干员" if is_showcase else "当前无驻守干员",
                    font=get_font(13),
                    fill=MUTED,
                )

        y += room_h + 12

    draw_footer(draw, width, height)
    return image_to_png_bytes(img)


def render_domain_card(nickname: str, domains: list[dict[str, Any]]) -> bytes:
    """Render regional domain development card."""
    width = 860
    height = max(320, 210 + max(1, len(domains)) * 64)
    img, draw = create_canvas(width, height)
    y = draw_header(draw, width, f"地区建设情报 // {nickname}")

    if not domains:
        draw_panel(draw, (24, y, width - 24, y + 110), accent=CYAN)
        draw.text((42, y + 40), "暂无地区建设数据（请确认游戏账号已在森空岛同步地区进度）", font=get_font(18), fill=MUTED)
        draw_footer(draw, width, height)
        return image_to_png_bytes(img)

    for dm in domains[:8]:
        draw_panel(draw, (24, y, width - 24, y + 54), accent=YELLOW)
        draw.text((42, y + 15), f"{dm['name']}  (Lv.{dm['level']})", font=get_font(19), fill=YELLOW)
        draw.text((340, y + 16), f"调度等级 Lv.{dm['depot_level']}", font=get_font(17), fill=CYAN)
        draw.text((570, y + 16), f"探索/节点: {dm['exploration']} / {dm['nodes_progress']}", font=get_font(16), fill=TEXT)
        y += 64

    draw_footer(draw, width, height)
    return image_to_png_bytes(img)


def render_monument_card(nickname: str, monuments: list[dict[str, Any]]) -> bytes:
    """Render Shadow Monument (影拓丰碑) records card."""
    width = 900
    rows = monuments[:12]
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
        draw.text((44, cy), f"• {cat}", font=get_font(18), fill=TEXT)
        draw.text((340, cy), "已启用" if enabled else "已关闭", font=get_font(18), fill=col)
        cy += 38

    draw_footer(draw, width, height, "提示: 管理员可通过 /群管理 添加管理 <openid> 授权他人")
    return image_to_png_bytes(img)

