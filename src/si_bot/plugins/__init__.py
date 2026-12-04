"""Feature plugins package for si-bot."""

from __future__ import annotations

from si_bot.framework import BotRouter, DailyScheduler

from .ai_wiki_plugin import register_ai_wiki_plugin
from .core import register_core_plugin
from .gacha_plugin import register_gacha_plugin
from .industry_plugin import register_industry_plugin
from .market_plugin import register_market_plugin
from .skland_plugin import register_skland_plugin


def register_all_plugins(router: BotRouter, scheduler: DailyScheduler) -> None:
    """Register all built-in Endfield plugins and scheduled jobs."""
    register_core_plugin(router)
    register_skland_plugin(router, scheduler)
    register_gacha_plugin(router)
    register_market_plugin(router)
    register_industry_plugin(router)
    register_ai_wiki_plugin(router)


__all__ = ["register_all_plugins"]
