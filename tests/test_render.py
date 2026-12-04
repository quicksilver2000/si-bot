"""Tests for Pillow Endfield industrial UI card renderers."""

from __future__ import annotations

import io

from PIL import Image

from si_bot.framework.router import CommandMeta
from si_bot.render import (
    render_gacha_card,
    render_help_card,
    render_leaderboard_card,
    render_market_card,
    render_note_card,
    render_production_card,
    render_profile_card,
    render_qr_card,
    render_status_card,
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
    _assert_valid_png(
        render_gacha_card(
            "佩丽卡",
            {
                "total": 45,
                "six_count": 1,
                "avg_six": 32.0,
                "current_pity": 13,
                "luck_label": "欧皇降临",
                "six_stars": [{"char_name": "莱万汀", "cost": 32, "pool_label": "限定特许"}],
            },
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
                "machines": [{"machine": "封装机", "count": 1, "exact": 1.0, "item": "初级源石电池"}],
                "raw_inputs": [{"item": "源石矿", "rate": 60.0}],
                "tree_lines": ["初级源石电池: 6.00/min (封装机 x1.00)"],
            },
        )
    )
