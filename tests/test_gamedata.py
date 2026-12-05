"""Tests for EndfieldData store, GitHub TableCfg sync compiler, and essence lookups."""

from __future__ import annotations

import os
import time
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import aiohttp
import pytest
from aiohttp import test_utils, web

from si_bot.integrations.gamedata import EndfieldDataStore


def test_seed_gamedata_lookups_and_essence_co_farm(tmp_path: Path) -> None:
    store = EndfieldDataStore(tmp_path / "cache")

    op = store.find_operator("莱万汀")
    assert op is not None
    assert op["rarity"] == 6

    wpn = store.find_weapon("宏愿")
    assert wpn is not None
    assert wpn["id"] == "wpn_sword_0023"

    suit = store.find_equip_suit("炽焰熔炉")
    assert suit is not None
    assert len(suit["pieces"]) >= 3

    item = store.find_item("源石矿")
    assert item is not None

    essence = store.find_weapon_essence_spots("协议手杖")
    assert essence is not None
    assert len(essence["tags"]) == 3
    assert len(essence["zones"]) >= 1
    co_all = [w for z in essence["zones"] for w in z["co_weapons"]]
    assert "艺术暴君" in co_all


async def test_sync_from_github_compiles_compact_cache(tmp_path: Path) -> None:
    tables = {
        "I18nTextTable_CN.json": {
            "101": "佩丽卡",
            "102": "协议手杖",
            "103": "轻超域",
            "104": "测试矿石",
            "105": "敏捷提升",
            "106": "攻击力提升",
            "107": "枢纽区测试点",
            "108": "精炼炉",
            "109": "寒冷附着",
            "110": "光荣记忆",
            "111": "暴击率提升",
            "112": "终结技充能",
            "113": "治疗加成",
            "114": "治愈",
            "115": "能量淤积点",
            "116": "重度能量淤积点·武陵城",
            "117": "武陵",
            "118": "武陵城",
        },
        "CharBattleTagTable.json": {
            "tag_09": {"id": 109, "text": ""},
        },
        "CharacterTable.json": {
            "chr_test": {
                "name": {"id": 101, "text": ""},
                "engName": {"id": 0, "text": "Perlica"},
                "rarity": 5,
                "profession": 5,
                "weaponType": 2,
                "attributes": [{"Attribute": {"attrs": [{"attrType": 1, "attrValue": 430}, {"attrType": 2, "attrValue": 34}]}}],
            }
        },
        "WeaponBasicTable.json": {
            "wpn_test": {
                "weaponName": {"id": 102, "text": ""},
                "engName": {"id": 0, "text": "Protocol Staff"},
                "rarity": 5,
                "maxLv": 90,
                "weaponType": 2,
            },
            # Real EndfieldData has no weaponName; Chinese name lives in ItemTable.json
            "wpn_sword_0017": {
                "engName": {"id": 0, "text": "Glorious Memory"},
                "rarity": 6,
                "maxLv": 90,
                "weaponType": 1,
            },
        },
        "EquipTable.json": {"eq_1": {"name": {"id": 0, "text": "轻超域护甲"}}},
        "EquipSuitTable.json": {"suit_1": {"suitName": {"id": 103, "text": ""}, "equipList": ["eq_1"]}},
        "ItemTable.json": {
            "item_ore": {"name": {"id": 104, "text": ""}, "rarity": 2, "type": "材料"},
            "wpn_sword_0017": {"name": {"id": 110, "text": ""}, "rarity": 6, "type": "武器"},
        },
        "GemTable.json": {
            "gat_agi": {"gemTermId": "gat_agi", "tagId": "attr_agi", "tagName": {"id": 105, "text": ""}, "termType": 0},
            "gat_atk": {"gemTermId": "gat_atk", "tagId": "attr_atk", "tagName": {"id": 106, "text": ""}, "termType": 1},
            "gat_cri": {"gemTermId": "gat_cri", "tagId": "attr_crirate", "tagName": {"id": 111, "text": ""}, "termType": 1},
            "gat_aheal": {"gemTermId": "gat_aheal", "tagId": "attr_heal", "tagName": {"id": 113, "text": ""}, "termType": 1},
            "gst_ult": {"gemTermId": "gst_ult", "tagId": "ult", "tagName": {"id": 112, "text": ""}, "termType": 2},
            "gst_heal": {"gemTermId": "gst_heal", "tagId": "heal", "tagName": {"id": 114, "text": ""}, "termType": 2},
        },
        "GemTagIdTable.json": {
            "attr_agi": "gat_agi",
            "attr_atk": "gat_atk",
            "attr_crirate": "gat_cri",
            "attr_heal": "gat_aheal",
            "ult": "gst_ult",
            "heal": "gst_heal",
        },
        "GemTagKeyToWeaponTable.json": {
            "attr_agi+attr_atk": {"list": ["wpn_test"]},
            "attr_agi+attr_crirate+ult": {"list": ["wpn_sword_0017"]},
        },
        "WorldEnergyPointGroupTable.json": {
            "gp_1": {
                "gameGroupName": {"id": 107, "text": ""},
                "primAttrTermIds": ["gat_agi"],
                "secAttrTermIds": ["gat_atk", "gat_cri", "gat_aheal"],
                "skillTermIds": ["gst_ult", "gst_heal"],
            },
            "world_energy_point_group05": {
                "gameGroupName": {"id": 115, "text": ""},
                "primAttrTermIds": ["gat_agi"],
                "secAttrTermIds": ["gat_atk"],
                "skillTermIds": ["gst_ult"],
            },
        },
        "WorldEnergyPointTable.json": {
            "world_energy_point05_1": {
                "gameGroupId": "world_energy_point_group05",
                "levelId": "map02_lv002",
                "gameName": {"id": 116, "text": ""},
            }
        },
        "LevelDescTable.json": {
            "map02_lv002": {"showName": {"id": 118, "text": ""}},
        },
        "DomainDataTable.json": {
            "domain_2": {
                "domainName": {"id": 117, "text": ""},
                "levelGroup": ["map02_lv002"],
            }
        },
        "FactoryBuildingTable.json": {"mc_1": {"name": {"id": 108, "text": ""}}},
        "FactoryMachineCraftTable.json": {
            "craft_1": {
                "machineId": "mc_1",
                "progressRound": 4,
                "ingredients": [{"group": [{"id": "item_ore", "count": 2}]}],
                "outcomes": [{"group": [{"id": "item_ore", "count": 1}]}],
            }
        },
    }

    async def handle_file(request: web.Request) -> web.Response:
        fname = request.match_info["fname"]
        return web.json_response(tables.get(fname, {}))

    app = web.Application()
    app.router.add_get("/TableCfg/{fname}", handle_file)

    cache_dir = tmp_path / "cache"
    store = EndfieldDataStore(cache_dir)
    async with test_utils.TestServer(app) as server:
        async with aiohttp.ClientSession() as session:
            stats = await store.sync_from_github(session, str(server.make_url("/TableCfg")))

    assert stats["operators"] == 1
    assert stats["weapons"] == 2
    assert stats["essence_zones"] == 2
    assert (cache_dir / "gamedata_index.json").is_file()
    assert store.find_operator("佩丽卡") is not None
    assert store.get_battle_tags()["tag_09"] == "寒冷附着"

    glorious = store.find_weapon("光荣记忆")
    assert glorious is not None
    assert glorious["id"] == "wpn_sword_0017"
    assert glorious["name"] == "光荣记忆"

    esp = store.find_weapon_essence_spots("协议手杖")
    assert esp is not None and len(esp["zones"]) == 2
    assert {z["zone_name"] for z in esp["zones"]} == {"枢纽区测试点", "武陵 · 武陵城"}

    esp_glorious = store.find_weapon_essence_spots("光荣记忆")
    assert esp_glorious is not None and len(esp_glorious["zones"]) == 1

    esp_heal = store.find_weapon_essence_spots("attr_agi attr_heal heal")
    assert esp_heal is not None
    assert [t["tag_id"] for t in esp_heal["tags"]] == ["attr_agi", "attr_heal", "heal"]
    assert len(esp_heal["zones"]) == 1


async def test_fetch_table_timeout_gives_descriptive_error(tmp_path: Path) -> None:
    store = EndfieldDataStore(tmp_path / "cache")
    fake_session = MagicMock(spec=aiohttp.ClientSession)
    fake_cm = MagicMock()
    fake_cm.__aenter__ = AsyncMock(side_effect=TimeoutError())
    fake_cm.__aexit__ = AsyncMock(return_value=False)
    fake_session.get.return_value = fake_cm

    with pytest.raises(RuntimeError) as exc_info:
        await store._fetch_table(
            fake_session,
            "https://raw.githubusercontent.com/rmxlinux/EndfieldData/main/TableCfg",
            "CharacterTable.json",
            required=True,
        )
    msg = str(exc_info.value)
    assert "CharacterTable.json" in msg
    assert "超时" in msg


def test_energy_point_zones_resolve_real_location_names_and_upgrade_caches(
    tmp_path: Path,
) -> None:
    """Energy point groups resolve real map locations from WorldEnergyPoint/Level/Domain tables."""
    store = EndfieldDataStore(tmp_path / "cache")
    generic = {"id": 900, "text": ""}
    compiled = store.compile_tables(
        i18n={
            "900": "能量淤积点",
            "901": "谷地刻写券",
            "902": "武陵刻写券",
            "910": "四号谷地",
            "911": "矿脉源区",
            "912": "新地区",
            "913": "重度能量淤积点·新地图",
            "914": "备用地图名",
        },
        char_tbl={},
        wpn_tbl={},
        equip_tbl={},
        suit_tbl={},
        item_tbl={
            "item_gem_stable_energy_point_tundra": {"name": {"id": 901, "text": ""}},
            "item_gem_stable_energy_point_wuling": {"name": {"id": 902, "text": ""}},
        },
        gem_tbl={},
        gem_tag_id_tbl={},
        gem_wpn_tbl={},
        energy_tbl={
            "world_energy_point_group03": {
                "gameGroupName": generic,
                "gemCustomItemId": "item_gem_stable_energy_point_tundra",
                "gemRandId": "item_gem_gold_ep_taiyuan_3",
            },
            "world_energy_point_group99": {
                "gameGroupName": generic,
                "gemCustomItemId": "item_gem_stable_energy_point_wuling",
                "gemRandId": "item_gem_gold_ep_wuling_99",
            },
            "world_energy_point_group98": {
                "gameGroupName": generic,
                "gemCustomItemId": "item_gem_stable_energy_point_wuling",
                "gemRandId": "item_gem_gold_ep_wuling_98",
            },
            "world_energy_point_group88": {
                "gameGroupName": generic,
                "gemCustomItemId": "item_gem_stable_energy_point_wuling",
                "gemRandId": "item_gem_gold_ep_wuling_8",
            },
        },
        craft_tbl={},
        building_tbl={},
        energy_point_tbl={
            "world_energy_point03_1": {
                "gameGroupId": "world_energy_point_group03",
                "levelId": "map01_lv006",
                "gameName": {"id": 900, "text": ""},
            },
            "world_energy_point99_1": {
                "gameGroupId": "world_energy_point_group99",
                "levelId": "map03_lv001",
                "gameName": {"id": 913, "text": ""},
            },
            "world_energy_point98_1": {
                "gameGroupId": "world_energy_point_group98",
                "levelId": "map02_lv999",
                "gameName": {"id": 900, "text": ""},
            },
        },
        level_desc_tbl={
            "map01_lv006": {"showName": {"id": 911, "text": ""}},
            "map02_lv999": {"showName": {"id": 914, "text": ""}},
        },
        domain_tbl={
            "domain_1": {"domainName": {"id": 910, "text": ""}, "levelGroup": ["map01_lv006"]},
            "domain_3": {"domainName": {"id": 912, "text": ""}, "levelGroup": ["map03_lv001"]},
        },
    )
    names = {z["id"]: z["name"] for z in compiled["essence_zones"]}
    assert names["world_energy_point_group03"] == "四号谷地 · 矿脉源区"
    assert names["world_energy_point_group99"] == "新地区 · 新地图"
    assert names["world_energy_point_group98"] == "武陵 · 备用地图名"
    assert names["world_energy_point_group88"] == "武陵 · 淤积点08"

    # Caches synced earlier (holding generic OR numbered placeholder names) upgrade on lookup.
    store.data = {
        "gems": {"attr_agi": {"name": "敏捷提升"}},
        "weapons": {},
        "essence_zones": [
            {"id": "world_energy_point_group05", "name": "武陵 · 淤积点01", "prim_terms": ["attr_agi"]},
            {"id": "world_energy_point_group07", "name": "武陵 · 淤积点03", "prim_terms": ["attr_agi"]},
            {"id": "world_energy_point_group12", "name": "武陵 · 淤积点08", "prim_terms": ["attr_agi"]},
            {"id": "world_energy_point_group03", "name": "能量淤积点", "prim_terms": ["attr_agi"]},
        ],
    }
    res = store.find_weapon_essence_spots("敏捷提升")
    assert res is not None
    zone_names = [z["zone_name"] for z in res["zones"]]
    assert zone_names == [
        "武陵 · 武陵城",
        "武陵 · 首墩",
        "武陵 · 雪松林",
        "四号谷地 · 矿脉源区",
    ]


def test_dynamic_table_overrides_known_zone_name_when_renamed_and_needs_sync(tmp_path: Path) -> None:
    """Dynamic EndfieldData tables override static fallback names, and needs_sync tracks freshness."""
    store = EndfieldDataStore(tmp_path / "cache")
    assert store.needs_sync() is True

    compiled = store.compile_tables(
        i18n={
            "900": "能量淤积点",
            "901": "武陵",
            "902": "能量淤积点·新武陵城",
        },
        char_tbl={},
        wpn_tbl={},
        equip_tbl={},
        suit_tbl={},
        item_tbl={},
        gem_tbl={},
        gem_tag_id_tbl={},
        gem_wpn_tbl={},
        energy_tbl={
            "world_energy_point_group05": {"gameGroupName": {"id": 900, "text": ""}},
        },
        craft_tbl={},
        building_tbl={},
        energy_point_tbl={
            "world_energy_point05_1": {
                "gameGroupId": "world_energy_point_group05",
                "levelId": "map02_lv002",
                "gameName": {"id": 902, "text": ""},
            }
        },
        level_desc_tbl={},
        domain_tbl={
            "domain_2": {"domainName": {"id": 901, "text": ""}, "levelGroup": ["map02_lv002"]},
        },
    )
    assert compiled["essence_zones"][0]["name"] == "武陵 · 新武陵城"

    store.cache_dir.mkdir(parents=True, exist_ok=True)
    store.cache_file.write_text("{}", encoding="utf-8")
    store.data = {"essence_zones": [{"id": "world_energy_point_group05", "name": "武陵 · 武陵城"}]}
    assert store.needs_sync(max_age_hours=24) is False

    # Stale placeholder zone name triggers startup sync even when file is fresh
    store.data = {"essence_zones": [{"id": "world_energy_point_group05", "name": "武陵 · 淤积点01"}]}
    assert store.needs_sync(max_age_hours=24) is True

    # Old cache mtime triggers startup sync
    store.data = {"essence_zones": [{"id": "world_energy_point_group05", "name": "武陵 · 武陵城"}]}
    old_ts = time.time() - 25 * 3600
    os.utime(store.cache_file, (old_ts, old_ts))
    assert store.needs_sync(max_age_hours=24) is True


def test_compile_tables_builds_gacha_pool_up_metadata(tmp_path: Path) -> None:
    store = EndfieldDataStore(tmp_path / "cache")
    compiled = store.compile_tables(
        i18n={"1": "莱万汀", "2": "熔铸", "3": "熔火灼痕", "4": "炽焰铸造"},
        char_tbl={"chr_0005_laevatain": {"name": {"id": 1, "text": ""}}},
        wpn_tbl={"wpn_sword_0023": {"weaponName": {"id": 2, "text": ""}}},
        equip_tbl={},
        suit_tbl={},
        item_tbl={},
        gem_tbl={},
        gem_tag_id_tbl={},
        gem_wpn_tbl={},
        energy_tbl={},
        craft_tbl={},
        building_tbl={},
        gacha_char_pool_tbl={
            "special_1_0_1": {
                "name": {"id": 3, "text": ""},
                "upCharIds": ["chr_0005_laevatain"],
            }
        },
        gacha_weapon_pool_tbl={
            "weponbox_1_0_1": {
                "name": {"id": 4, "text": ""},
                "upWeaponIds": ["wpn_sword_0023"],
            }
        },
    )
    pools = compiled["gacha_pools"]
    assert pools["special_1_0_1"] == {
        "id": "special_1_0_1",
        "name": "熔火灼痕",
        "is_weapon": False,
        "up_ids": ["chr_0005_laevatain"],
        "up_names": ["莱万汀"],
    }
    assert pools["weponbox_1_0_1"] == {
        "id": "weponbox_1_0_1",
        "name": "炽焰铸造",
        "is_weapon": True,
        "up_ids": ["wpn_sword_0023"],
        "up_names": ["熔铸"],
    }
