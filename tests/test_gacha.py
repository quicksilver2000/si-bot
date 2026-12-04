"""Tests for Endfield gacha URL parsing, pagination sync, and luck analysis."""

from __future__ import annotations

from pathlib import Path

import aiohttp
from aiohttp import test_utils, web

from si_bot.db import Database
from si_bot.integrations.gacha import (
    EndfieldGachaClient,
    analyze_pulls,
    parse_gacha_input,
)


def test_parse_gacha_input_url_and_raw_token() -> None:
    host, token, srv = parse_gacha_input(
        "https://ef-webview.gryphline.com/page?server_id=3&u8_token=ABC_TOKEN&lang=en-us"
    )
    assert host == "https://ef-webview.gryphline.com"
    assert token == "ABC_TOKEN"
    assert srv == "3"

    host2, token2, srv2 = parse_gacha_input("RAW_CN_TOKEN")
    assert host2 == "https://ef-webview.hypergryph.com"
    assert token2 == "RAW_CN_TOKEN"
    assert srv2 == "1"


def test_analyze_pulls_computes_pity_and_avg() -> None:
    pool = "E_CharacterGachaPoolType_Special"
    records = [
        {"pool_type": pool, "seq_id": str(i), "char_name": f"四星{i}", "rarity": 4}
        for i in range(1, 20)
    ]
    records.append({"pool_type": pool, "seq_id": "20", "char_name": "莱万汀", "rarity": 6})
    records.extend(
        {"pool_type": pool, "seq_id": str(i), "char_name": f"四星{i}", "rarity": 4}
        for i in range(21, 31)
    )
    stats = analyze_pulls(records)
    assert stats["total"] == 30
    assert stats["six_count"] == 1
    assert stats["avg_six"] == 20.0
    assert stats["current_pity"] == 10
    assert stats["six_stars"][0]["char_name"] == "莱万汀"


async def test_gacha_pagination_and_db_deduplication(tmp_path: Path) -> None:
    async def handle_char(request: web.Request) -> web.Response:
        pool = request.query.get("pool_type", "")
        seq = request.query.get("seq_id", "")
        if pool != "E_CharacterGachaPoolType_Special":
            return web.json_response({"code": 0, "data": {"list": [], "hasMore": False}})
        if not seq:
            return web.json_response(
                {
                    "code": 0,
                    "data": {
                        "list": [
                            {"seqId": "102", "charName": "陈千语", "rarity": 5},
                            {"seqId": "101", "charName": "洁尔佩塔", "rarity": 6},
                        ],
                        "hasMore": True,
                    },
                }
            )
        return web.json_response(
            {
                "code": 0,
                "data": {
                    "list": [{"seqId": "100", "charName": "狼卫", "rarity": 5}],
                    "hasMore": False,
                },
            }
        )

    app = web.Application()
    app.router.add_get("/api/record/char", handle_char)

    db = Database(tmp_path / "gacha.db")
    await db.connect()
    try:
        async with test_utils.TestServer(app) as server:
            async with aiohttp.ClientSession() as session:
                client = EndfieldGachaClient(session)
                rows = await client.fetch_pool_records(
                    host=str(server.make_url("")),
                    token="T1",
                    server_id="1",
                    pool_type="E_CharacterGachaPoolType_Special",
                )
                assert len(rows) == 3

                ins1 = await db.insert_gacha_records("U1", "G1", rows)
                ins2 = await db.insert_gacha_records("U1", "G1", rows)
                assert ins1 == 3
                assert ins2 == 0
                users = await db.get_group_gacha_users("G1")
                assert len(users) == 1
    finally:
        await db.close()
