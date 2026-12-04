"""Tests for Skland signature algorithm and client API integration."""

from __future__ import annotations

import hashlib
import hmac

import aiohttp
from aiohttp import test_utils, web

from si_bot.integrations.skland import SklandClient, generate_skland_signature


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
