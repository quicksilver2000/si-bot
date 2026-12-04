"""Card renderers returning PNG bytes for all bot features."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import qrcode
from PIL import Image

from .theme import (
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
)

if TYPE_CHECKING:
    from si_bot.framework.router import CommandMeta


def render_help_card(sections: dict[str, list[CommandMeta]]) -> bytes:
    """Render all bot commands grouped by module category."""
    width = 920
    total_rows = sum(len(cmds) for cmds in sections.values()) + len(sections) * 2
    height = max(560, 160 + total_rows * 34)
    img, draw = create_canvas(width, height)
    y = draw_header(draw, width, "终末地协议终端 // 指令总览")

    font_cat = get_font(20)
    font_cmd = get_font(18)
    font_desc = get_font(16)

    for category, cmds in sections.items():
        box_h = 42 + len(cmds) * 34 + 10
        draw_panel(draw, (24, y, width - 24, y + box_h), accent=YELLOW)
        draw.text((40, y + 10), f"[ {category} ]", font=font_cat, fill=YELLOW)
        cy = y + 44
        for meta in cmds:
            draw.text((44, cy), meta.usage, font=font_cmd, fill=CYAN)
            draw.text((350, cy + 2), meta.summary, font=font_desc, fill=TEXT)
            cy += 34
        y += box_h + 14

    draw_footer(draw, width, height, "提示: 群聊请 @机器人 后发送指令 | 例: @SI-Bot /帮助")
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


def render_profile_card(nickname: str, level: str, chars: list[dict[str, Any]]) -> bytes:
    """Render Endfield operator showcase card."""
    width = 880
    shown = chars[:12]
    rows = max(1, (len(shown) + 2) // 3)
    height = 200 + rows * 116
    img, draw = create_canvas(width, height)
    y = draw_header(draw, width, f"干员档案面板 // {nickname} (Lv.{level})")

    if not shown:
        draw_panel(draw, (24, y, width - 24, y + 110), accent=CYAN)
        draw.text((44, y + 40), "暂无可展示的干员数据（可能角色尚未同步至森空岛）", font=get_font(20), fill=MUTED)
        draw_footer(draw, width, height)
        return image_to_png_bytes(img)

    col_w = (width - 80) // 3
    for idx, ch in enumerate(shown):
        col = idx % 3
        row = idx // 3
        x0 = 24 + col * (col_w + 16)
        y0 = y + row * 114
        rarity = int(ch.get("rarity", 5) or 5)
        r_color = RARITY_COLORS.get(rarity, CYAN)
        draw_panel(draw, (x0, y0, x0 + col_w, y0 + 100), accent=r_color)
        name = str(ch.get("name", "未知干员"))
        lv = ch.get("level", "?")
        potential = ch.get("potential", 0)
        weapon = str(ch.get("weapon", "-"))
        draw.text((x0 + 16, y0 + 10), f"{name}", font=get_font(21), fill=TEXT)
        draw.text((x0 + 16, y0 + 40), f"★{rarity}  Lv.{lv}  潜能 {potential}", font=get_font(16), fill=r_color)
        draw.text((x0 + 16, y0 + 66), f"武器: {weapon[:14]}", font=get_font(15), fill=MUTED)

    draw_footer(draw, width, height, f"共展示 {len(shown)} 名干员")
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
