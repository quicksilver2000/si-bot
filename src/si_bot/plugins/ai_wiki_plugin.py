"""AI Wiki plugin: natural language Endfield Q&A via LLM + optional Endfield-MCP."""

from __future__ import annotations

from si_bot.framework import BotRouter, CommandContext
from si_bot.integrations import AiWikiService


def register_ai_wiki_plugin(router: BotRouter) -> None:
    """Register /问 command and natural language fallback handler."""

    async def _answer_question(ctx: CommandContext, question: str) -> None:
        ai_svc: AiWikiService = ctx.services["ai_wiki"]
        if not ai_svc.enabled:
            await ctx.reply_text(
                "尚未配置 LLM_API_KEY。你可以发送 /帮助 查看所有免 AI 指令。"
            )
            return
        answer = await ai_svc.ask(question)
        await ctx.reply_text(answer[:1800])

    @router.command(
        "ask",
        aliases=("问", "百科", "wiki"),
        usage="/问 <问题>",
        summary="AI 终末地百科问答（支持挂载 Endfield-MCP）",
        category="AI 百科",
    )
    async def cmd_ask(ctx: CommandContext) -> None:
        if not ctx.raw_args:
            await ctx.reply_text("用法：/问 <你的问题>，例如：/问 初级源石电池怎么配平")
            return
        await _answer_question(ctx, ctx.raw_args)

    async def fallback_handler(ctx: CommandContext) -> None:
        ai_svc: AiWikiService = ctx.services["ai_wiki"]
        if ai_svc.enabled and ctx.raw_args:
            await _answer_question(ctx, ctx.raw_args)
        else:
            await ctx.reply_text("未识别的指令。发送 /帮助 查看终末地协议终端所有功能。")

    router.set_fallback(fallback_handler)
