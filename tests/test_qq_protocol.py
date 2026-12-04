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
from si_bot.qq import (
    MessageEvent,
    QQGatewayClient,
    QQRestClient,
    QQTokenManager,
    strip_urls,
    sync_menu_and_panels,
)
from si_bot.qq.menu import build_default_c2c_menu, build_default_panel_items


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


def _qq_char_width(s: str) -> int:
    return sum(2 if ord(ch) > 127 else 1 for ch in s)


def test_menu_and_panel_payloads_respect_qq_limits() -> None:
    menu = build_default_c2c_menu()
    assert 1 <= len(menu) <= 10
    for item in menu:
        assert _qq_char_width(item["name"]) <= 10
        if item["type"] == "menu":
            subs = item["sub_menu_items"]
            assert 1 <= len(subs) <= 5
            for sub in subs:
                assert _qq_char_width(sub["name"]) <= 14

    for scope in ("group", "c2c"):
        panel = build_default_panel_items(scope)
        assert 1 <= len(panel) <= 20
        for p in panel:
            assert len(p["name"]) <= 14
            assert len(p["desc"]) <= 30


async def test_sync_menu_and_panels_create_idempotent_and_resilient() -> None:
    state: dict[str, object] = {"menu": [], "panels": {"group": [], "c2c": []}}
    calls: list[str] = []

    async def handle_get_menu(_req: web.Request) -> web.Response:
        calls.append("GET /v2/menu")
        return web.json_response({"menu": {"items": state["menu"]}})

    async def handle_put_menu(request: web.Request) -> web.Response:
        calls.append("PUT /v2/menu")
        body = await request.json()
        state["menu"] = body["menu"]["items"]
        return web.json_response({"version": 1})

    async def handle_get_panels(request: web.Request) -> web.Response:
        scope = request.query.get("scope", "group")
        calls.append(f"GET /v2/panels?scope={scope}")
        panels = state["panels"][scope]  # type: ignore[index]
        return web.json_response({"panels": panels})

    async def handle_post_panel(request: web.Request) -> web.Response:
        body = await request.json()
        scope = body["scope"]
        calls.append(f"POST /v2/panels:{scope}")
        panel_obj = {
            "panel_id": f"pid_{scope}",
            "target_type": body["target_type"],
            "remark": body["panel"]["remark"],
            "items": body["panel"]["items"],
        }
        state["panels"][scope].append(panel_obj)  # type: ignore[index]
        return web.json_response({"panel_id": f"pid_{scope}"})

    async def handle_put_panel(request: web.Request) -> web.Response:
        pid = request.match_info["panel_id"]
        calls.append(f"PUT /v2/panels/{pid}")
        body = await request.json()
        for scope_list in state["panels"].values():  # type: ignore[union-attr]
            for p in scope_list:
                if p["panel_id"] == pid:
                    p["items"] = body["panel"]["items"]
        return web.json_response({"version": 2})

    app = web.Application()
    app.router.add_get("/v2/menu", handle_get_menu)
    app.router.add_put("/v2/menu", handle_put_menu)
    app.router.add_get("/v2/panels", handle_get_panels)
    app.router.add_post("/v2/panels", handle_post_panel)
    app.router.add_put("/v2/panels/{panel_id}", handle_put_panel)

    fake_token_mgr = AsyncMock()
    fake_token_mgr.get_token = AsyncMock(return_value="tok_menu")

    async with test_utils.TestServer(app) as server:
        async with aiohttp.ClientSession() as session:
            client = QQRestClient(session, fake_token_mgr, api_base=str(server.make_url("")))

            # 1. First boot creates menu + group/c2c panels
            res1 = await sync_menu_and_panels(client)
            assert res1 == {"menu": "updated", "panel_group": "created", "panel_c2c": "created"}

            # 2. Second boot is idempotent (no PUT/POST)
            calls.clear()
            res2 = await sync_menu_and_panels(client)
            assert res2 == {"menu": "unchanged", "panel_group": "unchanged", "panel_c2c": "unchanged"}
            assert not any(c.startswith(("PUT", "POST")) for c in calls)

            # 3. Drifted existing panel triggers PUT /v2/panels/{panel_id}
            state["panels"]["group"][0]["items"] = []  # type: ignore[index]
            res3 = await sync_menu_and_panels(client)
            assert res3["panel_group"] == "updated"

    # 4. Permission/network errors never raise or crash startup
    err_app = web.Application()
    err_app.router.add_get("/v2/menu", lambda _r: web.Response(status=403, text="forbidden"))
    err_app.router.add_get("/v2/panels", lambda _r: web.Response(status=500, text="server err"))
    async with test_utils.TestServer(err_app) as err_server:
        async with aiohttp.ClientSession() as session:
            err_client = QQRestClient(
                session, fake_token_mgr, api_base=str(err_server.make_url(""))
            )
            res_err = await sync_menu_and_panels(err_client)
            assert res_err["menu"].startswith("skipped")
            assert res_err["panel_group"].startswith("skipped")
            assert res_err["panel_c2c"].startswith("skipped")
