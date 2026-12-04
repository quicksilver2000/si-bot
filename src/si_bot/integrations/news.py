"""Endfield official announcements and event calendar client."""

from __future__ import annotations

import asyncio
import html as html_lib
import io
import json
import logging
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

import aiohttp
from PIL import Image, ImageDraw

from si_bot.config import resolve_tz
from si_bot.integrations.gamedata import EndfieldDataStore
from si_bot.render.theme import get_font

logger = logging.getLogger(__name__)

_HTML_TAG_RE = re.compile(r"<[^>]+>")
_IMG_TAG_RE = re.compile(r"<img\b[^>]*>", re.IGNORECASE)
_ATTR_SRC_RE = re.compile(r"""\bsrc\s*=\s*(?:"([^"]*)"|'([^']*)')""", re.IGNORECASE)
_ATTR_ALT_RE = re.compile(r"""\balt\s*=\s*(?:"([^"]*)"|'([^']*)')""", re.IGNORECASE)
_MAX_CALENDAR_BYTES = 4_200_000
_BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def _strip_html(text: str) -> str:
    return _HTML_TAG_RE.sub("", text).replace("&nbsp;", " ").strip()


def parse_official_calendar_urls(
    html: str, base_url: str = "https://endfield.hypergryph.com/"
) -> dict[str, str]:
    """Extract `title`, `timeline`, and `content` image URLs from Endfield official HTML."""
    alt_map = {
        "calendar.title": "title",
        "calendar.timeline": "timeline",
        "calendar.content": "content",
    }
    found: dict[str, str] = {}
    for tag in _IMG_TAG_RE.findall(html):
        alt_match = _ATTR_ALT_RE.search(tag)
        if not alt_match:
            continue
        alt_val = html_lib.unescape((alt_match.group(1) or alt_match.group(2) or "").strip())
        key = alt_map.get(alt_val)
        if not key or key in found:
            continue
        src_match = _ATTR_SRC_RE.search(tag)
        if not src_match:
            continue
        src_val = html_lib.unescape((src_match.group(1) or src_match.group(2) or "").strip())
        if src_val:
            found[key] = urljoin(base_url, src_val)
    return found


def compose_official_calendar_image(
    content_bytes: bytes,
    *,
    title_bytes: bytes | None = None,
    timeline_bytes: bytes | None = None,
    source_label: str = "数据来源：终末地官方网站 (endfield.hypergryph.com)",
) -> bytes:
    """Stitch Endfield official calendar title, timeline, and content into one JPEG."""
    with Image.open(io.BytesIO(content_bytes)) as content_raw:
        content = content_raw.convert("RGB")

    w = content.width
    sections: list[Image.Image] = []

    if title_bytes:
        with Image.open(io.BytesIO(title_bytes)) as title_raw:
            title = title_raw.convert("RGB")
        if title.width != w:
            new_h = max(1, round(title.height * w / title.width))
            title = title.resize((w, new_h), Image.Resampling.LANCZOS)
        sections.append(title)

    if timeline_bytes:
        with Image.open(io.BytesIO(timeline_bytes)) as tl_raw:
            timeline = tl_raw.convert("RGB")
        # Official CSS shifts timeline left by -(timeline.width - content.width) to align dates
        if timeline.width > w:
            timeline = timeline.crop((timeline.width - w, 0, timeline.width, timeline.height))
        elif timeline.width < w:
            new_h = max(1, round(timeline.height * w / timeline.width))
            timeline = timeline.resize((w, new_h), Image.Resampling.LANCZOS)
        sections.append(timeline)

    sections.append(content)

    footer_h = 44
    total_h = sum(img.height for img in sections) + footer_h
    canvas = Image.new("RGB", (w, total_h), (255, 255, 255))

    y_offset = 0
    for img in sections:
        canvas.paste(img, (0, y_offset))
        y_offset += img.height

    draw = ImageDraw.Draw(canvas)
    footer_top = total_h - footer_h
    draw.rectangle((0, footer_top, w, total_h), fill=(22, 25, 31))
    font = get_font(20)
    mid_y = footer_top + footer_h // 2
    draw.text((24, mid_y), source_label, font=font, fill=(184, 192, 204), anchor="lm")
    draw.text(
        (w - 24, mid_y),
        "源源庄 // 官方版本日历",
        font=font,
        fill=(247, 209, 23),
        anchor="rm",
    )

    if canvas.width > 1920:
        scaled_h = max(1, round(canvas.height * 1920 / canvas.width))
        canvas = canvas.resize((1920, scaled_h), Image.Resampling.LANCZOS)

    def _encode_jpeg(image: Image.Image, quality: int) -> bytes:
        buf = io.BytesIO()
        image.save(buf, format="JPEG", quality=quality, optimize=True)
        return buf.getvalue()

    encoded = _encode_jpeg(canvas, 88)
    if len(encoded) > _MAX_CALENDAR_BYTES:
        encoded = _encode_jpeg(canvas, 78)
    if len(encoded) > _MAX_CALENDAR_BYTES and canvas.width > 1440:
        scaled_h = max(1, round(canvas.height * 1440 / canvas.width))
        resized = canvas.resize((1440, scaled_h), Image.Resampling.LANCZOS)
        encoded = _encode_jpeg(resized, 78)
    return encoded


class EndfieldNewsClient:
    """Fetches Endfield announcements, official calendar image, and event metadata."""

    CACHE_TTL_SEC = 600.0
    OFFICIAL_SITE_URL = "https://endfield.hypergryph.com/"
    CALENDAR_CACHE_TTL_SEC = 1800.0

    def __init__(
        self,
        session: aiohttp.ClientSession,
        gamedata: EndfieldDataStore,
        announcement_url: str,
        tz_name: str = "Asia/Shanghai",
        *,
        cache_dir: Path | None = None,
        official_site_url: str = OFFICIAL_SITE_URL,
    ) -> None:
        self._session = session
        self._gamedata = gamedata
        self._url = announcement_url.strip()
        self._tz_name = tz_name
        self._cache_dir = cache_dir
        self._official_site_url = official_site_url.strip() or self.OFFICIAL_SITE_URL
        self._cached_news: list[dict[str, Any]] = []
        self._cached_at: float | None = None
        self._cached_calendar_img: bytes | None = None
        self._cached_calendar_urls: dict[str, str] = {}
        self._cached_calendar_at: float | None = None
        self._disk_cache_loaded = False

    def _calendar_cache_paths(self) -> tuple[Path, Path] | None:
        if self._cache_dir is None:
            return None
        return (
            self._cache_dir / "official_calendar.jpg",
            self._cache_dir / "official_calendar_meta.json",
        )

    def _load_calendar_disk_cache(self) -> None:
        if self._disk_cache_loaded:
            return
        self._disk_cache_loaded = True
        paths = self._calendar_cache_paths()
        if paths is None:
            return
        img_path, meta_path = paths
        if not (img_path.is_file() and meta_path.is_file()):
            return
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            urls = meta.get("urls")
            if isinstance(urls, dict):
                self._cached_calendar_urls = {str(k): str(v) for k, v in urls.items()}
                self._cached_calendar_img = img_path.read_bytes()
        except Exception as exc:
            logger.debug("Failed to load cached official calendar: %s", exc)

    def _save_calendar_disk_cache(self, image_bytes: bytes, urls: dict[str, str]) -> None:
        paths = self._calendar_cache_paths()
        if paths is None:
            return
        img_path, meta_path = paths
        try:
            img_path.parent.mkdir(parents=True, exist_ok=True)
            img_path.write_bytes(image_bytes)
            meta = {
                "urls": urls,
                "updated_at": datetime.now(resolve_tz(self._tz_name)).isoformat(),
            }
            meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as exc:
            logger.warning("Failed to persist official calendar cache: %s", exc)

    async def _download_bytes(self, url: str) -> bytes:
        async with self._session.get(
            url,
            headers={"User-Agent": _BROWSER_UA, "Referer": self._official_site_url},
            timeout=aiohttp.ClientTimeout(total=30),
        ) as resp:
            if resp.status >= 400:
                raise RuntimeError(f"HTTP {resp.status} for {url}")
            return await resp.read()

    async def fetch_official_calendar_image(self, *, force_refresh: bool = False) -> bytes | None:
        """Fetch and stitch Endfield's official website calendar image with caching."""
        self._load_calendar_disk_cache()
        now = time.monotonic()
        if (
            not force_refresh
            and self._cached_calendar_img is not None
            and self._cached_calendar_at is not None
            and (now - self._cached_calendar_at) < self.CALENDAR_CACHE_TTL_SEC
        ):
            return self._cached_calendar_img

        try:
            async with self._session.get(
                self._official_site_url,
                headers={"User-Agent": _BROWSER_UA},
                timeout=aiohttp.ClientTimeout(total=15),
            ) as resp:
                if resp.status >= 400:
                    raise RuntimeError(f"HTTP {resp.status} fetching {self._official_site_url}")
                html_text = await resp.text(errors="ignore")

            urls = parse_official_calendar_urls(html_text, self._official_site_url)
            content_url = urls.get("content")
            if not content_url:
                raise RuntimeError("calendar.content URL not found in official HTML")

            if (
                not force_refresh
                and self._cached_calendar_img is not None
                and urls == self._cached_calendar_urls
            ):
                self._cached_calendar_at = now
                return self._cached_calendar_img

            async def _fetch_optional(key: str) -> bytes | None:
                target = urls.get(key)
                if not target:
                    return None
                try:
                    return await self._download_bytes(target)
                except Exception as exc:
                    logger.warning("Optional calendar asset %s failed: %s", key, exc)
                    return None

            content_bytes, title_bytes, timeline_bytes = await asyncio.gather(
                self._download_bytes(content_url),
                _fetch_optional("title"),
                _fetch_optional("timeline"),
            )

            stitched = compose_official_calendar_image(
                content_bytes,
                title_bytes=title_bytes,
                timeline_bytes=timeline_bytes,
            )
            self._cached_calendar_img = stitched
            self._cached_calendar_urls = urls
            self._cached_calendar_at = time.monotonic()
            self._save_calendar_disk_cache(stitched, urls)
            return stitched
        except Exception as exc:
            logger.warning("Failed to fetch Endfield official calendar: %s", exc)
            return self._cached_calendar_img

    async def fetch_announcements(self, limit: int = 8) -> list[dict[str, Any]]:
        """Fetch recent official announcements with graceful fallback."""
        now = time.monotonic()
        if (
            self._cached_news
            and self._cached_at is not None
            and (now - self._cached_at) < self.CACHE_TTL_SEC
        ):
            return self._cached_news[:limit]

        items: list[dict[str, Any]] = []
        if self._url:
            try:
                async with self._session.get(
                    self._url,
                    headers={"User-Agent": "si-bot-endfield"},
                    timeout=aiohttp.ClientTimeout(total=12),
                ) as resp:
                    if resp.status < 400:
                        data = await resp.json(content_type=None)
                        raw_list = (
                            (data.get("data") or {}).get("list")
                            or (data.get("data") or {}).get("announceList")
                            or data.get("list")
                            or []
                        )
                        for idx, row in enumerate(raw_list, start=1):
                            if not isinstance(row, dict):
                                continue
                            title = str(row.get("title") or row.get("announceName") or f"官方公告 #{idx}")
                            content = _strip_html(
                                str(row.get("content") or row.get("brief") or row.get("summary") or "")
                            )
                            pub_raw = row.get("publishTime") or row.get("createdAt") or row.get("startTime") or ""
                            pub_str = str(pub_raw)
                            if isinstance(pub_raw, (int, float)) and pub_raw > 1_000_000_000:
                                pub_str = datetime.fromtimestamp(
                                    float(pub_raw), tz=resolve_tz(self._tz_name)
                                ).strftime("%Y-%m-%d")
                            items.append(
                                {
                                    "index": idx,
                                    "title": title,
                                    "category": str(row.get("tabName") or row.get("category") or "官方公告"),
                                    "published_at": pub_str[:16] or "近期",
                                    "summary": content[:120] or "暂无摘要",
                                    "content": content[:800] or title,
                                }
                            )
            except Exception as exc:
                logger.warning("Failed to fetch Endfield announcements: %s", exc)

        if not items:
            # Graceful fallback derived from active calendar/announcements baseline
            for idx, ev in enumerate(self._gamedata.get_calendar_events(), start=1):
                items.append(
                    {
                        "index": idx,
                        "title": f"[{ev.get('category', '活动')}] {ev.get('name', '终末地动态')}",
                        "category": str(ev.get("category", "活动通知")),
                        "published_at": str(ev.get("start_date", "近期")),
                        "summary": str(ev.get("note", "")),
                        "content": f"{ev.get('name', '')}\n时间：{ev.get('start_date', '')} ~ {ev.get('end_date', '')}\n说明：{ev.get('note', '')}",
                    }
                )

        self._cached_news = items
        self._cached_at = now
        return items[:limit]

    async def fetch_calendar(self) -> list[dict[str, Any]]:
        """Compute active/upcoming status & days remaining for Endfield events."""
        today = datetime.now(resolve_tz(self._tz_name)).date()
        out: list[dict[str, Any]] = []
        for ev in self._gamedata.get_calendar_events():
            start_str = str(ev.get("start_date", ""))
            end_str = str(ev.get("end_date", ""))
            status = "进行中"
            days_left = "-"
            progress = 0.5
            try:
                s_date = datetime.strptime(start_str[:10], "%Y-%m-%d").date()
                e_date = datetime.strptime(end_str[:10], "%Y-%m-%d").date()
                total_days = max(1, (e_date - s_date).days)
                if today < s_date:
                    status = "即将开启"
                    days_left = f"{(s_date - today).days}天后"
                    progress = 0.0
                elif today > e_date:
                    status = "已结束"
                    days_left = "已结束"
                    progress = 1.0
                else:
                    rem = (e_date - today).days
                    status = "进行中"
                    days_left = f"剩 {rem} 天"
                    progress = min(1.0, max(0.0, (today - s_date).days / total_days))
            except ValueError:
                pass

            out.append(
                {
                    "name": str(ev.get("name", "未知活动")),
                    "category": str(ev.get("category", "活动")),
                    "start_date": start_str,
                    "end_date": end_str,
                    "status": status,
                    "days_left": days_left,
                    "progress": progress,
                    "note": str(ev.get("note", "")),
                }
            )
        return out
