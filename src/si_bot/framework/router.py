"""Command router with prefix stripping, aliases, and fallback handling."""

from __future__ import annotations

import logging
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from si_bot.config import Settings
from si_bot.db import Database
from si_bot.qq.api import QQRestClient
from si_bot.qq.models import MessageEvent

from .context import CommandContext

logger = logging.getLogger(__name__)

CommandHandler = Callable[[CommandContext], Awaitable[None]]

_LEADING_AT_RE = re.compile(r"^(?:<@!?\w+>\s*)+")


@dataclass(slots=True)
class CommandMeta:
    """Metadata describing a registered bot command."""

    name: str
    handler: CommandHandler
    aliases: tuple[str, ...] = ()
    usage: str = ""
    summary: str = ""
    category: str = "通用"


class BotRouter:
    """Dispatches incoming MessageEvents to matching command handlers."""

    def __init__(
        self,
        *,
        api: QQRestClient,
        db: Database,
        settings: Settings,
        services: dict[str, object] | None = None,
    ) -> None:
        self.api = api
        self.db = db
        self.settings = settings
        self.services: dict[str, object] = services if services is not None else {}
        self._commands: dict[str, CommandMeta] = {}
        self._registered: list[CommandMeta] = []
        self._fallback: CommandHandler | None = None

    def command(
        self,
        name: str,
        *,
        aliases: list[str] | tuple[str, ...] = (),
        usage: str = "",
        summary: str = "",
        category: str = "通用",
    ) -> Callable[[CommandHandler], CommandHandler]:
        """Decorator to register a command and its aliases."""

        def decorator(func: CommandHandler) -> CommandHandler:
            meta = CommandMeta(
                name=name.strip().lower(),
                handler=func,
                aliases=tuple(a.strip().lower() for a in aliases if a.strip()),
                usage=usage or f"/{name}",
                summary=summary,
                category=category,
            )
            self._registered.append(meta)
            self._commands[meta.name] = meta
            for alias in meta.aliases:
                self._commands[alias] = meta
            return func

        return decorator

    def set_fallback(self, handler: CommandHandler) -> None:
        """Register fallback handler when no command prefix matches."""
        self._fallback = handler

    def get_help_sections(self) -> dict[str, list[CommandMeta]]:
        """Group commands by category for help card rendering."""
        sections: dict[str, list[CommandMeta]] = {}
        for meta in self._registered:
            sections.setdefault(meta.category, []).append(meta)
        return sections

    def list_categories(self) -> list[str]:
        """Return unique registered command categories in order."""
        seen: list[str] = []
        for meta in self._registered:
            if meta.category not in seen:
                seen.append(meta.category)
        return seen

    def _clean_text(self, content: str) -> str:
        text = _LEADING_AT_RE.sub("", content).strip()
        for prefix in self.settings.prefix_list:
            if text.startswith(prefix):
                text = text[len(prefix) :].strip()
                break
        return text

    def _match_command(self, cleaned_text: str) -> tuple[CommandMeta | None, str]:
        if not cleaned_text:
            return None, ""
        lowered = cleaned_text.lower()
        # Sort longest triggers first so multi-word or longer names take precedence
        for trigger in sorted(self._commands.keys(), key=len, reverse=True):
            if lowered == trigger:
                return self._commands[trigger], ""
            if lowered.startswith(trigger) and lowered[len(trigger)].isspace():
                rest = cleaned_text[len(trigger) :].strip()
                return self._commands[trigger], rest
        return None, cleaned_text

    async def handle_event(self, event: MessageEvent) -> None:
        """Route a MessageEvent to the matched command or fallback handler."""
        if event.group_openid:
            await self.db.touch_group(event.group_openid)

        raw_stripped = _LEADING_AT_RE.sub("", event.content).strip()
        cleaned = self._clean_text(event.content)
        meta, rest = self._match_command(cleaned)

        ctx = CommandContext(
            event=event,
            api=self.api,
            db=self.db,
            settings=self.settings,
            services=self.services,
        )

        if meta is not None:
            if (
                event.group_openid
                and meta.category not in ("系统核心", "群管理")
                and not await self.db.is_category_enabled(event.group_openid, meta.category)
            ):
                await ctx.reply_text(
                    f"本群已关闭 [{meta.category}] 模块，群管理员可通过 /群管理 重新开启。"
                )
                return
            ctx.command = meta.name
            ctx.raw_args = rest
            ctx.args = rest.split() if rest else []
            try:
                await meta.handler(ctx)
            except Exception as exc:
                logger.exception("Command '%s' failed: %s", meta.name, exc)
                await ctx.reply_text(f"[终端异常] 指令 /{meta.name} 执行失败，请稍后再试。")
            return

        if self._fallback is not None and raw_stripped:
            ctx.raw_args = raw_stripped
            ctx.args = raw_stripped.split()
            try:
                await self._fallback(ctx)
            except Exception as exc:
                logger.exception("Fallback handler failed: %s", exc)
            return

        if not raw_stripped and "help" in self._commands:
            await self._commands["help"].handler(ctx)
