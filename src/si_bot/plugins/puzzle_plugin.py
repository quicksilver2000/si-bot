"""Puzzle plugin: solve Endfield circuit-repair puzzles by top-left ID."""

from __future__ import annotations

import asyncio

from si_bot.framework import BotRouter, CommandContext
from si_bot.integrations import PuzzleStore, solve_circuit_puzzle
from si_bot.render import render_puzzle_card


def register_puzzle_plugin(router: BotRouter) -> None:
    """Register /拼图查询 command backed by EFSIM presets & backtracking solver."""

    @router.command(
        "puzzle",
        aliases=("拼图查询", "拼图", "电路", "puzzle"),
        usage="/拼图查询 <拼图ID>",
        summary="根据左上角拼图ID解析并生成电路修复摆法图",
        category="工业产线",
    )
    async def cmd_puzzle(ctx: CommandContext) -> None:
        store: PuzzleStore = ctx.services["puzzle"]
        if not ctx.raw_args:
            samples = "、".join(store.list_sample_ids())
            await ctx.reply_text(
                f"用法：/拼图查询 <拼图ID>\n示例：/拼图查询 V40001-1\n已收录预设：{samples}（发送 /数据更新 可从 EFSIM 同步全部预设）"
            )
            return

        found = store.find_preset(ctx.raw_args)
        if not found:
            await ctx.reply_text(
                f"未找到拼图预设：{ctx.raw_args}。请核对游戏内左上角编号，或先发送 /数据更新 同步最新 EFSIM 预设库。"
            )
            return

        puzzle_name, preset = found
        solution = await asyncio.to_thread(solve_circuit_puzzle, preset, store.pieces)
        if not solution.get("solved"):
            await ctx.reply_text(f"拼图 [{puzzle_name}] 求解失败：{solution.get('reason', '未知错误')}")
            return

        await ctx.reply_image(render_puzzle_card(puzzle_name, solution))
