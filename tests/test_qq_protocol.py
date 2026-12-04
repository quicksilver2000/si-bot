"""Tests for QQ Official Bot API v2 protocol, token caching, and WS gateway handling."""

from __future__ import annotations

import base64
from pathlib import Path
from unittest.mock import AsyncMock

import aiohttp
from aiohttp import test_utils, web

from si_bot.config import Settings
from si_bot.db import Database
from si_bot.framework import BotRouter, CommandContext
from si_bot.qq import MessageEvent, QQGatewayClient, QQRestClient, QQTokenManager, strip_urls


def test_strip_urls_replaces_http_links() -> None:
    text = "点击 https://example.com/a?x=1 或 http://foo.bar/test 查看"
    cleaned = strip_urls(text)
    assert "https://" not in cleaned
    assert "http://" not in cleaned
    assert "[链接已隐藏]" in cleaned


async def test_token_manager_caches_and_refreshes() -> None:
    calls = 0

    async def handle_token(request: web.Request) -> web.Response:
        nonlocal calls
        calls += 1
        body = await request.json()
        assert body == {"appId": "10001", "clientSecret": "sec"}
        return web.json_response({"access_token": f"tok_{calls}", "expires_in": 7200})

    app = web.Application()
    app.router.add_post("/app/getAppAccessToken", handle_token)
    async with test_utils.TestServer(app) as server:
        async with aiohttp.ClientSession() as session:
            mgr = QQTokenManager(
                session,
                app_id="10001",
                client_secret="sec",
                auth_url=str(server.make_url("/app/getAppAccessToken")),
            )
            t1 = await mgr.get_token()
            t2 = await mgr.get_token()
            assert t1 == "tok_1"
            assert t2 == "tok_1"
            assert calls == 1

            t3 = await mgr.get_token(force_refresh=True)
            assert t3 == "tok_2"
            assert calls == 2


async def test_rest_upload_image_base64_and_send_media() -> None:
    captured: list[tuple[str, dict]] = []

    async def handle_files(request: web.Request) -> web.Response:
        body = await request.json()
        captured.append(("files", body))
        assert request.headers["Authorization"] == "QQBot fake_tok"
        return web.json_response({"file_info": "FILE_INFO_123"})

    async def handle_msgs(request: web.Request) -> web.Response:
        body = await request.json()
        captured.append(("messages", body))
        return web.json_response({"id": "msg_out_1"})

    app = web.Application()
    app.router.add_post("/v2/groups/G1/files", handle_files)
    app.router.add_post("/v2/groups/G1/messages", handle_msgs)

    fake_token_mgr = AsyncMock()
    fake_token_mgr.get_token = AsyncMock(return_value="fake_tok")

    async with test_utils.TestServer(app) as server:
        async with aiohttp.ClientSession() as session:
            client = QQRestClient(
                session,
                fake_token_mgr,
                api_base=str(server.make_url("")),
            )
            raw_img = b"\x89PNG\r\n\x1a\n" + b"0" * 64
            await client.send_image("group", "G1", raw_img, msg_id="in_1", msg_seq=2)

    assert captured[0][0] == "files"
    assert captured[0][1]["file_type"] == 1
    assert captured[0][1]["srv_send_msg"] is False
    assert base64.b64decode(captured[0][1]["file_data"]) == raw_img

    assert captured[1][0] == "messages"
    assert captured[1][1]["msg_type"] == 7
    assert captured[1][1]["media"] == {"file_info": "FILE_INFO_123"}
    assert captured[1][1]["msg_id"] == "in_1"
    assert captured[1][1]["msg_seq"] == 2


async def test_command_context_msg_seq_increments_and_router_parses_at(tmp_path: Path) -> None:
    db = Database(tmp_path / "test.db")
    await db.connect()
    try:
        api = AsyncMock(spec=QQRestClient)
        api.send_text = AsyncMock(return_value={})
        settings = Settings(DB_PATH=tmp_path / "test.db")
        router = BotRouter(api=api, db=db, settings=settings)

        received_args: list[str] = []

        @router.command("ping", aliases=("测",))
        async def cmd_ping(ctx: CommandContext) -> None:
            received_args.extend(ctx.args)
            await ctx.reply_text("pong 1")
            await ctx.reply_text("pong 2")

        ev = MessageEvent.from_dispatch(
            "GROUP_AT_MESSAGE_CREATE",
            {
                "id": "m1",
                "content": "<@!999999> /测 argA argB",
                "group_openid": "GRP_1",
                "author": {"member_openid": "USR_1"},
            },
        )
        assert ev is not None
        await router.handle_event(ev)

        assert received_args == ["argA", "argB"]
        assert api.send_text.await_count == 2
        assert api.send_text.await_args_list[0].kwargs["msg_seq"] == 1
        assert api.send_text.await_args_list[1].kwargs["msg_seq"] == 2
    finally:
        await db.close()


async def test_gateway_handles_hello_identify_and_dispatch() -> None:
    dispatched: list[MessageEvent] = []

    async def on_msg(ev: MessageEvent) -> None:
        dispatched.append(ev)

    fake_ws = AsyncMock()
    fake_ws.closed = False
    fake_ws.send_json = AsyncMock()

    token_mgr = AsyncMock()
    token_mgr.get_token = AsyncMock(return_value="tok_ws")
    rest = AsyncMock()

    async with aiohttp.ClientSession() as session:
        gw = QQGatewayClient(session, token_mgr, rest, on_msg)
        await gw._handle_payload(fake_ws, {"op": 10, "d": {"heartbeat_interval": 45000}})
        await gw._cancel_heartbeat()

        identify_call = fake_ws.send_json.await_args.args[0]
        assert identify_call["op"] == 2
        assert identify_call["d"]["intents"] == 33554432
        assert identify_call["d"]["token"] == "QQBot tok_ws"

        await gw._handle_payload(
            fake_ws,
            {
                "op": 0,
                "s": 7,
                "t": "READY",
                "d": {"session_id": "sess_abc", "user": {"username": "SI-Bot"}},
            },
        )
        assert gw._session_id == "sess_abc"
        assert gw._last_seq == 7

        await gw._handle_payload(
            fake_ws,
            {
                "op": 0,
                "s": 8,
                "t": "C2C_MESSAGE_CREATE",
                "d": {
                    "id": "c2c_1",
                    "content": "/帮助",
                    "author": {"user_openid": "U_PRIVATE"},
                },
            },
        )
        # Allow background dispatch task to finish
        for task in list(gw._background_tasks):
            await task
        assert len(dispatched) == 1
        assert dispatched[0].scene == "c2c"
        assert dispatched[0].user_openid == "U_PRIVATE"
