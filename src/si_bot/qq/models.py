"""Data models for QQ Official Bot API v2 events."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal


@dataclass(slots=True)
class Attachment:
    """Media attachment sent by a user."""

    content_type: str
    url: str
    filename: str = ""
    width: int = 0
    height: int = 0
    size: int = 0


@dataclass(slots=True)
class MessageEvent:
    """Unified message event for Group @Bot and C2C private chat."""

    scene: Literal["group", "c2c"]
    msg_id: str
    content: str
    user_openid: str
    group_openid: str = ""
    timestamp: str = ""
    attachments: list[Attachment] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def target_openid(self) -> str:
        """OpenID used in the REST endpoint path when replying."""
        return self.group_openid if self.scene == "group" else self.user_openid

    @classmethod
    def from_dispatch(cls, event_type: str, data: dict[str, Any]) -> MessageEvent | None:
        """Parse a Gateway DISPATCH payload into a MessageEvent."""
        author = data.get("author") or {}
        attachments = [
            Attachment(
                content_type=str(a.get("content_type", "")),
                url=str(a.get("url", "")),
                filename=str(a.get("filename", "")),
                width=int(a.get("width", 0) or 0),
                height=int(a.get("height", 0) or 0),
                size=int(a.get("size", 0) or 0),
            )
            for a in (data.get("attachments") or [])
            if a.get("url")
        ]

        if event_type == "GROUP_AT_MESSAGE_CREATE":
            return cls(
                scene="group",
                msg_id=str(data.get("id", "")),
                content=str(data.get("content", "")).strip(),
                user_openid=str(author.get("member_openid") or author.get("user_openid") or ""),
                group_openid=str(data.get("group_openid", "")),
                timestamp=str(data.get("timestamp", "")),
                attachments=attachments,
                raw=data,
            )

        if event_type == "C2C_MESSAGE_CREATE":
            return cls(
                scene="c2c",
                msg_id=str(data.get("id", "")),
                content=str(data.get("content", "")).strip(),
                user_openid=str(author.get("user_openid") or author.get("id") or ""),
                group_openid="",
                timestamp=str(data.get("timestamp", "")),
                attachments=attachments,
                raw=data,
            )

        return None
