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
                    "formula_id": "formation_magic_ming_item_xiranite_ming_1",
                    "output": "明状息壤",
                    "output_qty": 1,
                    "time_sec": 10,
                    "machine": "平衡炉",
                    "machine_id": "magic_balancer_1",
                    "inputs": {"息壤": 1},
                },
                {
                    "formula_id": "formation_magic_hui_item_xiranite_hui_1",
                    "output": "晦状息壤",
                    "output_qty": 1,
                    "time_sec": 10,
                    "machine": "平衡炉",
                    "machine_id": "magic_balancer_1",
                    "inputs": {"息壤": 1},
                },
                {
                    "formula_id": "magic_balancer_1_xiranite_enr",
                    "output": "重息壤",
                    "output_qty": 2,
                    "time_sec": 10,
                    "machine": "平衡炉",
                    "machine_id": "magic_balancer_1",
                    "inputs": {"明状息壤": 5, "晦状息壤": 5},
                },
                {
                    "formula_id": "formation_magic_heng_item_xiranite_enr_heng_1",
                    "output": "衡息壤",
                    "output_qty": 1,
                    "time_sec": 2,
                    "machine": "平衡炉",
                    "machine_id": "magic_balancer_1",
                    "inputs": {"息壤": 1},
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

    ming_node = next(n for n in plan["graph"]["nodes"] if n["item"] == "明状息壤")
    hui_node = next(n for n in plan["graph"]["nodes"] if n["item"] == "晦状息壤")
    heavy_node = next(n for n in plan["graph"]["nodes"] if n["item"] == "重息壤")
    assert ming_node["machine"] == "分影明晦炉"
    assert ming_node["formation"] == "阵列·明"
    assert ming_node["formation_badge"] == "4阶·明 100%"
    assert ming_node["count"] == 4
    assert ming_node["power"] == 0
    assert abs(ming_node["gas_drive_rate"] - 24.0) < 1e-6
    assert hui_node["machine"] == "分影明晦炉"
    assert hui_node["formation_badge"] == "4阶·晦 100%"
    assert heavy_node["machine"] == "平衡炉"

    # Drive-only 息壤气 must NOT appear as a flowchart node or wire edge
    assert not any(n["item"] == "息壤气" for n in plan["graph"]["nodes"])
    assert not any(e["from"] == "息壤气" for e in plan["graph"]["edges"])

    raw_map = {r["item"]: r for r in plan["raw_inputs"]}
    assert abs(raw_map["息壤气"]["rate"] - 24.0) < 1e-6
    assert abs(raw_map["息壤气"]["drive_rate"] - 24.0) < 1e-6
    assert abs(raw_map["息壤气"]["ingredient_rate"] - 0.0) < 1e-6
    assert raw_map["息壤气"]["source_tag"] == "地图采集"
    assert plan["formation_notes"]

    # Check 2-tier (40%) formation level override: 2 shared 分影明晦炉 = 12/min 息壤气
    plan_lv2 = planner.solve("重息壤", 12.0, formation_level=2)
    ming_lv2 = next(n for n in plan_lv2["graph"]["nodes"] if n["item"] == "明状息壤")
    assert ming_lv2["formation_badge"] == "2阶·明 40%"
    assert ming_lv2["count"] == 2
    assert abs(next(r["rate"] for r in plan_lv2["raw_inputs"] if r["item"] == "息壤气") - 12.0) < 1e-6

    # Single formation (明状息壤 alone) uses 明晦炉 x4 (24/min 息壤气), 阵列·衡 uses 4 layers (80%)
    single_ming = planner.solve("明状息壤", 15.0)
    furnace_row = next(m for m in single_ming["machines"] if m["machine"] == "明晦炉")
    assert furnace_row["count"] == 4
    assert abs(furnace_row["gas_rate"] - 24.0) < 1e-6

    heng_plan = planner.solve("衡息壤", 15.0)
    heng_node = next(n for n in heng_plan["graph"]["nodes"] if n["item"] == "衡息壤")
    assert heng_node["formation_badge"] == "2阶·衡 80%"
    assert heng_node["count"] == 4
    assert abs(next(r["rate"] for r in heng_plan["raw_inputs"] if r["item"] == "息壤气") - 24.0) < 1e-6


def test_production_planner_separates_ingredient_gas_from_drive_gas(tmp_path: Path) -> None:
    base_file = tmp_path / "base.json"
    base_file.write_text('{"machines": {}, "raw_items": ["清水"], "recipes": []}', encoding="utf-8")
    planner = ProductionPlanner(base_file)
    planner.merge_recipes(
        {
            "machines": {
                "气体反应炉": {"id": "gas_reactor_1", "power": 50},
                "平衡炉": {"id": "magic_balancer_1", "power": 50},
            },
            "recipes": [
                {
                    "formula_id": "formation_magic_ming_1",
                    "output": "明状息壤",
                    "output_qty": 1,
                    "time_sec": 2,
                    "machine": "平衡炉",
                    "machine_id": "magic_balancer_1",
                    "inputs": {"息壤": 1},
                },
                {
                    "formula_id": "gas_reactor_test",
                    "output": "气态灼铜",
                    "output_qty": 1,
                    "time_sec": 2,
                    "gas_env": 3,
                    "machine": "气体反应炉",
                    "machine_id": "gas_reactor_1",
                    "inputs": {"明状息壤": 1, "息壤气": 1},
                },
            ],
        }
    )

    plan = planner.solve("气态灼铜", 30.0)
    gas_nodes = [n for n in plan["graph"]["nodes"] if n["item"] == "息壤气"]
    assert len(gas_nodes) == 1
    # Graph node rate and edge reflect ONLY the 30/min ingredient flow into 气态灼铜
    assert abs(gas_nodes[0]["rate"] - 30.0) < 1e-6
    gas_edges = [e for e in plan["graph"]["edges"] if e["from"] == "息壤气"]
    assert len(gas_edges) == 1
    assert gas_edges[0]["to"] == "气态灼铜"
    assert abs(gas_edges[0]["rate"] - 30.0) < 1e-6

    # Raw summary combines 30 ingredient + 24 furnace drive = 54/min total
    gas_raw = next(r for r in plan["raw_inputs"] if r["item"] == "息壤气")
    assert abs(gas_raw["ingredient_rate"] - 30.0) < 1e-6
    assert abs(gas_raw["drive_rate"] - 24.0) < 1e-6
    assert abs(gas_raw["rate"] - 54.0) < 1e-6


def test_production_planner_selects_highest_efficiency_stable_env_and_crop_recipe(
    tmp_path: Path,
) -> None:
    base_file = tmp_path / "base.json"
    base_file.write_text('{"machines": {}, "raw_items": ["清水"], "recipes": []}', encoding="utf-8")
    planner = ProductionPlanner(base_file)
    planner.merge_recipes(
        {
            "machines": {
                "种植机": {"id": "planter_1", "power": 20},
                "采种机": {"id": "seedcollector_1", "power": 10},
                "精炼炉": {"id": "furnance_1", "power": 5},
                "天有洪炉": {"id": "xiranite_oven_1", "power": 50},
            },
            "recipes": [
                {
                    "formula_id": "planter_grass_1",
                    "output": "锦草",
                    "output_qty": 2,
                    "time_sec": 2,
                    "machine": "种植机",
                    "machine_id": "planter_1",
                    "inputs": {"锦草种子": 1, "清水": 1},
                },
                {
                    "formula_id": "seed_grass_1",
                    "output": "锦草种子",
                    "output_qty": 1,
                    "time_sec": 2,
                    "machine": "采种机",
                    "machine_id": "seedcollector_1",
                    "inputs": {"锦草": 1},
                },
                {
                    "formula_id": "carbon_moss",
                    "output": "碳块",
                    "output_qty": 1,
                    "time_sec": 2,
                    "machine": "精炼炉",
                    "machine_id": "furnance_1",
                    "inputs": {"荞花": 1},
                },
                {
                    "formula_id": "carbon_grass",
                    "output": "碳块",
                    "output_qty": 2,
                    "time_sec": 2,
                    "machine": "精炼炉",
                    "machine_id": "furnance_1",
                    "inputs": {"锦草": 1},
                },
                {
                    "formula_id": "xiranite_normal",
                    "output": "息壤",
                    "output_qty": 1,
                    "time_sec": 2,
                    "gas_env": 0,
                    "machine": "天有洪炉",
                    "machine_id": "xiranite_oven_1",
                    "inputs": {"稳定碳块": 2, "清水": 1},
                },
                {
                    "formula_id": "xiranite_stable_env",
                    "output": "息壤",
                    "output_qty": 1,
                    "time_sec": 2,
                    "gas_env": 1,
                    "machine": "天有洪炉",
                    "machine_id": "xiranite_oven_1",
                    "inputs": {"碳块": 1, "清水": 1},
                },
                {
                    "formula_id": "dense_carbon_block",
                    "output": "稳定碳块",
                    "output_qty": 1,
                    "time_sec": 2,
                    "machine": "精炼炉",
                    "machine_id": "furnance_1",
                    "inputs": {"致密碳粉末": 1},
                },
            ],
        }
    )

    plan = planner.solve("息壤", 30.0)
    assert plan["uses_gas_env"] is True
    assert not any("稳定碳块" in n["item"] for n in plan["graph"]["nodes"])
    raw_map = {r["item"]: r["rate"] for r in plan["raw_inputs"]}
    assert raw_map == {"清水": 30.0, "锦草": 15.0}
    xiranite_node = next(n for n in plan["graph"]["nodes"] if n["item"] == "息壤")
    assert xiranite_node["env_label"] == "稳定环境"
    assert any("稳定环境" in line for line in plan["tree_lines"])
    # /配方 returns recipes sorted with highest efficiency first
    all_xiranite = planner.get_all_recipes("息壤")
    assert all_xiranite[0]["formula_id"] == "xiranite_stable_env"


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
