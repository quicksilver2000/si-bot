"""Tests for Warfarin Wiki client, turbo-stream decoder, and text formatter."""

from __future__ import annotations

import io
from pathlib import Path

import aiohttp
from aiohttp import test_utils, web
from PIL import Image

from si_bot.integrations.warfarin import (
    WarfarinWikiClient,
    decode_turbo_stream,
    format_endfield_text,
)


def _make_sample_png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGBA", (120, 180), (56, 189, 248, 220)).save(buf, format="PNG")
    return buf.getvalue()


def test_decode_turbo_stream_and_format_text() -> None:
    arr = [
        {"_1": 2, "_3": -5},
        "routes/$lang.test",
        {"_4": 5},
        "missing",
        "name",
        "祀",
    ]
    decoded = decode_turbo_stream(arr)
    assert decoded["routes/$lang.test"] == {"name": "祀"}
    assert decoded["missing"] is None

    formatted = format_endfield_text(
        "造成<#ba.crystinflict>寒冷伤害</>，攻击力<@ba.vup>+{atk_up:0%}</>，持续{duration:0}秒。",
        {"atk_up": 0.25, "duration": 10.0},
    )
    assert formatted == "造成寒冷伤害，攻击力+25%，持续10秒。"


async def test_warfarin_fetch_operator_and_weapon_detail_with_cache(tmp_path: Path) -> None:
    sample_img = _make_sample_png()
    op_index_arr = [
        {"_1": 2},
        "routes/$lang.operators._index",
        {"_3": 4},
        "data",
        {"_5": 6},
        "response",
        {"_3": 7},
        [8],
        {"_9": 10, "_11": 12, "_13": 14, "_15": 16, "_17": 18, "_19": 20},
        "slug",
        "si",
        "id",
        "chr_0036_jsspsi",
        "name",
        "祀",
        "rarity",
        6,
        "profession",
        "辅助",
        "weaponType",
        3,
    ]
    op_detail_payload = {
        "routes/$lang.operators.$slug": {
            "data": {
                "banners": [{"name": "万物更新"}],
                "comboPartners": {"p1": {"name": "莱万汀"}},
                "response": {
                    "data": {
                        "characterTable": {
                            "charId": "chr_0036_jsspsi",
                            "name": "祀",
                            "engName": "Si",
                            "rarity": 6,
                            "profession": 4,
                            "weaponType": 3,
                            "charTypeId": "Cryst",
                            "mainAttrType": 41,
                            "subAttrType": 39,
                            "department": "宏山科学院",
                            "cvName": {"zh": "测试CV"},
                            "charBattleTagIds": ["tag_1"],
                            "attributes": [
                                {
                                    "Attribute": {
                                        "attrs": [
                                            {"attrType": 0, "attrValue": 90},
                                            {"attrType": 1, "attrValue": 6000},
                                            {"attrType": 2, "attrValue": 337},
                                            {"attrType": 39, "attrValue": 127},
                                            {"attrType": 40, "attrValue": 109},
                                            {"attrType": 41, "attrValue": 195},
                                            {"attrType": 42, "attrValue": 109},
                                        ]
                                    }
                                }
                            ],
                            "profileRecord": [{"recordDesc": "【代号】祀"}],
                        },
                        "charGrowthTable": {
                            "skillGroupMap": {
                                "s0": {"skillGroupType": 0, "name": "乘兴起笔", "desc": "至多5段<#ba.cryst>寒冷</>普攻"},
                                "s1": {"skillGroupType": 1, "name": "河山共影", "desc": "施加定身"},
                            },
                            "talentNodeMap": {
                                "t1": {
                                    "passiveSkillNodeInfo": {
                                        "index": 0,
                                        "level": 2,
                                        "name": "丹青不渝",
                                        "talentEffectId": "eff_t1",
                                    }
                                }
                            },
                        },
                        "characterPotentialTable": {
                            "potentialUnlockBundle": [
                                {"level": 1, "name": "春秋作墨", "potentialEffectId": "eff_p1"}
                            ]
                        },
                        "potentialTalentEffectTable": {
                            "eff_t1": {
                                "desc": "攻击速度+{ratio:0%}",
                                "dataList": [{"attachBuff": {"blackboard": [{"key": "ratio", "value": 0.3}]}}],
                            },
                            "eff_p1": {"desc": "全队攻击力+15%", "dataList": []},
                        },
                        "spaceshipSkillTable": {
                            "ss_1_2": {"name": "点器为伥·γ", "desc": "线索收集效率提升30%"}
                        },
                        "charTagTable": {"tag_1": {"tagName": "控制"}},
                    }
                },
            }
        }
    }
    wpn_index = {
        "routes/$lang.weapons._index": {
            "data": {
                "response": {
                    "data": [
                        {
                            "id": "wpn_claym_0003",
                            "slug": "industry-01",
                            "name": "工业零点一",
                            "rarity": 4,
                            "weaponType": 3,
                            "weaponTags": ["attr_str", "attr_atk"],
                        }
                    ]
                }
            }
        }
    }
    wpn_detail = {
        "routes/$lang.weapons.$slug": {
            "data": {
                "response": {
                    "data": {
                        "weaponBasicTable": {
                            "weaponId": "wpn_claym_0003",
                            "rarity": 4,
                            "maxLv": 90,
                            "weaponType": 3,
                            "weaponSkillList": ["sk_1"],
                        },
                        "itemTable": {"name": "工业零点一", "desc": "制式重剑", "iconId": "wpn_claym_0003"},
                        "skillPatchTable": {
                            "sk_1": {
                                "SkillPatchDataBundle": [
                                    {
                                        "skillName": "力量提升",
                                        "description": "力量+{str}",
                                        "blackboard": [{"key": "str", "value": 40}],
                                    }
                                ]
                            }
                        },
                    }
                }
            }
        }
    }

    calls: list[str] = []

    async def handle_route(request: web.Request) -> web.Response:
        calls.append(request.path)
        if request.path == "/cn/operators.data":
            return web.json_response(op_index_arr)
        if request.path == "/cn/operators/si.data":
            return web.json_response(op_detail_payload)
        if request.path == "/cn/weapons.data":
            return web.json_response(wpn_index)
        if request.path == "/cn/weapons/industry-01.data":
            return web.json_response(wpn_detail)
        if request.path.endswith(".webp") or request.path.endswith(".png"):
            return web.Response(body=sample_img, content_type="image/png")
        return web.Response(status=404)

    app = web.Application()
    app.router.add_get("/{tail:.*}", handle_route)

    async with test_utils.TestServer(app) as server:
        base = str(server.make_url("")).rstrip("/")
        async with aiohttp.ClientSession() as session:
            client = WarfarinWikiClient(session, tmp_path / "cache")
            client.SITE_BASE = base  # type: ignore[misc]
            client.IMAGE_BASE_STATIC = base  # type: ignore[misc]
            client.IMAGE_BASE_ASSETS = base  # type: ignore[misc]

            res = await client.fetch_operator_detail("祀")
            assert res is not None
            op, portrait = res
            assert op["name"] == "祀"
            assert op["profession"] == "辅助"
            assert op["element"] == "寒冷"
            assert op["max_stats"]["hp"] == 6000
            assert op["talents"][0]["desc"] == "攻击速度+30%"
            assert op["potentials"][0]["name"] == "春秋作墨"
            assert op["source"] == WarfarinWikiClient.SOURCE_LABEL
            assert portrait == sample_img

            # Second call hits disk cache (0 additional HTTP calls)
            before = len(calls)
            res_cached = await client.fetch_operator_detail("祀")
            assert res_cached is not None
            assert len(calls) == before

            w_res = await client.fetch_weapon_detail("工业零点一")
            assert w_res is not None
            wpn, w_icon = w_res
            assert wpn["skills"][0]["desc"] == "力量+40"
            assert wpn["source"] == WarfarinWikiClient.SOURCE_LABEL
            assert w_icon == sample_img
