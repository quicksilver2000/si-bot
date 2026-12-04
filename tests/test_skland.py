"""Tests for Skland signature algorithm and client API integration."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import io
from pathlib import Path
from unittest.mock import AsyncMock

import aiohttp
import pytest
from aiohttp import test_utils, web
from PIL import Image

from si_bot.config import Settings
from si_bot.db import Database
from si_bot.framework import BotRouter, DailyScheduler
from si_bot.integrations.skland import SklandClient, generate_skland_signature
from si_bot.plugins import skland_plugin
from si_bot.qq import MessageEvent, QQRestClient
from si_bot.render import render_crisis_card, render_monument_card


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


async def test_skland_indie_hard_monument_and_crisis_contract_endpoints(
    tmp_path: Path,
) -> None:
    async def handle_indie_hard(request: web.Request) -> web.Response:
        assert request.headers.get("sk-game-role") == "3_EF_MON_1_1"
        return web.json_response(
            {
                "code": 0,
                "data": {
                    "base": {"name": "丰碑管理员"},
                    "indieHard": {
                        "indieHardGroups": [
                            {
                                "id": "ih_1",
                                "name": "影拓丰碑·灼痛疤痕",
                                "isInActivity": True,
                                "achieve": {"isPlated": True},
                                "dungeonGroups": [
                                    {
                                        "normalDungeon": {
                                            "id": "stg_n1",
                                            "name": "寂灭高地",
                                            "recommendLevel": 70,
                                            "isPass": True,
                                            "bestRecord": {
                                                "passTs": 48,
                                                "indicatorCount": 4,
                                                "chars": [
                                                    {"name": "莱万汀"},
                                                    {"name": "佩丽卡"},
                                                ],
                                            },
                                        },
                                        "hardDungeon": {
                                            "id": "stg_h1",
                                            "name": "寂灭高地",
                                            "recommendLevel": 80,
                                            "isPass": True,
                                            "bestRecord": {
                                                "passTs": 75,
                                                "indicatorCount": 8,
                                                "chars": [
                                                    {"name": "莱万汀"},
                                                    {"name": "佩丽卡"},
                                                    {"name": "祀"},
                                                ],
                                            },
                                        },
                                    }
                                ],
                            }
                        ]
                    },
                },
            }
        )

    async def handle_crisis_contract(request: web.Request) -> web.Response:
        assert request.headers.get("sk-game-role") == "3_EF_MON_1_1"
        return web.json_response(
            {
                "code": 0,
                "data": {
                    "base": {"name": "丰碑管理员"},
                    "crisisContract": {
                        "status": {
                            "id": "cc_1",
                            "name": "危机合约·第一赛季",
                            "highest": 24,
                            "challengeCount": 5,
                            "achieve": {"isPlated": True},
                            "weeklyMission": {"count": 2, "total": 2},
                            "indicatorMission": {"count": 6, "total": 8},
                            "stageMission": {"count": 3, "total": 3},
                        },
                        "dungeon": {"id": "cc_stg_1", "name": "焦土矿场"},
                    },
                },
            }
        )

    app = web.Application()
    app.router.add_get("/api/v1/game/endfield/card/indie-hard", handle_indie_hard)
    app.router.add_get("/api/v1/game/endfield/card/crisis-contract", handle_crisis_contract)

    db = Database(tmp_path / "monument.db")
    await db.connect()
    try:
        await db.upsert_skland_account(
            user_openid="U_MON",
            hg_token="HG_TOK",
            cred="CRED_M",
            sign_token="SIGN_M",
            role_id="EF_MON_1",
            server_id="1",
            nickname="丰碑管理员",
            auto_signin=True,
        )
        async with test_utils.TestServer(app) as server:
            async with aiohttp.ClientSession() as session:
                client = SklandClient(session)
                client.ZONAI_BASE = str(server.make_url("")).rstrip("/")  # type: ignore[misc]

                mon_res = await client.get_endfield_monuments(
                    "CRED_M", "SIGN_M", role_id="EF_MON_1", server_id="1"
                )
                assert mon_res["nickname"] == "丰碑管理员"
                mn = mon_res["monuments"][0]
                assert mn["event_name"] == "影拓丰碑·灼痛疤痕"
                assert mn["name"] == "寂灭高地"
                assert mn["normal_cleared"] is True
                assert mn["hard_cleared"] is True
                assert mn["normal_ts"] == 48
                assert mn["hard_ts"] == 75
                assert mn["score"] == 8
                assert mn["plated"] is True
                assert mn["team"] == ["莱万汀", "佩丽卡", "祀"]
                assert render_monument_card("丰碑管理员", mon_res["monuments"]).startswith(
                    b"\x89PNG"
                )

                cc_res = await client.get_endfield_crisis(
                    "CRED_M", "SIGN_M", role_id="EF_MON_1", server_id="1"
                )
                cc = cc_res["crisis"][0]
                assert cc["season_name"] == "危机合约·第一赛季"
                assert cc["stage_name"] == "焦土矿场"
                assert cc["max_score"] == 24
                assert cc["rank"] == "已镀层"
                assert cc["tags_count"] == 6
                assert cc["tasks_done"] == 11
                assert cc["tasks_total"] == 13
                assert cc["attempts"] == 5
                assert render_crisis_card("丰碑管理员", cc_res["crisis"]).startswith(b"\x89PNG")

                # Verify /影拓丰碑 command end-to-end through BotRouter
                api = AsyncMock(spec=QQRestClient)
                api.send_image = AsyncMock(return_value={})
                api.send_text = AsyncMock(return_value={})
                router = BotRouter(
                    api=api,
                    db=db,
                    settings=Settings(DB_PATH=tmp_path / "monument.db"),
                    services={"skland": client},
                )
                scheduler = DailyScheduler("Asia/Shanghai")
                skland_plugin.register_skland_plugin(router, scheduler)

                ev = MessageEvent.from_dispatch(
                    "GROUP_AT_MESSAGE_CREATE",
                    {
                        "id": "m_mon",
                        "content": "/影拓丰碑",
                        "group_openid": "G_MON",
                        "author": {"member_openid": "U_MON"},
                    },
                )
                assert ev is not None
                await router.handle_event(ev)
                assert api.send_image.await_count == 1
                assert bytes(api.send_image.await_args.args[2]).startswith(b"\x89PNG")
    finally:
        await db.close()


async def test_skland_profile_shows_all_six_stars_filters_five_stars_and_renders_avatars(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    avatar_buf = io.BytesIO()
    Image.new("RGBA", (128, 128), (244, 208, 63, 255)).save(avatar_buf, format="PNG")
    avatar_png = avatar_buf.getvalue()

    rendered_counts: list[int] = []
    orig_render = skland_plugin.render_profile_card

    def _spy_render(*args: object, **kwargs: object) -> bytes:
        chars = kwargs.get("chars") if "chars" in kwargs else args[2]
        assert isinstance(chars, list)
        rendered_counts.append(len(chars))
        return orig_render(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(skland_plugin, "render_profile_card", _spy_render)

    async def handle_card(request: web.Request) -> web.Response:
        base_url = f"http://{request.host}"
        chars = []
        for i in range(1, 16):  # 15 six-star operators (> old 12 limit)
            chars.append(
                {
                    "id": f"c6_{i}",
                    "level": 80 + (i % 10),
                    "potentialLevel": i % 6,
                    "evolvePhase": 3,
                    "charData": {
                        "name": f"六星干员{i}",
                        "rarity": {"value": 6},
                        "profession": {"value": "辅助"},
                        "property": {"value": "寒冷"},
                        "avatarRtUrl": f"{base_url}/avatar/c6_{i}.png",
                    },
                    "weapon": {"level": 90, "weaponData": {"name": "专武"}},
                }
            )
        for i in range(1, 4):  # 3 five-star operators
            chars.append(
                {
                    "id": f"c5_{i}",
                    "level": 60,
                    "potentialLevel": 1,
                    "evolvePhase": 2,
                    "charData": {
                        "name": f"五星干员{i}",
                        "rarity": {"value": 5},
                        "avatarSqUrl": f"{base_url}/avatar/c5_{i}.png",
                    },
                    "weapon": {"level": 60, "weaponData": {"name": "制式武器"}},
                }
            )
        chars.append(
            {
                "id": "c4_1",
                "level": 40,
                "charData": {"name": "四星干员1", "rarity": {"value": 4}},
                "weapon": {"weaponData": {"name": "初始武器"}},
            }
        )
        return web.json_response(
            {
                "code": 0,
                "data": {
                    "detail": {
                        "base": {"name": "面板管理员", "level": 55, "roleId": "EF_PROF"},
                        "dungeon": {"curStamina": 100, "maxStamina": 240, "maxTs": 0},
                        "chars": chars,
                    }
                },
            }
        )

    async def handle_avatar(_request: web.Request) -> web.Response:
        return web.Response(body=avatar_png, content_type="image/png")

    app = web.Application()
    app.router.add_get("/api/v1/game/endfield/card/detail", handle_card)
    app.router.add_get("/avatar/{name}", handle_avatar)

    cache_dir = tmp_path / "cache"
    db = Database(tmp_path / "profile.db")
    await db.connect()
    try:
        await db.upsert_skland_account(
            user_openid="U_PROF",
            hg_token="HG",
            cred="CRED_P",
            sign_token="SIGN_P",
            role_id="EF_PROF",
            server_id="1",
            nickname="面板管理员",
            auto_signin=True,
        )
        async with test_utils.TestServer(app) as server:
            async with aiohttp.ClientSession() as session:
                client = SklandClient(session)
                client.ZONAI_BASE = str(server.make_url("")).rstrip("/")  # type: ignore[misc]

                api = AsyncMock(spec=QQRestClient)
                api.send_image = AsyncMock(return_value={})
                api.send_text = AsyncMock(return_value={})
                router = BotRouter(
                    api=api,
                    db=db,
                    settings=Settings(DB_PATH=tmp_path / "profile.db", CACHE_DIR=cache_dir),
                    services={"skland": client},
                )
                scheduler = DailyScheduler("Asia/Shanghai")
                skland_plugin.register_skland_plugin(router, scheduler)

                for idx, cmd in enumerate(("/面板", "/面板 5星", "/面板 仅5星", "/面板 全部"), start=1):
                    ev = MessageEvent.from_dispatch(
                        "GROUP_AT_MESSAGE_CREATE",
                        {
                            "id": f"m_p_{idx}",
                            "content": cmd,
                            "group_openid": "G_PROF",
                            "author": {"member_openid": "U_PROF"},
                        },
                    )
                    assert ev is not None
                    await router.handle_event(ev)

                assert rendered_counts == [15, 18, 3, 19]
                assert api.send_image.await_count == 4
                for call in api.send_image.await_args_list:
                    assert bytes(call.args[2]).startswith(b"\x89PNG")
                # Avatars persisted to disk cache
                assert len(list((cache_dir / "skland_avatars").glob("*.img"))) == 18
    finally:
        await db.close()


async def test_skland_spaceship_parses_room_types_hub_level_and_staff_avatars(
    tmp_path: Path,
) -> None:
    av_buf = io.BytesIO()
    Image.new("RGBA", (96, 96), (56, 189, 248, 255)).save(av_buf, format="PNG")
    av_png = av_buf.getvalue()

    async def handle_card(request: web.Request) -> web.Response:
        base_url = f"http://{request.host}"
        return web.json_response(
            {
                "code": 0,
                "data": {
                    "detail": {
                        "base": {"name": "帝江管理员", "level": 52, "roleId": "EF_SHIP"},
                        "dungeon": {"curStamina": 120, "maxStamina": 240, "maxTs": 0},
                        "chars": [
                            {
                                "id": "hash_laevat",
                                "level": 90,
                                "charData": {
                                    "id": "hash_laevat",
                                    "name": "莱万汀",
                                    "rarity": {"value": 6},
                                    "avatarSqUrl": f"{base_url}/av/laevat.png",
                                    "abilityTalents": [{"id": "chr_0016_laevat_1"}],
                                },
                                "weapon": {"weaponData": {"name": "熔铸火焰"}},
                            },
                            {
                                "id": "char_perlica_hash",
                                "level": 80,
                                "charData": {
                                    "id": "char_perlica_hash",
                                    "name": "佩丽卡",
                                    "rarity": {"value": 5},
                                    "avatarSqUrl": f"{base_url}/av/perlica.png",
                                },
                                "weapon": {"weaponData": {"name": "协议手杖"}},
                            },
                        ],
                        "spaceShip": {
                            "rooms": [
                                {"id": "rm_3", "type": 3, "level": 2, "chars": []},
                                {
                                    "id": "rm_1_b",
                                    "type": 1,
                                    "level": 3,
                                    "chars": [
                                        {
                                            "charId": "char_perlica_hash",
                                            "favorability": 12,
                                            "physicalStrength": 88,
                                        }
                                    ],
                                },
                                {
                                    "id": "rm_0",
                                    "type": 0,
                                    "level": 5,
                                    "chars": [
                                        {
                                            "charId": "chr_0016_laevat",
                                            "favorability": 20,
                                            "physicalStrength": 95,
                                        }
                                    ],
                                },
                                {"id": "rm_2", "type": 2, "level": 4, "chars": []},
                                {"id": "rm_5", "type": 5, "level": 2, "chars": []},
                                {"id": "rm_1_a", "type": 1, "level": 3, "chars": []},
                            ]
                        },
                    }
                },
            }
        )

    async def handle_avatar(_request: web.Request) -> web.Response:
        return web.Response(body=av_png, content_type="image/png")

    app = web.Application()
    app.router.add_get("/api/v1/game/endfield/card/detail", handle_card)
    app.router.add_get("/av/{name}", handle_avatar)

    cache_dir = tmp_path / "cache"
    db = Database(tmp_path / "ship.db")
    await db.connect()
    try:
        await db.upsert_skland_account(
            user_openid="U_SHIP",
            hg_token="HG",
            cred="CRED_S",
            sign_token="SIGN_S",
            role_id="EF_SHIP",
            server_id="1",
            nickname="帝江管理员",
            auto_signin=True,
        )
        async with test_utils.TestServer(app) as server:
            async with aiohttp.ClientSession() as session:
                client = SklandClient(session)
                client.ZONAI_BASE = str(server.make_url("")).rstrip("/")  # type: ignore[misc]

                card = await client.get_endfield_card(
                    "CRED_S", "SIGN_S", role_id="EF_SHIP", server_id="1"
                )
                ship = card["spaceship"]
                assert ship["control_level"] == 5
                assert [r["name"] for r in ship["rooms"]] == [
                    "总控中枢",
                    "会客室",
                    "制造舱 I",
                    "制造舱 II",
                    "培养舱",
                    "会客室(展示区)",
                ]
                assert ship["total_staff"] == 2
                staff_names = [m["name"] for r in ship["rooms"] for m in r["staff"]]
                assert staff_names == ["莱万汀", "佩丽卡"]

                api = AsyncMock(spec=QQRestClient)
                api.send_image = AsyncMock(return_value={})
                api.send_text = AsyncMock(return_value={})
                router = BotRouter(
                    api=api,
                    db=db,
                    settings=Settings(DB_PATH=tmp_path / "ship.db", CACHE_DIR=cache_dir),
                    services={"skland": client},
                )
                scheduler = DailyScheduler("Asia/Shanghai")
                skland_plugin.register_skland_plugin(router, scheduler)

                ev = MessageEvent.from_dispatch(
                    "GROUP_AT_MESSAGE_CREATE",
                    {
                        "id": "m_ship",
                        "content": "/帝江号查询",
                        "group_openid": "G_SHIP",
                        "author": {"member_openid": "U_SHIP"},
                    },
                )
                assert ev is not None
                await router.handle_event(ev)
                assert api.send_image.await_count == 1
                png_bytes = bytes(api.send_image.await_args.args[2])
                assert png_bytes.startswith(b"\x89PNG")
                with Image.open(io.BytesIO(png_bytes)) as rendered:
                    assert rendered.height > 650
    finally:
        await db.close()
