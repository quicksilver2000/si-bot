"""Endfield open-source ecosystem integrations."""

from .ai_mcp import AiWikiService
from .gacha import (
    CHAR_POOL_TYPES,
    WEAPON_POOL_TYPES,
    EndfieldGachaClient,
    GachaAuthError,
    analyze_pulls,
    is_weapon_pool,
    parse_gacha_input,
    resolve_pool_filter,
    simulate_pulls,
)
from .gamedata import EndfieldDataStore
from .news import EndfieldNewsClient
from .ocr import OcrClient
from .production import ProductionPlanner
from .puzzle import PuzzleStore, solve_circuit_puzzle
from .skland import SklandClient, SklandError, generate_skland_signature
from .warfarin import WarfarinWikiClient

__all__ = [
    "AiWikiService",
    "CHAR_POOL_TYPES",
    "EndfieldDataStore",
    "EndfieldGachaClient",
    "EndfieldNewsClient",
    "GachaAuthError",
    "OcrClient",
    "ProductionPlanner",
    "PuzzleStore",
    "SklandClient",
    "SklandError",
    "WEAPON_POOL_TYPES",
    "WarfarinWikiClient",
    "analyze_pulls",
    "generate_skland_signature",
    "is_weapon_pool",
    "parse_gacha_input",
    "resolve_pool_filter",
    "simulate_pulls",
    "solve_circuit_puzzle",
]
