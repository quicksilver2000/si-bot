"""Endfield AIC production chain planner & whole-chain efficiency solver."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

_PHASE_CONVERSION_MACHINES = frozenset({"液气转化机", "固气转化机", "拆解机"})
_ENV_LABELS: dict[int, str] = {
    1: "稳定环境",
    3: "特殊气体环境",
}

GAS_PER_FURNACE_PER_MIN = 6.0
GAS_SOURCE_ITEM = "息壤气"
GAS_SOURCE_ITEM_ID = "item_gas_xiranite"
GAS_RAW_ITEMS = frozenset({"息壤气", "惰性气体"})

FORMATION_SPECS: dict[str, dict[str, Any]] = {
    "阵列·明": {
        "short": "明",
        "max_level": 4,
        "probs": {1: 0.20, 2: 0.40, 3: 0.60, 4: 1.00},
        "layers_mult": 1,
    },
    "阵列·晦": {
        "short": "晦",
        "max_level": 4,
        "probs": {1: 0.20, 2: 0.40, 3: 0.60, 4: 1.00},
        "layers_mult": 1,
    },
    "阵列·衡": {
        "short": "衡",
        "max_level": 2,
        "probs": {1: 0.40, 2: 0.80},
        "layers_mult": 2,
    },
}


def gas_env_label(gas_env: int | None) -> str:
    """Return human-readable Endfield atmospheric environment tag for a recipe."""
    val = int(gas_env or 0)
    if val <= 0:
        return ""
    return _ENV_LABELS.get(val, "气体环境")


def _raw_material_weight(item_name: str) -> float:
    """Heuristic scarcity weight per 1/min of base input (gas wells > ores > crops > fluids)."""
    if item_name in GAS_RAW_ITEMS:
        return 4.0
    if item_name in {"清水", "污水", "沉积酸"}:
        return 0.5
    if item_name.endswith("矿") or item_name.endswith("矿石"):
        return 3.0
    return 1.0


def _is_dismantler(rec: dict[str, Any]) -> bool:
    mid = str(rec.get("machine_id") or "")
    mname = str(rec.get("machine") or "")
    return mid.startswith("dismantler") or mname == "拆解机"


def _formation_from_formula_id(formula_id: str) -> str:
    if formula_id.startswith("formation_magic_ming_"):
        return "阵列·明"
    if formula_id.startswith("formation_magic_hui_"):
        return "阵列·晦"
    if formula_id.startswith("formation_magic_heng_"):
        return "阵列·衡"
    return ""


def _normalize_formation_recipe(rec: dict[str, Any]) -> dict[str, Any]:
    """Remap Hypergryph's placeholder `magic_balancer_1` on `formation_magic_*` crafts to `明晦炉`."""
    fid = str(rec.get("formula_id") or "")
    if not fid.startswith("formation_magic_"):
        return rec
    formation = str(rec.get("formation") or _formation_from_formula_id(fid))
    if rec.get("machine_id") == "magic_spawner_1" and rec.get("formation") == formation:
        return rec
    out = dict(rec)
    out["machine_id"] = "magic_spawner_1"
    out["machine"] = "明晦炉"
    out["time_sec"] = 2
    if formation:
        out["formation"] = formation
    return out


def _recipe_sort_key(rec: dict[str, Any]) -> tuple[int, int, float, str]:
    """Static fallback preference before whole-chain efficiency scoring."""
    mid = str(rec.get("machine_id") or "")
    mname = str(rec.get("machine") or "")
    is_dismantler = 1 if _is_dismantler(rec) else 0
    is_transmuter = (
        1
        if (mid.startswith("transmuter") or mname in _PHASE_CONVERSION_MACHINES)
        else 0
    )
    out_qty = max(1.0, float(rec.get("output_qty", 1) or 1))
    time_sec = max(1.0, float(rec.get("time_sec", 2) or 2))
    return (is_dismantler, is_transmuter, -(out_qty / time_sec), str(rec.get("formula_id") or mname))


class ProductionPlanner:
    """Recursive AIC production line solver with whole-chain efficiency optimization."""

    def __init__(self, recipes_path: Path | str) -> None:
        self.recipes_path = Path(recipes_path)
        self.machines: dict[str, dict[str, Any]] = {}
        self.raw_items: set[str] = set()
        self.crop_raw_items: set[str] = set()
        self.gas_raw_items: set[str] = set(GAS_RAW_ITEMS)
        self.recipes: dict[str, dict[str, Any]] = {}
        self.recipes_by_output: dict[str, list[dict[str, Any]]] = {}
        self._local_outputs: set[str] = set()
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
        self.crop_raw_items = set()
        self.recipes = {}
        self.recipes_by_output = {}
        self._local_outputs = set()
        self.aliases = {}

        for r in data.get("recipes") or []:
            out_name = str(r["output"])
            self._local_outputs.add(out_name)
            self.recipes[out_name] = r
            self.recipes_by_output.setdefault(out_name, []).append(r)
            self.aliases[out_name.lower()] = out_name
            for alias in r.get("aliases") or []:
                self.aliases[str(alias).lower()] = out_name

    def merge_recipes(self, extra_data: dict[str, Any] | None) -> int:
        """Merge synced recipes and rank each output's crafts by whole-chain efficiency."""
        if not extra_data:
            return 0
        for mname, meta in (extra_data.get("machines") or {}).items():
            if isinstance(meta, dict):
                if meta.get("id") in ("magic_spawner_1", "magic_spawner_2"):
                    fixed = dict(meta)
                    fixed["power"] = 0
                    self.machines[str(mname)] = fixed
                else:
                    self.machines.setdefault(str(mname), dict(meta))

        self.machines.setdefault(
            "明晦炉",
            {
                "id": "magic_spawner_1",
                "name": "明晦炉",
                "power": 0,
                "icon_id": "item_port_magic_spawner_1",
            },
        )
        self.machines.setdefault(
            "分影明晦炉",
            {
                "id": "magic_spawner_2",
                "name": "分影明晦炉",
                "power": 0,
                "icon_id": "item_port_magic_spawner_2",
            },
        )

        grouped: dict[str, list[dict[str, Any]]] = {}
        seen_formation: set[tuple[str, str]] = set()
        for raw_r in extra_data.get("recipes") or []:
            r = _normalize_formation_recipe(raw_r)
            out_name = str(r.get("output") or "").strip()
            if not out_name or out_name in self._local_outputs:
                continue
            formation = str(r.get("formation") or "")
            if formation:
                fkey = (out_name, formation)
                if fkey in seen_formation:
                    continue
                seen_formation.add(fkey)
                self.machines.setdefault(
                    "明晦炉",
                    {
                        "id": "magic_spawner_1",
                        "name": "明晦炉",
                        "power": 0,
                        "icon_id": "item_port_magic_spawner_1",
                    },
                )
            grouped.setdefault(out_name, []).append(r)

        added = 0
        for out_name, candidates in grouped.items():
            non_dismantler = [c for c in candidates if not _is_dismantler(c)]
            filtered = non_dismantler or candidates
            sorted_cands = sorted(filtered, key=_recipe_sort_key)
            if out_name not in self.recipes:
                added += 1
            self.recipes_by_output[out_name] = sorted_cands
            self.recipes[out_name] = sorted_cands[0]
            self.aliases.setdefault(out_name.lower(), out_name)
            for rec in sorted_cands:
                for alias in rec.get("aliases") or []:
                    self.aliases.setdefault(str(alias).lower(), out_name)
            # Renewable planter crops (锦草, 芽针, 荞花, etc.) act as base inputs downstream
            if all(
                str(c.get("machine_id") or "") == "planter_1"
                or str(c.get("machine") or "") == "种植机"
                for c in filtered
            ):
                self.crop_raw_items.add(out_name)

        # Re-rank all merged candidate lists using full-chain cost evaluation
        memo: dict[str, tuple[tuple[float, float, float, int, int, str], dict[str, Any]]] = {}
        for out_name in grouped:
            ranked = self._rank_candidates(out_name, set(), memo)
            if ranked:
                self.recipes_by_output[out_name] = [rec for _, rec in ranked]
                self.recipes[out_name] = ranked[0][1]

        return added

    def _evaluate_recipe_cost(
        self,
        rec: dict[str, Any],
        visited: set[str],
        memo: dict[str, tuple[tuple[float, float, float, int, int, str], dict[str, Any]]],
    ) -> tuple[float, float, float, int, int, str] | None:
        out_qty = max(1.0, float(rec.get("output_qty", 1) or 1))
        time_sec = max(1.0, float(rec.get("time_sec", 2) or 2))
        m_rate = (out_qty / time_sec) * 60.0
        m_exact = 1.0 / m_rate
        m_name = str(rec.get("machine") or "制造机")
        unit_pwr = float((self.machines.get(m_name) or {}).get("power", 20))

        weighted_raw = 0.0
        tot_machines = m_exact
        tot_power = m_exact * unit_pwr
        max_depth = 1

        inputs: dict[str, float] = rec.get("inputs") or {}
        for in_name, in_qty in inputs.items():
            if in_name in visited:
                return None
            need = float(in_qty) / out_qty
            if (
                in_name in self.raw_items
                or in_name in self.crop_raw_items
                or in_name in self.gas_raw_items
                or in_name not in self.recipes_by_output
            ):
                weighted_raw += need * _raw_material_weight(in_name)
                continue
            best = self._best_recipe_with_cost(in_name, visited, memo)
            if best is None:
                return None
            sub_cost, _ = best
            weighted_raw += need * sub_cost[0]
            tot_machines += need * sub_cost[1]
            tot_power += need * sub_cost[2]
            max_depth = max(max_depth, 1 + sub_cost[3])

        gas_env = int(rec.get("gas_env", 0) or 0)
        return (
            round(weighted_raw, 4),
            round(tot_machines, 4),
            round(tot_power, 2),
            max_depth,
            0 if gas_env > 0 else 1,
            str(rec.get("formula_id") or m_name),
        )

    def _rank_candidates(
        self,
        item: str,
        visited: set[str],
        memo: dict[str, tuple[tuple[float, float, float, int, int, str], dict[str, Any]]],
    ) -> list[tuple[tuple[float, float, float, int, int, str], dict[str, Any]]]:
        candidates = self.recipes_by_output.get(item)
        if not candidates and item in self.recipes:
            candidates = [self.recipes[item]]
        if not candidates:
            return []

        next_visited = visited | {item}
        scored: list[tuple[tuple[float, float, float, int, int, str], dict[str, Any]]] = []
        had_cycle = False
        for rec in candidates:
            cost = self._evaluate_recipe_cost(rec, next_visited, memo)
            if cost is None:
                had_cycle = True
                continue
            scored.append((cost, rec))

        scored.sort(key=lambda pair: pair[0])
        if scored and not had_cycle and not visited:
            memo[item] = scored[0]
        return scored

    def _best_recipe_with_cost(
        self,
        item: str,
        visited: set[str],
        memo: dict[str, tuple[tuple[float, float, float, int, int, str], dict[str, Any]]],
    ) -> tuple[tuple[float, float, float, int, int, str], dict[str, Any]] | None:
        if item in memo:
            cached = memo[item]
            inputs = cached[1].get("inputs") or {}
            if not any(in_name in visited for in_name in inputs):
                return cached
        ranked = self._rank_candidates(item, visited, memo)
        return ranked[0] if ranked else None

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

    def get_all_recipes(self, item_name: str) -> list[dict[str, Any]]:
        """Return all recipes for `item_name`, ordered from highest to lowest efficiency."""
        canonical = self.resolve_item(item_name)
        if not canonical:
            return []
        return list(self.recipes_by_output.get(canonical) or [])

    def list_items(self) -> list[str]:
        return sorted(self.recipes.keys())

    def _pick_recipe(
        self,
        item: str,
        visited: set[str],
        memo: dict[str, tuple[tuple[float, float, float, int, int, str], dict[str, Any]]],
    ) -> dict[str, Any] | None:
        best = self._best_recipe_with_cost(item, visited, memo)
        if best is not None:
            return best[1]
        # Fall back to any candidate that does not immediately create an edge into `visited`
        candidates = self.recipes_by_output.get(item) or (
            [self.recipes[item]] if item in self.recipes else []
        )
        blocked = visited | {item}
        for rec in candidates:
            inputs = rec.get("inputs") or {}
            if not any(in_name in blocked for in_name in inputs):
                return rec
        return None

    def solve(
        self,
        item_query: str,
        target_rate_per_min: float = 6.0,
        *,
        formation_level: int | None = None,
    ) -> dict[str, Any]:
        """Solve machines, power, raw inputs, tree view, and layered DAG for `target_rate_per_min`."""
        target = self.resolve_item(item_query)
        if not target:
            raise KeyError(f"未找到物品配方: {item_query}")
        if target_rate_per_min <= 0:
            raise ValueError("目标速率必须大于 0")

        machine_totals: dict[tuple[str, str], float] = {}
        machine_env_map: dict[tuple[str, str], int] = {}
        machine_formation_map: dict[tuple[str, str], str] = {}
        formation_items: dict[str, str] = {}  # item_name -> formation ("阵列·明" / "阵列·晦" / "阵列·衡")
        raw_totals: dict[str, float] = {}
        drive_gas_totals: dict[str, float] = {}
        raw_sources: dict[str, str] = {}
        tree_lines: list[str] = []
        node_info: dict[str, dict[str, Any]] = {}
        edge_totals: dict[tuple[str, str], float] = {}
        reverse_deps: dict[str, list[str]] = {}
        cost_memo: dict[str, tuple[tuple[float, float, float, int, int, str], dict[str, Any]]] = {}

        def _ensure_node(name: str, default_kind: str, item_id: str = "") -> dict[str, Any]:
            node = node_info.get(name)
            if node is None:
                node = {
                    "item": name,
                    "item_id": item_id,
                    "rate": 0.0,
                    "kind": default_kind,
                    "machine": "",
                    "machine_id": "",
                    "exact": 0.0,
                    "count": 0,
                    "power": 0,
                    "gas_rate": 0.0,
                    "gas_drive_rate": 0.0,
                    "gas_drive_item": "",
                    "time_sec": 0.0,
                    "gas_env": 0,
                    "env_label": "",
                    "formation": "",
                    "formation_level": 0,
                    "formation_prob": 0.0,
                    "formation_badge": "",
                    "shared_machine": False,
                    "source_tag": "",
                    "has_cycle": False,
                }
                node_info[name] = node
            elif item_id and not node["item_id"]:
                node["item_id"] = item_id
            return node

        def _walk(
            item: str,
            rate: float,
            depth: int,
            visited: set[str],
            item_id_hint: str = "",
        ) -> None:
            indent = "  " * depth
            prefix = f"{indent}├─ " if depth > 0 else ""

            is_cycle = item in visited
            is_crop_raw = depth > 0 and item in self.crop_raw_items
            is_gas_raw = depth > 0 and item in self.gas_raw_items
            recipe = None
            if not (
                item in self.raw_items
                or is_crop_raw
                or is_gas_raw
                or item not in self.recipes
                or is_cycle
            ):
                recipe = self._pick_recipe(item, visited, cost_memo)
                if recipe is None:
                    is_cycle = True

            if recipe is None:
                raw_totals[item] = raw_totals.get(item, 0.0) + rate
                if is_gas_raw:
                    raw_sources[item] = "地图采集"
                    tag = " [地图采集]"
                else:
                    tag = " [循环截断]" if is_cycle else " [原料]"
                tree_lines.append(f"{prefix}{item}: {rate:.2f}/min{tag}")
                node = _ensure_node(
                    item,
                    "cycle" if is_cycle else "raw",
                    item_id_hint,
                )
                node["rate"] += rate
                if is_gas_raw:
                    node["source_tag"] = "地图采集"
                if is_cycle:
                    node["has_cycle"] = True
                return

            out_qty = float(recipe.get("output_qty", 1) or 1)
            time_sec = float(recipe.get("time_sec", 2) or 2)
            gas_env = int(recipe.get("gas_env", 0) or 0)
            env_tag = gas_env_label(gas_env)
            formation = str(recipe.get("formation") or "")
            rate_per_machine = (out_qty / time_sec) * 60.0
            exact_machines = rate / rate_per_machine
            machine_name = str(recipe.get("machine", "制造机"))
            machine_id = str(
                recipe.get("machine_id")
                or (self.machines.get(machine_name) or {}).get("id")
                or ""
            )
            out_id = str(recipe.get("output_id") or item_id_hint or "")

            if formation and formation in FORMATION_SPECS:
                formation_items[item] = formation
            else:
                key = (item, machine_name)
                machine_totals[key] = machine_totals.get(key, 0.0) + exact_machines
                machine_env_map[key] = max(machine_env_map.get(key, 0), gas_env)

            tags = [t for t in (env_tag, formation) if t]
            env_suffix = f" [{' · '.join(tags)}]" if tags else ""
            if formation and formation in FORMATION_SPECS:
                tree_lines.append(
                    f"{prefix}{item}: {rate:.2f}/min ({machine_name}){env_suffix}"
                )
            else:
                tree_lines.append(
                    f"{prefix}{item}: {rate:.2f}/min ({machine_name} x{exact_machines:.2f}){env_suffix}"
                )

            node = _ensure_node(item, "target" if depth == 0 else "crafted", out_id)
            if depth == 0:
                node["kind"] = "target"
            elif node["kind"] not in ("target", "crafted"):
                node["kind"] = "crafted"
            node["rate"] += rate
            node["machine"] = machine_name
            if machine_id and not node["machine_id"]:
                node["machine_id"] = machine_id
            if not formation:
                node["exact"] += exact_machines
            node["time_sec"] = time_sec
            if gas_env > node["gas_env"]:
                node["gas_env"] = gas_env
                node["env_label"] = env_tag
            if formation and not node["formation"]:
                node["formation"] = formation

            next_visited = visited | {item}
            inputs: dict[str, float] = recipe.get("inputs") or {}
            input_ids: dict[str, str] = recipe.get("input_ids") or {}
            deps = reverse_deps.setdefault(item, [])
            for in_name, in_qty in inputs.items():
                child_rate = rate * (float(in_qty) / out_qty)
                edge_key = (in_name, item)
                edge_totals[edge_key] = edge_totals.get(edge_key, 0.0) + child_rate
                if in_name not in deps:
                    deps.append(in_name)
                _walk(
                    in_name,
                    child_rate,
                    depth + 1,
                    next_visited,
                    str(input_ids.get(in_name) or ""),
                )

        _walk(target, target_rate_per_min, 0, set())

        machines_out: list[dict[str, Any]] = []
        total_power = 0
        for (item, machine_name), exact in machine_totals.items():
            count = math.ceil(exact - 1e-9)
            unit_power = int((self.machines.get(machine_name) or {}).get("power", 20))
            total_power += count * unit_power
            m_env = machine_env_map.get((item, machine_name), 0)
            machines_out.append(
                {
                    "item": item,
                    "machine": machine_name,
                    "exact": exact,
                    "count": count,
                    "power": count * unit_power,
                    "gas_rate": 0.0,
                    "gas_env": m_env,
                    "env_label": gas_env_label(m_env),
                    "formation": machine_formation_map.get((item, machine_name), ""),
                    "shared": False,
                }
            )
            if item in node_info:
                node_info[item]["count"] = count
                node_info[item]["power"] = count * unit_power

        # Compute formation furnace counts, shared 分影明晦炉 pairing, and map-collected 息壤气
        formation_notes: list[str] = []
        if formation_items:
            by_formation: dict[str, list[str]] = {}
            for f_item, f_type in formation_items.items():
                by_formation.setdefault(f_type, []).append(f_item)

            eff_level: dict[str, int] = {}
            eff_prob: dict[str, float] = {}
            layers_req: dict[str, int] = {}
            for f_type in by_formation:
                spec = FORMATION_SPECS[f_type]
                max_lvl = int(spec["max_level"])
                lvl = max(1, min(max_lvl, int(formation_level or max_lvl)))
                eff_level[f_type] = lvl
                eff_prob[f_type] = float(spec["probs"][lvl])
                layers_req[f_type] = lvl * int(spec["layers_mult"])

            total_gas_rate = 0.0

            def _badge_for(f_type: str) -> str:
                spec = FORMATION_SPECS[f_type]
                return f"{eff_level[f_type]}阶·{spec['short']} {int(round(eff_prob[f_type] * 100))}%"

            if "阵列·明" in by_formation and "阵列·晦" in by_formation:
                ming_layers = layers_req["阵列·明"]
                hui_layers = layers_req["阵列·晦"]
                dual_cnt = min(ming_layers, hui_layers)
                dual_gas = dual_cnt * GAS_PER_FURNACE_PER_MIN
                total_gas_rate += dual_gas
                shared_items = by_formation["阵列·明"] + by_formation["阵列·晦"]
                per_node_gas = dual_gas / len(shared_items)
                for f_item in shared_items:
                    f_type = formation_items[f_item]
                    badge = _badge_for(f_type)
                    node = node_info[f_item]
                    node["machine"] = "分影明晦炉"
                    node["machine_id"] = "magic_spawner_2"
                    node["count"] = dual_cnt
                    node["exact"] = float(dual_cnt)
                    node["power"] = 0
                    node["gas_rate"] = per_node_gas
                    node["gas_drive_rate"] = dual_gas
                    node["gas_drive_item"] = GAS_SOURCE_ITEM
                    node["formation_level"] = eff_level[f_type]
                    node["formation_prob"] = eff_prob[f_type]
                    node["formation_badge"] = badge
                    node["shared_machine"] = True
                pct = int(round(min(eff_prob["阵列·明"], eff_prob["阵列·晦"]) * 100))
                machines_out.append(
                    {
                        "item": " / ".join(shared_items),
                        "machine": "分影明晦炉",
                        "exact": float(dual_cnt),
                        "count": dual_cnt,
                        "power": 0,
                        "gas_rate": dual_gas,
                        "gas_env": 0,
                        "env_label": "",
                        "formation": f"{eff_level['阵列·明']}阶·明/晦 {pct}%",
                        "shared": True,
                    }
                )
            else:
                for f_type in ("阵列·明", "阵列·晦"):
                    if f_type not in by_formation:
                        continue
                    cnt = layers_req[f_type]
                    f_gas = cnt * GAS_PER_FURNACE_PER_MIN
                    total_gas_rate += f_gas
                    items_grp = by_formation[f_type]
                    per_node_gas = f_gas / len(items_grp)
                    badge = _badge_for(f_type)
                    for f_item in items_grp:
                        node = node_info[f_item]
                        node["machine"] = "明晦炉"
                        node["machine_id"] = "magic_spawner_1"
                        node["count"] = cnt
                        node["exact"] = float(cnt)
                        node["power"] = 0
                        node["gas_rate"] = per_node_gas
                        node["gas_drive_rate"] = f_gas
                        node["gas_drive_item"] = GAS_SOURCE_ITEM
                        node["formation_level"] = eff_level[f_type]
                        node["formation_prob"] = eff_prob[f_type]
                        node["formation_badge"] = badge
                        node["shared_machine"] = len(items_grp) > 1
                    machines_out.append(
                        {
                            "item": " / ".join(items_grp),
                            "machine": "明晦炉",
                            "exact": float(cnt),
                            "count": cnt,
                            "power": 0,
                            "gas_rate": f_gas,
                            "gas_env": 0,
                            "env_label": "",
                            "formation": badge,
                            "shared": len(items_grp) > 1,
                        }
                    )

            if "阵列·衡" in by_formation:
                cnt = layers_req["阵列·衡"]
                f_gas = cnt * GAS_PER_FURNACE_PER_MIN
                total_gas_rate += f_gas
                items_grp = by_formation["阵列·衡"]
                per_node_gas = f_gas / len(items_grp)
                badge = _badge_for("阵列·衡")
                for f_item in items_grp:
                    node = node_info[f_item]
                    node["machine"] = "明晦炉"
                    node["machine_id"] = "magic_spawner_1"
                    node["count"] = cnt
                    node["exact"] = float(cnt)
                    node["power"] = 0
                    node["gas_rate"] = per_node_gas
                    node["gas_drive_rate"] = f_gas
                    node["gas_drive_item"] = GAS_SOURCE_ITEM
                    node["formation_level"] = eff_level["阵列·衡"]
                    node["formation_prob"] = eff_prob["阵列·衡"]
                    node["formation_badge"] = badge
                    node["shared_machine"] = len(items_grp) > 1
                machines_out.append(
                    {
                        "item": " / ".join(items_grp),
                        "machine": "明晦炉",
                        "exact": float(cnt),
                        "count": cnt,
                        "power": 0,
                        "gas_rate": f_gas,
                        "gas_env": 0,
                        "env_label": "",
                        "formation": badge,
                        "shared": len(items_grp) > 1,
                    }
                )

            if total_gas_rate > 0:
                drive_gas_totals[GAS_SOURCE_ITEM] = (
                    drive_gas_totals.get(GAS_SOURCE_ITEM, 0.0) + total_gas_rate
                )
                raw_sources[GAS_SOURCE_ITEM] = "地图采集"
                tree_lines.append(
                    f"  ├─ {GAS_SOURCE_ITEM}: {total_gas_rate:.2f}/min [明晦炉气驱 · 地图采集]"
                )

            # Build readable formation reference notes
            if "阵列·明" in by_formation or "阵列·晦" in by_formation:
                formation_notes.append(
                    "阵列·明/晦等阶概率: 1阶20%(6/m) · 2阶40%(12/m) · 3阶60%(18/m) · 4阶100%(24/m)"
                )
            if "阵列·衡" in by_formation:
                formation_notes.append(
                    "阵列·衡(明+晦叠加): 1阶40%(2炉/12气) · 2阶80%(4炉/24气)"
                )
            if "阵列·明" in by_formation and "阵列·晦" in by_formation:
                formation_notes.append(
                    "双面分影明晦炉共用明/晦各1阵(每台气驱6/m) · 气驱息壤气已计入左下角与右下角总消耗"
                )
            elif any(p < 1.0 for p in eff_prob.values()):
                formation_notes.append(
                    "未满100%转化需分流回流 · 气驱息壤气已计入设备标牌与总消耗（地图采集）"
                )
            else:
                formation_notes.append(
                    "明晦炉气驱消耗已在机器节点直接标注并计入总原料消耗（地图采集）"
                )

        raw_out: list[dict[str, Any]] = []
        for name in sorted(set(raw_totals) | set(drive_gas_totals)):
            ing_rate = raw_totals.get(name, 0.0)
            drv_rate = drive_gas_totals.get(name, 0.0)
            row: dict[str, Any] = {
                "item": name,
                "rate": ing_rate + drv_rate,
            }
            if drv_rate > 0:
                row["ingredient_rate"] = ing_rate
                row["drive_rate"] = drv_rate
            if name in raw_sources:
                row["source_tag"] = raw_sources[name]
            raw_out.append(row)

        # Build strictly left-to-right topological layers from target backwards
        dist_from_target: dict[str, int] = {target: 0}
        consumers: dict[str, list[str]] = {}
        for src_item, dst_item in edge_totals:
            consumers.setdefault(src_item, []).append(dst_item)

        def _assign_depth(u: str, depth: int, path: set[str]) -> None:
            for dep in reverse_deps.get(u, []):
                if dep in path:
                    continue
                if depth + 1 > dist_from_target.get(dep, -1):
                    dist_from_target[dep] = depth + 1
                    _assign_depth(dep, depth + 1, path | {dep})

        _assign_depth(target, 0, {target})
        max_dist = max(dist_from_target.values(), default=0)

        col_buckets: dict[int, list[str]] = {}
        for name in node_info:
            col = max_dist - dist_from_target.get(name, 0)
            col_buckets.setdefault(col, []).append(name)

        num_cols = max_dist + 1
        row_index: dict[str, float] = {target: 0.0}
        temp_layers: list[list[str]] = [col_buckets.get(c, []) for c in range(num_cols)]
        for c in range(num_cols - 1, -1, -1):
            col_nodes = temp_layers[c]
            if c < num_cols - 1:
                def _barycenter(n: str) -> tuple[float, float, str]:
                    cons = [dst for dst in consumers.get(n, []) if dst in row_index]
                    avg_row = sum(row_index[dst] for dst in cons) / len(cons) if cons else 0.0
                    return (avg_row, -float(node_info[n]["rate"]), n)

                col_nodes.sort(key=_barycenter)
            for idx, n in enumerate(col_nodes):
                row_index[n] = float(idx)

        edges_out = [
            {"from": src_item, "to": dst_item, "rate": erate}
            for (src_item, dst_item), erate in edge_totals.items()
        ]
        uses_gas_env = any(int(n.get("gas_env") or 0) > 0 for n in node_info.values())

        return {
            "target": target,
            "rate": target_rate_per_min,
            "machines": machines_out,
            "raw_inputs": raw_out,
            "total_power": total_power,
            "uses_gas_env": uses_gas_env,
            "formation_notes": formation_notes,
            "tree_lines": tree_lines,
            "graph": {
                "nodes": list(node_info.values()),
                "edges": edges_out,
                "layers": temp_layers,
            },
        }
