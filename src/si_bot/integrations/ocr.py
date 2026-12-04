"""Optional OCR client & text parser for market price screenshot reporting."""

from __future__ import annotations

import base64
import re
from typing import Any

import aiohttp

_PRICE_PAIR_RE = re.compile(r"([\u4e00-\u9fffA-Za-z0-9_]{2,16})\s*[:：]?\s*(\d{2,6})")


def parse_price_pairs_from_text(text: str) -> list[tuple[str, int]]:
    """Extract `(item_name, price)` pairs from OCR or pasted text."""
    results: list[tuple[str, int]] = []
    for match in _PRICE_PAIR_RE.finditer(text):
        item = match.group(1).strip()
        price = int(match.group(2))
        if 10 <= price <= 999_999:
            results.append((item, price))
    return results


class OcrClient:
    """Calls an external HTTP OCR endpoint if `ocr_api_url` is configured."""

    def __init__(self, session: aiohttp.ClientSession, ocr_api_url: str = "") -> None:
        self._session = session
        self._url = ocr_api_url.strip()

    @property
    def enabled(self) -> bool:
        return bool(self._url)

    async def extract_prices_from_image_url(self, image_url: str) -> list[tuple[str, int]]:
        """Download image attachment and send Base64 payload to configured OCR API."""
        if not self._url:
            return []

        async with self._session.get(
            image_url, timeout=aiohttp.ClientTimeout(total=15)
        ) as img_resp:
            if img_resp.status >= 400:
                return []
            raw = await img_resp.read()

        b64 = base64.b64encode(raw).decode("ascii")
        async with self._session.post(
            self._url,
            json={"image_base64": b64},
            timeout=aiohttp.ClientTimeout(total=20),
        ) as resp:
            if resp.status >= 400:
                return []
            data: Any = await resp.json(content_type=None)

        if isinstance(data, dict):
            if isinstance(data.get("items"), list):
                out: list[tuple[str, int]] = []
                for entry in data["items"]:
                    if isinstance(entry, dict) and entry.get("name") and entry.get("price"):
                        out.append((str(entry["name"]), int(entry["price"])))
                if out:
                    return out
            text = str(data.get("text") or "")
            return parse_price_pairs_from_text(text)
        return []
