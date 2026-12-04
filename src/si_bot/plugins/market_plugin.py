"""Market plugin: group trading & friend price spread board ("跑商拼车板")."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from si_bot.config import resolve_tz
from si_bot.framework import BotRouter, CommandContext
from si_bot.integrations import OcrClient
from si_bot.render import render_market_card


def _today_str(tz_name: str) -> str:
    return datetime.now(resolve_tz(tz_name)).strftime("%Y-%m-%d")


def summarize_market_prices(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Aggregate daily entries by item_name and find highest sell / lowest buy price."""
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(str(row["item_name"]), []).append(row)

    summary: list[dict[str, Any]] = []
    for item_name, entries in grouped.items():
        max_entry = max(entries, key=lambda r: int(r["price"]))
        min_entry = min(entries, key=lambda r: int(r["price"]))
        summary.append(
            {
                "item_name": item_name,
                "max_entry": max_entry,
                "min_entry": min_entry,
                "count": len(entries),
                "spread": int(max_entry["price"]) - int(min_entry["price"]),
            }
        )

    summary.sort(key=lambda s: (-int(s["spread"]), str(s["item_name"])))
    return summary


def register_market_plugin(router: BotRouter) -> None:
    """Register group market trading price reporting and comparison commands."""

    @router.command(
        "price",
        aliases=("报物价", "物价"),
        usage="/报物价 <商品> <价格> [区域]",
        summary="申报今日物资调度价格（支持附带截图配合OCR）",
        category="跑商拼车",
    )
    async def cmd_report_price(ctx: CommandContext) -> None:
        if ctx.event.scene != "group":
            await ctx.reply_text("请在群聊中使用 /报物价 与群友拼车比价。")
            return

        trade_date = _today_str(ctx.settings.tz)
        acct = await ctx.db.get_skland_account(ctx.event.user_openid)
        nickname = acct["nickname"] if acct else ctx.event.user_openid[:8]

        # Check optional screenshot attachment OCR first when args are empty
        ocr: OcrClient | None = ctx.services.get("ocr")  # type: ignore[assignment]
        if not ctx.args and ctx.event.attachments:
            if ocr is None or not ocr.enabled:
                await ctx.reply_text("当前未配置 OCR_API_URL，请直接文字输入：/报物价 <商品> <价格>")
                return
            pairs: list[tuple[str, int]] = []
            for att in ctx.event.attachments:
                if "image" in att.content_type.lower() or att.filename.lower().endswith(
                    (".png", ".jpg", ".jpeg", ".webp")
                ):
                    pairs.extend(await ocr.extract_prices_from_image_url(att.url))
            if not pairs:
                await ctx.reply_text("未能从图片中识别出商品价格，请手动输入：/报物价 <商品> <价格>")
                return
            for item_name, price in pairs:
                await ctx.db.upsert_market_price(
                    group_openid=ctx.event.group_openid,
                    user_openid=ctx.event.user_openid,
                    nickname=nickname,
                    item_name=item_name,
                    price=price,
                    trade_date=trade_date,
                )
            summary = summarize_market_prices(
                await ctx.db.list_market_prices(ctx.event.group_openid, trade_date)
            )
            png = render_market_card(trade_date, summary)
            await ctx.reply_image(png, caption=f"OCR 已识别并更新 {len(pairs)} 条物价！")
            return

        if len(ctx.args) < 2:
            await ctx.reply_text("用法：/报物价 <商品名称> <整数价格> [区域]")
            return

        item_name = ctx.args[0].strip()
        try:
            price = int(ctx.args[1])
        except ValueError:
            await ctx.reply_text("价格必须为整数，例如：/报物价 协议棱柱 3200 四号谷地")
            return
        if price <= 0:
            await ctx.reply_text("价格必须大于 0。")
            return
        region = ctx.args[2].strip() if len(ctx.args) >= 3 else ""

        await ctx.db.upsert_market_price(
            group_openid=ctx.event.group_openid,
            user_openid=ctx.event.user_openid,
            nickname=nickname,
            item_name=item_name,
            price=price,
            trade_date=trade_date,
            region=region,
        )
        rows = await ctx.db.list_market_prices(ctx.event.group_openid, trade_date)
        png = render_market_card(trade_date, summarize_market_prices(rows))
        await ctx.reply_image(
            png,
            caption=f"已登记 [{nickname}] 的 {item_name}: {price}（今日物价榜已更新）",
        )

    @router.command(
        "market",
        aliases=("跑商", "比价", "物价榜"),
        usage="/跑商 [商品名]",
        summary="查看今日全群最高卖价与最低买价跑商拼车榜",
        category="跑商拼车",
    )
    async def cmd_market(ctx: CommandContext) -> None:
        if ctx.event.scene != "group":
            await ctx.reply_text("请在群聊中使用 /跑商 查看群内拼车榜。")
            return
        trade_date = _today_str(ctx.settings.tz)
        query = ctx.raw_args.strip() or None
        rows = await ctx.db.list_market_prices(ctx.event.group_openid, trade_date, item_name=query)
        png = render_market_card(trade_date, summarize_market_prices(rows))
        await ctx.reply_image(png)

    @router.command(
        "market_clear",
        aliases=("物价清空",),
        usage="/物价清空",
        summary="清空本群今日登记的跑商物价数据",
        category="跑商拼车",
    )
    async def cmd_market_clear(ctx: CommandContext) -> None:
        if ctx.event.scene != "group":
            await ctx.reply_text("仅支持在群聊中执行。")
            return
        trade_date = _today_str(ctx.settings.tz)
        count = await ctx.db.clear_market_prices(ctx.event.group_openid, trade_date)
        await ctx.reply_text(f"已清空本群今日（{trade_date}）共 {count} 条物价记录。")
