"""Tests for Pillow Endfield industrial UI card renderers."""

from __future__ import annotations

import io
from pathlib import Path

from PIL import Image

from si_bot.__main__ import build_app
from si_bot.config import Settings
from si_bot.framework.router import CommandMeta
from si_bot.render import (
    render_announcement_card,
    render_calendar_card,
    render_crisis_card,
    render_domain_card,
    render_equip_card,
    render_essence_card,
    render_gacha_card,
    render_gacha_sim_card,
    render_global_gacha_card,
    render_group_admin_card,
    render_help_card,
    render_item_card,
    render_leaderboard_card,
    render_market_card,
    render_monument_card,
    render_note_card,
    render_operator_wiki_card,
    render_production_card,
    render_profile_card,
    render_puzzle_card,
    render_qr_card,
    render_spaceship_card,
    render_status_card,
    render_weapon_card,
)


def _assert_valid_png(data: bytes) -> None:
    assert data.startswith(b"\x89PNG\r\n\x1a\n")
    with Image.open(io.BytesIO(data)) as img:
        w, h = img.size
        assert w > 200 and h > 200


async def _noop(_ctx: object) -> None:
    return None


def test_all_card_renderers_produce_valid_png() -> None:
    _assert_valid_png(
        render_help_card(
            {"系统核心": [CommandMeta(name="help", handler=_noop, usage="/帮助", summary="帮助")]}
        )
    )
    _assert_valid_png(render_status_card({"uptime": "1h", "accounts": 3, "gacha_records": 120}))
    _assert_valid_png(render_qr_card("https://example.com/scan?id=1", "扫码绑定", "请扫码授权"))
    _assert_valid_png(
        render_note_card(
            "佩丽卡",
            "10001",
            150,
            240,
            "约 2小时30分 回满",
            [("每日任务", "80 / 100"), ("干员数", "12")],
        )
    )
    _assert_valid_png(
        render_profile_card(
            "佩丽卡",
            "45",
            [{"name": "莱万汀", "rarity": 6, "level": 70, "potential": 1, "weapon": "熔铸剑"}],
        )
    )
    icon_buf = io.BytesIO()
    Image.new("RGBA", (64, 64), (240, 180, 40, 255)).save(icon_buf, format="PNG")
    _assert_valid_png(
        render_gacha_card(
            "佩丽卡",
            {
                "total": 96,
                "free_count": 10,
                "six_count": 3,
                "avg_six": 28.0,
                "current_pity": 13,
                "max_pity": 80,
                "win_rate": 50.0,
                "win_count": 1,
                "win_total": 2,
                "luck_label": "欧皇降临",
                "pool_summaries": [
                    {
                        "pool_type": "E_CharacterGachaPoolType_Special",
                        "pool_label": "特许寻访",
                        "is_weapon": False,
                        "max_pity": 80,
                        "big_pity_max": 120,
                        "total": 60,
                        "free_count": 10,
                        "six_count": 2,
                        "avg_six": 25.0,
                        "current_pity": 13,
                        "latest_banner_name": "冰锋凛冽",
                        "latest_banner_pulls": 95,
                        "latest_banner_got_up": False,
                    },
                    {
                        "pool_type": "E_WeaponGachaPoolType_Special",
                        "pool_label": "限定申领",
                        "is_weapon": True,
                        "max_pity": 40,
                        "big_pity_max": 80,
                        "total": 36,
                        "free_count": 0,
                        "six_count": 1,
                        "avg_six": 22.0,
                        "current_pity": 14,
                        "latest_banner_name": "炽焰铸造",
                        "latest_banner_pulls": 36,
                        "latest_banner_got_up": True,
                    },
                ],
                "six_stars": [
                    {
                        "char_id": "chr_0005_laevatain",
                        "char_name": "莱万汀",
                        "cost": 32,
                        "is_free": False,
                        "pool_label": "特许寻访",
                        "pool_name": "熔火灼痕",
                        "banner_pull": 32,
                        "big_pity_max": 120,
                        "pity_tag": "不歪",
                        "max_pity": 80,
                        "is_weapon": False,
                    },
                    {
                        "char_id": "chr_free",
                        "char_name": "余烬",
                        "cost": 0,
                        "is_free": True,
                        "pool_label": "特许寻访",
                        "pool_name": "冰锋凛冽",
                        "banner_pull": 70,
                        "big_pity_max": 120,
                        "pity_tag": "歪",
                        "max_pity": 80,
                        "is_weapon": False,
                    },
                    {
                        "char_id": "wpn_sword_0023",
                        "char_name": "宏愿",
                        "cost": 22,
                        "is_free": False,
                        "pool_label": "限定申领",
                        "pool_name": "炽焰铸造",
                        "banner_pull": 80,
                        "big_pity_max": 80,
                        "pity_tag": "大保底",
                        "max_pity": 40,
                        "is_weapon": True,
                    },
                ],
            },
            scope_label="全卡池总览",
            icons={"chr_0005_laevatain": icon_buf.getvalue(), "wpn_sword_0023": icon_buf.getvalue()},
        )
    )
    _assert_valid_png(
        render_leaderboard_card(
            [{"nickname": "佩丽卡", "total": 45, "six_count": 1, "avg_six": 32.0}]
        )
    )
    _assert_valid_png(
        render_market_card(
            "2026-12-04",
            [
                {
                    "item_name": "协议棱柱",
                    "max_entry": {"price": 4200, "nickname": "富哥"},
                    "min_entry": {"price": 2100, "nickname": "萌新"},
                }
            ],
        )
    )
    _assert_valid_png(
        render_production_card(
            "初级源石电池",
            6.0,
            {
                "total_power": 145,
                "machines": [{"machine": "封装机", "count": 1, "exact": 1.0, "item": "初级源石电池", "power": 50}],
                "raw_inputs": [{"item": "源石矿", "rate": 60.0}],
                "tree_lines": ["初级源石电池: 6.00/min (封装机 x1.00)"],
            },
        )
    )
    _assert_valid_png(
        render_production_card(
            "重息壤",
            12.0,
            {
                "total_power": 360,
                "machines": [
                    {"machine": "平衡炉", "count": 1, "exact": 1.0, "item": "重息壤", "power": 50},
                    {"machine": "平衡炉", "count": 5, "exact": 5.0, "item": "明状息壤", "power": 250},
                ],
                "raw_inputs": [{"item": "清水", "rate": 60.0}],
                "graph": {
                    "nodes": [
                        {"item": "清水", "rate": 60.0, "kind": "raw", "machine": "", "exact": 0, "count": 0},
                        {"item": "明状息壤", "rate": 30.0, "kind": "crafted", "machine": "平衡炉", "exact": 5.0, "count": 5},
                        {"item": "重息壤", "rate": 12.0, "kind": "target", "machine": "平衡炉", "exact": 1.0, "count": 1},
                    ],
                    "edges": [
                        {"from": "清水", "to": "明状息壤", "rate": 60.0},
                        {"from": "明状息壤", "to": "重息壤", "rate": 30.0},
                    ],
                    "layers": [["清水"], ["明状息壤"], ["重息壤"]],
                },
            },
            item_icons={"重息壤": icon_buf.getvalue(), "清水": icon_buf.getvalue()},
            machine_icons={"平衡炉": icon_buf.getvalue()},
        )
    )


def test_extended_card_renderers_produce_valid_png() -> None:
    portrait_buf = io.BytesIO()
    Image.new("RGBA", (240, 320), (56, 189, 248, 200)).save(portrait_buf, format="PNG")
    sample_rgba = portrait_buf.getvalue()

    _assert_valid_png(
        render_operator_wiki_card(
            {
                "id": "chr_0036_jsspsi",
                "name": "祀",
                "eng_name": "Si",
                "rarity": 6,
                "profession": "辅助",
                "element": "寒冷",
                "weapon_type": "双手剑",
                "main_attr": "智识",
                "sub_attr": "力量",
                "department": "宏山科学院",
                "cv_name": "测试CV",
                "banner_name": "万物更新",
                "tags": ["寒冷附着", "控制"],
                "max_stats": {"level": 99, "hp": 6000, "atk": 337, "str": 127, "agi": 109, "wisd": 195, "will": 109},
                "skills": [
                    {"kind": "普攻", "name": "乘兴起笔", "desc": "至多5段寒冷伤害普通攻击。"},
                    {"kind": "战技", "name": "河山共影", "desc": "施加笔意和定身效果。"},
                ],
                "talents": [{"name": "丹青不渝", "desc": "获得攻击速度+30%，持续5秒。"}],
                "potentials": [{"level": 1, "name": "春秋作墨", "desc": "全队获得额外增益。"}],
                "spaceship_skills": [{"name": "点器为伥·γ", "desc": "线索收集效率提升30%"}],
                "combo_partners": ["莱万汀", "管理员"],
                "desc": "【代号】祀\n与宏山科学院长期保有联系的巨兽代理人。",
                "source": "终末地华法琳Wiki (warfarin.wiki)",
            },
            portrait_bytes=sample_rgba,
        )
    )
    _assert_valid_png(
        render_weapon_card(
            {
                "id": "wpn_1",
                "name": "宏愿",
                "rarity": 6,
                "weapon_type": "单手剑",
                "max_lv": 90,
                "desc": "强力单手剑",
                "skills": [{"name": "力量提升·大", "desc": "力量+120"}],
                "source": "终末地华法琳Wiki (warfarin.wiki)",
            },
            {"tags": [{"name": "力量提升"}], "zones": [{"zone_name": "枢纽区", "co_weapons": ["赤缨"]}]},
            icon_bytes=sample_rgba,
        )
    )
    _assert_valid_png(
        render_equip_card({"id": "suit_1", "name": "炽焰熔炉套装", "pieces": ["护甲", "护手"], "bonus_desc": "灼热增伤"})
    )
    _assert_valid_png(
        render_item_card(
            {"id": "it_1", "name": "初级源石电池", "rarity": 3, "item_type": "供能", "desc": "供能用电池"},
            {"output": "初级源石电池", "output_qty": 1, "time_sec": 10, "machine": "封装机", "inputs": {"紫晶零件": 5}},
        )
    )
    _assert_valid_png(
        render_essence_card(
            {"query": "宏愿", "tags": [{"name": "力量"}, {"name": "攻击"}], "zones": [{"zone_name": "枢纽区", "co_weapons": ["赤缨"]}]}
        )
    )
    _assert_valid_png(
        render_puzzle_card(
            "V40001-1",
            {
                "n": 3,
                "m": 3,
                "grid": [[1, 1, 0], [1, 2, 2], [2, 2, 0]],
                "row1": [2, 2, 2],
                "col1": [3, 3, 0],
                "placements": [
                    {"index": 1, "name": "2*2 L形", "color": "#ff6b6b", "type": 1},
                    {"index": 2, "name": "2*2 L形", "color": "#38bdf8", "type": 1},
                ],
            },
        )
    )
    _assert_valid_png(
        render_spaceship_card("佩丽卡", {"control_level": 4, "total_staff": 3, "rooms": [{"name": "制造舱", "level": 3, "staff_count": 3, "status": "运转中"}]})
    )
    _assert_valid_png(
        render_domain_card("佩丽卡", [{"name": "四号谷地", "level": 5, "depot_level": 4, "exploration": "90%", "nodes_progress": "18/20"}])
    )
    _assert_valid_png(
        render_monument_card("佩丽卡", [{"name": "影拓丰碑", "stage": "EX-1", "score": 9000, "stars": 3, "cleared": True}])
    )
    _assert_valid_png(
        render_crisis_card("佩丽卡", [{"season_name": "S1", "rank": "SSS", "max_score": 24, "tags_count": 8, "tasks_done": 5, "tasks_total": 5}])
    )
    _assert_valid_png(
        render_calendar_card([{"name": "特许寻访", "category": "卡池", "start_date": "2026-12-01", "end_date": "2026-12-21", "status": "进行中", "days_left": "剩 17 天", "progress": 0.3, "note": "UP"}])
    )
    _assert_valid_png(
        render_announcement_card([{"index": 1, "title": "维护公告", "category": "公告", "published_at": "2026-12-04", "summary": "内容", "content": "详情"}])
    )
    _assert_valid_png(
        render_announcement_card([], detail={"title": "维护公告", "category": "公告", "published_at": "2026-12-04", "content": "详情正文"})
    )
    _assert_valid_png(
        render_global_gacha_card({"users": 10, "total": 1200, "six_count": 24, "six_rate": 2.0, "avg_six": 50.0, "top_six": [{"char_name": "莱万汀", "count": 9}]})
    )
    _assert_valid_png(
        render_gacha_sim_card("佩丽卡", [{"name": "莱万汀(UP)", "rarity": 6, "is_up": True, "cost": 45}], {"pity_6": 0, "up_counter": 45, "got_up": 1, "total_pulls": 45})
    )
    _assert_valid_png(
        render_group_admin_card("GROUP_1", {"subscribe_news": True, "admin_openids": ["U1"], "disabled_categories": ["跑商拼车"]}, ["游戏百科", "跑商拼车"])
    )


async def test_full_app_help_card_renders_cleanly(tmp_path: Path) -> None:
    app = await build_app(Settings(DB_PATH=tmp_path / "help.db"))
    try:
        png = render_help_card(app.router.get_help_sections())
        _assert_valid_png(png)
        with Image.open(io.BytesIO(png)) as img:
            assert img.size[0] == 1360
            assert img.size[1] >= 800
    finally:
        await app.close()
