"""Tests for Endfield AIC production chain solver and blueprint storage."""

from __future__ import annotations

import json
from pathlib import Path

from si_bot.db import Database
from si_bot.integrations.production import ProductionPlanner


def test_production_planner_multi_tier_and_power() -> None:
    planner = ProductionPlanner(Path("data/recipes.json"))
    # 初级源石电池: 1 per 10s = 6/min per 封装机 -> 6/min needs 1 封装机
    # Inputs: 紫晶零件x5 (30/min), 源石粉末x10 (60/min)
    plan = planner.solve("小电池", 6.0)
    assert plan["target"] == "初级源石电池"
    assert plan["total_power"] > 0

    machines = {m["item"]: m for m in plan["machines"]}
    assert machines["初级源石电池"]["count"] == 1
    assert machines["紫晶零件"]["count"] == 1
    assert machines["源石粉末"]["count"] == 2

    raw_map = {r["item"]: r["rate"] for r in plan["raw_inputs"]}
    assert raw_map["紫晶矿"] == 30.0
    assert raw_map["源石矿"] == 60.0


def test_production_planner_cycle_guard(tmp_path: Path) -> None:
    cycle_file = tmp_path / "cycle.json"
    cycle_file.write_text(
        json.dumps(
            {
                "machines": {"测试机": {"power": 10}},
                "raw_items": [],
                "recipes": [
                    {
                        "output": "物品A",
                        "output_qty": 1,
                        "time_sec": 60,
                        "machine": "测试机",
                        "inputs": {"物品B": 1},
                    },
                    {
                        "output": "物品B",
                        "output_qty": 1,
                        "time_sec": 60,
                        "machine": "测试机",
                        "inputs": {"物品A": 1},
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    planner = ProductionPlanner(cycle_file)
    plan = planner.solve("物品A", 1.0)
    assert any("循环截断" in line for line in plan["tree_lines"])


async def test_blueprint_crud(tmp_path: Path) -> None:
    db = Database(tmp_path / "bp.db")
    await db.connect()
    try:
        await db.upsert_blueprint(
            group_openid="G1",
            author_openid="U1",
            name="全自动小电池",
            code="EF-BP-123456",
            description="四号谷地紧凑版",
        )
        found = await db.search_blueprints("G1", "电池")
        assert len(found) == 1
        assert found[0]["code"] == "EF-BP-123456"

        assert await db.delete_blueprint("G1", "全自动小电池") is True
        assert await db.search_blueprints("G1") == []
    finally:
        await db.close()
