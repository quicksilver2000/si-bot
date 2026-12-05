"""Endfield gacha record fetcher and statistical analyzer."""

from __future__ import annotations

import logging
import random
import re
from typing import Any
from urllib.parse import parse_qs, urlparse

import aiohttp

from si_bot.config import proxy_for_url

logger = logging.getLogger(__name__)

CN_GACHA_HOST = "https://ef-webview.hypergryph.com"
GLOBAL_GACHA_HOST = "https://ef-webview.gryphline.com"
HG_AS_BASE = "https://as.hypergryph.com"
HG_BINDING_BASE = "https://binding-api-account-prod.hypergryph.com"
HG_ACCOUNT_APP_CODE = "be36d44aa36bfb5b"
GRYPHLINE_ACCOUNT_APP_CODE = "3dacefa138426cfe"

OPTIONAL_CHAR_POOLS = frozenset(
    {
        "E_CharacterGachaPoolType_Joint",
        "E_CharacterGachaPoolType_Rerun",
    }
)

POOL_TYPES: dict[str, str] = {
    "E_CharacterGachaPoolType_Special": "限定特许",
    "E_CharacterGachaPoolType_Joint": "附加寻访",
    "E_CharacterGachaPoolType_Rerun": "重构寻访",
    "E_CharacterGachaPoolType_Standard": "常驻基准",
    "E_CharacterGachaPoolType_Beginner": "新手起航",
}


class GachaAuthError(RuntimeError):
    """Raised when Hypergryph passport/U8 auth fails or token has expired."""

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

    async def exchange_hg_token_to_u8(
        self,
        hg_token: str,
        *,
        role_id: str = "",
        as_base: str = HG_AS_BASE,
        binding_base: str = HG_BINDING_BASE,
        app_code: str = HG_ACCOUNT_APP_CODE,
    ) -> dict[str, str]:
        """Exchange a Hypergryph passport `hg_token` into an Endfield `u8_token` and role metadata."""
        clean_token = hg_token.strip()
        if not clean_token:
            raise GachaAuthError("缺少鹰角通行证 Token")

        # 1. grant: hg_token -> app oauth token (type=1 for Hypergryph game center auth)
        grant_url = f"{as_base.rstrip('/')}/user/oauth2/v2/grant"
        async with self._session.post(
            grant_url,
            json={"type": 1, "appCode": app_code, "token": clean_token},
            proxy=proxy_for_url(grant_url, self._proxy_url, self._direct_domains),
            timeout=aiohttp.ClientTimeout(total=15),
        ) as resp:
            grant_data = await resp.json(content_type=None)

        if not isinstance(grant_data, dict):
            raise GachaAuthError("通行证授权响应异常")
        grant_code = grant_data.get("status") if "status" in grant_data else grant_data.get("code")
        if grant_code != 0:
            raise GachaAuthError(str(grant_data.get("msg") or "通行证授权失败或已过期"))
        oauth_token = str(
            (grant_data.get("data") or {}).get("token") or grant_data.get("token") or ""
        ).strip()
        if not oauth_token:
            raise GachaAuthError("OAuth 响应缺少 token")

        # 2. binding_list: locate Endfield uid + role metadata
        binding_url = f"{binding_base.rstrip('/')}/account/binding/v1/binding_list"
        async with self._session.get(
            binding_url,
            params={"token": oauth_token, "appCode": "endfield"},
            proxy=proxy_for_url(binding_url, self._proxy_url, self._direct_domains),
            timeout=aiohttp.ClientTimeout(total=15),
        ) as resp:
            binding_data = await resp.json(content_type=None)

        if not isinstance(binding_data, dict) or binding_data.get("status") != 0:
            msg = (
                binding_data.get("msg")
                if isinstance(binding_data, dict)
                else "获取角色绑定列表失败"
            )
            raise GachaAuthError(str(msg or "获取角色绑定列表失败"))

        extracted: list[dict[str, str]] = []
        apps = (binding_data.get("data") or {}).get("list") or []
        if isinstance(apps, list):
            for app in apps:
                if not isinstance(app, dict):
                    continue
                app_c = str(app.get("appCode") or "").lower()
                app_n = str(app.get("appName") or "").lower()
                if "endfield" not in app_c and "终末地" not in app_n and "endfield" not in app_n:
                    continue
                for b in app.get("bindingList") or app.get("binding_list") or []:
                    if not isinstance(b, dict):
                        continue
                    uid = str(b.get("uid") or "").strip()
                    if not uid:
                        continue
                    roles = b.get("roles") or []
                    if isinstance(roles, list) and roles:
                        for role in roles:
                            if not isinstance(role, dict):
                                continue
                            rid = str(role.get("roleId") or role.get("role_id") or "").strip()
                            nick = str(
                                role.get("nickName") or role.get("nick_name") or ""
                            ).strip()
                            srv = str(
                                role.get("serverId") or role.get("server_id") or "1"
                            ).strip() or "1"
                            extracted.append(
                                {
                                    "uid": uid,
                                    "role_id": rid,
                                    "nickname": nick,
                                    "server_id": srv,
                                }
                            )
                    else:
                        extracted.append(
                            {
                                "uid": uid,
                                "role_id": "",
                                "nickname": "",
                                "server_id": "1",
                            }
                        )

        if not extracted:
            raise GachaAuthError("未找到终末地游戏角色绑定，请确认该账号已创建角色")

        selected = next(
            (r for r in extracted if role_id and r["role_id"] == role_id),
            extracted[0],
        )

        # 3. u8_token_by_uid: exchange uid + oauth_token -> ephemeral u8_token
        u8_url = f"{binding_base.rstrip('/')}/account/binding/v1/u8_token_by_uid"
        async with self._session.post(
            u8_url,
            json={"uid": selected["uid"], "token": oauth_token},
            proxy=proxy_for_url(u8_url, self._proxy_url, self._direct_domains),
            timeout=aiohttp.ClientTimeout(total=15),
        ) as resp:
            u8_data = await resp.json(content_type=None)

        if not isinstance(u8_data, dict) or u8_data.get("status") != 0:
            msg = u8_data.get("msg") if isinstance(u8_data, dict) else "获取抽卡 u8_token 失败"
            raise GachaAuthError(str(msg or "获取抽卡 u8_token 失败"))

        u8_token = str((u8_data.get("data") or {}).get("token") or "").strip()
        if not u8_token:
            raise GachaAuthError("u8_token 响应缺少 token")

        return {**selected, "u8_token": u8_token}

    async def sync_all_pools(self, raw_input: str) -> list[dict[str, Any]]:
        """Sync character records across all Endfield pools."""
        host, token, server_id = parse_gacha_input(raw_input)
        if not token:
            raise ValueError("未能识别有效的抽卡 token 或链接")

        return await self._sync_pools_with_u8(host=host, token=token, server_id=server_id)

    async def sync_all_pools_by_hg_token(
        self,
        hg_token: str,
        *,
        role_id: str = "",
        host: str = CN_GACHA_HOST,
        as_base: str = HG_AS_BASE,
        binding_base: str = HG_BINDING_BASE,
        app_code: str = HG_ACCOUNT_APP_CODE,
    ) -> tuple[dict[str, str], list[dict[str, Any]]]:
        """Exchange `hg_token` to `u8_token` and sync all character gacha pools."""
        auth_info = await self.exchange_hg_token_to_u8(
            hg_token,
            role_id=role_id,
            as_base=as_base,
            binding_base=binding_base,
            app_code=app_code,
        )
        records = await self._sync_pools_with_u8(
            host=host,
            token=auth_info["u8_token"],
            server_id=auth_info["server_id"],
        )
        return auth_info, records

    async def _sync_pools_with_u8(
        self,
        *,
        host: str,
        token: str,
        server_id: str,
    ) -> list[dict[str, Any]]:
        all_records: list[dict[str, Any]] = []
        for pool_type in POOL_TYPES:
            try:
                rows = await self.fetch_pool_records(
                    host=host,
                    token=token,
                    server_id=server_id,
                    pool_type=pool_type,
                )
            except Exception as exc:
                msg = str(exc).lower()
                is_token_err = any(k in msg for k in ("token", "失效", "invalid", "过期"))
                if pool_type in OPTIONAL_CHAR_POOLS and not is_token_err:
                    logger.warning("Optional gacha pool %s skipped: %s", pool_type, exc)
                    continue
                raise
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
