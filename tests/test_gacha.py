"""Tests for Endfield gacha URL parsing, pagination sync, and luck analysis."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import aiohttp
import pytest
from aiohttp import test_utils, web

from si_bot.config import Settings
from si_bot.db import Database
from si_bot.framework import BotRouter
from si_bot.integrations.gacha import (
    HG_ACCOUNT_APP_CODE,
    EndfieldGachaClient,
    GachaAuthError,
    analyze_pulls,
    parse_gacha_input,
    resolve_pool_filter,
)
from si_bot.plugins import gacha_plugin
from si_bot.qq import MessageEvent, QQRestClient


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


async def test_gacha_hg_token_exchange_and_sync_all_pools() -> None:
    grant_calls: list[dict[str, Any]] = []
    fail_grant = False

    async def handle_grant(request: web.Request) -> web.Response:
        payload = await request.json()
        grant_calls.append(payload)
        if fail_grant:
            return web.json_response({"status": 10001, "msg": "token expired"})
        assert payload == {
            "type": 1,
            "appCode": HG_ACCOUNT_APP_CODE,
            "token": "HG_MASTER_TOKEN",
        }
        return web.json_response({"status": 0, "data": {"token": "OAUTH_TMP_TOKEN"}})

    async def handle_binding_list(request: web.Request) -> web.Response:
        assert request.query.get("token") == "OAUTH_TMP_TOKEN"
        assert request.query.get("appCode") == "endfield"
        return web.json_response(
            {
                "status": 0,
                "data": {
                    "list": [
                        {
                            "appCode": "endfield",
                            "appName": "明日方舟：终末地",
                            "bindingList": [
                                {
                                    "uid": "998877",
                                    "roles": [
                                        {
                                            "roleId": "10086",
                                            "nickName": "源源庄掌柜",
                                            "serverId": "1",
                                        }
                                    ],
                                }
                            ],
                        }
                    ]
                },
            }
        )

    async def handle_u8(request: web.Request) -> web.Response:
        payload = await request.json()
        assert payload == {"uid": "998877", "token": "OAUTH_TMP_TOKEN"}
        return web.json_response({"status": 0, "data": {"token": "U8_LIVE_TOKEN"}})

    async def handle_char(request: web.Request) -> web.Response:
        assert request.query.get("token") == "U8_LIVE_TOKEN"
        assert request.query.get("server_id") == "1"
        pool = request.query.get("pool_type", "")
        if pool == "E_CharacterGachaPoolType_Special":
            return web.json_response(
                {
                    "code": 0,
                    "data": {
                        "list": [{"seqId": "5001", "charName": "莱万汀", "rarity": 6}],
                        "hasMore": False,
                    },
                }
            )
        if pool == "E_CharacterGachaPoolType_Rerun":
            return web.json_response(
                {
                    "code": 0,
                    "data": {
                        "list": [{"seqId": "5002", "charName": "洁尔佩塔", "rarity": 6}],
                        "hasMore": False,
                    },
                }
            )
        return web.json_response({"code": 0, "data": {"list": [], "hasMore": False}})

    app = web.Application()
    app.router.add_post("/user/oauth2/v2/grant", handle_grant)
    app.router.add_get("/account/binding/v1/binding_list", handle_binding_list)
    app.router.add_post("/account/binding/v1/u8_token_by_uid", handle_u8)
    app.router.add_get("/api/record/char", handle_char)

    async with test_utils.TestServer(app) as server:
        base = str(server.make_url(""))
        async with aiohttp.ClientSession() as session:
            client = EndfieldGachaClient(session)
            auth_info, rows = await client.sync_all_pools_by_hg_token(
                "HG_MASTER_TOKEN",
                host=base,
                as_base=base,
                binding_base=base,
            )
            assert auth_info == {
                "uid": "998877",
                "role_id": "10086",
                "nickname": "源源庄掌柜",
                "server_id": "1",
                "u8_token": "U8_LIVE_TOKEN",
            }
            assert len(rows) == 2
            assert {r["char_name"] for r in rows} == {"莱万汀", "洁尔佩塔"}

            fail_grant = True
            with pytest.raises(GachaAuthError, match="expired"):
                await client.sync_all_pools_by_hg_token(
                    "HG_MASTER_TOKEN",
                    host=base,
                    as_base=base,
                    binding_base=base,
                )


async def test_gacha_sync_command_bound_auto_expired_fallback_and_qr_flow(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(gacha_plugin, "_QR_POLL_INTERVAL", 0.005)
    db = Database(tmp_path / "gacha_cmd.db")
    await db.connect()
    try:
        api = AsyncMock(spec=QQRestClient)
        api.send_text = AsyncMock(return_value={})
        api.send_image = AsyncMock(return_value={})

        gacha_client = MagicMock(spec=EndfieldGachaClient)
        gacha_client.sync_all_pools_by_hg_token = AsyncMock(
            return_value=(
                {"nickname": "管理员A", "u8_token": "U8_1", "uid": "1", "role_id": "2", "server_id": "1"},
                [
                    {
                        "pool_type": "E_CharacterGachaPoolType_Special",
                        "seq_id": "10",
                        "char_id": "c1",
                        "char_name": "伊冯",
                        "rarity": 6,
                        "is_free": False,
                        "is_new": True,
                        "pulled_at": "1760000000",
                    }
                ],
            )
        )

        skland = MagicMock()
        skland.create_scan_login = AsyncMock(return_value=("SCAN_G1", "https://example.com/qr"))
        poll_seq = iter([(100, "", ""), (101, "", ""), (0, "CODE_OK", "")])
        skland.check_scan_status = AsyncMock(side_effect=lambda _sid: next(poll_seq))
        skland.get_token_by_scan_code = AsyncMock(return_value="NEW_HG_TOKEN")
        skland.exchange_token_to_cred = AsyncMock(return_value=("NEW_CRED", "NEW_SIGN"))
        skland.get_endfield_binding = AsyncMock(
            return_value={"role_id": "20001", "server_id": "1", "nickname": "扫码管理员"}
        )

        router = BotRouter(
            api=api,
            db=db,
            settings=Settings(DB_PATH=tmp_path / "gacha_cmd.db"),
            services={"gacha": gacha_client, "skland": skland},
        )
        gacha_plugin.register_gacha_plugin(router)

        # Scenario A: Bound user sends `/抽卡同步` -> auto-syncs using saved hg_token without QR
        await db.upsert_skland_account(
            user_openid="U_BOUND",
            hg_token="OLD_HG",
            cred="C",
            sign_token="S",
            role_id="2",
            server_id="1",
            nickname="管理员A",
        )
        ev_bound = MessageEvent.from_dispatch(
            "GROUP_AT_MESSAGE_CREATE",
            {
                "id": "m1",
                "content": "/抽卡同步",
                "group_openid": "G1",
                "author": {"member_openid": "U_BOUND"},
            },
        )
        assert ev_bound is not None
        await router.handle_event(ev_bound)
        gacha_client.sync_all_pools_by_hg_token.assert_awaited_once_with("OLD_HG", role_id="2")
        assert api.send_image.await_count == 1
        assert len(await db.get_gacha_records("U_BOUND")) == 1
        skland.create_scan_login.assert_not_awaited()

        # Scenario B: Bound user whose hg_token expired -> auto-generates QR code
        api.send_text.reset_mock()
        api.send_image.reset_mock()
        gacha_client.sync_all_pools_by_hg_token = AsyncMock(
            side_effect=GachaAuthError("token expired")
        )
        ev_exp = MessageEvent.from_dispatch(
            "GROUP_AT_MESSAGE_CREATE",
            {
                "id": "m2",
                "content": "/抽卡同步",
                "group_openid": "G1",
                "author": {"member_openid": "U_BOUND"},
            },
        )
        assert ev_exp is not None
        await router.handle_event(ev_exp)
        assert any("已过期" in call.args[2] for call in api.send_text.await_args_list)
        skland.create_scan_login.assert_awaited_once()
        task_b = gacha_plugin._ACTIVE_GACHA_QR_TASKS.pop("U_BOUND", None)
        if task_b is not None:
            task_b.cancel()
            await asyncio.gather(task_b, return_exceptions=True)

        # Scenario C: Unbound user sends `/抽卡同步` -> QR -> polls -> binds & syncs gacha card
        api.send_text.reset_mock()
        api.send_image.reset_mock()
        skland.create_scan_login.reset_mock()
        poll_seq = iter([(100, "", ""), (101, "", ""), (0, "CODE_OK", "")])
        gacha_client.sync_all_pools_by_hg_token = AsyncMock(
            return_value=(
                {"nickname": "扫码管理员", "u8_token": "U8_2", "uid": "9", "role_id": "20001", "server_id": "1"},
                [
                    {
                        "pool_type": "E_CharacterGachaPoolType_Special",
                        "seq_id": "99",
                        "char_id": "c2",
                        "char_name": "莱万汀",
                        "rarity": 6,
                        "is_free": False,
                        "is_new": True,
                        "pulled_at": "1760000100",
                    }
                ],
            )
        )
        ev_qr = MessageEvent.from_dispatch(
            "GROUP_AT_MESSAGE_CREATE",
            {
                "id": "m3",
                "content": "/抽卡同步",
                "group_openid": "G1",
                "author": {"member_openid": "U_NEW"},
            },
        )
        assert ev_qr is not None
        await router.handle_event(ev_qr)
        task_c = gacha_plugin._ACTIVE_GACHA_QR_TASKS.get("U_NEW")
        assert task_c is not None
        await asyncio.wait_for(task_c, timeout=2.0)

        # QR image sent first, then gacha stats PNG image sent after scan completes
        assert api.send_image.await_count == 2
        gacha_client.sync_all_pools_by_hg_token.assert_awaited_once_with("NEW_HG_TOKEN")
        acct_new = await db.get_skland_account("U_NEW")
        assert acct_new is not None and acct_new["hg_token"] == "NEW_HG_TOKEN"
        assert len(await db.get_gacha_records("U_NEW")) == 1

        # Scenario D: Explicit `/抽卡同步 扫码` forces QR flow even for bound user
        skland.create_scan_login.reset_mock()
        poll_seq = iter([(100, "", ""), (101, "", ""), (0, "CODE_OK", "")])
        ev_force = MessageEvent.from_dispatch(
            "GROUP_AT_MESSAGE_CREATE",
            {
                "id": "m4",
                "content": "/抽卡同步 扫码",
                "group_openid": "G1",
                "author": {"member_openid": "U_BOUND"},
            },
        )
        assert ev_force is not None
        await router.handle_event(ev_force)
        skland.create_scan_login.assert_awaited_once()
        task_d = gacha_plugin._ACTIVE_GACHA_QR_TASKS.pop("U_BOUND", None)
        if task_d is not None:
            await asyncio.wait_for(task_d, timeout=2.0)
    finally:
        for task in list(gacha_plugin._ACTIVE_GACHA_QR_TASKS.values()):
            task.cancel()
        if gacha_plugin._ACTIVE_GACHA_QR_TASKS:
            await asyncio.gather(*gacha_plugin._ACTIVE_GACHA_QR_TASKS.values(), return_exceptions=True)
            gacha_plugin._ACTIVE_GACHA_QR_TASKS.clear()
        await db.close()


def test_analyze_pulls_excludes_free_pulls_from_pity_and_tracks_weapon_pools() -> None:
    pool = "E_CharacterGachaPoolType_Special"
    records: list[dict[str, Any]] = []
    # 75 paid pulls + 10 free pulls (including a free 6-star) + 1 paid 6-star => paid cost = 76
    for i in range(1, 76):
        records.append(
            {
                "pool_type": pool,
                "seq_id": str(i),
                "char_id": "c_4",
                "char_name": f"四星{i}",
                "rarity": 4,
                "is_free": False,
                "pulled_at": str(1000 + i),
            }
        )
    for i in range(76, 86):
        records.append(
            {
                "pool_type": pool,
                "seq_id": str(i),
                "char_id": "c_free" if i == 80 else "c_4",
                "char_name": "免费六星" if i == 80 else f"免费四星{i}",
                "rarity": 6 if i == 80 else 4,
                "is_free": True,
                "pulled_at": str(1000 + i),
            }
        )
    records.append(
        {
            "pool_type": pool,
            "seq_id": "86",
            "char_id": "chr_0005_laevatain",
            "char_name": "莱万汀",
            "rarity": 6,
            "is_free": False,
            "pulled_at": "1086",
        }
    )

    stats = analyze_pulls(records)
    assert stats["total"] == 86
    assert stats["free_count"] == 10
    assert stats["six_count"] == 2
    assert stats["six_stars"][0]["is_free"] is True
    assert stats["six_stars"][0]["cost"] == 0
    assert stats["six_stars"][1]["char_name"] == "莱万汀"
    assert stats["six_stars"][1]["cost"] == 76
    assert stats["avg_six"] == 76.0
    assert stats["current_pity"] == 0


async def test_weapon_pool_sync_filter_command_and_icons(tmp_path: Path) -> None:
    async def handle_char(request: web.Request) -> web.Response:
        pool = request.query.get("pool_type", "")
        if pool == "E_CharacterGachaPoolType_Standard":
            return web.json_response(
                {
                    "code": 0,
                    "data": {
                        "list": [
                            {
                                "seqId": "201",
                                "charId": "chr_0008_ember",
                                "charName": "余烬",
                                "rarity": 6,
                                "isFree": False,
                                "gachaTs": "1760000200",
                            },
                            {
                                "seqId": "200",
                                "charId": "gift_book",
                                "charName": "情报书",
                                "kind": "gift_info",
                                "rarity": 4,
                                "gachaTs": "1760000199",
                            },
                        ],
                        "hasMore": False,
                    },
                }
            )
        return web.json_response({"code": 0, "data": {"list": [], "hasMore": False}})

    async def handle_wpn_pools(_request: web.Request) -> web.Response:
        return web.json_response(
            {
                "code": 0,
                "data": [
                    {"poolId": "weponbox_1_0_1", "poolName": "炽焰铸造", "poolType": "special"},
                    {"poolId": "weaponbox_constant_1", "poolName": "武库常驻", "poolType": "constant"},
                    {"poolId": "rerun_wpn_1", "poolName": "往期重铸", "poolType": "rerun"},
                ],
            }
        )

    async def handle_wpn_records(request: web.Request) -> web.Response:
        pid = request.query.get("pool_id", "")
        pids = request.query.get("pool_ids", "")
        if pid == "weponbox_1_0_1":
            return web.json_response(
                {
                    "code": 0,
                    "data": {
                        "list": [
                            {
                                "seqId": "11",
                                "poolId": "weponbox_1_0_1",
                                "poolName": "炽焰铸造",
                                "weaponId": "wpn_sword_0023",
                                "weaponName": "宏愿",
                                "rarity": 6,
                                "gachaTs": "1760000300",
                            },
                            {
                                "seqId": "10",
                                "poolId": "weponbox_1_0_1",
                                "poolName": "炽焰铸造",
                                "weaponId": "wpn_gift",
                                "weaponName": "赠礼",
                                "kind": "gift_token",
                                "rarity": 5,
                                "gachaTs": "1760000299",
                            },
                        ],
                        "hasMore": False,
                    },
                }
            )
        if pids == "rerun_wpn_1":
            return web.json_response(
                {
                    "code": 0,
                    "data": {
                        "list": [
                            {
                                "seqId": "5",
                                "poolId": "rerun_wpn_1",
                                "poolName": "往期重铸",
                                "poolType": "rerun",
                                "weaponId": "wpn_funnel_0005",
                                "weaponName": "悼亡诗",
                                "rarity": 6,
                                "gachaTs": "1760000400",
                            }
                        ],
                        "hasMore": False,
                    },
                }
            )
        return web.json_response({"code": 0, "data": {"list": [], "hasMore": False}})

    app = web.Application()
    app.router.add_get("/api/record/char", handle_char)
    app.router.add_get("/api/record/weapon/pool", handle_wpn_pools)
    app.router.add_get("/api/record/weapon", handle_wpn_records)

    assert resolve_pool_filter("武器") == (
        "全部武器申领",
        (
            "E_WeaponGachaPoolType_Special",
            "E_WeaponGachaPoolType_Constant",
            "E_WeaponGachaPoolType_Rerun",
        ),
    )
    assert resolve_pool_filter("未知卡池") is None

    db = Database(tmp_path / "wpn_gacha.db")
    await db.connect()
    try:
        async with test_utils.TestServer(app) as server:
            async with aiohttp.ClientSession() as session:
                client = EndfieldGachaClient(session)
                rows = await client._sync_pools_with_u8(
                    host=str(server.make_url("")),
                    token="T1",
                    server_id="1",
                )
        # gift_* items filtered out -> 1 char (Standard) + 2 weapon pulls
        assert len(rows) == 3
        await db.insert_gacha_records("U1", "G1", rows)

        warfarin = MagicMock()
        warfarin.fetch_operator_icon = AsyncMock(return_value=b"")
        warfarin.fetch_weapon_icon = AsyncMock(return_value=b"")

        api = AsyncMock(spec=QQRestClient)
        api.send_text = AsyncMock(return_value={})
        api.send_image = AsyncMock(return_value={})

        router = BotRouter(
            api=api,
            db=db,
            settings=Settings(DB_PATH=tmp_path / "wpn_gacha.db"),
            services={"gacha": client, "warfarin": warfarin},
        )
        gacha_plugin.register_gacha_plugin(router)

        for content in ("/寻访分析", "/寻访分析 武器", "/寻访分析 常驻"):
            ev = MessageEvent.from_dispatch(
                "GROUP_AT_MESSAGE_CREATE",
                {
                    "id": f"m_{content}",
                    "content": content,
                    "group_openid": "G1",
                    "author": {"member_openid": "U1"},
                },
            )
            assert ev is not None
            await router.handle_event(ev)

        assert api.send_image.await_count == 3
        warfarin.fetch_operator_icon.assert_awaited()
        warfarin.fetch_weapon_icon.assert_awaited()

        # Unknown pool filter returns friendly help text
        ev_bad = MessageEvent.from_dispatch(
            "GROUP_AT_MESSAGE_CREATE",
            {
                "id": "m_bad",
                "content": "/寻访分析 不存在的池",
                "group_openid": "G1",
                "author": {"member_openid": "U1"},
            },
        )
        assert ev_bad is not None
        await router.handle_event(ev_bad)
        assert "未识别的卡池名称" in api.send_text.await_args.args[2]
    finally:
        await db.close()


async def test_banner_phase_win_loss_big_pity_and_db_backfill(tmp_path: Path) -> None:
    pool_type = "E_CharacterGachaPoolType_Special"
    pool_meta = {
        "special_1_0_1": {
            "id": "special_1_0_1",
            "name": "熔火灼痕",
            "up_ids": ["chr_0005_laevatain"],
            "up_names": ["莱万汀"],
        },
        "special_1_0_2": {
            "id": "special_1_0_2",
            "name": "冰锋凛冽",
            "up_ids": ["chr_0009_yvonne"],
            "up_names": ["伊冯"],
        },
    }

    # Build pulls across 2 banners:
    # Banner 1: 55th pull hits UP -> "不歪"
    # Banner 2: 70th pull loses 50/50 -> "歪"; 120th pull (50 pity cost) hits 120 guarantee -> "大保底"
    pulls: list[dict[str, Any]] = []
    for i in range(1, 55):
        pulls.append(
            {
                "pool_type": pool_type,
                "pool_id": "special_1_0_1",
                "pool_name": "熔火灼痕",
                "seq_id": str(i),
                "char_id": "c_4",
                "char_name": "佩丽卡",
                "rarity": 4,
                "pulled_at": str(1000 + i),
            }
        )
    pulls.append(
        {
            "pool_type": pool_type,
            "pool_id": "special_1_0_1",
            "pool_name": "熔火灼痕",
            "seq_id": "55",
            "char_id": "chr_0005_laevatain",
            "char_name": "莱万汀",
            "rarity": 6,
            "pulled_at": "1055",
        }
    )
    for i in range(56, 125):
        pulls.append(
            {
                "pool_type": pool_type,
                "pool_id": "special_1_0_2",
                "pool_name": "冰锋凛冽",
                "seq_id": str(i),
                "char_id": "c_4",
                "char_name": "陈千语",
                "rarity": 4,
                "pulled_at": str(2000 + i),
            }
        )
    pulls.append(
        {
            "pool_type": pool_type,
            "pool_id": "special_1_0_2",
            "pool_name": "冰锋凛冽",
            "seq_id": "125",
            "char_id": "chr_0008_ember",
            "char_name": "余烬",
            "rarity": 6,
            "pulled_at": "2125",
        }
    )
    for i in range(126, 175):
        pulls.append(
            {
                "pool_type": pool_type,
                "pool_id": "special_1_0_2",
                "pool_name": "冰锋凛冽",
                "seq_id": str(i),
                "char_id": "c_4",
                "char_name": "陈千语",
                "rarity": 4,
                "pulled_at": str(2000 + i),
            }
        )
    pulls.append(
        {
            "pool_type": pool_type,
            "pool_id": "special_1_0_2",
            "pool_name": "冰锋凛冽",
            "seq_id": "175",
            "char_id": "chr_0009_yvonne",
            "char_name": "伊冯",
            "rarity": 6,
            "pulled_at": "2175",
        }
    )

    stats = analyze_pulls(pulls, pool_meta=pool_meta)
    assert stats["win_count"] == 1
    assert stats["win_total"] == 2
    assert stats["win_rate"] == 50.0

    six = stats["six_stars"]
    assert [(s["char_name"], s["pity_tag"], s["pool_name"], s["banner_pull"], s["cost"]) for s in six] == [
        ("莱万汀", "不歪", "熔火灼痕", 55, 55),
        ("余烬", "歪", "冰锋凛冽", 70, 70),
        ("伊冯", "大保底", "冰锋凛冽", 120, 50),
    ]
    summary = stats["pool_summaries"][0]
    assert summary["latest_banner_name"] == "冰锋凛冽"
    assert summary["latest_banner_pulls"] == 120
    assert summary["latest_banner_got_up"] is True

    # Test DB backfill on previously stored row missing pool_id/pool_name
    db = Database(tmp_path / "backfill.db")
    await db.connect()
    try:
        old_rec = [{**pulls[54], "pool_id": "", "pool_name": ""}]
        ins1 = await db.insert_gacha_records("U1", "G1", old_rec)
        assert ins1 == 1
        assert (await db.get_gacha_records("U1"))[0]["pool_name"] == ""

        # Re-inserting with pool_id/pool_name returns inserted==0 AND backfills columns!
        ins2 = await db.insert_gacha_records("U1", "G1", [pulls[54]])
        assert ins2 == 0
        updated = (await db.get_gacha_records("U1"))[0]
        assert updated["pool_id"] == "special_1_0_1"
        assert updated["pool_name"] == "熔火灼痕"
    finally:
        await db.close()
