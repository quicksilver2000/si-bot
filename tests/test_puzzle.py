"""Tests for EFSIM puzzle preset lookup, GitHub sync, and circuit-repair solver."""

from __future__ import annotations

from pathlib import Path

import aiohttp
from aiohttp import test_utils, web

from si_bot.integrations.puzzle import PuzzleStore, solve_circuit_puzzle


def test_solve_seed_presets() -> None:
    store = PuzzleStore(Path("data/cache_nonexistent"))
    for query in ("V40001-1", "v4_bot_0001-1", "V40002-1", "WL0001"):
        found = store.find_preset(query)
        assert found is not None, f"Missing preset for {query}"
        name, preset = found
        sol = solve_circuit_puzzle(preset, store.pieces)
        assert sol["solved"] is True, f"Failed solving {name}: {sol}"
        # Verify row & column sums match targets
        grid = sol["grid"]
        n, m = sol["n"], sol["m"]
        for r in range(n):
            assert sum(1 for c in range(m) if grid[r][c] > 0) == sol["row1"][r]
        for c in range(m):
            assert sum(1 for r in range(n) if grid[r][c] > 0) == sol["col1"][c]


def test_solve_type2_puzzle() -> None:
    pieces = {
        "12rectangle": {"name": "1*2", "shape": [[0, 0], [0, 1]], "color": "#4a90e2"}
    }
    preset = {
        "name": "T2TEST",
        "n": 2,
        "m": 2,
        "isType2Activated": True,
        "target": {"row": [2, 0], "col": [1, 1], "row2": [0, 2], "col2": [1, 1]},
        "gridCell": [],
        "component": [{"id": "12rectangle", "count": 1, "count2": 1}],
    }
    sol = solve_circuit_puzzle(preset, pieces)
    assert sol["solved"] is True
    assert len(sol["placements"]) == 2


async def test_puzzle_sync_from_github(tmp_path: Path) -> None:
    async def handle_cfg(_req: web.Request) -> web.Response:
        return web.json_response(
            {"12rectangle": {"name": "1*2", "shape": [[0, 0], [0, 1]], "color": "#4a90e2"}}
        )

    async def handle_presets(_req: web.Request) -> web.Response:
        return web.json_response(
            {
                "SYNC_001": {
                    "name": "SYNC001",
                    "n": 2,
                    "m": 2,
                    "isType2Activated": False,
                    "target": {"row": [2, 0], "col": [1, 1]},
                    "gridCell": [],
                    "component": [{"id": "12rectangle", "count": 1, "count2": 0}],
                }
            }
        )

    app = web.Application()
    app.router.add_get("/public/config.json", handle_cfg)
    app.router.add_get("/public/presets.json", handle_presets)

    cache_dir = tmp_path / "cache"
    store = PuzzleStore(cache_dir)
    async with test_utils.TestServer(app) as server:
        async with aiohttp.ClientSession() as session:
            cnt = await store.sync_from_github(session, str(server.make_url("/public")))

    assert cnt == 1
    found = store.find_preset("SYNC001")
    assert found is not None
    sol = solve_circuit_puzzle(found[1], store.pieces)
    assert sol["solved"] is True
