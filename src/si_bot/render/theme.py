"""Endfield industrial theme palette, cross-platform CJK font loader, and drawing primitives."""

from __future__ import annotations

import io
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

# Endfield Protocol Terminal color palette
BG = (17, 19, 24)  # #111318
PANEL = (26, 29, 36)  # #1A1D24
PANEL_ALT = (33, 37, 46)  # #21252E
BORDER = (44, 49, 60)  # #2C313C
YELLOW = (244, 208, 63)  # #F4D03F (Endfield industrial yellow)
CYAN = (56, 189, 248)  # #38BDF8
TEXT = (241, 245, 249)  # #F1F5F9
MUTED = (148, 163, 184)  # #94A3B8
GREEN = (34, 197, 94)  # #22C55E
RED = (239, 68, 68)  # #EF4444
ORANGE = (249, 115, 22)  # #F97316
PURPLE = (168, 85, 247)  # #A855F7

RARITY_COLORS: dict[int, tuple[int, int, int]] = {
    6: (249, 115, 22),
    5: (244, 208, 63),
    4: (168, 85, 247),
    3: (56, 189, 248),
}

_FONT_CANDIDATES = (
    # Linux / Docker ARM64 (fonts-wqy-zenhei / Noto)
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    # Windows
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/msyhbd.ttc",
    "C:/Windows/Fonts/simhei.ttf",
    "C:/Windows/Fonts/Deng.ttf",
    # macOS
    "/System/Library/Fonts/PingFang.ttc",
)


@lru_cache(maxsize=16)
def get_font(size: int = 20) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Load a CJK-capable font with fallback to Pillow's default font."""
    for path in _FONT_CANDIDATES:
        if Path(path).is_file():
            try:
                return ImageFont.truetype(path, size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def create_canvas(width: int, height: int) -> tuple[Image.Image, ImageDraw.ImageDraw]:
    """Create a dark industrial canvas with subtle grid accents."""
    img = Image.new("RGB", (width, height), BG)
    draw = ImageDraw.Draw(img)
    # Subtle vertical & horizontal protocol grid lines
    for x in range(0, width, 60):
        draw.line([(x, 0), (x, height)], fill=(22, 25, 31), width=1)
    for y in range(0, height, 60):
        draw.line([(0, y), (width, y)], fill=(22, 25, 31), width=1)
    return img, draw


def draw_header(
    draw: ImageDraw.ImageDraw,
    width: int,
    title: str,
    subtitle: str = "YUANYUANZHUANG // SI-BOT",
) -> int:
    """Draw industrial header bar and return next y coordinate."""
    draw.rectangle([(0, 0), (width, 86)], fill=PANEL)
    draw.rectangle([(0, 0), (10, 86)], fill=YELLOW)
    draw.line([(0, 86), (width, 86)], fill=YELLOW, width=2)

    draw.text((28, 14), subtitle, font=get_font(15), fill=YELLOW)
    draw.text((28, 38), title, font=get_font(28), fill=TEXT)

    # Decorative industrial stripes on top-right
    for idx in range(5):
        x0 = width - 40 - idx * 18
        draw.polygon(
            [(x0, 16), (x0 + 10, 16), (x0 - 4, 34), (x0 - 14, 34)],
            fill=YELLOW if idx % 2 == 0 else BORDER,
        )
    return 104


def draw_footer(draw: ImageDraw.ImageDraw, width: int, height: int, note: str = "") -> None:
    """Draw bottom status strip."""
    y = height - 38
    draw.line([(24, y), (width - 24, y)], fill=BORDER, width=1)
    footer_text = note or "YUANYUANZHUANG // SI-BOT ONLINE"
    draw.text((24, y + 10), footer_text, font=get_font(14), fill=MUTED)


def draw_panel(
    draw: ImageDraw.ImageDraw,
    box: tuple[int, int, int, int],
    *,
    fill: tuple[int, int, int] = PANEL,
    outline: tuple[int, int, int] = BORDER,
    accent: tuple[int, int, int] | None = None,
) -> None:
    """Draw a sharp-cornered industrial panel with optional left accent bar."""
    draw.rectangle(box, fill=fill, outline=outline, width=1)
    if accent is not None:
        x0, y0, _, y1 = box
        draw.rectangle([(x0, y0), (x0 + 5, y1)], fill=accent)


def draw_progress_bar(
    draw: ImageDraw.ImageDraw,
    box: tuple[int, int, int, int],
    ratio: float,
    *,
    bar_color: tuple[int, int, int] = YELLOW,
    bg_color: tuple[int, int, int] = (40, 45, 56),
) -> None:
    """Draw horizontal progress bar clamped to [0, 1]."""
    clamped = max(0.0, min(1.0, ratio))
    x0, y0, x1, y1 = box
    draw.rectangle(box, fill=bg_color, outline=BORDER, width=1)
    fill_x = x0 + int((x1 - x0) * clamped)
    if fill_x > x0:
        draw.rectangle([(x0, y0), (fill_x, y1)], fill=bar_color)


def wrap_text(text: str, max_chars: int = 38) -> list[str]:
    """Simple character-count line wrapper that handles mixed CJK/ASCII cleanly."""
    lines: list[str] = []
    for paragraph in text.splitlines() or [""]:
        current = ""
        weight = 0.0
        for ch in paragraph:
            ch_w = 1.0 if ord(ch) > 127 else 0.55
            if weight + ch_w > max_chars and current:
                lines.append(current)
                current = ch
                weight = ch_w
            else:
                current += ch
                weight += ch_w
        lines.append(current)
    return lines


def wrap_text_px(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    max_width: int,
) -> list[str]:
    """Wrap text by measured pixel width so lines never overflow or overlap."""
    lines: list[str] = []
    for paragraph in text.splitlines() or [""]:
        current = ""
        for ch in paragraph:
            candidate = current + ch
            if current and draw.textlength(candidate, font=font) > max_width:
                lines.append(current)
                current = ch
            else:
                current = candidate
        lines.append(current)
    return lines


def image_to_png_bytes(img: Image.Image) -> bytes:
    """Serialize PIL Image to PNG bytes."""
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()
