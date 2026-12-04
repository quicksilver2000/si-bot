"""Tests for Skland signature algorithm and client API integration."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
from pathlib import Path
from unittest.mock import AsyncMock

import aiohttp
import pytest
from aiohttp import test_utils, web

from si_bot.config import Settings
from si_bot.db import Database
from si_bot.framework import BotRouter, DailyScheduler
from si_bot.integrations.skland import SklandClient, generate_skland_signature
from si_bot.plugins import skland_plugin
from si_bot.qq import MessageEvent, QQRestClient


def test_generate_skland_signature_vector() -> None:
    sign, ts, header_ca = generate_skland_signature(
        "/api/v1/game/endfield/attendance",
        "POST",
        body_data=None,
        sign_token="secret_sign_token",
        d_id="dev123",
        platform="1",
        v_name="1.5.1",
        timestamp="1700000000",
    )
    expected_ca = '{"platform":"1","timestamp":"1700000000","dId":"dev123","vName":"1.5.1"}'
    assert ts == "1700000000"
    assert header_ca == expected_ca

    raw = f"/api/v1/game/endfield/attendance1700000000{expected_ca}"
    expected_hmac = hmac.new(b"secret_sign_token", raw.encode(), hashlib.sha256).hexdigest()
    expected_md5 = hashlib.md5(expected_hmac.encode()).hexdigest()
    assert sign == expected_md5


async def test_skland_attendance_and_card_parsing() -> None:
    async def handle_binding(request: web.Request) -> web.Response:
        assert "sign" in request.headers
        assert request.headers["cred"] == "CRED_1"
        return web.json_response(
            {
                "code": 0,
                "data": {
                    "list": [
                        {
                            "appCode": "endfield",
                            "bindingList": [
                                {
                                    "uid": "10086",
                                    "isDefault": True,
                                    "roles": [
                                        {
                                            "roleId": "EF_001",
                                            "serverId": "1",
                                            "nickname": "佩丽卡管理员",
                                        }
                                    ],
                                }
                            ],
                        }
                    ]
                },
            }
        )

    async def handle_attendance(request: web.Request) -> web.Response:
        assert request.headers.get("sk-game-role") == "3_EF_001_1"
        return web.json_response(
            {
                "code": 0,
                "data": {
                    "awardIds": [{"id": "aw_1", "count": 500}],
                    "resourceInfoMap": {"aw_1": {"name": "折金票"}},
                },
            }
        )

    async def handle_card(request: web.Request) -> web.Response:
        return web.json_response(
            {
                "code": 0,
                "data": {
                    "detail": {
                        "base": {"name": "佩丽卡管理员", "level": 42, "roleId": "EF_001"},
                        "dungeon": {"curStamina": 180, "maxStamina": 240, "maxTs": 0},
                        "dailyMission": {"dailyActivation": 80, "maxDailyActivation": 100},
                        "chars": [
                            {
                                "charData": {"name": "佩丽卡", "rarity": {"value": 6}},
                                "level": 70,
                                "potentialLevel": 2,
                                "weapon": {"weaponData": {"name": "协议手杖"}},
                            }
                        ],
                    }
                },
            }
        )

    app = web.Application()
    app.router.add_get("/api/v1/game/player/binding", handle_binding)
    app.router.add_post("/api/v1/game/endfield/attendance", handle_attendance)
    app.router.add_get("/api/v1/game/endfield/card/detail", handle_card)

    async with test_utils.TestServer(app) as server:
        async with aiohttp.ClientSession() as session:
            client = SklandClient(session)
            client.ZONAI_BASE = str(server.make_url(""))  # type: ignore[misc]

            binding = await client.get_endfield_binding("CRED_1", "SIGN_1")
            assert binding == {"role_id": "EF_001", "server_id": "1", "nickname": "佩丽卡管理员"}

            att = await client.endfield_attendance(
                "CRED_1", "SIGN_1", role_id="EF_001", server_id="1"
            )
            assert att["rewards"] == ["折金票x500"]

            card = await client.get_endfield_card(
                "CRED_1", "SIGN_1", role_id="EF_001", server_id="1"
            )
            assert card["stamina"] == 180
            assert card["chars"][0]["name"] == "佩丽卡"
            assert card["chars"][0]["rarity"] == 6


async def test_skland_qr_scan_status_and_poll_flow(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    poll_calls = 0

    async def handle_gen_scan(_request: web.Request) -> web.Response:
        return web.json_response(
            {
                "status": 0,
                "msg": "OK",
                "type": "A",
                "data": {
                    "scanId": "sid-1",
                    "scanUrl": "hypergryph://scan_login?scanId=sid-1",
                },
            }
        )

    async def handle_scan_status(request: web.Request) -> web.Response:
        nonlocal poll_calls
        assert request.query.get("scanId") == "sid-1"
        poll_calls += 1
        if poll_calls == 1:
            return web.json_response({"status": 100, "msg": "未扫码", "type": "A"})
        if poll_calls == 2:
            return web.json_response({"status": 101, "msg": "已扫码待确认", "type": "A"})
        return web.json_response(
            {"status": 0, "msg": "OK", "type": "A", "data": {"scanCode": "sc-ok"}}
        )

    async def handle_token_by_scan(request: web.Request) -> web.Response:
        body = await request.json()
        assert body == {"scanCode": "sc-ok"}
        return web.json_response({"status": 0, "msg": "OK", "data": {"token": "hg-tok"}})

    async def handle_grant(request: web.Request) -> web.Response:
        body = await request.json()
        assert body["token"] == "hg-tok"
        return web.json_response({"status": 0, "msg": "OK", "data": {"code": "oauth-code"}})

    async def handle_generate_cred(request: web.Request) -> web.Response:
        body = await request.json()
        assert body["code"] == "oauth-code"
        return web.json_response(
            {"code": 0, "data": {"cred": "CRED_QR", "token": "SIGN_QR"}}
        )

    async def handle_binding(_request: web.Request) -> web.Response:
        return web.json_response(
            {
                "code": 0,
                "data": {
                    "list": [
                        {
                            "appCode": "endfield",
                            "bindingList": [
                                {
                                    "uid": "10086",
                                    "isDefault": True,
                                    "roles": [
                                        {
                                            "roleId": "EF_QR_1",
                                            "serverId": "1",
                                            "nickname": "测试管理员",
                                        }
                                    ],
                                }
                            ],
                        }
                    ]
                },
            }
        )

    app = web.Application()
    app.router.add_post("/general/v1/gen_scan/login", handle_gen_scan)
    app.router.add_get("/general/v1/scan_status", handle_scan_status)
    app.router.add_post("/user/auth/v1/token_by_scan_code", handle_token_by_scan)
    app.router.add_post("/user/oauth2/v2/grant", handle_grant)
    app.router.add_post("/web/v1/user/auth/generate_cred_by_code", handle_generate_cred)
    app.router.add_get("/api/v1/game/player/binding", handle_binding)

    monkeypatch.setattr(skland_plugin, "_QR_POLL_INTERVAL", 0.01)

    db = Database(tmp_path / "qr_ok.db")
    await db.connect()
    try:
        async with test_utils.TestServer(app) as server:
            async with aiohttp.ClientSession() as session:
                client = SklandClient(session)
                base_url = str(server.make_url(""))
                client.AS_BASE = base_url  # type: ignore[misc]
                client.ZONAI_BASE = base_url  # type: ignore[misc]

                api = AsyncMock(spec=QQRestClient)
                api.send_text = AsyncMock(return_value={})
                api.send_image = AsyncMock(return_value={})

                router = BotRouter(
                    api=api,
                    db=db,
                    settings=Settings(DB_PATH=tmp_path / "qr_ok.db"),
                    services={"skland": client},
                )
                scheduler = DailyScheduler("Asia/Shanghai")
                skland_plugin.register_skland_plugin(router, scheduler)

                ev = MessageEvent.from_dispatch(
                    "GROUP_AT_MESSAGE_CREATE",
                    {
                        "id": "m_qr_ok",
                        "content": "/绑定",
                        "group_openid": "G_QR",
                        "author": {"member_openid": "U_QR_OK"},
                    },
                )
                assert ev is not None
                await router.handle_event(ev)

                assert api.send_image.await_count == 1
                task = skland_plugin._ACTIVE_QR_TASKS.get("U_QR_OK")
                assert isinstance(task, asyncio.Task)
                await asyncio.wait_for(task, timeout=5.0)

                assert poll_calls == 3
                assert api.send_text.await_count == 1
                reply_text = str(api.send_text.await_args.args[2])
                assert "扫码绑定成功" in reply_text
                assert "测试管理员" in reply_text

                saved = await db.get_skland_account("U_QR_OK")
                assert saved is not None
                assert saved["role_id"] == "EF_QR_1"
                assert saved["nickname"] == "测试管理员"
    finally:
        await db.close()


async def test_skland_qr_scan_expired_status(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    poll_calls = 0

    async def handle_gen_scan(_request: web.Request) -> web.Response:
        return web.json_response(
            {
                "status": 0,
                "msg": "OK",
                "type": "A",
                "data": {
                    "scanId": "sid-exp",
                    "scanUrl": "hypergryph://scan_login?scanId=sid-exp",
                },
            }
        )

    async def handle_scan_status(_request: web.Request) -> web.Response:
        nonlocal poll_calls
        poll_calls += 1
        if poll_calls == 1:
            return web.json_response({"status": 100, "msg": "未扫码", "type": "A"})
        return web.json_response({"status": 102, "msg": "二维码已过期", "type": "A"})

    app = web.Application()
    app.router.add_post("/general/v1/gen_scan/login", handle_gen_scan)
    app.router.add_get("/general/v1/scan_status", handle_scan_status)

    monkeypatch.setattr(skland_plugin, "_QR_POLL_INTERVAL", 0.01)

    db = Database(tmp_path / "qr_exp.db")
    await db.connect()
    try:
        async with test_utils.TestServer(app) as server:
            async with aiohttp.ClientSession() as session:
                client = SklandClient(session)
                base_url = str(server.make_url(""))
                client.AS_BASE = base_url  # type: ignore[misc]

                api = AsyncMock(spec=QQRestClient)
                api.send_text = AsyncMock(return_value={})
                api.send_image = AsyncMock(return_value={})

                router = BotRouter(
                    api=api,
                    db=db,
                    settings=Settings(DB_PATH=tmp_path / "qr_exp.db"),
                    services={"skland": client},
                )
                scheduler = DailyScheduler("Asia/Shanghai")
                skland_plugin.register_skland_plugin(router, scheduler)

                ev = MessageEvent.from_dispatch(
                    "GROUP_AT_MESSAGE_CREATE",
                    {
                        "id": "m_qr_exp",
                        "content": "/绑定",
                        "group_openid": "G_QR",
                        "author": {"member_openid": "U_QR_EXP"},
                    },
                )
                assert ev is not None
                await router.handle_event(ev)

                assert api.send_image.await_count == 1
                task = skland_plugin._ACTIVE_QR_TASKS.get("U_QR_EXP")
                assert isinstance(task, asyncio.Task)
                await asyncio.wait_for(task, timeout=5.0)

                assert poll_calls == 2
                assert api.send_text.await_count == 1
                reply_text = str(api.send_text.await_args.args[2])
                assert "二维码已过期" in reply_text
    finally:
        await db.close()
