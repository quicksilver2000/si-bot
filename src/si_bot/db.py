"""Async SQLite persistence layer for si-bot."""

from __future__ import annotations

import json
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
                pool_id TEXT NOT NULL DEFAULT '',
                pool_name TEXT NOT NULL DEFAULT '',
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

            CREATE TABLE IF NOT EXISTS gacha_sim_state (
                user_openid TEXT PRIMARY KEY,
                pity_6 INTEGER NOT NULL DEFAULT 0,
                pity_5 INTEGER NOT NULL DEFAULT 0,
                up_counter INTEGER NOT NULL DEFAULT 0,
                got_up INTEGER NOT NULL DEFAULT 0,
                total_pulls INTEGER NOT NULL DEFAULT 0,
                six_count INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS group_settings (
                group_openid TEXT PRIMARY KEY,
                disabled_categories TEXT NOT NULL DEFAULT '[]',
                admin_openids TEXT NOT NULL DEFAULT '[]',
                welcome_text TEXT NOT NULL DEFAULT '',
                subscribe_news INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL
            );
            """
        )
        await self.conn.commit()
        cur = await self.conn.execute("PRAGMA table_info(gacha_records)")
        existing_cols = {str(r["name"]) for r in await cur.fetchall()}
        migrated = False
        if "pool_id" not in existing_cols:
            await self.conn.execute(
                "ALTER TABLE gacha_records ADD COLUMN pool_id TEXT NOT NULL DEFAULT ''"
            )
            migrated = True
        if "pool_name" not in existing_cols:
            await self.conn.execute(
                "ALTER TABLE gacha_records ADD COLUMN pool_name TEXT NOT NULL DEFAULT ''"
            )
            migrated = True
        if migrated:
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
                user_openid, group_openid, pool_type, pool_id, pool_name,
                seq_id, char_id, char_name, rarity, is_free, is_new, pulled_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    user_openid,
                    group_openid,
                    str(r.get("pool_type", "special")),
                    str(r.get("pool_id", "")),
                    str(r.get("pool_name", "")),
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
        inserted = self.conn.total_changes - before

        backfill = [
            (
                str(r.get("pool_id", "")),
                str(r.get("pool_name", "")),
                user_openid,
                str(r.get("pool_type", "special")),
                str(r["seq_id"]),
            )
            for r in records
            if r.get("pool_id") or r.get("pool_name")
        ]
        if backfill:
            await self.conn.executemany(
                """
                UPDATE gacha_records
                SET pool_id = CASE WHEN pool_id = '' THEN ? ELSE pool_id END,
                    pool_name = CASE WHEN pool_name = '' THEN ? ELSE pool_name END
                WHERE user_openid = ? AND pool_type = ? AND seq_id = ?
                  AND (pool_id = '' OR pool_name = '')
                """,
                backfill,
            )
            await self.conn.commit()
        return inserted

    async def get_gacha_records(
        self,
        user_openid: str,
        pool_type: str | None = None,
        pool_types: tuple[str, ...] | None = None,
    ) -> list[dict[str, Any]]:
        if pool_types:
            placeholders = ",".join("?" for _ in pool_types)
            cur = await self.conn.execute(
                f"""
                SELECT * FROM gacha_records
                WHERE user_openid = ? AND pool_type IN ({placeholders})
                ORDER BY CAST(pulled_at AS INTEGER) ASC, CAST(seq_id AS INTEGER) ASC, id ASC
                """,
                (user_openid, *pool_types),
            )
        elif pool_type:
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
                ORDER BY CAST(pulled_at AS INTEGER) ASC, CAST(seq_id AS INTEGER) ASC, id ASC
                """,
                (user_openid,),
            )
        rows = await cur.fetchall()
        return [dict(r) for r in rows]

    async def get_group_gacha_users(self, group_openid: str) -> list[dict[str, Any]]:
        """Return distinct users who synced character pulls in a group with their nickname."""
        cur = await self.conn.execute(
            """
            SELECT DISTINCT g.user_openid, COALESCE(s.nickname, SUBSTR(g.user_openid, 1, 8)) AS nickname
            FROM gacha_records g
            LEFT JOIN skland_accounts s ON s.user_openid = g.user_openid
            WHERE g.group_openid = ? AND g.pool_type NOT LIKE 'E_WeaponGachaPoolType_%'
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

    # === Global Gacha Stats & Simulator ===

    async def get_global_gacha_stats(self) -> dict[str, Any]:
        """Aggregate anonymized global character pull statistics across all bot users."""
        cur = await self.conn.execute(
            """
            SELECT COUNT(*), COUNT(DISTINCT user_openid), SUM(CASE WHEN rarity >= 6 THEN 1 ELSE 0 END)
            FROM gacha_records
            WHERE pool_type NOT LIKE 'E_WeaponGachaPoolType_%'
            """
        )
        row = await cur.fetchone()
        total = int(row[0] or 0) if row else 0
        users = int(row[1] or 0) if row else 0
        six_count = int(row[2] or 0) if row else 0
        six_rate = (six_count / total * 100.0) if total else 0.0
        avg_six = (total / six_count) if six_count else 0.0

        top_cur = await self.conn.execute(
            """
            SELECT char_name, COUNT(*) AS cnt
            FROM gacha_records
            WHERE rarity >= 6 AND pool_type NOT LIKE 'E_WeaponGachaPoolType_%'
            GROUP BY char_name
            ORDER BY cnt DESC, char_name ASC
            LIMIT 8
            """
        )
        top_rows = await top_cur.fetchall()
        top_six = [{"char_name": str(r[0]), "count": int(r[1])} for r in top_rows]
        return {
            "users": users,
            "total": total,
            "six_count": six_count,
            "six_rate": six_rate,
            "avg_six": avg_six,
            "top_six": top_six,
        }

    async def get_gacha_sim_state(self, user_openid: str) -> dict[str, int]:
        cur = await self.conn.execute(
            "SELECT * FROM gacha_sim_state WHERE user_openid = ?",
            (user_openid,),
        )
        row = await cur.fetchone()
        if not row:
            return {
                "pity_6": 0,
                "pity_5": 0,
                "up_counter": 0,
                "got_up": 0,
                "total_pulls": 0,
                "six_count": 0,
            }
        return {
            "pity_6": int(row["pity_6"]),
            "pity_5": int(row["pity_5"]),
            "up_counter": int(row["up_counter"]),
            "got_up": int(row["got_up"]),
            "total_pulls": int(row["total_pulls"]),
            "six_count": int(row["six_count"]),
        }

    async def save_gacha_sim_state(self, user_openid: str, state: dict[str, int]) -> None:
        await self.conn.execute(
            """
            INSERT INTO gacha_sim_state (
                user_openid, pity_6, pity_5, up_counter, got_up, total_pulls, six_count, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_openid) DO UPDATE SET
                pity_6 = excluded.pity_6,
                pity_5 = excluded.pity_5,
                up_counter = excluded.up_counter,
                got_up = excluded.got_up,
                total_pulls = excluded.total_pulls,
                six_count = excluded.six_count,
                updated_at = excluded.updated_at
            """,
            (
                user_openid,
                int(state.get("pity_6", 0)),
                int(state.get("pity_5", 0)),
                int(state.get("up_counter", 0)),
                int(state.get("got_up", 0)),
                int(state.get("total_pulls", 0)),
                int(state.get("six_count", 0)),
                _utc_now_iso(),
            ),
        )
        await self.conn.commit()

    async def reset_gacha_sim_state(self, user_openid: str) -> None:
        await self.conn.execute(
            "DELETE FROM gacha_sim_state WHERE user_openid = ?",
            (user_openid,),
        )
        await self.conn.commit()

    # === Group Settings ===

    async def get_group_settings(self, group_openid: str) -> dict[str, Any]:
        cur = await self.conn.execute(
            "SELECT * FROM group_settings WHERE group_openid = ?",
            (group_openid,),
        )
        row = await cur.fetchone()
        if not row:
            return {
                "group_openid": group_openid,
                "disabled_categories": [],
                "admin_openids": [],
                "welcome_text": "",
                "subscribe_news": False,
            }
        try:
            disabled = json.loads(row["disabled_categories"] or "[]")
        except Exception:
            disabled = []
        try:
            admins = json.loads(row["admin_openids"] or "[]")
        except Exception:
            admins = []
        return {
            "group_openid": group_openid,
            "disabled_categories": [str(x) for x in disabled],
            "admin_openids": [str(x) for x in admins],
            "welcome_text": str(row["welcome_text"] or ""),
            "subscribe_news": bool(row["subscribe_news"]),
        }

    async def update_group_settings(
        self,
        group_openid: str,
        *,
        disabled_categories: list[str] | None = None,
        admin_openids: list[str] | None = None,
        welcome_text: str | None = None,
        subscribe_news: bool | None = None,
    ) -> dict[str, Any]:
        cur = await self.get_group_settings(group_openid)
        new_disabled = (
            disabled_categories if disabled_categories is not None else cur["disabled_categories"]
        )
        new_admins = admin_openids if admin_openids is not None else cur["admin_openids"]
        new_welcome = welcome_text if welcome_text is not None else cur["welcome_text"]
        new_sub = subscribe_news if subscribe_news is not None else cur["subscribe_news"]

        await self.conn.execute(
            """
            INSERT INTO group_settings (
                group_openid, disabled_categories, admin_openids, welcome_text, subscribe_news, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(group_openid) DO UPDATE SET
                disabled_categories = excluded.disabled_categories,
                admin_openids = excluded.admin_openids,
                welcome_text = excluded.welcome_text,
                subscribe_news = excluded.subscribe_news,
                updated_at = excluded.updated_at
            """,
            (
                group_openid,
                json.dumps(sorted(set(new_disabled)), ensure_ascii=False),
                json.dumps(sorted(set(new_admins)), ensure_ascii=False),
                new_welcome,
                1 if new_sub else 0,
                _utc_now_iso(),
            ),
        )
        await self.conn.commit()
        return await self.get_group_settings(group_openid)

    async def is_category_enabled(self, group_openid: str, category: str) -> bool:
        if not group_openid:
            return True
        gs = await self.get_group_settings(group_openid)
        return category not in gs["disabled_categories"]
