"""Tests for AI Wiki service with local recipe tool-calling and optional Endfield-MCP."""

from __future__ import annotations

import json
from pathlib import Path

import aiohttp
from aiohttp import test_utils, web

from si_bot.integrations.ai_mcp import AiWikiService
from si_bot.integrations.production import ProductionPlanner


async def test_ai_wiki_tool_calling_loop() -> None:
    turn = 0

    async def handle_mcp(request: web.Request) -> web.Response:
        body = await request.json()
        if body["method"] == "tools/list":
            return web.json_response(
                {
                    "jsonrpc": "2.0",
                    "id": body["id"],
                    "result": {
                        "tools": [
                            {
                                "name": "mcp_lore_lookup",
                                "description": "查询终末地世界观词条",
                                "inputSchema": {
                                    "type": "object",
                                    "properties": {"query": {"type": "string"}},
                                },
                            }
                        ]
                    },
                }
            )
        return web.json_response(
            {
                "jsonrpc": "2.0",
                "id": body["id"],
                "result": {"content": [{"type": "text", "text": "塔卫二协议核心资料"}]},
            }
        )

    async def handle_chat(request: web.Request) -> web.Response:
        nonlocal turn
        turn += 1
        body = await request.json()
        if turn == 1:
            return web.json_response(
                {
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": None,
                                "tool_calls": [
                                    {
                                        "id": "call_1",
                                        "type": "function",
                                        "function": {
                                            "name": "local_calc_production",
                                            "arguments": json.dumps(
                                                {"item_name": "小电池", "rate_per_min": 6}
                                            ),
                                        },
                                    }
                                ],
                            }
                        }
                    ]
                }
            )
        # Second turn should contain tool result
        assert any(m.get("role") == "tool" and "初级源石电池" in m.get("content", "") for m in body["messages"])
        return web.json_response(
            {"choices": [{"message": {"role": "assistant", "content": "每分钟 6 个初级源石电池需要 1 台封装机。"}}]}
        )

    app = web.Application()
    app.router.add_post("/mcp", handle_mcp)
    app.router.add_post("/v1/chat/completions", handle_chat)

    planner = ProductionPlanner(Path("data/recipes.json"))
    async with test_utils.TestServer(app) as server:
        async with aiohttp.ClientSession() as session:
            svc = AiWikiService(
                session=session,
                planner=planner,
                llm_base_url=str(server.make_url("/v1")),
                llm_api_key="test-key",
                llm_model="gpt-4o-mini",
                mcp_url=str(server.make_url("/mcp")),
            )
            answer = await svc.ask("小电池一分钟6个要多少设备")
            assert "封装机" in answer
            assert turn == 2
