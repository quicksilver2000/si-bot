"""Async SQLite persistence layer for si-bot."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import aiosqlite


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class Database:
    """SQLite database wrapper with WAL mode and schema initialization."""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self._conn: aiosqlite.Connection | None = None

    async def connect(self) -> None:
        """Open database connection, enable WAL, and ensure schema exists."""
        if str(self.path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = await aiosqlite.connect(str(self.path))
        self._conn.row_factory = aiosqlite.Row
        await self._conn.execute("PRAGMA journal_mode=WAL;")
        await self._conn.execute("PRAGMA foreign_keys=ON;")
        await self._init_schema()

    async def close(self) -> None:
        """Close the database connection."""
        if self._conn is not None:
            await self._conn.close()
            self._conn = None

    @property
    def conn(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise RuntimeError("Database is not connected; call connect() first.")
        return self._conn

    async def _init_schema(self) -> None:
        await self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS skland_accounts (
                user_openid TEXT PRIMARY KEY,
                hg_token TEXT NOT NULL,
                cred TEXT NOT NULL,
                sign_token TEXT NOT NULL,
                role_id TEXT NOT NULL DEFAULT '',
                server_id TEXT NOT NULL DEFAULT '',
                nickname TEXT NOT NULL DEFAULT '管理员',
                auto_signin INTEGER NOT NULL DEFAULT 1,
                last_signin_date TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS gacha_records (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_openid TEXT NOT NULL,
                group_openid TEXT NOT NULL DEFAULT '',
                pool_type TEXT NOT NULL,
                seq_id TEXT NOT NULL,
                char_id TEXT NOT NULL DEFAULT '',
                char_name TEXT NOT NULL,
                rarity INTEGER NOT NULL,
                is_free INTEGER NOT NULL DEFAULT 0,
                is_new INTEGER NOT NULL DEFAULT 0,
                pulled_at TEXT NOT NULL DEFAULT '',
                UNIQUE(user_openid, pool_type, seq_id)
            );

            CREATE INDEX IF NOT EXISTS idx_gacha_user
                ON gacha_records(user_openid);
            CREATE INDEX IF NOT EXISTS idx_gacha_group
                ON gacha_records(group_openid);

            CREATE TABLE IF NOT EXISTS market_prices (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                group_openid TEXT NOT NULL,
                user_openid TEXT NOT NULL,
                nickname TEXT NOT NULL DEFAULT '',
                item_name TEXT NOT NULL,
                price INTEGER NOT NULL,
                region TEXT NOT NULL DEFAULT '',
                trade_date TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(group_openid, user_openid, item_name, trade_date)
            );

            CREATE INDEX IF NOT EXISTS idx_market_group_date
                ON market_prices(group_openid, trade_date);

            CREATE TABLE IF NOT EXISTS blueprints (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                group_openid TEXT NOT NULL,
                author_openid TEXT NOT NULL,
                name TEXT NOT NULL,
                code TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                tags TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                UNIQUE(group_openid, name)
            );

            CREATE TABLE IF NOT EXISTS group_bindings (
                group_openid TEXT PRIMARY KEY,
                notify_signin INTEGER NOT NULL DEFAULT 0,
                last_seen_at TEXT NOT NULL
            );
            """
        )
        await self.conn.commit()

    # === Group Tracking ===

    async def touch_group(self, group_openid: str) -> None:
        if not group_openid:
            return
        await self.conn.execute(
            """
            INSERT INTO group_bindings (group_openid, notify_signin, last_seen_at)
            VALUES (?, 0, ?)
            ON CONFLICT(group_openid) DO UPDATE SET last_seen_at = excluded.last_seen_at
            """,
            (group_openid, _utc_now_iso()),
        )
        await self.conn.commit()

    # === Skland Accounts ===

    async def upsert_skland_account(
        self,
        *,
        user_openid: str,
        hg_token: str,
        cred: str,
        sign_token: str,
        role_id: str = "",
        server_id: str = "",
        nickname: str = "管理员",
        auto_signin: bool = True,
    ) -> None:
        await self.conn.execute(
            """
            INSERT INTO skland_accounts (
                user_openid, hg_token, cred, sign_token, role_id, server_id,
                nickname, auto_signin, last_signin_date, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, '', ?)
            ON CONFLICT(user_openid) DO UPDATE SET
                hg_token = excluded.hg_token,
                cred = excluded.cred,
                sign_token = excluded.sign_token,
                role_id = excluded.role_id,
                server_id = excluded.server_id,
                nickname = excluded.nickname,
                auto_signin = excluded.auto_signin,
                updated_at = excluded.updated_at
            """,
            (
                user_openid,
                hg_token,
                cred,
                sign_token,
                role_id,
                server_id,
                nickname,
                1 if auto_signin else 0,
                _utc_now_iso(),
            ),
        )
        await self.conn.commit()

    async def get_skland_account(self, user_openid: str) -> dict[str, Any] | None:
        cur = await self.conn.execute(
            "SELECT * FROM skland_accounts WHERE user_openid = ?",
            (user_openid,),
        )
        row = await cur.fetchone()
        return dict(row) if row else None

    async def delete_skland_account(self, user_openid: str) -> bool:
        cur = await self.conn.execute(
            "DELETE FROM skland_accounts WHERE user_openid = ?",
            (user_openid,),
        )
        await self.conn.commit()
        return cur.rowcount > 0

    async def set_auto_signin(self, user_openid: str, enabled: bool) -> bool:
        cur = await self.conn.execute(
            "UPDATE skland_accounts SET auto_signin = ?, updated_at = ? WHERE user_openid = ?",
            (1 if enabled else 0, _utc_now_iso(), user_openid),
        )
        await self.conn.commit()
        return cur.rowcount > 0

    async def list_auto_signin_accounts(self) -> list[dict[str, Any]]:
        cur = await self.conn.execute(
            "SELECT * FROM skland_accounts WHERE auto_signin = 1"
        )
        rows = await cur.fetchall()
        return [dict(r) for r in rows]

    async def mark_signed_today(self, user_openid: str, date_str: str) -> None:
        await self.conn.execute(
            "UPDATE skland_accounts SET last_signin_date = ?, updated_at = ? WHERE user_openid = ?",
            (date_str, _utc_now_iso(), user_openid),
        )
        await self.conn.commit()

    async def update_skland_creds(
        self,
        user_openid: str,
        cred: str,
        sign_token: str,
        role_id: str | None = None,
        server_id: str | None = None,
        nickname: str | None = None,
    ) -> None:
        acct = await self.get_skland_account(user_openid)
        if not acct:
            return
        await self.conn.execute(
            """
            UPDATE skland_accounts
            SET cred = ?, sign_token = ?, role_id = ?, server_id = ?, nickname = ?, updated_at = ?
            WHERE user_openid = ?
            """,
            (
                cred,
                sign_token,
                role_id if role_id is not None else acct["role_id"],
                server_id if server_id is not None else acct["server_id"],
                nickname if nickname is not None else acct["nickname"],
                _utc_now_iso(),
                user_openid,
            ),
        )
        await self.conn.commit()

    # === Gacha Records ===

    async def insert_gacha_records(
        self,
        user_openid: str,
        group_openid: str,
        records: list[dict[str, Any]],
    ) -> int:
        if not records:
            return 0
        before = self.conn.total_changes
        await self.conn.executemany(
            """
            INSERT OR IGNORE INTO gacha_records (
                user_openid, group_openid, pool_type, seq_id, char_id,
                char_name, rarity, is_free, is_new, pulled_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    user_openid,
                    group_openid,
                    str(r.get("pool_type", "special")),
                    str(r["seq_id"]),
                    str(r.get("char_id", "")),
                    str(r["char_name"]),
                    int(r["rarity"]),
                    1 if r.get("is_free") else 0,
                    1 if r.get("is_new") else 0,
                    str(r.get("pulled_at", "")),
                )
                for r in records
            ],
        )
        await self.conn.commit()
        return self.conn.total_changes - before

    async def get_gacha_records(
        self,
        user_openid: str,
        pool_type: str | None = None,
    ) -> list[dict[str, Any]]:
        if pool_type:
            cur = await self.conn.execute(
                """
                SELECT * FROM gacha_records
                WHERE user_openid = ? AND pool_type = ?
                ORDER BY CAST(seq_id AS INTEGER) ASC, id ASC
                """,
                (user_openid, pool_type),
            )
        else:
            cur = await self.conn.execute(
                """
                SELECT * FROM gacha_records
                WHERE user_openid = ?
                ORDER BY pulled_at ASC, CAST(seq_id AS INTEGER) ASC, id ASC
                """,
                (user_openid,),
            )
        rows = await cur.fetchall()
        return [dict(r) for r in rows]

    async def get_group_gacha_users(self, group_openid: str) -> list[dict[str, Any]]:
        """Return distinct users who synced pulls in a group with their nickname if bound."""
        cur = await self.conn.execute(
            """
            SELECT DISTINCT g.user_openid, COALESCE(s.nickname, SUBSTR(g.user_openid, 1, 8)) AS nickname
            FROM gacha_records g
            LEFT JOIN skland_accounts s ON s.user_openid = g.user_openid
            WHERE g.group_openid = ?
            """,
            (group_openid,),
        )
        rows = await cur.fetchall()
        return [dict(r) for r in rows]

    # === Market Prices ===

    async def upsert_market_price(
        self,
        *,
        group_openid: str,
        user_openid: str,
        nickname: str,
        item_name: str,
        price: int,
        trade_date: str,
        region: str = "",
    ) -> None:
        await self.conn.execute(
            """
            INSERT INTO market_prices (
                group_openid, user_openid, nickname, item_name, price, region, trade_date, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(group_openid, user_openid, item_name, trade_date) DO UPDATE SET
                nickname = excluded.nickname,
                price = excluded.price,
                region = excluded.region,
                updated_at = excluded.updated_at
            """,
            (
                group_openid,
                user_openid,
                nickname,
                item_name,
                price,
                region,
                trade_date,
                _utc_now_iso(),
            ),
        )
        await self.conn.commit()

    async def list_market_prices(
        self,
        group_openid: str,
        trade_date: str,
        item_name: str | None = None,
    ) -> list[dict[str, Any]]:
        if item_name:
            cur = await self.conn.execute(
                """
                SELECT * FROM market_prices
                WHERE group_openid = ? AND trade_date = ? AND item_name LIKE ?
                ORDER BY item_name ASC, price DESC
                """,
                (group_openid, trade_date, f"%{item_name}%"),
            )
        else:
            cur = await self.conn.execute(
                """
                SELECT * FROM market_prices
                WHERE group_openid = ? AND trade_date = ?
                ORDER BY item_name ASC, price DESC
                """,
                (group_openid, trade_date),
            )
        rows = await cur.fetchall()
        return [dict(r) for r in rows]

    async def clear_market_prices(self, group_openid: str, trade_date: str) -> int:
        cur = await self.conn.execute(
            "DELETE FROM market_prices WHERE group_openid = ? AND trade_date = ?",
            (group_openid, trade_date),
        )
        await self.conn.commit()
        return cur.rowcount

    # === Blueprints ===

    async def upsert_blueprint(
        self,
        *,
        group_openid: str,
        author_openid: str,
        name: str,
        code: str,
        description: str = "",
        tags: str = "",
    ) -> None:
        await self.conn.execute(
            """
            INSERT INTO blueprints (
                group_openid, author_openid, name, code, description, tags, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(group_openid, name) DO UPDATE SET
                author_openid = excluded.author_openid,
                code = excluded.code,
                description = excluded.description,
                tags = excluded.tags
            """,
            (group_openid, author_openid, name, code, description, tags, _utc_now_iso()),
        )
        await self.conn.commit()

    async def search_blueprints(
        self,
        group_openid: str,
        keyword: str = "",
        limit: int = 10,
    ) -> list[dict[str, Any]]:
        if keyword:
            like = f"%{keyword}%"
            cur = await self.conn.execute(
                """
                SELECT * FROM blueprints
                WHERE group_openid = ? AND (name LIKE ? OR description LIKE ? OR tags LIKE ?)
                ORDER BY id DESC LIMIT ?
                """,
                (group_openid, like, like, like, limit),
            )
        else:
            cur = await self.conn.execute(
                """
                SELECT * FROM blueprints
                WHERE group_openid = ?
                ORDER BY id DESC LIMIT ?
                """,
                (group_openid, limit),
            )
        rows = await cur.fetchall()
        return [dict(r) for r in rows]

    async def delete_blueprint(self, group_openid: str, name: str) -> bool:
        cur = await self.conn.execute(
            "DELETE FROM blueprints WHERE group_openid = ? AND name = ?",
            (group_openid, name),
        )
        await self.conn.commit()
        return cur.rowcount > 0

    # === Stats ===

    async def get_stats(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        queries = {
            "accounts": "SELECT COUNT(*) FROM skland_accounts",
            "gacha_records": "SELECT COUNT(*) FROM gacha_records",
            "market_prices": "SELECT COUNT(*) FROM market_prices",
            "blueprints": "SELECT COUNT(*) FROM blueprints",
            "groups": "SELECT COUNT(*) FROM group_bindings",
        }
        for key, sql in queries.items():
            cur = await self.conn.execute(sql)
            row = await cur.fetchone()
            counts[key] = int(row[0]) if row else 0
        return counts
