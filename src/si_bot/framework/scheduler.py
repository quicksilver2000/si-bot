"""Lightweight asyncio daily scheduler for automated tasks."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta

from si_bot.config import resolve_tz

logger = logging.getLogger(__name__)


class DailyScheduler:
    """Runs registered callbacks once per day at a configured HH:MM in local TZ."""

    def __init__(self, tz_name: str = "Asia/Shanghai") -> None:
        self._tz = resolve_tz(tz_name)
        self._jobs: list[tuple[str, int, int, Callable[[], Awaitable[None]]]] = []
        self._tasks: list[asyncio.Task[None]] = []
        self._stop = asyncio.Event()

    def add_daily_job(
        self,
        name: str,
        hour: int,
        minute: int,
        callback: Callable[[], Awaitable[None]],
    ) -> None:
        """Schedule `callback` daily at `hour:minute`."""
        self._jobs.append((name, hour, minute, callback))

    def start(self) -> None:
        """Start background timer tasks for all registered daily jobs."""
        for name, hour, minute, cb in self._jobs:
            task = asyncio.create_task(self._run_loop(name, hour, minute, cb))
            self._tasks.append(task)

    async def stop(self) -> None:
        """Stop all scheduled tasks."""
        self._stop.set()
        for task in self._tasks:
            task.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()

    def _seconds_until_next(self, hour: int, minute: int) -> float:
        now = datetime.now(self._tz)
        target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if target <= now:
            target += timedelta(days=1)
        return max((target - now).total_seconds(), 1.0)

    async def _run_loop(
        self,
        name: str,
        hour: int,
        minute: int,
        callback: Callable[[], Awaitable[None]],
    ) -> None:
        while not self._stop.is_set():
            wait_sec = self._seconds_until_next(hour, minute)
            logger.info("Scheduled job '%s' next run in %.0fs (%02d:%02d)", name, wait_sec, hour, minute)
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=wait_sec)
                break
            except TimeoutError:
                pass
            try:
                await callback()
            except Exception:
                logger.exception("Scheduled job '%s' failed", name)
