"""Tests for group market price spread board and OCR text parser."""

from __future__ import annotations

from pathlib import Path

from si_bot.db import Database
from si_bot.integrations.ocr import parse_price_pairs_from_text
from si_bot.plugins.market_plugin import summarize_market_prices


def test_parse_price_pairs_from_text() -> None:
    pairs = parse_price_pairs_from_text("协议棱柱: 3450\n源石结晶 1280")
    assert ("协议棱柱", 3450) in pairs
    assert ("源石结晶", 1280) in pairs


async def test_market_db_and_spread_summary(tmp_path: Path) -> None:
    db = Database(tmp_path / "market.db")
    await db.connect()
    try:
        await db.upsert_market_price(
            group_openid="G1",
            user_openid="U1",
            nickname="管理员A",
            item_name="协议棱柱",
            price=2100,
            trade_date="2026-12-04",
        )
        await db.upsert_market_price(
            group_openid="G1",
            user_openid="U2",
            nickname="管理员B",
            item_name="协议棱柱",
            price=4600,
            trade_date="2026-12-04",
        )
        rows = await db.list_market_prices("G1", "2026-12-04")
        summary = summarize_market_prices(rows)
        assert len(summary) == 1
        assert summary[0]["max_entry"]["nickname"] == "管理员B"
        assert summary[0]["min_entry"]["nickname"] == "管理员A"
        assert summary[0]["spread"] == 2500

        cleared = await db.clear_market_prices("G1", "2026-12-04")
        assert cleared == 2
    finally:
        await db.close()
