"""Endfield gacha record fetcher and statistical analyzer."""

from __future__ import annotations

import random
import re
from typing import Any
from urllib.parse import parse_qs, urlparse

import aiohttp

from si_bot.config import proxy_for_url

CN_GACHA_HOST = "https://ef-webview.hypergryph.com"
GLOBAL_GACHA_HOST = "https://ef-webview.gryphline.com"

POOL_TYPES: dict[str, str] = {
    "E_CharacterGachaPoolType_Special": "限定特许",
    "E_CharacterGachaPoolType_Standard": "常驻基准",
    "E_CharacterGachaPoolType_Beginner": "新手起航",
}

_URL_EXTRACT_RE = re.compile(r"https?://ef-webview\.(?:hypergryph|gryphline)\.com\S+", re.I)


def parse_gacha_input(raw_input: str) -> tuple[str, str, str]:
    """Parse raw token or pasted webview URL into `(host, token, server_id)`."""
    text = raw_input.strip()
    match = _URL_EXTRACT_RE.search(text)
    if match:
        parsed = urlparse(match.group(0))
        qs = parse_qs(parsed.query)
        token = (qs.get("token") or qs.get("u8_token") or [""])[0]
        server_id = (qs.get("server_id") or ["1"])[0]
        host = f"{parsed.scheme}://{parsed.netloc}"
        return host, token, server_id

    if "token=" in text or "u8_token=" in text:
        qs = parse_qs(text.lstrip("?"))
        token = (qs.get("token") or qs.get("u8_token") or [""])[0]
        server_id = (qs.get("server_id") or ["1"])[0]
        host = GLOBAL_GACHA_HOST if server_id in {"2", "3"} else CN_GACHA_HOST
        return host, token, server_id

    return CN_GACHA_HOST, text, "1"


class EndfieldGachaClient:
    """Async client to sync character pull history from Endfield webview API."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        *,
        proxy_url: str = "",
        direct_domains: tuple[str, ...] = (),
    ) -> None:
        self._session = session
        self._proxy_url = proxy_url
        self._direct_domains = direct_domains

    async def fetch_pool_records(
        self,
        *,
        host: str,
        token: str,
        server_id: str,
        pool_type: str,
        max_pages: int = 100,
    ) -> list[dict[str, Any]]:
        """Fetch paginated pull records for one pool type."""
        records: list[dict[str, Any]] = []
        seq_id = ""
        url = f"{host.rstrip('/')}/api/record/char"

        for _ in range(max_pages):
            params: dict[str, str] = {
                "server_id": server_id,
                "pool_type": pool_type,
                "lang": "zh-cn",
                "token": token,
            }
            if seq_id:
                params["seq_id"] = seq_id

            async with self._session.get(
                url,
                params=params,
                proxy=proxy_for_url(url, self._proxy_url, self._direct_domains),
                timeout=aiohttp.ClientTimeout(total=15),
            ) as resp:
                data = await resp.json(content_type=None)

            if not isinstance(data, dict) or data.get("code") not in (0, None):
                msg = data.get("msg") if isinstance(data, dict) else "HTTP error"
                raise RuntimeError(f"Gacha API error: {msg}")

            payload = data.get("data") or {}
            items = payload.get("list") or []
            if not items:
                break

            for item in items:
                records.append(
                    {
                        "pool_type": pool_type,
                        "seq_id": str(item.get("seqId", "")),
                        "char_id": str(item.get("charId", "")),
                        "char_name": str(item.get("charName", "未知干员")),
                        "rarity": int(item.get("rarity", 4) or 4),
                        "is_free": bool(item.get("isFree", False)),
                        "is_new": bool(item.get("isNew", False)),
                        "pulled_at": str(item.get("gachaTs", "")),
                    }
                )

            if not payload.get("hasMore"):
                break
            next_seq = str(items[-1].get("seqId", ""))
            if not next_seq or next_seq == seq_id:
                break
            seq_id = next_seq

        return records

    async def sync_all_pools(self, raw_input: str) -> list[dict[str, Any]]:
        """Sync character records across all Endfield pools."""
        host, token, server_id = parse_gacha_input(raw_input)
        if not token:
            raise ValueError("未能识别有效的抽卡 token 或链接")

        all_records: list[dict[str, Any]] = []
        for pool_type in POOL_TYPES:
            rows = await self.fetch_pool_records(
                host=host,
                token=token,
                server_id=server_id,
                pool_type=pool_type,
            )
            all_records.extend(rows)
        return all_records


def analyze_pulls(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute pity, 6-star average, and luck rating from chronological pull records."""
    total = len(records)
    six_stars: list[dict[str, Any]] = []
    pity_by_pool: dict[str, int] = {}

    for rec in records:
        pool = str(rec.get("pool_type", "special"))
        pity_by_pool[pool] = pity_by_pool.get(pool, 0) + 1
        rarity = int(rec.get("rarity", 0))
        if rarity >= 6:
            cost = pity_by_pool[pool]
            pity_by_pool[pool] = 0
            six_stars.append(
                {
                    "char_name": rec.get("char_name", "未知"),
                    "cost": cost,
                    "pool_type": pool,
                    "pool_label": POOL_TYPES.get(pool, pool),
                }
            )

    six_count = len(six_stars)
    avg_six = (sum(s["cost"] for s in six_stars) / six_count) if six_count else 0.0
    special_pity = pity_by_pool.get("E_CharacterGachaPoolType_Special", 0)
    current_pity = special_pity or (max(pity_by_pool.values()) if pity_by_pool else 0)

    if six_count == 0:
        luck_label = "蓄力中"
    elif avg_six <= 35:
        luck_label = "欧皇降临"
    elif avg_six <= 52:
        luck_label = "小欧"
    elif avg_six <= 65:
        luck_label = "平稳"
    else:
        luck_label = "非酋预警"

    return {
        "total": total,
        "six_count": six_count,
        "avg_six": avg_six,
        "current_pity": current_pity,
        "luck_label": luck_label,
        "six_stars": six_stars,
    }


def simulate_pulls(
    count: int,
    state: dict[str, int],
    *,
    up_name: str = "莱万汀(UP)",
    standard_six: tuple[str, ...] = ("洁尔佩塔", "余烬", "伊冯", "艾尔黛拉"),
    five_stars: tuple[str, ...] = ("佩丽卡", "陈千语", "狼卫", "赛希", "弧光"),
    four_stars: tuple[str, ...] = ("埃特拉", "卡契尔", "安塔尔", "秋栗"),
    rng: random.Random | None = None,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Simulate Endfield headhunting pulls (0.8% base, 66+ soft pity, 80 hard pity, 120 UP guarantee)."""
    rand = rng or random.Random()
    cur = {
        "pity_6": int(state.get("pity_6", 0)),
        "pity_5": int(state.get("pity_5", 0)),
        "up_counter": int(state.get("up_counter", 0)),
        "got_up": int(state.get("got_up", 0)),
        "total_pulls": int(state.get("total_pulls", 0)),
        "six_count": int(state.get("six_count", 0)),
    }

    results: list[dict[str, Any]] = []
    for _ in range(max(1, min(count, 20))):
        cur["total_pulls"] += 1
        cur["up_counter"] += 1

        # 6-star probability: 0.8% base, +5% per pull after 65 pulls (66th pull = 5.8%, ..., 80th = 100%)
        if cur["pity_6"] >= 79:
            p6 = 1.0
        elif cur["pity_6"] >= 65:
            p6 = min(1.0, 0.008 + (cur["pity_6"] - 64) * 0.05)
        else:
            p6 = 0.008

        # 120-pull guaranteed featured UP if not yet obtained
        force_up = cur["got_up"] == 0 and cur["up_counter"] >= 120
        roll = rand.random()

        if force_up or roll < p6:
            is_up = force_up or (rand.random() < 0.5)
            name = up_name if is_up else rand.choice(standard_six)
            cost = cur["pity_6"] + 1
            cur["pity_6"] = 0
            cur["pity_5"] = 0
            cur["six_count"] += 1
            if is_up:
                cur["got_up"] = 1
            results.append({"name": name, "rarity": 6, "is_up": is_up, "cost": cost})
        elif cur["pity_5"] >= 9 or roll < (p6 + 0.08):
            cur["pity_6"] += 1
            cur["pity_5"] = 0
            results.append(
                {"name": rand.choice(five_stars), "rarity": 5, "is_up": False, "cost": 0}
            )
        else:
            cur["pity_6"] += 1
            cur["pity_5"] += 1
            results.append(
                {"name": rand.choice(four_stars), "rarity": 4, "is_up": False, "cost": 0}
            )

    return results, cur
