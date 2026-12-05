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

    graph = plan["graph"]
    layers = graph["layers"]
    assert layers[-1] == ["初级源石电池"]
    col_of = {name: c for c, col in enumerate(layers) for name in col}
    for edge in graph["edges"]:
        assert col_of[edge["from"]] < col_of[edge["to"]]


def test_production_planner_prefers_synthesis_over_phase_transmuter(tmp_path: Path) -> None:
    empty_recipes = tmp_path / "base.json"
    empty_recipes.write_text('{"machines": {}, "raw_items": ["高密碳粉", "清水"], "recipes": []}', encoding="utf-8")
    planner = ProductionPlanner(empty_recipes)
    planner.merge_recipes(
        {
            "machines": {
                "固气转化机": {"id": "transmuter_2", "power": 50, "icon_id": "item_port_phase_trans_2"},
                "天有洪炉": {"id": "xiranite_oven_1", "power": 80, "icon_id": "item_port_xiranite_oven_1"},
                "平衡炉": {"id": "magic_balancer_1", "power": 50, "icon_id": "item_port_magic_balancer_1"},
            },
            "recipes": [
                {
                    "formula_id": "liquid_transmuter_2_solid_xiranite",
                    "output": "息壤",
                    "output_qty": 1,
                    "time_sec": 2,
                    "machine": "固气转化机",
                    "machine_id": "transmuter_2",
                    "inputs": {"息壤气": 1},
                },
                {
                    "formula_id": "xiranite_oven_1",
                    "output": "息壤",
                    "output_qty": 1,
                    "time_sec": 2,
                    "machine": "天有洪炉",
                    "machine_id": "xiranite_oven_1",
                    "inputs": {"高密碳粉": 2, "清水": 1},
                },
                {
                    "formula_id": "liquid_transmuter_2_gas",
                    "output": "息壤气",
                    "output_qty": 1,
                    "time_sec": 2,
                    "machine": "固气转化机",
                    "machine_id": "transmuter_2",
                    "inputs": {"息壤": 1},
                },
                {
                    "formula_id": "ming_1",
                    "output": "明状息壤",
                    "output_qty": 1,
                    "time_sec": 10,
                    "machine": "平衡炉",
                    "machine_id": "magic_balancer_1",
                    "inputs": {"息壤": 1},
                },
                {
                    "formula_id": "hui_1",
                    "output": "晦状息壤",
                    "output_qty": 1,
                    "time_sec": 10,
                    "machine": "平衡炉",
                    "machine_id": "magic_balancer_1",
                    "inputs": {"息壤": 1},
                },
                {
                    "formula_id": "heavy_1",
                    "output": "重息壤",
                    "output_qty": 2,
                    "time_sec": 10,
                    "machine": "平衡炉",
                    "machine_id": "magic_balancer_1",
                    "inputs": {"明状息壤": 5, "晦状息壤": 5},
                },
            ],
        }
    )

    plan = planner.solve("重息壤", 12.0)
    assert not any("循环截断" in line for line in plan["tree_lines"])
    # Merged graph should keep 息壤 as a single shared node feeding 明状息壤 and 晦状息壤
    xiranite_nodes = [n for n in plan["graph"]["nodes"] if n["item"] == "息壤"]
    assert len(xiranite_nodes) == 1
    assert xiranite_nodes[0]["machine"] == "天有洪炉"
    assert abs(xiranite_nodes[0]["rate"] - 60.0) < 1e-6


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
