"""Execution context passed to command handlers."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from si_bot.config import Settings
from si_bot.db import Database
from si_bot.qq.api import QQRestClient
from si_bot.qq.models import MessageEvent


@dataclass
class CommandContext:
    """Context object encapsulating an incoming message and reply helpers."""

    event: MessageEvent
    api: QQRestClient
    db: Database
    settings: Settings
    command: str = ""
    args: list[str] = field(default_factory=list)
    raw_args: str = ""
    services: dict[str, Any] = field(default_factory=dict)
    _seq_counter: int = 0

    def next_seq(self) -> int:
        """Increment and return strictly increasing `msg_seq` for passive replies."""
        self._seq_counter += 1
        return self._seq_counter

    async def reply_text(self, text: str) -> dict[str, Any]:
        """Reply to the originating group or C2C user with plain text."""
        return await self.api.send_text(
            self.event.scene,
            self.event.target_openid,
            text,
            msg_id=self.event.msg_id or None,
            msg_seq=self.next_seq(),
        )

    async def reply_image(self, image_bytes: bytes, caption: str = "") -> dict[str, Any]:
        """Reply to the originating group or C2C user with an uploaded PNG/JPEG image."""
        return await self.api.send_image(
            self.event.scene,
            self.event.target_openid,
            image_bytes,
            msg_id=self.event.msg_id or None,
            msg_seq=self.next_seq(),
            caption=caption,
        )
