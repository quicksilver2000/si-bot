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

CHAR_POOL_TYPES: dict[str, str] = {
    "E_CharacterGachaPoolType_Special": "特许寻访",
    "E_CharacterGachaPoolType_Standard": "基础寻访",
    "E_CharacterGachaPoolType_Beginner": "启程寻访",
    "E_CharacterGachaPoolType_Rerun": "重构寻访",
    "E_CharacterGachaPoolType_Joint": "辉光庆典",
}

WEAPON_POOL_TYPES: dict[str, str] = {
    "E_WeaponGachaPoolType_Special": "限定申领",
    "E_WeaponGachaPoolType_Constant": "常驻申领",
    "E_WeaponGachaPoolType_Rerun": "重构申领",
}

POOL_TYPES: dict[str, str] = {**CHAR_POOL_TYPES, **WEAPON_POOL_TYPES}

POOL_MAX_PITY: dict[str, int] = {
    "E_CharacterGachaPoolType_Special": 80,
    "E_CharacterGachaPoolType_Standard": 80,
    "E_CharacterGachaPoolType_Beginner": 40,
    "E_CharacterGachaPoolType_Rerun": 80,
    "E_CharacterGachaPoolType_Joint": 80,
    "E_WeaponGachaPoolType_Special": 40,
    "E_WeaponGachaPoolType_Constant": 40,
    "E_WeaponGachaPoolType_Rerun": 40,
}

POOL_BIG_PITY: dict[str, int] = {
    "E_CharacterGachaPoolType_Special": 120,
    "E_CharacterGachaPoolType_Rerun": 120,
    "E_WeaponGachaPoolType_Special": 80,
    "E_WeaponGachaPoolType_Rerun": 80,
}

_POOL_FILTER_ALIASES: dict[str, tuple[str, tuple[str, ...] | None]] = {
    "": ("全卡池总览", None),
    "总览": ("全卡池总览", None),
    "汇总": ("全卡池总览", None),
    "all": ("全卡池总览", None),
    "全部": ("全卡池总览", None),
    "限定": ("特许寻访", ("E_CharacterGachaPoolType_Special",)),
    "特许": ("特许寻访", ("E_CharacterGachaPoolType_Special",)),
    "特许寻访": ("特许寻访", ("E_CharacterGachaPoolType_Special",)),
    "限定池": ("特许寻访", ("E_CharacterGachaPoolType_Special",)),
    "角色限定": ("特许寻访", ("E_CharacterGachaPoolType_Special",)),
    "special": ("特许寻访", ("E_CharacterGachaPoolType_Special",)),
    "常驻": ("基础寻访", ("E_CharacterGachaPoolType_Standard",)),
    "基础": ("基础寻访", ("E_CharacterGachaPoolType_Standard",)),
    "基础寻访": ("基础寻访", ("E_CharacterGachaPoolType_Standard",)),
    "常驻池": ("基础寻访", ("E_CharacterGachaPoolType_Standard",)),
    "standard": ("基础寻访", ("E_CharacterGachaPoolType_Standard",)),
    "新手": ("启程寻访", ("E_CharacterGachaPoolType_Beginner",)),
    "启程": ("启程寻访", ("E_CharacterGachaPoolType_Beginner",)),
    "启程寻访": ("启程寻访", ("E_CharacterGachaPoolType_Beginner",)),
    "新手池": ("启程寻访", ("E_CharacterGachaPoolType_Beginner",)),
    "beginner": ("启程寻访", ("E_CharacterGachaPoolType_Beginner",)),
    "重构": ("重构寻访", ("E_CharacterGachaPoolType_Rerun",)),
    "重构寻访": ("重构寻访", ("E_CharacterGachaPoolType_Rerun",)),
    "复刻": ("重构寻访", ("E_CharacterGachaPoolType_Rerun",)),
    "rerun": ("重构寻访", ("E_CharacterGachaPoolType_Rerun",)),
    "附加": ("辉光庆典", ("E_CharacterGachaPoolType_Joint",)),
    "辉光": ("辉光庆典", ("E_CharacterGachaPoolType_Joint",)),
    "辉光庆典": ("辉光庆典", ("E_CharacterGachaPoolType_Joint",)),
    "joint": ("辉光庆典", ("E_CharacterGachaPoolType_Joint",)),
    "角色": ("全部角色池", tuple(CHAR_POOL_TYPES.keys())),
    "角色池": ("全部角色池", tuple(CHAR_POOL_TYPES.keys())),
    "干员": ("全部角色池", tuple(CHAR_POOL_TYPES.keys())),
    "char": ("全部角色池", tuple(CHAR_POOL_TYPES.keys())),
    "武器": ("全部武器申领", tuple(WEAPON_POOL_TYPES.keys())),
    "武器池": ("全部武器申领", tuple(WEAPON_POOL_TYPES.keys())),
    "申领": ("全部武器申领", tuple(WEAPON_POOL_TYPES.keys())),
    "武库": ("全部武器申领", tuple(WEAPON_POOL_TYPES.keys())),
    "weapon": ("全部武器申领", tuple(WEAPON_POOL_TYPES.keys())),
    "武器限定": ("限定申领（武器）", ("E_WeaponGachaPoolType_Special",)),
    "限定武器": ("限定申领（武器）", ("E_WeaponGachaPoolType_Special",)),
    "限定申领": ("限定申领（武器）", ("E_WeaponGachaPoolType_Special",)),
    "武器常驻": ("常驻申领（武器）", ("E_WeaponGachaPoolType_Constant",)),
    "常驻武器": ("常驻申领（武器）", ("E_WeaponGachaPoolType_Constant",)),
    "常驻申领": ("常驻申领（武器）", ("E_WeaponGachaPoolType_Constant",)),
    "武器重构": ("重构申领（武器）", ("E_WeaponGachaPoolType_Rerun",)),
    "重构武器": ("重构申领（武器）", ("E_WeaponGachaPoolType_Rerun",)),
    "重构申领": ("重构申领（武器）", ("E_WeaponGachaPoolType_Rerun",)),
}


def is_weapon_pool(pool_type: str) -> bool:
    """Return True if `pool_type` represents an Endfield weapon banner."""
    return pool_type.startswith("E_WeaponGachaPoolType_")


def resolve_weapon_pool_type(pool_id: str, raw_pool_type: str = "") -> str:
    """Map Endfield weapon poolId/poolType string to normalized internal `pool_type` key."""
    pid = str(pool_id or "").strip().lower()
    ptype = str(raw_pool_type or "").strip().lower()
    if "constant" in pid or ptype == "constant":
        return "E_WeaponGachaPoolType_Constant"
    if ptype == "rerun" or pid.startswith("rerun") or "rerun_" in pid:
        return "E_WeaponGachaPoolType_Rerun"
    return "E_WeaponGachaPoolType_Special"


def resolve_pool_filter(raw_arg: str) -> tuple[str, tuple[str, ...] | None] | None:
    """Resolve user filter argument into `(scope_label, pool_types_or_None)`."""
    return _POOL_FILTER_ALIASES.get(raw_arg.strip().lower())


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
        self._pool_meta_cache: dict[str, dict[str, Any] | None] = {}

    async def fetch_pool_metadata(
        self,
        pool_id: str,
        *,
        host: str = CN_GACHA_HOST,
        server_id: str = "1",
    ) -> dict[str, Any] | None:
        """Fetch live banner name and UP 6-star list from `/api/content` with memory cache."""
        pid = pool_id.strip()
        if not pid:
            return None
        if pid in self._pool_meta_cache:
            cached = self._pool_meta_cache[pid]
            return dict(cached) if cached else None

        url = f"{host.rstrip('/')}/api/content"
        params = {"lang": "zh-cn", "pool_id": pid, "server_id": server_id}
        try:
            async with self._session.get(
                url,
                params=params,
                proxy=proxy_for_url(url, self._proxy_url, self._direct_domains),
                timeout=aiohttp.ClientTimeout(total=10),
            ) as resp:
                if resp.status >= 400:
                    self._pool_meta_cache[pid] = None
                    return None
                data = await resp.json(content_type=None)
        except Exception as exc:
            logger.debug("Pool metadata fetch failed for %s: %s", pid, exc)
            return None

        if not isinstance(data, dict) or data.get("code") != 0:
            self._pool_meta_cache[pid] = None
            return None
        pool = (data.get("data") or {}).get("pool")
        if not isinstance(pool, dict):
            self._pool_meta_cache[pid] = None
            return None

        pool_name = str(pool.get("pool_name") or "").strip()
        up6_name = str(pool.get("up6_name") or "").strip()
        pool_type_raw = str(pool.get("pool_type") or "")
        all_items = [x for x in (pool.get("all") or []) if isinstance(x, dict)]

        up_names: list[str] = []
        if pool_type_raw == "extra":
            for reward in pool.get("rotate_reward_item_list") or []:
                nm = str(reward or "").strip()
                if nm.endswith("的信物"):
                    nm = nm[:-3].strip()
                if nm and nm not in up_names:
                    up_names.append(nm)
        if not up_names and up6_name:
            up_names.append(up6_name)

        up_ids: list[str] = []
        for nm in up_names:
            found = next(
                (x for x in all_items if str(x.get("name") or "") == nm and int(x.get("rarity", 0) or 0) == 6),
                next((x for x in all_items if str(x.get("name") or "") == nm), None),
            )
            if found and found.get("id"):
                uid = str(found["id"])
                if uid not in up_ids:
                    up_ids.append(uid)

        meta = {
            "id": pid,
            "name": pool_name or pid,
            "is_weapon": str(pool.get("pool_gacha_type") or "") == "weapon",
            "up_ids": up_ids,
            "up_names": up_names,
        }
        self._pool_meta_cache[pid] = meta
        return dict(meta)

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
                if str(item.get("kind") or "").lower().startswith("gift"):
                    continue
                records.append(
                    {
                        "pool_type": pool_type,
                        "pool_id": str(item.get("poolId") or ""),
                        "pool_name": str(item.get("poolName") or ""),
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

    async def fetch_weapon_pools(
        self,
        *,
        host: str,
        token: str,
        server_id: str,
    ) -> list[dict[str, Any]]:
        """Fetch list of Endfield weapon arsenal pools for an account."""
        url = f"{host.rstrip('/')}/api/record/weapon/pool"
        params = {"server_id": server_id, "lang": "zh-cn", "token": token}
        async with self._session.get(
            url,
            params=params,
            proxy=proxy_for_url(url, self._proxy_url, self._direct_domains),
            timeout=aiohttp.ClientTimeout(total=15),
        ) as resp:
            if resp.status >= 400:
                raise RuntimeError(f"Weapon pool API HTTP {resp.status}")
            data = await resp.json(content_type=None)
        if not isinstance(data, dict) or data.get("code") not in (0, None):
            msg = data.get("msg") if isinstance(data, dict) else "HTTP error"
            raise RuntimeError(f"Weapon pool API error: {msg}")
        pools = data.get("data") or []
        return [p for p in pools if isinstance(p, dict)]

    async def fetch_weapon_records(
        self,
        *,
        host: str,
        token: str,
        server_id: str,
        pool_id: str = "",
        pool_ids: str = "",
        default_pool_type: str = "",
        max_pages: int = 100,
    ) -> list[dict[str, Any]]:
        """Fetch paginated pull records for one or more Endfield weapon pools."""
        records: list[dict[str, Any]] = []
        seq_id = ""
        url = f"{host.rstrip('/')}/api/record/weapon"

        for _ in range(max_pages):
            params: dict[str, str] = {
                "server_id": server_id,
                "lang": "zh-cn",
                "token": token,
            }
            if pool_id:
                params["pool_id"] = pool_id
            elif pool_ids:
                params["pool_ids"] = pool_ids
            if seq_id:
                params["seq_id"] = seq_id

            async with self._session.get(
                url,
                params=params,
                proxy=proxy_for_url(url, self._proxy_url, self._direct_domains),
                timeout=aiohttp.ClientTimeout(total=15),
            ) as resp:
                if resp.status >= 400:
                    raise RuntimeError(f"Weapon record API HTTP {resp.status}")
                data = await resp.json(content_type=None)

            if not isinstance(data, dict) or data.get("code") not in (0, None):
                msg = data.get("msg") if isinstance(data, dict) else "HTTP error"
                raise RuntimeError(f"Weapon record API error: {msg}")

            payload = data.get("data") or {}
            items = payload.get("list") or []
            if not items:
                break

            for item in items:
                if not isinstance(item, dict):
                    continue
                if str(item.get("kind") or "").lower().startswith("gift"):
                    continue
                pid = str(item.get("poolId") or pool_id or "").strip()
                pname = str(item.get("poolName") or "").strip()
                raw_seq = str(item.get("seqId") or "").strip()
                seq_key = f"{pid}:{raw_seq}" if pid else raw_seq
                ptype = resolve_weapon_pool_type(
                    pid, str(item.get("poolType") or default_pool_type)
                )
                records.append(
                    {
                        "pool_type": ptype,
                        "pool_id": pid,
                        "pool_name": pname,
                        "seq_id": seq_key,
                        "char_id": str(item.get("weaponId") or ""),
                        "char_name": str(item.get("weaponName") or "未知武器"),
                        "rarity": int(item.get("rarity", 4) or 4),
                        "is_free": False,
                        "is_new": bool(item.get("isNew", False)),
                        "pulled_at": str(item.get("gachaTs", "")),
                    }
                )

            if not payload.get("hasMore"):
                break
            next_seq = str(items[-1].get("seqId") or "")
            if not next_seq or next_seq == seq_id:
                break
            seq_id = next_seq

        return records

    async def sync_weapon_pools(
        self,
        *,
        host: str,
        token: str,
        server_id: str,
    ) -> list[dict[str, Any]]:
        """Discover all weapon banners and fetch pull records across independent & rerun pools."""
        pools = await self.fetch_weapon_pools(host=host, token=token, server_id=server_id)
        if not pools:
            return []

        rerun_ids: list[str] = []
        independent: list[tuple[str, str]] = []
        for p in pools:
            pid = str(p.get("poolId") or "").strip()
            if not pid:
                continue
            raw_pt = str(p.get("poolType") or "")
            norm_pt = resolve_weapon_pool_type(pid, raw_pt)
            if norm_pt == "E_WeaponGachaPoolType_Rerun":
                rerun_ids.append(pid)
            else:
                independent.append((pid, raw_pt))

        all_records: list[dict[str, Any]] = []
        for pid, raw_pt in independent:
            rows = await self.fetch_weapon_records(
                host=host,
                token=token,
                server_id=server_id,
                pool_id=pid,
                default_pool_type=raw_pt,
            )
            all_records.extend(rows)

        if rerun_ids:
            rows = await self.fetch_weapon_records(
                host=host,
                token=token,
                server_id=server_id,
                pool_ids=",".join(rerun_ids),
                default_pool_type="rerun",
            )
            all_records.extend(rows)

        return all_records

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
        for pool_type in CHAR_POOL_TYPES:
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

        try:
            wpn_rows = await self.sync_weapon_pools(
                host=host,
                token=token,
                server_id=server_id,
            )
            all_records.extend(wpn_rows)
        except Exception as exc:
            msg = str(exc).lower()
            if any(k in msg for k in ("token", "失效", "invalid", "过期")):
                raise
            logger.warning("Weapon gacha sync skipped: %s", exc)

        return all_records


def _record_sort_key(indexed_rec: tuple[int, dict[str, Any]]) -> tuple[int, int, int]:
    idx, rec = indexed_rec
    raw_ts = str(rec.get("pulled_at") or "").strip()
    try:
        ts_val = int(float(raw_ts)) if raw_ts else 0
    except ValueError:
        ts_val = 0
    seq_s = str(rec.get("seq_id") or "").rsplit(":", 1)[-1]
    seq_digits = re.search(r"(\d+)$", seq_s)
    seq_val = int(seq_digits.group(1)) if seq_digits else 0
    return (ts_val, seq_val, idx)


def analyze_pulls(
    records: list[dict[str, Any]],
    *,
    pool_meta: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Compute per-pool pity, 50/50 win-rate, 120/80 big-pity tags, and luck rating."""
    ordered = [rec for _, rec in sorted(enumerate(records), key=_record_sort_key)]

    total = len(ordered)
    free_count = 0
    paid_total = 0
    six_stars: list[dict[str, Any]] = []
    pity_by_key: dict[str, int] = {}
    latest_key_by_type: dict[str, str] = {}
    per_pool: dict[str, dict[str, Any]] = {}

    banner_paid_pulls: dict[tuple[str, str], int] = {}
    banner_got_up: dict[tuple[str, str], bool] = {}
    banner_lost_before_up: dict[tuple[str, str], bool] = {}
    latest_banner_by_type: dict[str, tuple[str, str]] = {}

    fifty_fifty_wins = 0
    fifty_fifty_total = 0

    paid_six_count = 0
    paid_six_cost_sum = 0

    for rec in ordered:
        pool_type = str(rec.get("pool_type", "E_CharacterGachaPoolType_Special"))
        pool_id = str(rec.get("pool_id") or "").strip()
        raw_pool_name = str(rec.get("pool_name") or "").strip()
        meta = (pool_meta or {}).get(pool_id) if pool_id else None
        banner_name = raw_pool_name or str((meta or {}).get("name") or "").strip()
        if banner_name == pool_id and raw_pool_name:
            banner_name = raw_pool_name

        wpn = is_weapon_pool(pool_type)
        pity_key = f"{pool_type}:{pool_id}" if (wpn and pool_id) else pool_type
        latest_key_by_type[pool_type] = pity_key
        if pool_id:
            latest_banner_by_type[pool_type] = (pool_id, banner_name or pool_id)

        ps = per_pool.setdefault(
            pool_type,
            {
                "pool_type": pool_type,
                "pool_label": POOL_TYPES.get(pool_type, pool_type),
                "is_weapon": wpn,
                "max_pity": POOL_MAX_PITY.get(pool_type, 80),
                "total": 0,
                "paid_total": 0,
                "free_count": 0,
                "six_count": 0,
                "paid_six_count": 0,
                "six_cost_sum": 0,
            },
        )
        ps["total"] += 1

        is_free = bool(rec.get("is_free", False))
        if is_free:
            free_count += 1
            ps["free_count"] += 1
        else:
            paid_total += 1
            ps["paid_total"] += 1
            pity_by_key[pity_key] = pity_by_key.get(pity_key, 0) + 1
            if pool_id:
                b_key = (pool_type, pool_id)
                banner_paid_pulls[b_key] = banner_paid_pulls.get(b_key, 0) + 1

        rarity = int(rec.get("rarity", 0) or 0)
        if rarity >= 6:
            ps["six_count"] += 1
            if is_free:
                cost = 0
            else:
                cost = pity_by_key.get(pity_key, 0)
                pity_by_key[pity_key] = 0
                paid_six_count += 1
                paid_six_cost_sum += cost
                ps["paid_six_count"] += 1
                ps["six_cost_sum"] += cost

            char_id = str(rec.get("char_id") or "")
            char_name = str(rec.get("char_name") or "未知")
            big_pity_max = POOL_BIG_PITY.get(pool_type, 0)
            b_key = (pool_type, pool_id)
            banner_pull_num = banner_paid_pulls.get(b_key, 0) if pool_id else 0

            up_ids = {str(x) for x in ((meta or {}).get("up_ids") or []) if x}
            up_names = {str(x) for x in ((meta or {}).get("up_names") or []) if x}
            is_up: bool | None = None
            pity_tag = ""
            if big_pity_max > 0 and (up_ids or up_names):
                matched_up = (bool(char_id) and char_id in up_ids) or (
                    bool(char_name) and char_name in up_names
                )
                is_up = matched_up
                if not matched_up:
                    pity_tag = "歪"
                    if not banner_got_up.get(b_key, False):
                        banner_lost_before_up[b_key] = True
                        fifty_fifty_total += 1
                else:
                    if not banner_got_up.get(b_key, False):
                        banner_got_up[b_key] = True
                        if big_pity_max > 0 and not is_free and banner_pull_num >= big_pity_max:
                            pity_tag = "大保底"
                        elif banner_lost_before_up.get(b_key, False):
                            pity_tag = "UP"
                        else:
                            pity_tag = "不歪"
                            fifty_fifty_total += 1
                            fifty_fifty_wins += 1
                    else:
                        pity_tag = "UP"

            six_stars.append(
                {
                    "char_id": char_id,
                    "char_name": char_name,
                    "cost": cost,
                    "is_free": is_free,
                    "pool_type": pool_type,
                    "pool_label": POOL_TYPES.get(pool_type, pool_type),
                    "pool_id": pool_id,
                    "pool_name": banner_name,
                    "banner_pull": banner_pull_num,
                    "big_pity_max": big_pity_max,
                    "is_up": is_up,
                    "pity_tag": pity_tag,
                    "max_pity": POOL_MAX_PITY.get(pool_type, 80),
                    "is_weapon": wpn,
                }
            )

    pool_summaries: list[dict[str, Any]] = []
    ordered_types = list(POOL_TYPES.keys()) + [
        pt for pt in per_pool if pt not in POOL_TYPES
    ]
    for pt in ordered_types:
        ps = per_pool.get(pt)
        if not ps or ps["total"] <= 0:
            continue
        p_six = ps["paid_six_count"]
        cur_key = latest_key_by_type.get(pt, pt)
        big_max = POOL_BIG_PITY.get(pt, 0)
        latest_pid, latest_bname = latest_banner_by_type.get(pt, ("", ""))
        b_key = (pt, latest_pid)
        pool_summaries.append(
            {
                "pool_type": pt,
                "pool_label": ps["pool_label"],
                "is_weapon": ps["is_weapon"],
                "max_pity": ps["max_pity"],
                "big_pity_max": big_max,
                "total": ps["total"],
                "paid_total": ps["paid_total"],
                "free_count": ps["free_count"],
                "six_count": ps["six_count"],
                "avg_six": (ps["six_cost_sum"] / p_six) if p_six else 0.0,
                "current_pity": pity_by_key.get(cur_key, 0),
                "latest_banner_name": latest_bname,
                "latest_banner_pulls": banner_paid_pulls.get(b_key, 0) if latest_pid else 0,
                "latest_banner_got_up": banner_got_up.get(b_key, False) if latest_pid else False,
            }
        )

    six_count = len(six_stars)
    avg_six = (paid_six_cost_sum / paid_six_count) if paid_six_count else 0.0
    win_rate = (fifty_fifty_wins / fifty_fifty_total * 100.0) if fifty_fifty_total else None

    if len(pool_summaries) == 1:
        current_pity = int(pool_summaries[0]["current_pity"])
        max_pity = int(pool_summaries[0]["max_pity"])
    else:
        special_summary = next(
            (s for s in pool_summaries if s["pool_type"] == "E_CharacterGachaPoolType_Special"),
            None,
        )
        if special_summary is not None:
            current_pity = int(special_summary["current_pity"])
            max_pity = int(special_summary["max_pity"])
        elif pool_summaries:
            current_pity = int(pool_summaries[0]["current_pity"])
            max_pity = int(pool_summaries[0]["max_pity"])
        else:
            current_pity = 0
            max_pity = 80

    if paid_six_count == 0:
        luck_label = "蓄力中"
    elif max_pity <= 40:
        if avg_six <= 18:
            luck_label = "欧皇降临"
        elif avg_six <= 26:
            luck_label = "小欧"
        elif avg_six <= 33:
            luck_label = "平稳"
        else:
            luck_label = "非酋预警"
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
        "paid_total": paid_total,
        "free_count": free_count,
        "six_count": six_count,
        "avg_six": avg_six,
        "current_pity": current_pity,
        "max_pity": max_pity,
        "win_rate": win_rate,
        "win_count": fifty_fifty_wins,
        "win_total": fifty_fifty_total,
        "luck_label": luck_label,
        "six_stars": six_stars,
        "pool_summaries": pool_summaries,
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
