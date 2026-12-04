"""QQ Official Bot API v2 WebSocket gateway client."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from collections.abc import Awaitable, Callable
from typing import Any

import aiohttp

from .api import QQRestClient
from .auth import QQTokenManager
from .models import MessageEvent

logger = logging.getLogger(__name__)

# Bit 25: GROUP_AND_C2C_EVENT (GROUP_AT_MESSAGE_CREATE, C2C_MESSAGE_CREATE, etc.)
INTENT_GROUP_AND_C2C = 1 << 25  # 33554432

MessageHandler = Callable[[MessageEvent], Awaitable[None]]


class QQGatewayClient:
    """Manages WebSocket connection, Identify/Resume, Heartbeat, and Event Dispatch."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        token_manager: QQTokenManager,
        rest_client: QQRestClient,
        on_message: MessageHandler,
        *,
        intents: int = INTENT_GROUP_AND_C2C,
        shard: tuple[int, int] = (0, 1),
    ) -> None:
        self._session = session
        self._token_manager = token_manager
        self._rest = rest_client
        self._on_message = on_message
        self._intents = intents
        self._shard = list(shard)

        self._stop_event = asyncio.Event()
        self._session_id: str = ""
        self._last_seq: int | None = None
        self._ws: aiohttp.ClientWebSocketResponse | None = None
        self._heartbeat_task: asyncio.Task[None] | None = None
        self._background_tasks: set[asyncio.Task[None]] = set()

    async def run_forever(self) -> None:
        """Connect to QQ Gateway and automatically reconnect on disconnects."""
        backoff = 2.0
        while not self._stop_event.is_set():
            try:
                gateway_url = await self._rest.get_gateway()
                logger.info("Connecting to QQ Gateway: %s", gateway_url)
                await self._connect_once(gateway_url)
                backoff = 2.0
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                if self._stop_event.is_set():
                    break
                logger.warning("QQ Gateway disconnected (%s); reconnecting in %.1fs", exc, backoff)
                try:
                    await asyncio.wait_for(self._stop_event.wait(), timeout=backoff)
                except TimeoutError:
                    pass
                backoff = min(backoff * 2.0, 60.0)

    async def stop(self) -> None:
        """Signal the gateway loop to shut down cleanly."""
        self._stop_event.set()
        await self._cancel_heartbeat()
        if self._ws is not None and not self._ws.closed:
            await self._ws.close()
        for task in list(self._background_tasks):
            task.cancel()
        if self._background_tasks:
            await asyncio.gather(*self._background_tasks, return_exceptions=True)

    async def _connect_once(self, gateway_url: str) -> None:
        async with self._session.ws_connect(
            gateway_url,
            heartbeat=None,
            timeout=aiohttp.ClientWSTimeout(ws_close=10),
        ) as ws:
            self._ws = ws
            try:
                async for msg in ws:
                    if self._stop_event.is_set():
                        break
                    if msg.type == aiohttp.WSMsgType.TEXT:
                        payload = json.loads(msg.data)
                        await self._handle_payload(ws, payload)
                    elif msg.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED):
                        logger.info("WebSocket closed by server: %s", msg.data)
                        break
                    elif msg.type == aiohttp.WSMsgType.ERROR:
                        logger.warning("WebSocket error: %s", ws.exception())
                        break
            finally:
                await self._cancel_heartbeat()
                self._ws = None

    async def _handle_payload(
        self,
        ws: aiohttp.ClientWebSocketResponse,
        payload: dict[str, Any],
    ) -> None:
        op = payload.get("op")
        s = payload.get("s")
        if s is not None:
            self._last_seq = int(s)

        if op == 10:  # Hello
            interval_ms = int((payload.get("d") or {}).get("heartbeat_interval", 45000))
            await self._start_heartbeat(ws, interval_ms / 1000.0)
            if self._session_id and self._last_seq is not None:
                await self._send_resume(ws)
            else:
                await self._send_identify(ws)
            return

        if op == 11:  # Heartbeat ACK
            logger.debug("Gateway heartbeat ACK (seq=%s)", self._last_seq)
            return

        if op == 7:  # Reconnect
            logger.info("Gateway requested reconnect (Op 7)")
            await ws.close()
            return

        if op == 9:  # Invalid Session
            can_resume = bool(payload.get("d"))
            logger.warning("Gateway invalid session (Op 9, resumable=%s)", can_resume)
            if not can_resume:
                self._session_id = ""
                self._last_seq = None
            await asyncio.sleep(1.5)
            await self._send_identify(ws)
            return

        if op == 0:  # Dispatch
            event_type = str(payload.get("t", ""))
            data = payload.get("d") or {}
            await self._handle_dispatch(event_type, data)

    async def _handle_dispatch(self, event_type: str, data: dict[str, Any]) -> None:
        if event_type == "READY":
            self._session_id = str(data.get("session_id", ""))
            user = data.get("user") or {}
            logger.info(
                "QQ Bot READY: username=%s session_id=%s",
                user.get("username", "unknown"),
                self._session_id[:12] if self._session_id else "",
            )
            return

        if event_type == "RESUMED":
            logger.info("QQ Bot session resumed successfully.")
            return

        event = MessageEvent.from_dispatch(event_type, data)
        if event is None:
            logger.debug("Ignoring unhandled event type: %s", event_type)
            return

        task = asyncio.create_task(self._safe_dispatch_message(event))
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)

    async def _safe_dispatch_message(self, event: MessageEvent) -> None:
        try:
            await self._on_message(event)
        except Exception:
            logger.exception("Unhandled error processing message event (%s)", event.scene)

    async def _send_identify(self, ws: aiohttp.ClientWebSocketResponse) -> None:
        token = await self._token_manager.get_token()
        await ws.send_json(
            {
                "op": 2,
                "d": {
                    "token": f"QQBot {token}",
                    "intents": self._intents,
                    "shard": self._shard,
                    "properties": {
                        "$os": "linux",
                        "$browser": "si-bot",
                        "$device": "si-bot",
                    },
                },
            }
        )
        logger.debug("Sent Op 2 Identify (intents=%s)", self._intents)

    async def _send_resume(self, ws: aiohttp.ClientWebSocketResponse) -> None:
        token = await self._token_manager.get_token()
        await ws.send_json(
            {
                "op": 6,
                "d": {
                    "token": f"QQBot {token}",
                    "session_id": self._session_id,
                    "seq": self._last_seq,
                },
            }
        )
        logger.debug("Sent Op 6 Resume (session_id=%s, seq=%s)", self._session_id, self._last_seq)

    async def _start_heartbeat(
        self,
        ws: aiohttp.ClientWebSocketResponse,
        interval_sec: float,
    ) -> None:
        await self._cancel_heartbeat()
        interval = max(interval_sec, 5.0)

        async def _beat() -> None:
            while not self._stop_event.is_set() and not ws.closed:
                await asyncio.sleep(interval)
                if ws.closed:
                    break
                await ws.send_json({"op": 1, "d": self._last_seq})

        self._heartbeat_task = asyncio.create_task(_beat())

    async def _cancel_heartbeat(self) -> None:
        if self._heartbeat_task is not None:
            self._heartbeat_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._heartbeat_task
            self._heartbeat_task = None
