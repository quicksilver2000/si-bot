"""Warfarin Wiki (warfarin.wiki/cn) client, turbo-stream decoder, and portrait fetcher."""

from __future__ import annotations

import json
import logging
import re
import time
from pathlib import Path
from typing import Any

import aiohttp

from si_bot.config import proxy_for_url

logger = logging.getLogger(__name__)

_RICH_TAG_RE = re.compile(r"</?(?:[@#][a-zA-Z0-9_.]+)?/?>")
_PLACEHOLDER_RE = re.compile(r"\{(?:(1)\s*-\s*)?([a-zA-Z0-9_]+)(?::([^}]+))?\}")
_RAW_TAG_ID_RE = re.compile(r"^tag_\d+$")

_ELEMENT_MAP = {
    "Cryst": "寒冷",
    "Fire": "灼热",
    "Natural": "自然",
    "Pulse": "电磁",
    "Physical": "物理",
}

_PROFESSION_MAP = {
    0: "近卫",
    2: "重装",
    4: "辅助",
    5: "术师",
    7: "先锋",
    8: "突击",
}

_WEAPON_TYPE_MAP = {
    0: "通用",
    1: "单手剑",
    2: "施术单元",
    3: "双手剑",
    5: "长柄武器",
    6: "手铳",
}

_MAIN_ATTR_MAP = {
    39: "力量",
    40: "敏捷",
    41: "智识",
    42: "意志",
}

_FACILITY_NAME_ALIASES: dict[str, str] = {
    "装配机": "装备原件机",
    "采矿机": "电驱矿机",
    "发电站": "热能池",
}

_ITEM_NAME_ALIASES: dict[str, str] = {
    "源石矿": "源矿",
    "初级源石电池": "低容谷地电池",
    "中级源石电池": "中容谷地电池",
    "高级源石电池": "高容谷地电池",
    "密致源石粉": "致密源石粉末",
    "铁制零件": "蓝铁零件",
    "铁制瓶": "蓝铁瓶",
    "紫晶瓶": "紫晶质瓶",
    "荞花胶囊": "荞愈胶囊",
}

_EXCLUDED_ITEM_TYPES = frozenset(
    {"系统蓝图", "STA协议模板", "配方解锁", "装备制造模板", "普通设备", "功能设备", "装备"}
)

_SKILL_ORDER: tuple[tuple[int, str], ...] = (
    (0, "普攻"),
    (1, "战技"),
    (3, "连携技"),
    (2, "终结技"),
)


def decode_turbo_stream(arr: Any) -> Any:
    """Decode React Router v7 turbo-stream `.data` array payloads into nested Python objects."""
    if not isinstance(arr, list) or not arr:
        return arr

    cache: dict[int, Any] = {}

    def _resolve(idx: Any) -> Any:
        if not isinstance(idx, int) or isinstance(idx, bool):
            return idx
        if idx < 0 or idx >= len(arr):
            return None
        if idx in cache:
            return cache[idx]

        val = arr[idx]
        if isinstance(val, list):
            out: list[Any] = []
            cache[idx] = out
            out.extend(_resolve(x) for x in val)
            return out
        if isinstance(val, dict):
            out_d: dict[Any, Any] = {}
            cache[idx] = out_d
            for k, v in val.items():
                if isinstance(k, str) and k.startswith("_") and k[1:].isdigit():
                    rk = _resolve(int(k[1:]))
                    out_d[rk] = _resolve(v)
                else:
                    out_d[k] = _resolve(v)
            return out_d

        cache[idx] = val
        return val

    return _resolve(0)


def _fmt_number(num: float) -> str:
    if abs(num - round(num)) < 1e-6:
        return str(int(round(num)))
    return f"{num:.2f}".rstrip("0").rstrip(".")


def format_endfield_text(template: str, blackboard: dict[str, Any] | None = None) -> str:
    """Format Endfield template text: substitute `{key:fmt}` placeholders and strip markup tags."""
    if not template:
        return ""
    bb = blackboard or {}
    bb_lower = {str(k).lower(): v for k, v in bb.items()}

    def _repl(match: re.Match[str]) -> str:
        complement = match.group(1) == "1"
        key = match.group(2)
        fmt = match.group(3) or ""
        if key in bb:
            val = bb[key]
        elif key.lower() in bb_lower:
            val = bb_lower[key.lower()]
        else:
            return match.group(0)
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            num = 1.0 - float(val) if complement else float(val)
            if "%" in fmt:
                pct = num * 100.0
                dec_match = re.search(r"\.(0+)%", fmt)
                if dec_match:
                    decimals = min(4, len(dec_match.group(1)))
                    return f"{pct:.{decimals}f}".rstrip("0").rstrip(".") + "%"
                return f"{_fmt_number(pct)}%"
            if fmt == "0":
                return str(int(round(num)))
            if "." in fmt:
                frac = fmt.split(".", 1)[1]
                decimals = min(4, max(1, sum(1 for c in frac if c == "0")))
                return f"{num:.{decimals}f}".rstrip("0").rstrip(".")
            return _fmt_number(num)
        return str(val)

    text = _PLACEHOLDER_RE.sub(_repl, template)
    text = _RICH_TAG_RE.sub("", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _collect_blackboard_from_effect(effect: dict[str, Any]) -> dict[str, Any]:
    bb: dict[str, Any] = {}
    for entry in effect.get("dataList") or []:
        if not isinstance(entry, dict):
            continue
        for src in (
            (entry.get("attachBuff") or {}).get("blackboard") or [],
            (entry.get("attachSkill") or {}).get("blackboard") or [],
        ):
            for item in src:
                if isinstance(item, dict) and item.get("key"):
                    k = str(item["key"])
                    val = item.get("valueStr") or item.get("value")
                    if val not in ("", None):
                        bb[k] = val
        sbm = entry.get("skillBbModifier") or {}
        if isinstance(sbm, dict) and sbm.get("bbKey"):
            bb[str(sbm["bbKey"])] = sbm.get("stringValue") or sbm.get("floatValue", 0)
        spm = entry.get("skillParamModifier") or {}
        if isinstance(spm, dict) and spm.get("modifyType"):
            p_type = int(spm.get("paramType") or 0)
            p_val = spm.get("paramValue")
            if p_val is not None:
                if p_type == 1:
                    bb["costValue"] = p_val
                elif p_type == 2:
                    bb["coolDown"] = p_val
    return bb


def _collect_blackboard_list(bb_list: list[Any]) -> dict[str, Any]:
    bb: dict[str, Any] = {}
    for item in bb_list or []:
        if isinstance(item, dict) and item.get("key"):
            val = item.get("valueStr") or item.get("value")
            if val not in ("", None):
                bb[str(item["key"])] = val
    return bb


class WarfarinWikiClient:
    """Async client for warfarin.wiki/cn structured `.data` endpoints & portrait assets."""

    SITE_BASE = "https://warfarin.wiki"
    IMAGE_BASE_STATIC = "https://static.warfarin.wiki"
    IMAGE_BASE_ASSETS = "https://assets.warfarin.wiki"
    SOURCE_LABEL = "终末地华法琳Wiki (warfarin.wiki)"
    CACHE_TTL_SEC = 7 * 86400

    def __init__(
        self,
        session: aiohttp.ClientSession,
        cache_dir: Path | str,
        *,
        proxy_url: str = "",
        direct_domains: tuple[str, ...] = (),
    ) -> None:
        self._session = session
        self.cache_dir = Path(cache_dir) / "warfarin"
        self._proxy_url = proxy_url
        self._direct_domains = direct_domains

    async def _fetch_turbo_json(self, url: str, cache_name: str) -> dict[str, Any]:
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        cache_file = self.cache_dir / cache_name
        if cache_file.is_file():
            age = time.time() - cache_file.stat().st_mtime
            if age < self.CACHE_TTL_SEC:
                return json.loads(cache_file.read_text(encoding="utf-8"))

        headers = {"User-Agent": "Mozilla/5.0 (compatible; si-bot/0.1)"}
        async with self._session.get(
            url,
            headers=headers,
            proxy=proxy_for_url(url, self._proxy_url, self._direct_domains),
            timeout=aiohttp.ClientTimeout(total=30),
        ) as resp:
            if resp.status >= 400:
                raise RuntimeError(f"Warfarin Wiki HTTP {resp.status}: {url}")
            raw_arr = await resp.json(content_type=None)

        decoded = decode_turbo_stream(raw_arr)
        cache_file.write_text(json.dumps(decoded, ensure_ascii=False), encoding="utf-8")
        return decoded

    async def _fetch_image_cached(self, urls: list[str], cache_filename: str) -> bytes | None:
        img_dir = self.cache_dir / "images"
        img_dir.mkdir(parents=True, exist_ok=True)
        cached = img_dir / cache_filename
        if cached.is_file():
            data = cached.read_bytes()
            if data:
                return data

        headers = {"User-Agent": "Mozilla/5.0 (compatible; si-bot/0.1)"}
        for url in urls:
            try:
                async with self._session.get(
                    url,
                    headers=headers,
                    proxy=proxy_for_url(url, self._proxy_url, self._direct_domains),
                    timeout=aiohttp.ClientTimeout(total=20),
                ) as resp:
                    if resp.status == 200:
                        raw = await resp.read()
                        if raw:
                            cached.write_bytes(raw)
                            return raw
            except Exception as exc:
                logger.debug("Image fetch failed (%s): %s", url, exc)
        return None

    @staticmethod
    def _extract_route_data(decoded: dict[str, Any], route_prefix: str) -> dict[str, Any]:
        for k, v in decoded.items():
            if k.startswith(route_prefix) and isinstance(v, dict):
                return v.get("data") or {}
        return {}

    async def get_operators_index(self) -> list[dict[str, Any]]:
        decoded = await self._fetch_turbo_json(
            f"{self.SITE_BASE}/cn/operators.data",
            "operators_index.json",
        )
        route_data = self._extract_route_data(decoded, "routes/$lang.operators._index")
        resp = route_data.get("response") or {}
        items = resp.get("data") or []
        return [it for it in items if isinstance(it, dict)]

    async def get_weapons_index(self) -> list[dict[str, Any]]:
        decoded = await self._fetch_turbo_json(
            f"{self.SITE_BASE}/cn/weapons.data",
            "weapons_index.json",
        )
        route_data = self._extract_route_data(decoded, "routes/$lang.weapons._index")
        resp = route_data.get("response") or {}
        items = resp.get("data") or []
        return [it for it in items if isinstance(it, dict)]

    async def get_items_index(self) -> list[dict[str, Any]]:
        decoded = await self._fetch_turbo_json(
            f"{self.SITE_BASE}/cn/items.data",
            "items_index.json",
        )
        route_data = self._extract_route_data(decoded, "routes/$lang.items._index")
        resp = route_data.get("response") or {}
        items = resp.get("data") or []
        return [it for it in items if isinstance(it, dict)]

    async def get_facilities_index(self) -> list[dict[str, Any]]:
        decoded = await self._fetch_turbo_json(
            f"{self.SITE_BASE}/cn/facilities.data",
            "facilities_index.json",
        )
        route_data = self._extract_route_data(decoded, "routes/$lang.facilities._index")
        resp = route_data.get("response") or {}
        groups = resp.get("data") or []
        entries: list[dict[str, Any]] = []
        for grp in groups:
            if not isinstance(grp, dict):
                continue
            for entry in grp.get("entries") or []:
                if isinstance(entry, dict):
                    entries.append(entry)
        return entries

    @staticmethod
    def _match_index_entry(entries: list[dict[str, Any]], query: str) -> dict[str, Any] | None:
        q = query.strip().lower()
        if not q:
            return None
        for e in entries:
            if (
                str(e.get("name", "")).lower() == q
                or str(e.get("slug", "")).lower() == q
                or str(e.get("id", "")).lower() == q
            ):
                return e
        for e in entries:
            if (
                q in str(e.get("name", "")).lower()
                or q in str(e.get("slug", "")).lower()
                or q in str(e.get("id", "")).lower()
            ):
                return e
        return None

    async def fetch_operator_detail(
        self,
        query: str,
        *,
        battle_tags: dict[str, str] | None = None,
    ) -> tuple[dict[str, Any], bytes | None] | None:
        """Fetch full operator profile, skills, talents, potentials, and portrait image."""
        index = await self.get_operators_index()
        entry = self._match_index_entry(index, query)
        if not entry:
            return None

        slug = str(entry.get("slug") or entry.get("id"))
        decoded = await self._fetch_turbo_json(
            f"{self.SITE_BASE}/cn/operators/{slug}.data",
            f"op_{slug}.json",
        )
        route_data = self._extract_route_data(decoded, "routes/$lang.operators.$slug")
        resp_obj = route_data.get("response") or {}
        data = resp_obj.get("data") or {}
        refs = resp_obj.get("refs") or {}
        ref_tags = refs.get("tagDataTable") or {}
        ct = data.get("characterTable") or {}
        cg = data.get("charGrowthTable") or {}
        pte = data.get("potentialTalentEffectTable") or {}
        skill_patch = data.get("skillPatchTable") or {}
        tag_table = data.get("charTagTable") or {}

        char_id = str(ct.get("charId") or entry.get("id") or "")
        rarity = int(ct.get("rarity") or entry.get("rarity") or 5)
        prof_id = ct.get("profession")
        profession = str(
            entry.get("profession")
            or (_PROFESSION_MAP.get(int(prof_id), str(prof_id)) if prof_id is not None else "-")
        )
        elem_code = str(ct.get("charTypeId") or entry.get("charTypeId") or "")
        element = _ELEMENT_MAP.get(elem_code, elem_code or "-")
        wtype_id = ct.get("weaponType") or entry.get("weaponType")
        weapon_type = (
            _WEAPON_TYPE_MAP.get(int(wtype_id), str(wtype_id))
            if isinstance(wtype_id, int)
            else str(wtype_id or "-")
        )

        # Max-level attributes (last entry in attributes list)
        attr_map: dict[int, float] = {}
        attrs_list = ct.get("attributes") or []
        if attrs_list:
            last_attr = (attrs_list[-1].get("Attribute") or attrs_list[-1]) if isinstance(attrs_list[-1], dict) else {}
            for row in last_attr.get("attrs") or []:
                if isinstance(row, dict) and "attrType" in row:
                    attr_map[int(row["attrType"])] = float(row.get("attrValue", 0) or 0)

        max_stats = {
            "level": int(round(attr_map.get(0, 90))),
            "hp": int(round(attr_map.get(1, 0))),
            "atk": int(round(attr_map.get(2, 0))),
            "str": int(round(attr_map.get(39, 0))),
            "agi": int(round(attr_map.get(40, 0))),
            "wisd": int(round(attr_map.get(41, 0))),
            "will": int(round(attr_map.get(42, 0))),
        }

        # Skills ordered: 普攻, 战技, 连携技, 终结技
        sg_map = cg.get("skillGroupMap") or {}
        by_type: dict[int, dict[str, Any]] = {}
        for sg in sg_map.values():
            if isinstance(sg, dict) and "skillGroupType" in sg:
                by_type[int(sg["skillGroupType"])] = sg
        skills: list[dict[str, str]] = []
        for s_type, s_label in _SKILL_ORDER:
            sg = by_type.get(s_type)
            if not sg:
                continue
            bb: dict[str, Any] = {}
            for sid in sg.get("skillIdList") or []:
                bundle = (skill_patch.get(str(sid)) or {}).get("SkillPatchDataBundle") or []
                if bundle:
                    bb.update(_collect_blackboard_list((bundle[-1] or {}).get("blackboard") or []))
            skills.append(
                {
                    "kind": s_label,
                    "name": str(sg.get("name") or s_label),
                    "desc": format_endfield_text(str(sg.get("desc") or ""), bb),
                }
            )

        # Talents: keep highest level per talent index
        talents_by_idx: dict[int, tuple[int, dict[str, str]]] = {}
        for node in (cg.get("talentNodeMap") or {}).values():
            if not isinstance(node, dict):
                continue
            p_info = node.get("passiveSkillNodeInfo") or {}
            t_name = str(p_info.get("name") or "").strip()
            if not t_name:
                continue
            t_idx = int(p_info.get("index", 0) or 0)
            t_lv = int(p_info.get("level", 1) or 1)
            eff_id = str(p_info.get("talentEffectId") or "")
            eff = pte.get(eff_id) or {}
            raw_desc = str(eff.get("desc") or p_info.get("desc") or node.get("desc") or "")
            bb = _collect_blackboard_from_effect(eff) if isinstance(eff, dict) else {}
            prev = talents_by_idx.get(t_idx)
            if prev is None or t_lv >= prev[0]:
                talents_by_idx[t_idx] = (
                    t_lv,
                    {"name": t_name, "desc": format_endfield_text(raw_desc, bb) or "详见游戏内天赋描述"},
                )
        talents = [talents_by_idx[k][1] for k in sorted(talents_by_idx.keys())]

        # Potentials 1..5
        potentials: list[dict[str, Any]] = []
        pot_bundle = (data.get("characterPotentialTable") or {}).get("potentialUnlockBundle") or []
        for p in pot_bundle:
            if not isinstance(p, dict):
                continue
            eff_id = str(p.get("potentialEffectId") or "")
            eff = pte.get(eff_id) or {}
            raw_desc = str(eff.get("desc") or p.get("desc") or "")
            bb = _collect_blackboard_from_effect(eff) if isinstance(eff, dict) else {}
            potentials.append(
                {
                    "level": int(p.get("level", 0) or 0),
                    "name": str(p.get("name") or ""),
                    "desc": format_endfield_text(raw_desc, bb) or "-",
                }
            )

        # Spaceship skills: highest level per skill group
        ss_raw = data.get("spaceshipSkillTable") or {}
        ss_dedup: dict[str, dict[str, str]] = {}
        for sk_id, sk in ss_raw.items():
            if not isinstance(sk, dict):
                continue
            base_key = str(sk_id).rsplit("_", 1)[0]
            ss_dedup[base_key] = {
                "name": str(sk.get("name") or ""),
                "desc": format_endfield_text(str(sk.get("desc") or "")),
            }
        spaceship_skills = list(ss_dedup.values())

        # Tags, faction, CV, banner, combo partners, concise bio
        btag_map = battle_tags or {}
        tags: list[str] = []
        for tid in ct.get("charBattleTagIds") or []:
            tid_s = str(tid)
            resolved = (
                btag_map.get(tid_s)
                or (ref_tags.get(tid_s) or {}).get("tagName")
                or (tag_table.get(tid_s) or {}).get("tagName")
            )
            if resolved:
                tags.append(str(resolved))
            elif tid_s and not _RAW_TAG_ID_RE.fullmatch(tid_s):
                tags.append(tid_s)
        if not tags and isinstance(tag_table, dict):
            for field in ("expertTagIds", "hobbyTagIds"):
                for tid in tag_table.get(field) or []:
                    t_obj = ref_tags.get(str(tid))
                    if (
                        isinstance(t_obj, dict)
                        and not t_obj.get("hideTag")
                        and t_obj.get("tagName")
                    ):
                        tags.append(str(t_obj["tagName"]))

        bloc_id = str(tag_table.get("blocTagId") or "")
        bloc_obj = ref_tags.get(bloc_id) if isinstance(ref_tags, dict) else None
        department = (
            str(bloc_obj["tagName"])
            if isinstance(bloc_obj, dict) and bloc_obj.get("tagName")
            else str(ct.get("department") or "终末地工业")
        )

        banners = route_data.get("banners") or []
        banner_name = str(banners[0].get("name", "")) if banners and isinstance(banners[0], dict) else ""
        partners_map = route_data.get("comboPartners") or {}
        combo_partners = [
            str(v.get("name"))
            for v in partners_map.values()
            if isinstance(v, dict) and v.get("name")
        ][:8]

        bio = ""
        records = ct.get("profileRecord") or []
        if records and isinstance(records[0], dict):
            bio = str(records[0].get("recordDesc") or "").strip()

        cv_raw = ct.get("cvName") or {}
        if isinstance(cv_raw, dict):
            cv_name = str(cv_raw.get("zh") or cv_raw.get("cn") or cv_raw.get("jp") or next(iter(cv_raw.values()), ""))
        else:
            cv_name = str(cv_raw or "")

        portrait_bytes = None
        if char_id:
            portrait_bytes = await self._fetch_image_cached(
                [
                    f"{self.IMAGE_BASE_STATIC}/v5/characterportrait/{char_id}.webp",
                    f"{self.IMAGE_BASE_ASSETS}/v5/characterportrait/{char_id}.png",
                ],
                f"{char_id}_portrait.img",
            )

        op = {
            "id": char_id,
            "slug": slug,
            "name": str(ct.get("name") or entry.get("name") or query),
            "eng_name": str(ct.get("engName") or slug),
            "rarity": rarity,
            "profession": profession,
            "element": element,
            "weapon_type": weapon_type,
            "main_attr": _MAIN_ATTR_MAP.get(int(ct.get("mainAttrType") or 0), "-"),
            "sub_attr": _MAIN_ATTR_MAP.get(int(ct.get("subAttrType") or 0), "-"),
            "department": department,
            "cv_name": cv_name,
            "banner_name": banner_name,
            "tags": tags[:6],
            "base_hp": max_stats["hp"],
            "base_atk": max_stats["atk"],
            "base_def": int(round(attr_map.get(3, 0))),
            "max_stats": max_stats,
            "skills": skills,
            "talents": talents,
            "potentials": potentials,
            "spaceship_skills": spaceship_skills,
            "combo_partners": combo_partners,
            "desc": bio,
            "source": self.SOURCE_LABEL,
        }
        return op, portrait_bytes

    async def fetch_weapon_detail(
        self, query: str
    ) -> tuple[dict[str, Any], bytes | None] | None:
        """Fetch detailed weapon stats, formatted skill passives, and icon image."""
        index = await self.get_weapons_index()
        entry = self._match_index_entry(index, query)
        if not entry:
            return None

        slug = str(entry.get("slug") or entry.get("id"))
        decoded = await self._fetch_turbo_json(
            f"{self.SITE_BASE}/cn/weapons/{slug}.data",
            f"wpn_{slug}.json",
        )
        route_data = self._extract_route_data(decoded, "routes/$lang.weapons.$slug")
        data = ((route_data.get("response") or {}).get("data")) or {}
        wb = data.get("weaponBasicTable") or {}
        it = data.get("itemTable") or {}
        skill_patch = data.get("skillPatchTable") or {}

        wid = str(wb.get("weaponId") or entry.get("id") or "")
        icon_id = str(it.get("iconId") or wid)
        wtype_id = wb.get("weaponType") or entry.get("weaponType")
        weapon_type = (
            _WEAPON_TYPE_MAP.get(int(wtype_id), str(wtype_id))
            if isinstance(wtype_id, int)
            else str(wtype_id or "-")
        )

        skills: list[dict[str, str]] = []
        for sk_id in wb.get("weaponSkillList") or []:
            bundle = (skill_patch.get(str(sk_id)) or {}).get("SkillPatchDataBundle") or []
            if not bundle:
                continue
            top = bundle[-1] or {}
            bb = _collect_blackboard_list(top.get("blackboard") or [])
            skills.append(
                {
                    "name": str(top.get("skillName") or sk_id),
                    "desc": format_endfield_text(str(top.get("description") or ""), bb),
                }
            )

        icon_bytes = None
        if icon_id:
            icon_bytes = await self._fetch_image_cached(
                [
                    f"{self.IMAGE_BASE_STATIC}/v5/itemicon/{icon_id}.webp",
                    f"{self.IMAGE_BASE_ASSETS}/v5/itemicon/{icon_id}.png",
                ],
                f"{icon_id}_icon.img",
            )

        weapon = {
            "id": wid,
            "slug": slug,
            "name": str(it.get("name") or entry.get("name") or query),
            "rarity": int(wb.get("rarity") or entry.get("rarity") or 4),
            "max_lv": int(wb.get("maxLv") or 90),
            "weapon_type": weapon_type,
            "gem_tag_key": "+".join(str(t) for t in (entry.get("weaponTags") or [])),
            "desc": format_endfield_text(str(it.get("desc") or "")),
            "skills": skills,
            "source": self.SOURCE_LABEL,
        }
        return weapon, icon_bytes

    async def fetch_operator_icon(
        self, char_id: str = "", char_name: str = ""
    ) -> bytes | None:
        """Fetch and disk-cache square operator avatar icon bytes from Warfarin CDN."""
        cid = char_id.strip()
        if not cid and char_name:
            try:
                entry = self._match_index_entry(await self.get_operators_index(), char_name)
                if entry:
                    cid = str(entry.get("id") or "").strip()
            except Exception as exc:
                logger.debug("Operator index lookup failed for %s: %s", char_name, exc)
        if not cid:
            return None
        return await self._fetch_image_cached(
            [
                f"{self.IMAGE_BASE_STATIC}/v5/charicon/icon_{cid}.webp",
                f"{self.IMAGE_BASE_ASSETS}/v5/charicon/icon_{cid}.png",
                f"{self.IMAGE_BASE_STATIC}/v5/characterportrait/{cid}.webp",
            ],
            f"{cid}_sq_icon.img",
        )

    async def fetch_weapon_icon(
        self, weapon_id: str = "", weapon_name: str = ""
    ) -> bytes | None:
        """Fetch and disk-cache weapon icon bytes from Warfarin CDN."""
        wid = weapon_id.strip()
        if not wid and weapon_name:
            try:
                entry = self._match_index_entry(await self.get_weapons_index(), weapon_name)
                if entry:
                    wid = str(entry.get("id") or "").strip()
            except Exception as exc:
                logger.debug("Weapon index lookup failed for %s: %s", weapon_name, exc)
        if not wid:
            return None
        return await self._fetch_image_cached(
            [
                f"{self.IMAGE_BASE_STATIC}/v5/itemicon/{wid}.webp",
                f"{self.IMAGE_BASE_ASSETS}/v5/itemicon/{wid}.png",
            ],
            f"{wid}_icon.img",
        )

    @staticmethod
    def _resolve_item_icon_id(
        items: list[dict[str, Any]], query: str, *, allow_facilities: bool = False
    ) -> str:
        raw_q = query.strip()
        if not raw_q:
            return ""
        queries = [raw_q.lower()]
        aliased = _ITEM_NAME_ALIASES.get(raw_q)
        if aliased:
            queries.append(aliased.lower())

        def _is_excluded(entry: dict[str, Any]) -> bool:
            if entry.get("iconCompositeId") or int(entry.get("type") or 0) == 64:
                return True
            if not allow_facilities and str(entry.get("typeName") or "") in _EXCLUDED_ITEM_TYPES:
                return True
            return False

        # 1. Exact non-blueprint / non-facility match
        for q in queries:
            for entry in items:
                if _is_excluded(entry):
                    continue
                if (
                    str(entry.get("name", "")).lower() == q
                    or str(entry.get("id", "")).lower() == q
                ):
                    return str(entry.get("iconId") or entry.get("id") or "")
        # 2. Any exact match
        for q in queries:
            for entry in items:
                if (
                    str(entry.get("name", "")).lower() == q
                    or str(entry.get("id", "")).lower() == q
                ):
                    return str(entry.get("iconId") or entry.get("id") or "")
        # 3. Filtered substring match
        for q in queries:
            for entry in items:
                if _is_excluded(entry):
                    continue
                if q in str(entry.get("name", "")).lower() or q in str(entry.get("id", "")).lower():
                    return str(entry.get("iconId") or entry.get("id") or "")
        return ""

    async def fetch_item_icon(self, item_id: str = "", item_name: str = "") -> bytes | None:
        """Fetch and disk-cache an item icon PNG/WebP from Warfarin CDN."""
        iid = item_id.strip()
        if iid:
            raw = await self._fetch_image_cached(
                [
                    f"{self.IMAGE_BASE_STATIC}/v5/itemicon/{iid}.webp",
                    f"{self.IMAGE_BASE_ASSETS}/v5/itemicon/{iid}.png",
                ],
                f"{iid}_icon.img",
            )
            if raw:
                return raw

        if item_name:
            try:
                resolved = self._resolve_item_icon_id(await self.get_items_index(), item_name)
                if resolved and resolved != iid:
                    return await self._fetch_image_cached(
                        [
                            f"{self.IMAGE_BASE_STATIC}/v5/itemicon/{resolved}.webp",
                            f"{self.IMAGE_BASE_ASSETS}/v5/itemicon/{resolved}.png",
                        ],
                        f"{resolved}_icon.img",
                    )
            except Exception as exc:
                logger.debug("Item icon index lookup failed for %s: %s", item_name, exc)
        return None

    async def fetch_facility_icon(
        self, machine_name: str = "", icon_id: str = "", machine_id: str = ""
    ) -> bytes | None:
        """Fetch and disk-cache a production facility/machine icon from Warfarin CDN."""
        candidates: list[str] = []
        target_name = _FACILITY_NAME_ALIASES.get(machine_name.strip(), machine_name.strip())

        try:
            facilities = await self.get_facilities_index()
            mid = machine_id.strip().lower()
            if mid:
                for entry in facilities:
                    if str(entry.get("id", "")).lower() == mid:
                        cid = str(entry.get("iconId") or "").strip()
                        if cid and cid not in candidates:
                            candidates.append(cid)
            for q in (target_name, machine_name.strip()):
                if not q:
                    continue
                entry = self._match_index_entry(facilities, q)
                if entry:
                    cid = str(entry.get("iconId") or "").strip()
                    if cid and cid not in candidates:
                        candidates.append(cid)
        except Exception as exc:
            logger.debug("Facility index lookup failed for %s: %s", machine_name, exc)

        if icon_id.strip() and icon_id.strip() not in candidates:
            candidates.append(icon_id.strip())

        if not candidates and (target_name or machine_name.strip()):
            try:
                items = await self.get_items_index()
                for q in (target_name, machine_name.strip()):
                    if not q:
                        continue
                    cid = self._resolve_item_icon_id(items, q, allow_facilities=True)
                    if cid and cid not in candidates:
                        candidates.append(cid)
            except Exception as exc:
                logger.debug("Facility fallback item lookup failed for %s: %s", machine_name, exc)

        for cid in candidates:
            raw = await self._fetch_image_cached(
                [
                    f"{self.IMAGE_BASE_STATIC}/v5/itemicon/{cid}.webp",
                    f"{self.IMAGE_BASE_ASSETS}/v5/itemicon/{cid}.png",
                ],
                f"{cid}_icon.img",
            )
            if raw:
                return raw
        return None
