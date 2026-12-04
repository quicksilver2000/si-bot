"""Skland (森空岛) & Hypergryph QR login / Endfield API client."""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from typing import Any
from urllib.parse import urlencode

import aiohttp

SKLAND_APP_CODE = "4ca99fa6b56cc2ba"
DEFAULT_VNAME = "1.5.1"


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

    async def get_endfield_card(
        self,
        cred: str,
        sign_token: str,
        *,
        role_id: str,
        server_id: str,
    ) -> dict[str, Any]:
        """Fetch Endfield player detail card (stamina, level, characters)."""
        params: dict[str, Any] = {}
        if role_id:
            params["roleId"] = role_id
        if server_id:
            params["serverId"] = server_id
        extra = {"sk-game-role": f"3_{role_id}_{server_id}"} if role_id else {}

        resp = await self._signed_request(
            "GET",
            "/api/v1/game/endfield/card/detail",
            cred=cred,
            sign_token=sign_token,
            query_params=params or None,
            extra_headers=extra,
        )
        detail = (resp.get("data") or {}).get("detail") or (resp.get("data") or {})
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
        for c in chars_raw:
            char_data = c.get("charData") or c
            weapon_obj = c.get("weapon") or {}
            weapon_data = weapon_obj.get("weaponData") or weapon_obj
            rarity_raw = char_data.get("rarity", 5)
            if isinstance(rarity_raw, dict):
                rarity_val = int(rarity_raw.get("value", 5) or 5)
            else:
                rarity_val = int(rarity_raw or 5)
            chars.append(
                {
                    "name": char_data.get("name") or c.get("name") or "未知干员",
                    "level": c.get("level") or char_data.get("level") or 1,
                    "rarity": rarity_val,
                    "potential": c.get("potentialLevel", c.get("potential", 0)),
                    "weapon": weapon_data.get("name") or "-",
                }
            )

        space_raw = detail.get("spaceShip") or detail.get("spaceship") or {}
        rooms_raw = space_raw.get("rooms")
        rooms_list: list[dict[str, Any]] = []
        if isinstance(rooms_raw, list):
            for rm in rooms_raw:
                if isinstance(rm, dict):
                    staff = rm.get("chars") or rm.get("staff") or []
                    rooms_list.append(
                        {
                            "name": str(rm.get("name") or rm.get("roomName") or rm.get("type") or "舱室"),
                            "level": int(rm.get("level", 1) or 1),
                            "type": str(rm.get("type") or "设施"),
                            "staff_count": len(staff) if isinstance(staff, list) else int(staff or 0),
                            "status": str(rm.get("status") or "运转中"),
                        }
                    )
        spaceship = {
            "control_level": int(
                space_raw.get("controlCenterLevel") or space_raw.get("level") or 1
            ),
            "rooms": rooms_list,
            "total_staff": sum(int(r.get("staff_count", 0)) for r in rooms_list),
            "summary": str(rooms_raw) if not isinstance(rooms_raw, list) and rooms_raw else f"{len(rooms_list)} 舱室",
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

        monuments_raw = (
            detail.get("shadowMonument")
            or detail.get("monuments")
            or detail.get("achieve")
            or []
        )
        monuments: list[dict[str, Any]] = []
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

        crisis_raw = (
            detail.get("crisis")
            or detail.get("contingencyContract")
            or detail.get("cc")
            or []
        )
        if isinstance(crisis_raw, dict):
            crisis_raw = [crisis_raw]
        crisis: list[dict[str, Any]] = []
        if isinstance(crisis_raw, list):
            for cc in crisis_raw:
                if isinstance(cc, dict):
                    crisis.append(
                        {
                            "season_name": str(cc.get("seasonName") or cc.get("name") or "当前赛季"),
                            "max_score": int(cc.get("maxScore", cc.get("score", 0)) or 0),
                            "rank": str(cc.get("rank") or cc.get("medal") or "-"),
                            "tags_count": int(cc.get("tagsCount", len(cc.get("tags") or [])) or 0),
                            "tasks_done": int(cc.get("tasksDone", 0) or 0),
                            "tasks_total": int(cc.get("tasksTotal", 0) or 0),
                        }
                    )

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
