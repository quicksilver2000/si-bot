"""Tests for EndfieldData store, GitHub TableCfg sync compiler, and essence lookups."""

from __future__ import annotations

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
    assert stats["essence_zones"] == 1
    assert (cache_dir / "gamedata_index.json").is_file()
    assert store.find_operator("佩丽卡") is not None
    assert store.get_battle_tags()["tag_09"] == "寒冷附着"

    glorious = store.find_weapon("光荣记忆")
    assert glorious is not None
    assert glorious["id"] == "wpn_sword_0017"
    assert glorious["name"] == "光荣记忆"

    esp = store.find_weapon_essence_spots("协议手杖")
    assert esp is not None and len(esp["zones"]) == 1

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
