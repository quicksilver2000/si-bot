"""Endfield circuit-repair puzzle preset store and backtracking solver (efsim-compatible)."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import aiohttp

from si_bot.config import proxy_for_url

_ID_NORM_RE = re.compile(r"[\s_\-Δ△]+")


def _normalize_id(text: str) -> str:
    return _ID_NORM_RE.sub("", text).upper()


def _normalize_coords(coords: list[tuple[int, int]]) -> tuple[tuple[int, int], ...]:
    min_r = min(r for r, _ in coords)
    min_c = min(c for _, c in coords)
    return tuple(sorted((r - min_r, c - min_c) for r, c in coords))


def generate_rotations(shape: list[list[int]]) -> list[tuple[tuple[int, int], ...]]:
    """Generate unique 90-degree rotations of a piece shape normalized to (0, 0)."""
    seen: set[tuple[tuple[int, int], ...]] = set()
    rotations: list[tuple[tuple[int, int], ...]] = []
    cur = [(int(r), int(c)) for r, c in shape]
    for _ in range(4):
        norm = _normalize_coords(cur)
        if norm not in seen:
            seen.add(norm)
            rotations.append(norm)
        cur = [(c, -r) for r, c in cur]
    return rotations


def _extract_obstacles(grid_cell: list[Any], n: int, m: int) -> set[tuple[int, int]]:
    obstacles: set[tuple[int, int]] = set()
    for cell in grid_cell or []:
        if isinstance(cell, (list, tuple)) and len(cell) >= 2:
            r, c = int(cell[0]), int(cell[1])
            if 0 <= r < n and 0 <= c < m:
                obstacles.add((r, c))
        elif isinstance(cell, dict):
            r = int(cell.get("row", -1))
            c = int(cell.get("col", -1))
            state = str(cell.get("state", "blocked")).lower()
            if state not in ("", "empty", "0", "none") and 0 <= r < n and 0 <= c < m:
                obstacles.add((r, c))
    return obstacles


def solve_circuit_puzzle(
    preset: dict[str, Any],
    pieces_cfg: dict[str, Any],
    *,
    max_nodes: int = 150_000,
) -> dict[str, Any]:
    """Solve an Endfield circuit-repair puzzle and return grid placement layout."""
    n = int(preset.get("n", 0))
    m = int(preset.get("m", 0))
    if n <= 0 or m <= 0 or n > 10 or m > 10:
        return {"solved": False, "reason": f"无效棋盘尺寸 {n}x{m}"}

    target = preset.get("target") or {}
    row1 = [int(x) for x in (target.get("row") or [0] * n)]
    col1 = [int(x) for x in (target.get("col") or [0] * m)]
    type2_active = bool(preset.get("isType2Activated", False))
    row2 = [int(x) for x in (target.get("row2") or [0] * n)] if type2_active else [0] * n
    col2 = [int(x) for x in (target.get("col2") or [0] * m)] if type2_active else [0] * m

    obstacles = _extract_obstacles(preset.get("gridCell") or [], n, m)

    # Expand piece instances
    items: list[dict[str, Any]] = []
    for comp in preset.get("component") or []:
        cid = str(comp.get("id", ""))
        cfg = pieces_cfg.get(cid)
        if not cfg:
            return {"solved": False, "reason": f"未知拼图组件 ID: {cid}"}
        rots = generate_rotations(cfg.get("shape") or [])
        if not rots:
            continue
        c1 = int(comp.get("count", 0) or 0)
        c2 = int(comp.get("count2", 0) or 0) if type2_active else 0
        for _ in range(c1):
            items.append(
                {
                    "id": cid,
                    "name": str(cfg.get("name", cid)),
                    "color": str(cfg.get("color", "#38bdf8")),
                    "type": 1,
                    "rots": rots,
                    "size": len(rots[0]),
                }
            )
        for _ in range(c2):
            items.append(
                {
                    "id": cid,
                    "name": str(cfg.get("name", cid)),
                    "color": str(cfg.get("color", "#f4d03f")),
                    "type": 2,
                    "rots": rots,
                    "size": len(rots[0]),
                }
            )

    if not items:
        return {"solved": False, "reason": "拼图组件列表为空"}

    # Quick total cell count feasibility check
    t1_cells = sum(it["size"] for it in items if it["type"] == 1)
    t2_cells = sum(it["size"] for it in items if it["type"] == 2)
    if t1_cells != sum(row1) or t1_cells != sum(col1):
        return {"solved": False, "reason": "Type-1 目标格子总数与组件不匹配"}
    if type2_active and (t2_cells != sum(row2) or t2_cells != sum(col2)):
        return {"solved": False, "reason": "Type-2 目标格子总数与组件不匹配"}

    # Largest pieces first for fast pruning
    items.sort(key=lambda it: -it["size"])

    rem_r1 = list(row1)
    rem_c1 = list(col1)
    rem_r2 = list(row2)
    rem_c2 = list(col2)
    occupied: list[list[int]] = [[-1 if (r, c) in obstacles else 0 for c in range(m)] for r in range(n)]
    placements: list[dict[str, Any]] = []
    nodes = 0

    def _backtrack(idx: int) -> bool:
        nonlocal nodes
        if idx == len(items):
            return (
                all(x == 0 for x in rem_r1)
                and all(x == 0 for x in rem_c1)
                and (not type2_active or (all(x == 0 for x in rem_r2) and all(x == 0 for x in rem_c2)))
            )

        nodes += 1
        if nodes > max_nodes:
            return False

        piece = items[idx]
        ptype = piece["type"]
        rr = rem_r1 if ptype == 1 else rem_r2
        rc = rem_c1 if ptype == 1 else rem_c2

        for rot in piece["rots"]:
            max_dr = max(dr for dr, _ in rot)
            max_dc = max(dc for _, dc in rot)
            for base_r in range(n - max_dr):
                # Early row prune
                if any(rr[base_r + dr] <= 0 for dr, _ in rot):
                    continue
                for base_c in range(m - max_dc):
                    cells = [(base_r + dr, base_c + dc) for dr, dc in rot]
                    if any(occupied[r][c] != 0 for r, c in cells):
                        continue
                    # Check row & col capacity
                    ok = True
                    for r, c in cells:
                        rr[r] -= 1
                        rc[c] -= 1
                        if rr[r] < 0 or rc[c] < 0:
                            ok = False
                    if ok:
                        piece_num = idx + 1
                        for r, c in cells:
                            occupied[r][c] = piece_num
                        placements.append(
                            {
                                "index": piece_num,
                                "id": piece["id"],
                                "name": piece["name"],
                                "color": piece["color"],
                                "type": ptype,
                                "cells": cells,
                            }
                        )
                        if _backtrack(idx + 1):
                            return True
                        placements.pop()
                        for r, c in cells:
                            occupied[r][c] = 0
                    for r, c in cells:
                        rr[r] += 1
                        rc[c] += 1
        return False

    if not _backtrack(0):
        return {"solved": False, "reason": "未能找到满足行列约束的拼图摆法（可能搜索超限）"}

    return {
        "solved": True,
        "n": n,
        "m": m,
        "grid": occupied,
        "placements": placements,
        "row1": row1,
        "col1": col1,
        "row2": row2 if type2_active else [],
        "col2": col2 if type2_active else [],
        "obstacles": sorted(obstacles),
    }


class PuzzleStore:
    """Stores efsim piece shapes & presets with GitHub live sync."""

    def __init__(
        self,
        cache_dir: Path | str,
        seed_path: Path | str | None = None,
        *,
        proxy_url: str = "",
        direct_domains: tuple[str, ...] = (),
    ) -> None:
        self.cache_dir = Path(cache_dir)
        self.cache_file = self.cache_dir / "puzzles_index.json"
        self.seed_path = (
            Path(seed_path)
            if seed_path is not None
            else Path(__file__).resolve().parents[3] / "data" / "seed_puzzles.json"
        )
        self._proxy_url = proxy_url
        self._direct_domains = direct_domains
        self.pieces: dict[str, Any] = {}
        self.presets: dict[str, Any] = {}
        self.load()

    def load(self) -> None:
        """Load synced puzzle cache if available, otherwise fall back to Docker defaults or bundled seed."""
        candidates = [
            self.cache_file,
            self.seed_path,
            Path("/app/defaults/seed_puzzles.json"),
            Path(__file__).resolve().parents[3] / "data" / "seed_puzzles.json",
        ]
        target = next((p for p in candidates if p.is_file()), None)
        if target is not None:
            raw = json.loads(target.read_text(encoding="utf-8"))
            self.pieces = raw.get("pieces") or {}
            self.presets = raw.get("presets") or {}
        else:
            self.pieces = {}
            self.presets = {}

    def list_sample_ids(self, limit: int = 8) -> list[str]:
        return [str(v.get("name") or k) for k, v in list(self.presets.items())[:limit]]

    def find_preset(self, query: str) -> tuple[str, dict[str, Any]] | None:
        q_raw = query.strip()
        if not q_raw:
            return None
        q_norm = _normalize_id(q_raw)

        # 1. Exact key or display name match
        for key, val in self.presets.items():
            name = str(val.get("name") or key)
            if q_raw.lower() == key.lower() or q_raw.lower() == name.lower():
                return name, val

        # 2. Normalized exact match (ignores underscores, dashes, Δ)
        for key, val in self.presets.items():
            name = str(val.get("name") or key)
            if _normalize_id(key) == q_norm or _normalize_id(name) == q_norm:
                return name, val

        # 3. Substring match
        for key, val in self.presets.items():
            name = str(val.get("name") or key)
            if q_norm in _normalize_id(key) or q_norm in _normalize_id(name):
                return name, val
        return None

    async def sync_from_github(
        self,
        session: aiohttp.ClientSession,
        efsim_api_base: str,
    ) -> int:
        base = efsim_api_base.rstrip("/")
        accept = (
            "application/vnd.github.raw+json"
            if "api.github.com" in base
            else "application/json, */*"
        )
        headers = {
            "User-Agent": "si-bot-endfield",
            "Accept": accept,
        }
        timeout = aiohttp.ClientTimeout(total=180, sock_connect=20, sock_read=60)

        async def _get_json(filename: str) -> Any:
            url = f"{base}/{filename}"
            try:
                async with session.get(
                    url,
                    headers=headers,
                    proxy=proxy_for_url(url, self._proxy_url, self._direct_domains),
                    timeout=timeout,
                ) as resp:
                    if resp.status >= 400:
                        raise RuntimeError(f"下载 {filename} 失败 (HTTP {resp.status})")
                    return await resp.json(content_type=None)
            except TimeoutError as exc:
                raise RuntimeError(f"下载 EFSIM {filename} 超时（请检查代理与网速）") from exc

        pieces = await _get_json("config.json")
        presets = await _get_json("presets.json")

        payload = {"pieces": pieces, "presets": presets}
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.cache_file.write_text(
            json.dumps(payload, ensure_ascii=False),
            encoding="utf-8",
        )
        self.pieces = pieces
        self.presets = presets
        return len(self.presets)
