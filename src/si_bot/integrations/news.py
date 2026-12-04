"""Endfield official announcements and event calendar client."""

from __future__ import annotations

import logging
import re
import time
from datetime import datetime
from typing import Any

import aiohttp

from si_bot.config import resolve_tz
from si_bot.integrations.gamedata import EndfieldDataStore

logger = logging.getLogger(__name__)

_HTML_TAG_RE = re.compile(r"<[^>]+>")


def _strip_html(text: str) -> str:
    return _HTML_TAG_RE.sub("", text).replace("&nbsp;", " ").strip()


class EndfieldNewsClient:
    """Fetches Endfield announcements (with TTL cache) and merges event calendar."""

    CACHE_TTL_SEC = 600.0

    def __init__(
        self,
        session: aiohttp.ClientSession,
        gamedata: EndfieldDataStore,
        announcement_url: str,
        tz_name: str = "Asia/Shanghai",
    ) -> None:
        self._session = session
        self._gamedata = gamedata
        self._url = announcement_url.strip()
        self._tz_name = tz_name
        self._cached_news: list[dict[str, Any]] = []
        self._cached_at: float = 0.0

    async def fetch_announcements(self, limit: int = 8) -> list[dict[str, Any]]:
        """Fetch recent official announcements with graceful fallback."""
        now = time.monotonic()
        if self._cached_news and (now - self._cached_at) < self.CACHE_TTL_SEC:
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
