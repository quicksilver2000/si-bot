"""Endfield AIC production chain planner & recipe solver."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any


class ProductionPlanner:
    """Recursive AIC production line solver inspired by endfield-calc and aepc."""

    def __init__(self, recipes_path: Path | str) -> None:
        self.recipes_path = Path(recipes_path)
        self.machines: dict[str, dict[str, Any]] = {}
        self.raw_items: set[str] = set()
        self.recipes: dict[str, dict[str, Any]] = {}
        self.aliases: dict[str, str] = {}
        self.load()

    def load(self) -> None:
        """Load recipes from configured path, Docker image defaults, or bundled dataset."""
        candidates = [
            self.recipes_path,
            Path("/app/defaults/recipes.json"),
            Path(__file__).resolve().parents[3] / "data" / "recipes.json",
        ]
        path = next((p for p in candidates if p.is_file()), None)
        if path is None:
            return

        data = json.loads(path.read_text(encoding="utf-8"))
        self.machines = data.get("machines") or {}
        self.raw_items = set(data.get("raw_items") or [])
        self.recipes = {}
        self.aliases = {}

        for r in data.get("recipes") or []:
            out_name = str(r["output"])
            self.recipes[out_name] = r
            self.aliases[out_name.lower()] = out_name
            for alias in r.get("aliases") or []:
                self.aliases[str(alias).lower()] = out_name

    def merge_recipes(self, extra_data: dict[str, Any] | None) -> int:
        """Merge additional recipes (e.g., synced from EndfieldData) without overwriting local ones."""
        if not extra_data:
            return 0
        added = 0
        for r in extra_data.get("recipes") or []:
            out_name = str(r.get("output") or "").strip()
            if not out_name or out_name in self.recipes:
                continue
            self.recipes[out_name] = r
            self.aliases[out_name.lower()] = out_name
            for alias in r.get("aliases") or []:
                self.aliases.setdefault(str(alias).lower(), out_name)
            added += 1
        return added

    def resolve_item(self, query: str) -> str | None:
        """Resolve exact name, alias, or substring match."""
        q = query.strip().lower()
        if not q:
            return None
        if q in self.aliases:
            return self.aliases[q]
        for key, canonical in self.aliases.items():
            if q in key:
                return canonical
        return None

    def get_recipe(self, item_name: str) -> dict[str, Any] | None:
        canonical = self.resolve_item(item_name)
        if not canonical:
            return None
        return self.recipes.get(canonical)

    def list_items(self) -> list[str]:
        return sorted(self.recipes.keys())

    def solve(self, item_query: str, target_rate_per_min: float = 6.0) -> dict[str, Any]:
        """Solve required machines, power, raw inputs, and tree view for `target_rate_per_min`."""
        target = self.resolve_item(item_query)
        if not target:
            raise KeyError(f"未找到物品配方: {item_query}")
        if target_rate_per_min <= 0:
            raise ValueError("目标速率必须大于 0")

        machine_totals: dict[tuple[str, str], float] = {}
        raw_totals: dict[str, float] = {}
        tree_lines: list[str] = []

        def _walk(item: str, rate: float, depth: int, visited: set[str]) -> None:
            indent = "  " * depth
            prefix = f"{indent}├─ " if depth > 0 else ""

            if item in self.raw_items or item not in self.recipes or item in visited:
                raw_totals[item] = raw_totals.get(item, 0.0) + rate
                tag = " [循环截断]" if item in visited else " [原料]"
                tree_lines.append(f"{prefix}{item}: {rate:.2f}/min{tag}")
                return

            recipe = self.recipes[item]
            out_qty = float(recipe.get("output_qty", 1))
            time_sec = float(recipe.get("time_sec", 2))
            rate_per_machine = (out_qty / time_sec) * 60.0
            exact_machines = rate / rate_per_machine
            machine_name = str(recipe.get("machine", "制造机"))

            key = (item, machine_name)
            machine_totals[key] = machine_totals.get(key, 0.0) + exact_machines
            tree_lines.append(
                f"{prefix}{item}: {rate:.2f}/min ({machine_name} x{exact_machines:.2f})"
            )

            next_visited = visited | {item}
            inputs: dict[str, float] = recipe.get("inputs") or {}
            for in_name, in_qty in inputs.items():
                child_rate = rate * (float(in_qty) / out_qty)
                _walk(in_name, child_rate, depth + 1, next_visited)

        _walk(target, target_rate_per_min, 0, set())

        machines_out: list[dict[str, Any]] = []
        total_power = 0
        for (item, machine_name), exact in machine_totals.items():
            count = math.ceil(exact - 1e-9)
            unit_power = int((self.machines.get(machine_name) or {}).get("power", 20))
            total_power += count * unit_power
            machines_out.append(
                {
                    "item": item,
                    "machine": machine_name,
                    "exact": exact,
                    "count": count,
                    "power": count * unit_power,
                }
            )

        raw_out = [
            {"item": name, "rate": rate}
            for name, rate in sorted(raw_totals.items(), key=lambda kv: kv[0])
        ]

        return {
            "target": target,
            "rate": target_rate_per_min,
            "machines": machines_out,
            "raw_inputs": raw_out,
            "total_power": total_power,
            "tree_lines": tree_lines,
        }
