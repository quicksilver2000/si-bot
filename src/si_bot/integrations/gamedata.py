"""EndfieldData game data loader, GitHub TableCfg compiler, and wiki/essence lookup."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from pathlib import Path
from typing import Any

import aiohttp

from si_bot.config import proxy_for_url

logger = logging.getLogger(__name__)

# EndfieldData gives every energy point group the same generic name, so resolve real map locations.
_GENERIC_ZONE_NAMES = frozenset({"", "能量淤积点", "重度能量淤积点"})
_REGION_ALIASES = {"谷地": "四号谷地"}
_KNOWN_ENERGY_POINT_NAMES: dict[str, str] = {
    "world_energy_point_group01": "四号谷地 · 枢纽区",
    "world_energy_point_group02": "四号谷地 · 源石研究园",
    "world_energy_point_group03": "四号谷地 · 矿脉源区",
    "world_energy_point_group04": "四号谷地 · 供能高地",
    "world_energy_point_group05": "武陵 · 武陵城",
    "world_energy_point_group06": "武陵 · 清波寨",
    "world_energy_point_group07": "武陵 · 首墩",
    "world_energy_point_group08": "武陵 · 试验园区",
    "world_energy_point_group09": "武陵 · 藏剑谷",
    "world_energy_point_group10": "武陵 · 应龙关",
    "world_energy_point_group11": "武陵 · 北部禁区",
    "world_energy_point_group12": "武陵 · 雪松林",
    "world_energy_point_group13": "武陵 · 祀的画",
    "world_energy_point_group14": "武陵 · 旧水坝",
}
_PLACEHOLDER_ZONE_NAME_RE = re.compile(r"^(?:.+\s*[·・]\s*)?淤积点\d*$")


def _is_placeholder_zone_name(name: str, gid: str) -> bool:
    s = name.strip()
    return s in _GENERIC_ZONE_NAMES or s == gid or bool(_PLACEHOLDER_ZONE_NAME_RE.match(s))


def _extract_zone_location_name(game_name: str, level_name: str) -> str:
    """Extract sub-area location name from WorldEnergyPointTable `gameName` or LevelDesc."""
    cleaned = game_name.strip()
    if cleaned and cleaned not in _GENERIC_ZONE_NAMES:
        stripped = re.sub(r"^(?:重度)?能量淤积点\s*[·・]\s*", "", cleaned).strip()
        if stripped:
            return stripped
    return level_name.strip()


def _zone_display_name(
    gid: str,
    base: str,
    region_raw: str,
    rand_id: str,
    *,
    location_name: str = "",
) -> str:
    """Return a real in-game energy point location name like `武陵 · 武陵城`."""
    if base and not _is_placeholder_zone_name(base, gid):
        return base.strip()
    region = region_raw.replace("刻写券", "").strip()
    region = _REGION_ALIASES.get(region, region)
    loc = location_name.strip()
    if loc:
        if region and not re.match(rf"^{re.escape(region)}(?:\s*[·・]|$)", loc):
            return f"{region} · {loc}"
        return loc
    if gid in _KNOWN_ENERGY_POINT_NAMES:
        return _KNOWN_ENERGY_POINT_NAMES[gid]
    m = re.search(r"_(\d+)$", rand_id or "") or re.search(r"(\d+)$", gid)
    num = int(m.group(1)) if m else 0
    prefix = f"{region} · " if region else ""
    return f"{prefix}淤积点{num:02d}" if num else f"{prefix}淤积点"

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


def _resolve_i18n(val: Any, i18n: dict[str, str], default: str = "") -> str:
    if isinstance(val, str):
        return val.strip() or default
    if isinstance(val, dict):
        txt = str(val.get("text") or "").strip()
        if txt:
            return txt
        tid = val.get("id")
        if tid is not None:
            resolved = i18n.get(str(tid), "").strip()
            if resolved:
                return resolved
    return default


def _extract_attr_map(char_entry: dict[str, Any]) -> dict[int, float]:
    out: dict[int, float] = {}
    attrs_wrap = char_entry.get("attributes") or []
    if not attrs_wrap:
        return out
    first = attrs_wrap[0] if isinstance(attrs_wrap, list) else {}
    inner = (first.get("Attribute") or first) if isinstance(first, dict) else {}
    for row in inner.get("attrs") or []:
        if isinstance(row, dict) and "attrType" in row:
            out[int(row["attrType"])] = float(row.get("attrValue", 0) or 0)
    return out


class EndfieldDataStore:
    """In-memory normalized store backed by cache/gamedata_index.json or seed_gamedata.json."""

    def __init__(
        self,
        cache_dir: Path | str,
        seed_path: Path | str | None = None,
        *,
        proxy_url: str = "",
        direct_domains: tuple[str, ...] = (),
    ) -> None:
        self.cache_dir = Path(cache_dir)
        self.cache_file = self.cache_dir / "gamedata_index.json"
        self.seed_path = (
            Path(seed_path)
            if seed_path is not None
            else Path(__file__).resolve().parents[3] / "data" / "seed_gamedata.json"
        )
        self._proxy_url = proxy_url
        self._direct_domains = direct_domains
        self.data: dict[str, Any] = {}
        self.load()

    def load(self) -> None:
        """Load compiled cache if available, otherwise fall back to Docker defaults or bundled seed."""
        candidates = [
            self.cache_file,
            self.seed_path,
            Path("/app/defaults/seed_gamedata.json"),
            Path(__file__).resolve().parents[3] / "data" / "seed_gamedata.json",
        ]
        target = next((p for p in candidates if p.is_file()), None)
        if target is not None:
            self.data = json.loads(target.read_text(encoding="utf-8"))
        else:
            self.data = {
                "version": "empty",
                "operators": {},
                "weapons": {},
                "equip_suits": {},
                "items": {},
                "gems": {},
                "essence_zones": [],
                "calendar_events": [],
            }

    @property
    def version(self) -> str:
        return str(self.data.get("version", "unknown"))

    def stats(self) -> dict[str, int]:
        return {
            "operators": len(self.data.get("operators") or {}),
            "weapons": len(self.data.get("weapons") or {}),
            "equip_suits": len(self.data.get("equip_suits") or {}),
            "items": len(self.data.get("items") or {}),
            "essence_zones": len(self.data.get("essence_zones") or []),
            "recipes": len((self.data.get("recipes") or {}).get("recipes") or []),
        }

    def needs_sync(self, max_age_hours: float = 24.0) -> bool:
        """Return True when compiled cache is missing, older than `max_age_hours`, or outdated."""
        if not self.cache_file.is_file():
            return True
        try:
            age_sec = time.time() - self.cache_file.stat().st_mtime
            if age_sec >= max_age_hours * 3600:
                return True
        except OSError:
            return True
        for z in self.data.get("essence_zones") or []:
            if isinstance(z, dict):
                zid = str(z.get("id") or "")
                zname = str(z.get("name") or "")
                if _is_placeholder_zone_name(zname, zid):
                    return True
        if self.version == "endfield-data-synced" and not (
            isinstance(self.data.get("gacha_pools"), dict) and self.data.get("gacha_pools")
        ):
            return True
        if self.version == "endfield-data-synced":
            recipes_block = self.data.get("recipes") or {}
            if not recipes_block.get("machines"):
                return True
            compiled_list = recipes_block.get("recipes") or []
            if compiled_list and "gas_env" not in compiled_list[0]:
                return True
            if any(
                str(r.get("formula_id") or "").startswith("formation_magic_")
                and r.get("machine_id") == "magic_balancer_1"
                for r in compiled_list
            ):
                return True
        return False

    # === Fuzzy Lookups ===

    def _fuzzy_find(
        self,
        collection: dict[str, dict[str, Any]],
        query: str,
        *,
        extra_fields: tuple[str, ...] = ("eng_name", "id"),
    ) -> dict[str, Any] | None:
        q = query.strip().lower()
        if not q:
            return None
        if q in collection:
            return collection[q]
        # Exact name/extra match first
        for item in collection.values():
            if str(item.get("name", "")).lower() == q:
                return item
            for field in extra_fields:
                if str(item.get(field, "")).lower() == q:
                    return item
        # Substring match
        for item in collection.values():
            if q in str(item.get("name", "")).lower():
                return item
            for field in extra_fields:
                if q in str(item.get(field, "")).lower():
                    return item
        return None

    def find_operator(self, query: str) -> dict[str, Any] | None:
        return self._fuzzy_find(self.data.get("operators") or {}, query)

    def find_weapon(self, query: str) -> dict[str, Any] | None:
        return self._fuzzy_find(self.data.get("weapons") or {}, query)

    def find_equip_suit(self, query: str) -> dict[str, Any] | None:
        return self._fuzzy_find(self.data.get("equip_suits") or {}, query, extra_fields=("id",))

    def find_item(self, query: str) -> dict[str, Any] | None:
        return self._fuzzy_find(self.data.get("items") or {}, query, extra_fields=("id",))

    def list_sample_names(self, key: str, limit: int = 8) -> list[str]:
        coll = self.data.get(key) or {}
        if isinstance(coll, dict):
            return [str(v.get("name", k)) for k, v in list(coll.items())[:limit]]
        return []

    def get_calendar_events(self) -> list[dict[str, Any]]:
        return list(self.data.get("calendar_events") or [])

    def get_synced_recipes(self) -> dict[str, Any] | None:
        recipes = self.data.get("recipes")
        return recipes if isinstance(recipes, dict) else None

    def get_battle_tags(self) -> dict[str, str]:
        """Return resolved combat battle tag ID -> Chinese name mapping."""
        raw = self.data.get("battle_tags")
        return {str(k): str(v) for k, v in raw.items() if v} if isinstance(raw, dict) else {}

    def get_gacha_pools(self) -> dict[str, dict[str, Any]]:
        """Return compiled gacha pool metadata keyed by `pool_id`."""
        raw = self.data.get("gacha_pools")
        return {str(k): dict(v) for k, v in raw.items() if isinstance(v, dict)} if isinstance(raw, dict) else {}

    def find_weapon_essence_spots(
        self,
        query: str,
        *,
        exclude_weapon_id: str = "",
    ) -> dict[str, Any] | None:
        """Resolve weapon's 3 essence stats, matching farming zones, and co-farmable weapons."""
        gems: dict[str, dict[str, Any]] = self.data.get("gems") or {}
        weapons: dict[str, dict[str, Any]] = self.data.get("weapons") or {}
        zones: list[dict[str, Any]] = self.data.get("essence_zones") or []

        weapon = self.find_weapon(query)
        tag_keys: list[str] = []
        title = query.strip()

        if weapon is not None:
            title = str(weapon.get("name", title))
            raw_key = str(weapon.get("gem_tag_key") or "")
            tag_keys = [t.strip() for t in raw_key.split("+") if t.strip()]
        else:
            # Allow searching directly by Chinese stat name (e.g., "力量 攻击 爆发")
            parts = [p.strip().lower() for p in query.replace("+", " ").split() if p.strip()]
            for p in parts:
                matched_id: str | None = None
                for tag_id, g_info in gems.items():
                    g_name = str(g_info.get("name", "")).lower()
                    if p == tag_id.lower() or p == g_name:
                        matched_id = tag_id
                        break
                if matched_id is None:
                    for tag_id, g_info in gems.items():
                        g_name = str(g_info.get("name", "")).lower()
                        if p in tag_id.lower() or p in g_name:
                            matched_id = tag_id
                            break
                if matched_id is not None and matched_id not in tag_keys:
                    tag_keys.append(matched_id)

        if not tag_keys:
            return None

        resolved_tags = [
            {"tag_id": t, "name": str((gems.get(t) or {}).get("name") or t)}
            for t in tag_keys
        ]
        tag_set = set(tag_keys)
        exclude_id = str((weapon or {}).get("id") or exclude_weapon_id or "")

        matched_zones: list[dict[str, Any]] = []
        for z in zones:
            zone_all = (
                set(z.get("prim_terms") or [])
                | set(z.get("sec_terms") or [])
                | set(z.get("skill_terms") or [])
            )
            if tag_set.issubset(zone_all):
                co_weapons: list[str] = []
                for w in weapons.values():
                    if exclude_id and str(w.get("id") or "") == exclude_id:
                        continue
                    w_tags = {
                        x.strip()
                        for x in str(w.get("gem_tag_key") or "").split("+")
                        if x.strip()
                    }
                    if w_tags and w_tags.issubset(zone_all):
                        co_weapons.append(str(w.get("name", w.get("id", ""))))
                zid = str(z.get("id") or "")
                zone_name = str(z.get("name") or zid or "未知淤积点")
                if _is_placeholder_zone_name(zone_name, zid):
                    # Upgrade caches synced before real location names (both generic and numbered).
                    zone_name = _zone_display_name(zid, "", "", "")
                matched_zones.append(
                    {
                        "zone_name": zone_name,
                        "co_weapons": co_weapons[:6],
                    }
                )

        return {
            "query": title,
            "weapon": weapon,
            "tags": resolved_tags,
            "zones": matched_zones,
        }

    # === Live Sync from rmxlinux/EndfieldData ===

    async def _fetch_table(
        self,
        session: aiohttp.ClientSession,
        api_base: str,
        filename: str,
        *,
        required: bool = False,
        sem: asyncio.Semaphore | None = None,
    ) -> Any:
        url = f"{api_base.rstrip('/')}/{filename}"
        accept = (
            "application/vnd.github.raw+json"
            if "api.github.com" in url
            else "application/json, */*"
        )
        headers = {
            "User-Agent": "si-bot-endfield",
            "Accept": accept,
        }
        timeout = aiohttp.ClientTimeout(total=300, sock_connect=20, sock_read=60)
        proxy = proxy_for_url(url, self._proxy_url, self._direct_domains)

        async def _once() -> Any:
            async with session.get(url, headers=headers, proxy=proxy, timeout=timeout) as resp:
                if resp.status >= 400:
                    raise RuntimeError(f"下载 {filename} 失败 (HTTP {resp.status})")
                return await resp.json(content_type=None)

        async def _run() -> Any:
            last_exc: Exception | None = None
            for attempt in range(2):
                try:
                    return await _once()
                except TimeoutError as exc:
                    last_exc = RuntimeError(
                        f"下载 {filename} 超时（请检查 OVERSEAS_PROXY 代理连接与网速）"
                    )
                    last_exc.__cause__ = exc
                except aiohttp.ClientError as exc:
                    last_exc = RuntimeError(f"下载 {filename} 网络异常: {exc}")
                    last_exc.__cause__ = exc
                except Exception as exc:
                    last_exc = exc
                    break
                if attempt == 0:
                    await asyncio.sleep(1.0)
            if required and last_exc is not None:
                raise last_exc
            if last_exc is not None:
                logger.warning("Optional table %s skipped: %s", filename, last_exc)
            return {}

        if sem is None:
            return await _run()
        async with sem:
            return await _run()

    async def sync_from_github(
        self,
        session: aiohttp.ClientSession,
        api_base: str,
    ) -> dict[str, int]:
        """Download EndfieldData TableCfg files concurrently, resolve CN i18n, and persist cache."""
        sem = asyncio.Semaphore(4)
        (
            i18n_raw,
            char_tbl,
            wpn_tbl,
            equip_tbl,
            suit_tbl,
            item_tbl,
            gem_tbl,
            gem_tag_id_tbl,
            gem_wpn_tbl,
            energy_tbl,
            energy_point_tbl,
            level_desc_tbl,
            domain_tbl,
            craft_tbl,
            building_tbl,
            battle_tag_tbl,
            gacha_char_pool_tbl,
            gacha_weapon_pool_tbl,
        ) = await asyncio.gather(
            self._fetch_table(session, api_base, "I18nTextTable_CN.json", sem=sem),
            self._fetch_table(session, api_base, "CharacterTable.json", required=True, sem=sem),
            self._fetch_table(session, api_base, "WeaponBasicTable.json", required=True, sem=sem),
            self._fetch_table(session, api_base, "EquipTable.json", sem=sem),
            self._fetch_table(session, api_base, "EquipSuitTable.json", sem=sem),
            self._fetch_table(session, api_base, "ItemTable.json", sem=sem),
            self._fetch_table(session, api_base, "GemTable.json", sem=sem),
            self._fetch_table(session, api_base, "GemTagIdTable.json", sem=sem),
            self._fetch_table(session, api_base, "GemTagKeyToWeaponTable.json", sem=sem),
            self._fetch_table(session, api_base, "WorldEnergyPointGroupTable.json", sem=sem),
            self._fetch_table(session, api_base, "WorldEnergyPointTable.json", sem=sem),
            self._fetch_table(session, api_base, "LevelDescTable.json", sem=sem),
            self._fetch_table(session, api_base, "DomainDataTable.json", sem=sem),
            self._fetch_table(session, api_base, "FactoryMachineCraftTable.json", sem=sem),
            self._fetch_table(session, api_base, "FactoryBuildingTable.json", sem=sem),
            self._fetch_table(session, api_base, "CharBattleTagTable.json", sem=sem),
            self._fetch_table(session, api_base, "GachaCharPoolTable.json", sem=sem),
            self._fetch_table(session, api_base, "GachaWeaponPoolTable.json", sem=sem),
        )
        i18n: dict[str, str] = (
            {str(k): str(v) for k, v in i18n_raw.items()}
            if isinstance(i18n_raw, dict)
            else {}
        )

        compiled = self.compile_tables(
            i18n=i18n,
            char_tbl=char_tbl,
            wpn_tbl=wpn_tbl,
            equip_tbl=equip_tbl,
            suit_tbl=suit_tbl,
            item_tbl=item_tbl,
            gem_tbl=gem_tbl,
            gem_tag_id_tbl=gem_tag_id_tbl,
            gem_wpn_tbl=gem_wpn_tbl,
            energy_tbl=energy_tbl,
            craft_tbl=craft_tbl,
            building_tbl=building_tbl,
            battle_tag_tbl=battle_tag_tbl,
            energy_point_tbl=energy_point_tbl,
            level_desc_tbl=level_desc_tbl,
            domain_tbl=domain_tbl,
            gacha_char_pool_tbl=gacha_char_pool_tbl,
            gacha_weapon_pool_tbl=gacha_weapon_pool_tbl,
        )
        # Preserve seed calendar events if compiled doesn't include any
        if not compiled.get("calendar_events"):
            compiled["calendar_events"] = self.data.get("calendar_events") or []

        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.cache_file.write_text(
            json.dumps(compiled, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        self.data = compiled
        return self.stats()

    def compile_tables(
        self,
        *,
        i18n: dict[str, str],
        char_tbl: dict[str, Any],
        wpn_tbl: dict[str, Any],
        equip_tbl: dict[str, Any],
        suit_tbl: dict[str, Any],
        item_tbl: dict[str, Any],
        gem_tbl: dict[str, Any],
        gem_tag_id_tbl: dict[str, Any],
        gem_wpn_tbl: dict[str, Any],
        energy_tbl: dict[str, Any],
        craft_tbl: dict[str, Any],
        building_tbl: dict[str, Any],
        battle_tag_tbl: dict[str, Any] | None = None,
        energy_point_tbl: dict[str, Any] | None = None,
        level_desc_tbl: dict[str, Any] | None = None,
        domain_tbl: dict[str, Any] | None = None,
        gacha_char_pool_tbl: dict[str, Any] | None = None,
        gacha_weapon_pool_tbl: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Normalize raw EndfieldData TableCfg dicts into a compact queryable index."""
        # Reverse map weapon_id -> gem_tag_key
        wpn_to_gem_key: dict[str, str] = {}
        if isinstance(gem_wpn_tbl, dict):
            for tag_key, obj in gem_wpn_tbl.items():
                if isinstance(obj, dict):
                    for wid in obj.get("list") or []:
                        wpn_to_gem_key[str(wid)] = str(tag_key)

        # Term ID -> tagId
        term_to_tag: dict[str, str] = {}
        gems_out: dict[str, dict[str, Any]] = {}
        if isinstance(gem_tbl, dict):
            for term_id, g in gem_tbl.items():
                if not isinstance(g, dict):
                    continue
                tag_id = str(g.get("tagId") or term_id)
                term_to_tag[str(term_id)] = tag_id
                gems_out[tag_id] = {
                    "term_id": str(term_id),
                    "name": _resolve_i18n(g.get("tagName"), i18n, tag_id),
                    "term_type": int(g.get("termType", 0) or 0),
                }
        if isinstance(gem_tag_id_tbl, dict):
            for tag_id, term_id in gem_tag_id_tbl.items():
                term_to_tag[str(term_id)] = str(tag_id)

        operators_out: dict[str, dict[str, Any]] = {}
        if isinstance(char_tbl, dict):
            for cid, c in char_tbl.items():
                if not isinstance(c, dict):
                    continue
                attrs = _extract_attr_map(c)
                prof = c.get("profession", 0)
                wtype = c.get("weaponType", 0)
                operators_out[cid] = {
                    "id": cid,
                    "name": _resolve_i18n(
                        c.get("name"), i18n, _resolve_i18n(c.get("engName"), i18n, cid)
                    ),
                    "eng_name": _resolve_i18n(c.get("engName"), i18n, cid),
                    "rarity": int(c.get("rarity", 5) or 5),
                    "profession": _PROFESSION_MAP.get(int(prof), str(prof))
                    if isinstance(prof, int)
                    else str(prof),
                    "weapon_type": _WEAPON_TYPE_MAP.get(int(wtype), str(wtype))
                    if isinstance(wtype, int)
                    else str(wtype),
                    "department": _resolve_i18n(c.get("department"), i18n, "终末地工业"),
                    "base_hp": int(attrs.get(1, 0)),
                    "base_atk": int(attrs.get(2, 0)),
                    "base_def": int(attrs.get(3, 0)),
                    "tags": [str(t) for t in (c.get("charTagList") or [])[:4]],
                    "desc": _resolve_i18n(c.get("charDesc") or c.get("desc"), i18n, ""),
                }

        items_out: dict[str, dict[str, Any]] = {}
        item_name_by_id: dict[str, str] = {}
        if isinstance(item_tbl, dict):
            for iid, it in item_tbl.items():
                if not isinstance(it, dict):
                    continue
                name = _resolve_i18n(it.get("name"), i18n, iid)
                item_name_by_id[iid] = name
                items_out[iid] = {
                    "id": iid,
                    "icon_id": str(it.get("iconId") or iid),
                    "name": name,
                    "rarity": int(it.get("rarity", 1) or 1),
                    "item_type": str(it.get("type", "道具")),
                    "desc": _resolve_i18n(it.get("desc") or it.get("decoDesc"), i18n, ""),
                }

        weapons_out: dict[str, dict[str, Any]] = {}
        if isinstance(wpn_tbl, dict):
            for wid, w in wpn_tbl.items():
                if not isinstance(w, dict):
                    continue
                wtype = w.get("weaponType", 0)
                weapons_out[wid] = {
                    "id": wid,
                    "name": _resolve_i18n(
                        w.get("weaponName") or w.get("name"),
                        i18n,
                        item_name_by_id.get(wid) or _resolve_i18n(w.get("engName"), i18n, wid),
                    ),
                    "eng_name": _resolve_i18n(w.get("engName"), i18n, wid),
                    "rarity": int(w.get("rarity", 4) or 4),
                    "max_lv": int(w.get("maxLv", 90) or 90),
                    "weapon_type": _WEAPON_TYPE_MAP.get(int(wtype), str(wtype))
                    if isinstance(wtype, int)
                    else str(wtype),
                    "gem_tag_key": wpn_to_gem_key.get(wid, ""),
                    "desc": _resolve_i18n(w.get("weaponDesc"), i18n, ""),
                }

        suits_out: dict[str, dict[str, Any]] = {}
        if isinstance(suit_tbl, dict):
            for sid, s in suit_tbl.items():
                if not isinstance(s, dict):
                    continue
                eq_ids = s.get("equipList") or []
                pieces: list[str] = []
                for eid in eq_ids[:8]:
                    eq = equip_tbl.get(eid) if isinstance(equip_tbl, dict) else None
                    p_name = (
                        _resolve_i18n((eq or {}).get("name"), i18n, item_name_by_id.get(eid, eid))
                        if isinstance(eq, dict)
                        else item_name_by_id.get(eid, str(eid))
                    )
                    if p_name not in pieces:
                        pieces.append(p_name)
                suits_out[sid] = {
                    "id": sid,
                    "name": _resolve_i18n(s.get("suitName") or s.get("name"), i18n, sid),
                    "pieces": pieces[:6],
                    "bonus_desc": _resolve_i18n(
                        s.get("suitDesc") or s.get("skillDesc") or s.get("desc"),
                        i18n,
                        "装备同套装多件部位可激活套装效果。",
                    ),
                }

        level_to_domain: dict[str, str] = {}
        if isinstance(domain_tbl, dict):
            for dom in domain_tbl.values():
                if not isinstance(dom, dict):
                    continue
                dname = _resolve_i18n(dom.get("domainName"), i18n, "")
                if dname:
                    for lid in dom.get("levelGroup") or []:
                        level_to_domain[str(lid)] = dname

        level_to_name: dict[str, str] = {}
        if isinstance(level_desc_tbl, dict):
            for lid, lv in level_desc_tbl.items():
                if not isinstance(lv, dict):
                    continue
                lname = _resolve_i18n(lv.get("showName") or lv.get("levelName"), i18n, "")
                if lname:
                    level_to_name[str(lid)] = lname

        group_loc_info: dict[str, tuple[str, str]] = {}
        if isinstance(energy_point_tbl, dict):
            for row in energy_point_tbl.values():
                if not isinstance(row, dict):
                    continue
                gid = str(row.get("gameGroupId") or "")
                if not gid:
                    continue
                lvl_id = str(row.get("levelId") or "")
                gname = _resolve_i18n(row.get("gameName"), i18n, "")
                loc = _extract_zone_location_name(gname, level_to_name.get(lvl_id, ""))
                dom = level_to_domain.get(lvl_id, "")
                if gid not in group_loc_info or (not group_loc_info[gid][0] and loc):
                    group_loc_info[gid] = (loc, dom)

        zones_out: list[dict[str, Any]] = []
        if isinstance(energy_tbl, dict):
            for gid, z in energy_tbl.items():
                if not isinstance(z, dict):
                    continue
                loc_name, domain_name = group_loc_info.get(gid, ("", ""))
                region_raw = domain_name or item_name_by_id.get(
                    str(z.get("gemCustomItemId") or ""), ""
                )
                zones_out.append(
                    {
                        "id": gid,
                        "name": _zone_display_name(
                            gid,
                            _resolve_i18n(z.get("gameGroupName"), i18n, gid),
                            region_raw,
                            str(z.get("gemRandId") or ""),
                            location_name=loc_name,
                        ),
                        "prim_terms": [
                            term_to_tag.get(str(t), str(t)) for t in (z.get("primAttrTermIds") or [])
                        ],
                        "sec_terms": [
                            term_to_tag.get(str(t), str(t)) for t in (z.get("secAttrTermIds") or [])
                        ],
                        "skill_terms": [
                            term_to_tag.get(str(t), str(t))
                            for t in (z.get("skillTermIds") or z.get("skillAttrTermIds") or [])
                        ],
                    }
                )

        # Compile FactoryMachineCraftTable -> ProductionPlanner recipes format
        machine_names: dict[str, str] = {}
        machines_meta: dict[str, dict[str, Any]] = {}
        if isinstance(building_tbl, dict):
            for bid, b in building_tbl.items():
                if not isinstance(b, dict):
                    continue
                bname = _resolve_i18n(b.get("name"), i18n, bid)
                machine_names[bid] = bname
                raw_power = b.get("powerConsume")
                power = int(raw_power) if raw_power is not None else 20
                icon_on_panel = str(b.get("iconOnPanel") or "")
                icon_id = (
                    f"item_{icon_on_panel[5:]}"
                    if icon_on_panel.startswith("icon_")
                    else (icon_on_panel or f"item_port_{bid}")
                )
                existing_meta = machines_meta.get(bname)
                if not existing_meta or (int(existing_meta.get("power", 0) or 0) <= 0 < power):
                    machines_meta[bname] = {
                        "id": bid,
                        "name": bname,
                        "power": power,
                        "icon_id": icon_id,
                    }

        compiled_recipes: list[dict[str, Any]] = []
        seen_formation_keys: set[tuple[str, str]] = set()
        if isinstance(craft_tbl, dict):
            for rec in craft_tbl.values():
                if not isinstance(rec, dict):
                    continue
                outcomes = rec.get("outcomes") or []
                ingredients = rec.get("ingredients") or []
                if not outcomes or not ingredients:
                    continue
                out_group = (outcomes[0] or {}).get("group") or []
                if not out_group:
                    continue
                out_id = str(out_group[0].get("id", ""))
                out_qty = int(out_group[0].get("count", 1) or 1)
                out_name = item_name_by_id.get(out_id, out_id)

                inputs_map: dict[str, int] = {}
                input_ids_map: dict[str, str] = {}
                for ing in ingredients:
                    for g in (ing or {}).get("group") or []:
                        iid = str(g.get("id", ""))
                        if iid:
                            in_name = item_name_by_id.get(iid, iid)
                            inputs_map[in_name] = int(g.get("count", 1) or 1)
                            input_ids_map[in_name] = iid
                if not inputs_map:
                    continue
                formula_id = str(rec.get("id") or "")
                mid = str(rec.get("machineId", "component_mc_1"))
                time_sec = max(1, int(rec.get("progressRound", 2) or 2))
                formation = ""
                if formula_id.startswith("formation_magic_"):
                    if formula_id.startswith("formation_magic_ming_"):
                        formation = "阵列·明"
                    elif formula_id.startswith("formation_magic_hui_"):
                        formation = "阵列·晦"
                    elif formula_id.startswith("formation_magic_heng_"):
                        formation = "阵列·衡"
                    if formation:
                        dedupe_key = (out_id, formation)
                        if dedupe_key in seen_formation_keys:
                            continue
                        seen_formation_keys.add(dedupe_key)
                    # Projected belt conversion runs via 明晦炉 (magic_spawner_1), not 平衡炉
                    mid = "magic_spawner_1"
                    time_sec = 2

                entry: dict[str, Any] = {
                    "formula_id": formula_id,
                    "output": out_name,
                    "output_id": out_id,
                    "output_qty": out_qty,
                    "time_sec": time_sec,
                    "gas_env": int(rec.get("gasEnv", 0) or 0),
                    "machine": machine_names.get(mid, mid if mid != "magic_spawner_1" else "明晦炉"),
                    "machine_id": mid,
                    "aliases": [out_id] if out_id != out_name else [],
                    "inputs": inputs_map,
                    "input_ids": input_ids_map,
                }
                if formation:
                    entry["formation"] = formation
                compiled_recipes.append(entry)

        battle_tags_out: dict[str, str] = {}
        if isinstance(battle_tag_tbl, dict):
            for tid, val in battle_tag_tbl.items():
                resolved = _resolve_i18n(val, i18n, "")
                if resolved:
                    battle_tags_out[str(tid)] = resolved

        gacha_pools_out: dict[str, dict[str, Any]] = {}
        if isinstance(gacha_char_pool_tbl, dict):
            for pid, row in gacha_char_pool_tbl.items():
                if not isinstance(row, dict):
                    continue
                up_ids = [str(x) for x in (row.get("upCharIds") or []) if x]
                up_names = [
                    str((operators_out.get(cid) or {}).get("name") or "")
                    for cid in up_ids
                    if (operators_out.get(cid) or {}).get("name")
                ]
                gacha_pools_out[str(pid)] = {
                    "id": str(pid),
                    "name": _resolve_i18n(row.get("name"), i18n, str(pid)),
                    "is_weapon": False,
                    "up_ids": up_ids,
                    "up_names": up_names,
                }
        if isinstance(gacha_weapon_pool_tbl, dict):
            for pid, row in gacha_weapon_pool_tbl.items():
                if not isinstance(row, dict):
                    continue
                up_ids = [str(x) for x in (row.get("upWeaponIds") or []) if x]
                up_names = [
                    str(
                        (weapons_out.get(wid) or {}).get("name")
                        or item_name_by_id.get(wid)
                        or ""
                    )
                    for wid in up_ids
                    if (weapons_out.get(wid) or {}).get("name") or item_name_by_id.get(wid)
                ]
                gacha_pools_out[str(pid)] = {
                    "id": str(pid),
                    "name": _resolve_i18n(row.get("name"), i18n, str(pid)),
                    "is_weapon": True,
                    "up_ids": up_ids,
                    "up_names": up_names,
                }

        return {
            "version": "endfield-data-synced",
            "operators": operators_out,
            "weapons": weapons_out,
            "equip_suits": suits_out,
            "items": items_out,
            "gems": gems_out,
            "essence_zones": zones_out,
            "battle_tags": battle_tags_out,
            "gacha_pools": gacha_pools_out,
            "recipes": {"machines": machines_meta, "recipes": compiled_recipes},
        }
