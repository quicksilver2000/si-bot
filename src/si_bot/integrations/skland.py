"""Skland (森空岛) & Hypergryph QR login / Endfield API client."""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import aiohttp

SKLAND_APP_CODE = "4ca99fa6b56cc2ba"
DEFAULT_VNAME = "1.5.1"

_SPACESHIP_ROOM_NAMES: dict[int, str] = {
    0: "总控中枢",
    1: "制造舱",
    2: "培养舱",
    3: "会客室(展示区)",
    5: "会客室",
}
_SPACESHIP_ROOM_ORDER: dict[int, int] = {0: 0, 5: 1, 1: 2, 2: 3, 3: 4}
_ROMAN_NUMS: tuple[str, ...] = ("I", "II", "III", "IV", "V", "VI")
_TALENT_SUFFIX_RE = re.compile(r"_\d+$")
_CHR_NUM_RE = re.compile(r"^(chr_\d+)")


class SklandError(RuntimeError):
    """Raised when Hypergryph/Skland API returns an error."""


def generate_skland_signature(
    uri_path: str,
    method: str,
    *,
    body_data: dict[str, Any] | None = None,
    query_params: dict[str, Any] | None = None,
    sign_token: str,
    d_id: str = "",
    platform: str = "1",
    v_name: str = DEFAULT_VNAME,
    timestamp: str | None = None,
) -> tuple[str, str, str]:
    """Compute Skland `sign = md5(hmac_sha256(sign_token, path + payload + ts + header_ca))`."""
    ts = timestamp if timestamp is not None else str(int(time.time()) - 2)
    if method.upper() == "GET":
        payload_str = urlencode(query_params) if query_params else ""
    else:
        payload_str = json.dumps(body_data, separators=(",", ":")) if body_data else ""

    header_ca = {
        "platform": platform,
        "timestamp": ts,
        "dId": d_id,
        "vName": v_name,
    }
    header_ca_str = json.dumps(header_ca, separators=(",", ":"))
    sign_source = f"{uri_path}{payload_str}{ts}{header_ca_str}"
    digest_hex = hmac.new(
        sign_token.encode("utf-8"),
        sign_source.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    final_sign = hashlib.md5(digest_hex.encode("utf-8")).hexdigest()
    return final_sign, ts, header_ca_str


def _val_str(obj: Any) -> str:
    if isinstance(obj, dict):
        return str(obj.get("value") or obj.get("name") or "")
    return str(obj or "")


def _parse_monuments(detail: dict[str, Any]) -> list[dict[str, Any]]:
    """Parse Umbral Monument (影拓丰碑) from `indieHard` or legacy `card/detail` payloads."""
    indie_hard = detail.get("indieHard") if isinstance(detail.get("indieHard"), dict) else detail
    groups = (indie_hard or {}).get("indieHardGroups") or []
    monuments: list[dict[str, Any]] = []
    if isinstance(groups, list) and groups:
        for group in groups:
            if not isinstance(group, dict):
                continue
            event_name = str(group.get("name") or "影拓丰碑")
            is_active = bool(group.get("isInActivity"))
            achieve = group.get("achieve") if isinstance(group.get("achieve"), dict) else {}
            plated = bool(achieve.get("isPlated") or achieve.get("plated"))
            for pair in group.get("dungeonGroups") or []:
                if not isinstance(pair, dict):
                    continue
                normal = pair.get("normalDungeon") or {}
                hard = pair.get("hardDungeon") or {}
                head = normal or hard
                normal_cleared = bool(normal.get("isPass"))
                hard_cleared = bool(hard.get("isPass"))
                n_rec = (
                    normal.get("bestRecord")
                    if isinstance(normal.get("bestRecord"), dict)
                    else {}
                )
                h_rec = (
                    hard.get("bestRecord") if isinstance(hard.get("bestRecord"), dict) else {}
                )
                best_rec = h_rec or n_rec
                n_ts = n_rec.get("passTs")
                h_ts = h_rec.get("passTs")
                score = int(best_rec.get("indicatorCount") or best_rec.get("score") or 0)
                team = [
                    str(c.get("name") or "")
                    for c in (best_rec.get("chars") or [])
                    if isinstance(c, dict) and c.get("name")
                ][:4]
                rec_lv = head.get("recommendLevel")
                stage_label = f"Lv.{rec_lv}" if rec_lv else str(head.get("id") or "-")
                monuments.append(
                    {
                        "event_name": event_name,
                        "name": str(head.get("name") or event_name),
                        "stage": stage_label,
                        "normal_cleared": normal_cleared,
                        "hard_cleared": hard_cleared,
                        "cleared": normal_cleared or hard_cleared,
                        "normal_ts": int(round(n_ts)) if isinstance(n_ts, (int, float)) else None,
                        "hard_ts": int(round(h_ts)) if isinstance(h_ts, (int, float)) else None,
                        "score": score,
                        "stars": 2 if hard_cleared else (1 if normal_cleared else 0),
                        "plated": plated,
                        "active": is_active,
                        "team": team,
                    }
                )
        return monuments

    monuments_raw = detail.get("shadowMonument") or detail.get("monuments") or []
    if isinstance(monuments_raw, list):
        for mn in monuments_raw:
            if isinstance(mn, dict):
                monuments.append(
                    {
                        "name": str(mn.get("name") or mn.get("title") or "影拓丰碑"),
                        "stage": str(mn.get("stage") or mn.get("stageName") or "-"),
                        "score": int(mn.get("score", 0) or 0),
                        "cleared": bool(mn.get("cleared", mn.get("isPass", False))),
                        "stars": int(mn.get("stars", 0) or 0),
                    }
                )
    return monuments


def _parse_crisis(detail: dict[str, Any]) -> list[dict[str, Any]]:
    """Parse Contingency Contract (危机合约) from `crisisContract` or legacy payloads."""
    cc_payload = detail.get("crisisContract")
    if isinstance(cc_payload, (list, dict)):
        pairs: list[tuple[dict[str, Any], dict[str, Any]]] = []
        if isinstance(cc_payload, list):
            pairs = [(x, {}) for x in cc_payload if isinstance(x, dict)]
        else:
            status_obj = cc_payload.get("status")
            pairs = [
                (status_obj if isinstance(status_obj, dict) else cc_payload, cc_payload)
            ]
        crisis: list[dict[str, Any]] = []
        for status, src in pairs:
            tasks_done = 0
            tasks_total = 0
            for m_key in ("weeklyMission", "indicatorMission", "stageMission"):
                m_obj = status.get(m_key)
                if isinstance(m_obj, dict):
                    tasks_done += int(m_obj.get("count") or 0)
                    tasks_total += int(m_obj.get("total") or 0)
            ind_mission = (
                status.get("indicatorMission")
                if isinstance(status.get("indicatorMission"), dict)
                else {}
            )
            unlocked_mods = [
                m
                for m in (src.get("indicators") or [])
                if isinstance(m, dict) and m.get("isUnlock")
            ]
            tags_count = int(ind_mission.get("count") or len(unlocked_mods) or 0)
            achieve = status.get("achieve") if isinstance(status.get("achieve"), dict) else {}
            attempts = int(status.get("challengeCount") or 0)
            if achieve.get("isPlated") or achieve.get("plated"):
                rank = "已镀层"
            elif achieve.get("name"):
                rank = str(achieve["name"])
            else:
                rank = "已挑战" if attempts > 0 else "未挑战"
            dungeon = src.get("dungeon") if isinstance(src.get("dungeon"), dict) else {}
            crisis.append(
                {
                    "season_name": str(status.get("name") or "当前赛季"),
                    "max_score": int(status.get("highest") or 0),
                    "rank": rank,
                    "tags_count": tags_count,
                    "tasks_done": tasks_done,
                    "tasks_total": tasks_total,
                    "attempts": attempts,
                    "stage_name": str(dungeon.get("name") or ""),
                }
            )
        return crisis

    crisis_raw = (
        detail.get("crisis")
        or detail.get("contingencyContract")
        or detail.get("cc")
        or []
    )
    if isinstance(crisis_raw, dict):
        crisis_raw = [crisis_raw]
    out: list[dict[str, Any]] = []
    if isinstance(crisis_raw, list):
        for cc in crisis_raw:
            if isinstance(cc, dict):
                out.append(
                    {
                        "season_name": str(cc.get("seasonName") or cc.get("name") or "当前赛季"),
                        "max_score": int(cc.get("maxScore", cc.get("score", 0)) or 0),
                        "rank": str(cc.get("rank") or cc.get("medal") or "-"),
                        "tags_count": int(cc.get("tagsCount", len(cc.get("tags") or [])) or 0),
                        "tasks_done": int(cc.get("tasksDone", 0) or 0),
                        "tasks_total": int(cc.get("tasksTotal", 0) or 0),
                    }
                )
    return out


class SklandClient:
    """Async client for Hypergryph Passport QR login and Skland Endfield endpoints."""

    AS_BASE = "https://as.hypergryph.com"
    ZONAI_BASE = "https://zonai.skland.com"

    def __init__(self, session: aiohttp.ClientSession) -> None:
        self._session = session

    async def _post_json(
        self,
        url: str,
        payload: dict[str, Any],
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        async with self._session.post(
            url,
            json=payload,
            headers=headers,
            timeout=aiohttp.ClientTimeout(total=15),
        ) as resp:
            data = await resp.json(content_type=None)
            return data if isinstance(data, dict) else {}

    async def _signed_request(
        self,
        method: str,
        path: str,
        *,
        cred: str,
        sign_token: str,
        body_data: dict[str, Any] | None = None,
        query_params: dict[str, Any] | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        sign, ts, _ = generate_skland_signature(
            path,
            method,
            body_data=body_data,
            query_params=query_params,
            sign_token=sign_token,
        )
        headers = {
            "Accept": "application/json, text/plain, */*",
            "Content-Type": "application/json;charset=utf-8",
            "cred": cred,
            "sign": sign,
            "timestamp": ts,
            "platform": "1",
            "dId": "",
            "vName": DEFAULT_VNAME,
        }
        if extra_headers:
            headers.update(extra_headers)

        url = f"{self.ZONAI_BASE}{path}"
        async with self._session.request(
            method,
            url,
            params=query_params if method.upper() == "GET" else None,
            json=body_data if method.upper() != "GET" else None,
            headers=headers,
            timeout=aiohttp.ClientTimeout(total=20),
        ) as resp:
            data = await resp.json(content_type=None)
            if not isinstance(data, dict):
                raise SklandError(f"Unexpected Skland response format ({resp.status})")
            code = data.get("code")
            if resp.status >= 400 or (code is not None and code != 0):
                msg = data.get("message") or data.get("msg") or f"HTTP {resp.status}"
                raise SklandError(f"Skland API error ({code}): {msg}")
            return data

    # === QR Login Flow ===

    async def create_scan_login(self) -> tuple[str, str]:
        """Request QR scan login session. Returns `(scan_id, scan_url)`."""
        data = await self._post_json(
            f"{self.AS_BASE}/general/v1/gen_scan/login",
            {"appCode": SKLAND_APP_CODE},
        )
        if data.get("status") != 0:
            raise SklandError(f"gen_scan/login failed: {data.get('msg', data)}")
        inner = data.get("data") or {}
        scan_id = str(inner.get("scanId", ""))
        scan_url = str(inner.get("scanUrl", ""))
        if not scan_id or not scan_url:
            raise SklandError("Missing scanId or scanUrl in gen_scan/login response")
        return scan_id, scan_url

    async def check_scan_status(self, scan_id: str) -> tuple[int, str, str]:
        """Poll scan status. Returns `(status_code, scan_code, msg)`.

        Hypergryph statuses:
        - `100`: waiting for scan (`未扫码`)
        - `101`: scanned, pending mobile confirmation (`已扫码待确认`)
        - `0`: confirmed (includes `data.scanCode`)
        - `102` / other: expired or cancelled
        - `-1`: transient network or response parse error
        """
        try:
            async with self._session.get(
                f"{self.AS_BASE}/general/v1/scan_status",
                params={"scanId": scan_id},
                headers={"User-Agent": f"Skland/{DEFAULT_VNAME}"},
                timeout=aiohttp.ClientTimeout(total=10),
            ) as resp:
                data = await resp.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError, ValueError):
            return -1, "", ""
        if not isinstance(data, dict):
            return -1, "", ""
        try:
            status = int(data.get("status", -1))
        except (TypeError, ValueError):
            return -1, "", ""
        inner = data.get("data") or {}
        scan_code = str(inner.get("scanCode", "")) if isinstance(inner, dict) else ""
        msg = str(data.get("msg", "") or "")
        return status, scan_code, msg

    async def get_token_by_scan_code(self, scan_code: str) -> str:
        """Exchange confirmed scanCode for Hypergryph passport `token`."""
        data = await self._post_json(
            f"{self.AS_BASE}/user/auth/v1/token_by_scan_code",
            {"scanCode": scan_code},
        )
        if data.get("status") != 0:
            raise SklandError(f"token_by_scan_code failed: {data.get('msg', data)}")
        token = str((data.get("data") or {}).get("token", ""))
        if not token:
            raise SklandError("Missing token in token_by_scan_code response")
        return token

    # === OAuth2 -> Cred ===

    async def exchange_token_to_cred(self, hg_token: str) -> tuple[str, str]:
        """Exchange `hg_token` -> OAuth code -> `(cred, sign_token)`."""
        grant = await self._post_json(
            f"{self.AS_BASE}/user/oauth2/v2/grant",
            {"token": hg_token.strip(), "appCode": SKLAND_APP_CODE, "type": 0},
        )
        if grant.get("status") != 0:
            raise SklandError(f"OAuth grant failed: {grant.get('msg', grant)}")
        code = str((grant.get("data") or {}).get("code", ""))
        if not code:
            raise SklandError("Missing OAuth code from grant response")

        cred_resp = await self._post_json(
            f"{self.ZONAI_BASE}/web/v1/user/auth/generate_cred_by_code",
            {"kind": 1, "code": code},
        )
        if cred_resp.get("code") != 0:
            raise SklandError(
                f"generate_cred_by_code failed: {cred_resp.get('message', cred_resp)}"
            )
        inner = cred_resp.get("data") or {}
        cred = str(inner.get("cred", ""))
        sign_token = str(inner.get("token", ""))
        if not cred or not sign_token:
            raise SklandError("Missing cred or sign_token in generate_cred_by_code response")
        return cred, sign_token

    # === Endfield Game Endpoints ===

    async def get_endfield_binding(self, cred: str, sign_token: str) -> dict[str, Any]:
        """Fetch bound player roles and pick the Endfield role (appCode='endfield')."""
        resp = await self._signed_request(
            "GET",
            "/api/v1/game/player/binding",
            cred=cred,
            sign_token=sign_token,
        )
        app_list = (resp.get("data") or {}).get("list") or []
        for app in app_list:
            app_code = str(app.get("appCode", "")).lower()
            if "endfield" in app_code:
                roles = app.get("bindingList") or []
                if roles:
                    default_role = next((r for r in roles if r.get("isDefault")), roles[0])
                    role_info = (default_role.get("roles") or [default_role])[0]
                    return {
                        "role_id": str(role_info.get("roleId") or default_role.get("uid") or ""),
                        "server_id": str(role_info.get("serverId") or "1"),
                        "nickname": str(
                            role_info.get("nickname")
                            or default_role.get("nickName")
                            or "管理员"
                        ),
                    }
        # Fallback if binding exists only with generic role
        for app in app_list:
            roles = app.get("bindingList") or []
            if roles:
                r = roles[0]
                return {
                    "role_id": str(r.get("uid", "")),
                    "server_id": str(r.get("channelMasterId") or "1"),
                    "nickname": str(r.get("nickName") or "管理员"),
                }
        raise SklandError("未在森空岛账号下找到终末地绑定角色")

    async def endfield_attendance(
        self,
        cred: str,
        sign_token: str,
        *,
        role_id: str,
        server_id: str,
    ) -> dict[str, Any]:
        """Perform daily Endfield check-in."""
        extra = {"sk-game-role": f"3_{role_id}_{server_id}"} if role_id else {}
        resp = await self._signed_request(
            "POST",
            "/api/v1/game/endfield/attendance",
            cred=cred,
            sign_token=sign_token,
            extra_headers=extra,
        )
        data = resp.get("data") or {}
        awards = data.get("awardIds") or data.get("awards") or []
        resource_map = data.get("resourceInfoMap") or {}
        reward_texts: list[str] = []
        for aw in awards:
            if isinstance(aw, dict):
                aid = str(aw.get("id", ""))
                info = resource_map.get(aid) or {}
                name = info.get("name") or aw.get("name") or "签到奖励"
                cnt = aw.get("count") or info.get("count") or 1
                reward_texts.append(f"{name}x{cnt}")
        return {
            "rewards": reward_texts or ["每日签到成功"],
            "raw": data,
        }

    async def _fetch_card_endpoint(
        self,
        path: str,
        cred: str,
        sign_token: str,
        *,
        role_id: str,
        server_id: str,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {}
        if role_id:
            params["roleId"] = role_id
        if server_id:
            params["serverId"] = server_id
        extra = {"sk-game-role": f"3_{role_id}_{server_id}"} if role_id else {}
        resp = await self._signed_request(
            "GET",
            path,
            cred=cred,
            sign_token=sign_token,
            query_params=params or None,
            extra_headers=extra,
        )
        data = resp.get("data") or {}
        detail = data.get("detail") or data
        return detail if isinstance(detail, dict) else {}

    async def get_endfield_monuments(
        self,
        cred: str,
        sign_token: str,
        *,
        role_id: str,
        server_id: str,
    ) -> dict[str, Any]:
        """Fetch Shadow Monument (影拓丰碑) records from `/api/v1/game/endfield/card/indie-hard`."""
        detail = await self._fetch_card_endpoint(
            "/api/v1/game/endfield/card/indie-hard",
            cred,
            sign_token,
            role_id=role_id,
            server_id=server_id,
        )
        return {
            "nickname": str((detail.get("base") or {}).get("name") or ""),
            "monuments": _parse_monuments(detail),
        }

    async def get_endfield_crisis(
        self,
        cred: str,
        sign_token: str,
        *,
        role_id: str,
        server_id: str,
    ) -> dict[str, Any]:
        """Fetch Crisis Contract (危机合约) records from `/api/v1/game/endfield/card/crisis-contract`."""
        detail = await self._fetch_card_endpoint(
            "/api/v1/game/endfield/card/crisis-contract",
            cred,
            sign_token,
            role_id=role_id,
            server_id=server_id,
        )
        return {
            "nickname": str((detail.get("base") or {}).get("name") or ""),
            "crisis": _parse_crisis(detail),
        }

    async def fetch_avatar_bytes(
        self, url: str, *, cache_dir: Path | None = None
    ) -> bytes | None:
        """Download operator avatar/portrait image with optional local disk cache."""
        clean_url = url.strip()
        if not clean_url:
            return None
        cache_path: Path | None = None
        if cache_dir is not None:
            digest = hashlib.sha1(clean_url.encode("utf-8")).hexdigest()
            cache_path = cache_dir / "skland_avatars" / f"{digest}.img"
            if cache_path.is_file():
                cached = cache_path.read_bytes()
                if cached:
                    return cached

        try:
            async with self._session.get(
                clean_url,
                headers={"User-Agent": f"Skland/{DEFAULT_VNAME}"},
                timeout=aiohttp.ClientTimeout(total=10),
            ) as resp:
                if resp.status == 200:
                    raw = await resp.read()
                    if raw:
                        if cache_path is not None:
                            cache_path.parent.mkdir(parents=True, exist_ok=True)
                            cache_path.write_bytes(raw)
                        return raw
        except Exception:
            return None
        return None

    async def get_endfield_card(
        self,
        cred: str,
        sign_token: str,
        *,
        role_id: str,
        server_id: str,
    ) -> dict[str, Any]:
        """Fetch Endfield player detail card (stamina, level, characters)."""
        detail = await self._fetch_card_endpoint(
            "/api/v1/game/endfield/card/detail",
            cred,
            sign_token,
            role_id=role_id,
            server_id=server_id,
        )
        base = detail.get("base") or {}
        dungeon = detail.get("dungeon") or detail.get("stamina") or {}
        daily_mission = detail.get("dailyMission") or {}
        chars_raw = detail.get("chars") or detail.get("characters") or []

        cur_stamina = int(dungeon.get("curStamina", dungeon.get("current", 0)) or 0)
        max_stamina = int(dungeon.get("maxStamina", dungeon.get("max", 240)) or 240)
        max_ts = int(dungeon.get("maxTs", 0) or 0)
        recover_text = "理智已回满"
        if cur_stamina < max_stamina and max_ts > 0:
            remain = max(0, max_ts - int(time.time()))
            hrs, mins = divmod(remain // 60, 60)
            recover_text = f"约 {hrs}小时{mins}分 回满" if remain > 0 else "即将回满"
        elif cur_stamina < max_stamina:
            recover_text = "恢复中"

        chars: list[dict[str, Any]] = []
        char_lookup: dict[str, dict[str, str]] = {}
        for c in chars_raw:
            char_data = c.get("charData") or c
            weapon_obj = c.get("weapon") or {}
            weapon_data = weapon_obj.get("weaponData") or weapon_obj
            rarity_raw = char_data.get("rarity", 5)
            if isinstance(rarity_raw, dict):
                rarity_val = int(rarity_raw.get("value", 5) or 5)
            else:
                rarity_val = int(rarity_raw or 5)
            ch_id = str(c.get("id") or char_data.get("id") or "")
            ch_name = str(char_data.get("name") or c.get("name") or "未知干员")
            av_url = str(
                char_data.get("avatarRtUrl")
                or char_data.get("avatarSqUrl")
                or char_data.get("illustrationUrl")
                or ""
            )
            sq_url = str(
                char_data.get("avatarSqUrl")
                or char_data.get("avatarRtUrl")
                or char_data.get("illustrationUrl")
                or ""
            )
            lookup_entry = {"name": ch_name, "avatar_url": sq_url}
            for key_id in (c.get("id"), c.get("charId"), char_data.get("id")):
                if key_id:
                    char_lookup[str(key_id)] = lookup_entry
            for tal in char_data.get("abilityTalents") or []:
                if isinstance(tal, dict) and tal.get("id"):
                    t_id = str(tal["id"])
                    chr_code = _TALENT_SUFFIX_RE.sub("", t_id)
                    if chr_code:
                        char_lookup.setdefault(chr_code, lookup_entry)
                    m_num = _CHR_NUM_RE.match(t_id)
                    if m_num:
                        char_lookup.setdefault(m_num.group(1), lookup_entry)

            chars.append(
                {
                    "id": ch_id,
                    "name": ch_name,
                    "level": int(c.get("level") or char_data.get("level") or 1),
                    "rarity": rarity_val,
                    "potential": int(c.get("potentialLevel", c.get("potential", 0)) or 0),
                    "evolve_phase": int(c.get("evolvePhase", 0) or 0),
                    "profession": _val_str(char_data.get("profession")),
                    "element": _val_str(char_data.get("property")),
                    "weapon": weapon_data.get("name") or "-",
                    "weapon_level": int(weapon_obj.get("level", 0) or 0),
                    "avatar_url": av_url,
                }
            )

        def _room_type_int(raw_type: Any) -> int:
            if isinstance(raw_type, int) and not isinstance(raw_type, bool):
                return raw_type
            if isinstance(raw_type, str) and raw_type.strip().isdigit():
                return int(raw_type.strip())
            return -1

        def _resolve_crew_member(entry: Any) -> dict[str, Any]:
            if isinstance(entry, str):
                hit = char_lookup.get(entry) or {}
                return {
                    "char_id": entry,
                    "name": hit.get("name") or entry,
                    "avatar_url": hit.get("avatar_url") or "",
                }
            if isinstance(entry, dict):
                cid = str(entry.get("charId") or entry.get("id") or "")
                hit = char_lookup.get(cid)
                if hit is None and cid.startswith("chr_"):
                    m_num = _CHR_NUM_RE.match(cid)
                    if m_num:
                        hit = char_lookup.get(m_num.group(1))
                resolved_name = (
                    (hit or {}).get("name")
                    or str(entry.get("name") or "")
                    or (cid[:14] if cid else "干员")
                )
                av = (hit or {}).get("avatar_url") or str(entry.get("avatarUrl") or "")
                out: dict[str, Any] = {
                    "char_id": cid,
                    "name": resolved_name,
                    "avatar_url": av,
                }
                if entry.get("favorability") is not None:
                    out["favorability"] = int(entry["favorability"])
                if entry.get("physicalStrength") is not None:
                    out["physical_strength"] = int(round(float(entry["physicalStrength"])))
                return out
            return {"char_id": "", "name": "干员", "avatar_url": ""}

        space_raw = detail.get("spaceShip") or detail.get("spaceship") or {}
        rooms_raw = space_raw.get("rooms")
        rooms_list: list[dict[str, Any]] = []
        hub_level_from_rooms: int | None = None
        if isinstance(rooms_raw, list):
            dict_rooms = [rm for rm in rooms_raw if isinstance(rm, dict)]
            dict_rooms.sort(
                key=lambda rm: (
                    _SPACESHIP_ROOM_ORDER.get(_room_type_int(rm.get("type")), 99),
                    str(rm.get("id") or ""),
                )
            )
            type_counts: dict[int, int] = {}
            for rm in dict_rooms:
                rt = _room_type_int(rm.get("type"))
                if rt >= 0:
                    type_counts[rt] = type_counts.get(rt, 0) + 1
            type_seen: dict[int, int] = {}

            for rm in dict_rooms:
                rt = _room_type_int(rm.get("type"))
                lv = int(rm.get("level", 1) or 1)
                explicit_name = str(rm.get("name") or rm.get("roomName") or "").strip()
                if explicit_name:
                    room_name = explicit_name
                else:
                    base_name = _SPACESHIP_ROOM_NAMES.get(
                        rt, f"舱室({rm.get('type', '?')})"
                    )
                    if rt >= 0 and type_counts.get(rt, 0) > 1:
                        idx = type_seen.get(rt, 0)
                        type_seen[rt] = idx + 1
                        suffix = _ROMAN_NUMS[idx] if idx < len(_ROMAN_NUMS) else str(idx + 1)
                        room_name = f"{base_name} {suffix}"
                    else:
                        room_name = base_name
                if hub_level_from_rooms is None and (
                    rt == 0 or "总控" in room_name or "中枢" in room_name
                ):
                    hub_level_from_rooms = lv

                staff_raw = rm.get("chars") or rm.get("staff") or []
                if isinstance(staff_raw, list):
                    staff_members = [_resolve_crew_member(ch) for ch in staff_raw]
                    staff_count = len(staff_members)
                else:
                    staff_members = []
                    staff_count = int(staff_raw or 0)
                status_text = str(
                    rm.get("status")
                    or (
                        "运转中"
                        if staff_count > 0
                        else ("展示中" if rt == 3 else "空闲中")
                    )
                )
                rooms_list.append(
                    {
                        "name": room_name,
                        "level": lv,
                        "type": str(rm.get("type") if rm.get("type") is not None else "设施"),
                        "staff_count": staff_count,
                        "staff": staff_members,
                        "status": status_text,
                    }
                )

        control_level = int(
            space_raw.get("controlCenterLevel")
            or space_raw.get("level")
            or hub_level_from_rooms
            or 1
        )
        if not isinstance(rooms_raw, list) and rooms_raw:
            summary_str = str(rooms_raw)
        elif rooms_list:
            summary_str = f"中枢Lv.{control_level} · {len(rooms_list)} 舱室"
        else:
            summary_str = "0 舱室"
        spaceship = {
            "control_level": control_level,
            "rooms": rooms_list,
            "total_staff": sum(int(r.get("staff_count", 0)) for r in rooms_list),
            "summary": summary_str,
        }

        domains_raw = detail.get("domain") or detail.get("domains") or []
        domains: list[dict[str, Any]] = []
        if isinstance(domains_raw, list):
            for dm in domains_raw:
                if isinstance(dm, dict):
                    domains.append(
                        {
                            "name": str(dm.get("name") or dm.get("domainName") or "未知区域"),
                            "level": int(dm.get("level", 1) or 1),
                            "exploration": str(dm.get("exploration", dm.get("progress", "-"))),
                            "depot_level": int(dm.get("depotLevel", dm.get("settlementLevel", 1)) or 1),
                            "nodes_progress": str(
                                dm.get("collectionProgress") or dm.get("nodes") or "-"
                            ),
                        }
                    )

        monuments = _parse_monuments(detail)
        crisis = _parse_crisis(detail)

        extra_items: list[tuple[str, str]] = [
            ("开拓等级", f"Lv.{base.get('level', '?')}"),
            (
                "每日任务",
                f"{daily_mission.get('dailyActivation', 0)} / {daily_mission.get('maxDailyActivation', 100)}",
            ),
            ("干员数量", f"{len(chars)} 名"),
            ("帝江号/基建", spaceship["summary"]),
        ]

        return {
            "nickname": str(base.get("name") or "管理员"),
            "level": str(base.get("level") or "?"),
            "role_id": str(base.get("roleId") or role_id),
            "stamina": cur_stamina,
            "max_stamina": max_stamina,
            "recover_text": recover_text,
            "extra_items": extra_items,
            "chars": chars,
            "spaceship": spaceship,
            "domains": domains,
            "monuments": monuments,
            "crisis": crisis,
        }
