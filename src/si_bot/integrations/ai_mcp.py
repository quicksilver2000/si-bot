"""AI Wiki assistant powered by OpenAI-compatible LLM + optional Endfield-MCP."""

from __future__ import annotations

import json
import logging
from typing import Any

import aiohttp

from si_bot.config import proxy_for_url
from si_bot.integrations.production import ProductionPlanner

logger = logging.getLogger(__name__)


class McpHttpClient:
    """Minimal JSON-RPC 2.0 client for Streamable HTTP MCP servers (e.g. Endfield-MCP)."""

    def __init__(self, session: aiohttp.ClientSession, endpoint: str) -> None:
        self._session = session
        self._endpoint = endpoint.strip()
        self._req_id = 0

    @property
    def enabled(self) -> bool:
        return bool(self._endpoint)

    async def _rpc(self, method: str, params: dict[str, Any] | None = None) -> Any:
        self._req_id += 1
        payload = {
            "jsonrpc": "2.0",
            "id": self._req_id,
            "method": method,
            "params": params or {},
        }
        async with self._session.post(
            self._endpoint,
            json=payload,
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            timeout=aiohttp.ClientTimeout(total=15),
        ) as resp:
            data = await resp.json(content_type=None)
        if isinstance(data, dict) and "error" in data:
            raise RuntimeError(f"MCP error: {data['error']}")
        return (data or {}).get("result")

    async def list_tools(self) -> list[dict[str, Any]]:
        if not self.enabled:
            return []
        try:
            result = await self._rpc("tools/list")
            tools = (result or {}).get("tools") or []
            return [t for t in tools if isinstance(t, dict) and t.get("name")]
        except Exception as exc:
            logger.warning("Failed to fetch tools from Endfield-MCP (%s): %s", self._endpoint, exc)
            return []

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> str:
        result = await self._rpc("tools/call", {"name": name, "arguments": arguments})
        content = (result or {}).get("content") or []
        parts = [str(c.get("text", "")) for c in content if isinstance(c, dict)]
        return "\n".join(p for p in parts if p) or json.dumps(result, ensure_ascii=False)


class AiWikiService:
    """Answers Endfield questions using an LLM + Endfield-MCP + local recipe tools."""

    SYSTEM_PROMPT = (
        "你是《明日方舟：终末地》的 QQ 群助手「源源庄掌柜」SI-Bot。"
        "请用简洁、准确的中文回答管理员关于终末地角色、剧情、基建产线、配队与游戏机制的问题。"
        "不要在回复中输出 raw http/https 链接，以防触发 QQ 群消息风控。"
    )

    def __init__(
        self,
        *,
        session: aiohttp.ClientSession,
        planner: ProductionPlanner,
        llm_base_url: str,
        llm_api_key: str,
        llm_model: str,
        mcp_url: str = "",
        proxy_url: str = "",
        direct_domains: tuple[str, ...] = (),
    ) -> None:
        self._session = session
        self._planner = planner
        self._llm_base_url = llm_base_url.rstrip("/")
        self._llm_api_key = llm_api_key.strip()
        self._llm_model = llm_model.strip() or "gpt-4o-mini"
        self._proxy_url = proxy_url
        self._direct_domains = direct_domains
        self.mcp = McpHttpClient(session, mcp_url)

    @property
    def enabled(self) -> bool:
        return bool(self._llm_api_key)

    def _local_tools_schema(self) -> list[dict[str, Any]]:
        return [
            {
                "type": "function",
                "function": {
                    "name": "local_calc_production",
                    "description": "计算终末地 AIC 工业产线所需设备数量、耗电和原料速率",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "item_name": {"type": "string", "description": "目标物品名称"},
                            "rate_per_min": {
                                "type": "number",
                                "description": "每分钟目标产量，默认 6",
                            },
                        },
                        "required": ["item_name"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "local_list_recipes",
                    "description": "列出本地配方库中支持的所有终末地工业物品",
                    "parameters": {"type": "object", "properties": {}},
                },
            },
        ]

    async def _run_local_tool(self, name: str, args: dict[str, Any]) -> str:
        if name == "local_list_recipes":
            return json.dumps({"items": self._planner.list_items()}, ensure_ascii=False)
        if name == "local_calc_production":
            item = str(args.get("item_name", ""))
            rate = float(args.get("rate_per_min", 6.0) or 6.0)
            try:
                plan = self._planner.solve(item, rate)
                return json.dumps(plan, ensure_ascii=False)
            except Exception as exc:
                return json.dumps({"error": str(exc)}, ensure_ascii=False)
        return json.dumps({"error": f"Unknown tool: {name}"}, ensure_ascii=False)

    async def ask(self, question: str) -> str:
        """Query the LLM with tool-calling support (Endfield-MCP + local recipe tools)."""
        if not self.enabled:
            return "未配置 LLM_API_KEY，请在 .env 中设置后再使用 AI 百科功能。"

        tools = self._local_tools_schema()
        mcp_tool_names: set[str] = set()
        for t in await self.mcp.list_tools():
            t_name = str(t["name"])
            mcp_tool_names.add(t_name)
            tools.append(
                {
                    "type": "function",
                    "function": {
                        "name": t_name,
                        "description": str(t.get("description", "")),
                        "parameters": t.get("inputSchema")
                        or {"type": "object", "properties": {}},
                    },
                }
            )

        messages: list[dict[str, Any]] = [
            {"role": "system", "content": self.SYSTEM_PROMPT},
            {"role": "user", "content": question},
        ]

        headers = {
            "Authorization": f"Bearer {self._llm_api_key}",
            "Content-Type": "application/json",
        }
        endpoint = f"{self._llm_base_url}/chat/completions"

        for _ in range(4):
            body = {
                "model": self._llm_model,
                "messages": messages,
                "tools": tools,
                "tool_choice": "auto",
            }
            async with self._session.post(
                endpoint,
                json=body,
                headers=headers,
                proxy=proxy_for_url(endpoint, self._proxy_url, self._direct_domains),
                timeout=aiohttp.ClientTimeout(total=45),
            ) as resp:
                data = await resp.json(content_type=None)
                if resp.status >= 400:
                    err_msg = data.get("error", {}).get("message") if isinstance(data, dict) else data
                    raise RuntimeError(f"LLM API failed ({resp.status}): {err_msg}")

            choice = ((data.get("choices") or [{}])[0]).get("message") or {}
            tool_calls = choice.get("tool_calls") or []
            if not tool_calls:
                return str(choice.get("content") or "暂无回答").strip()

            messages.append(choice)
            for tc in tool_calls:
                fn = tc.get("function") or {}
                fn_name = str(fn.get("name", ""))
                try:
                    fn_args = json.loads(fn.get("arguments") or "{}")
                except json.JSONDecodeError:
                    fn_args = {}

                if fn_name in mcp_tool_names:
                    try:
                        tool_out = await self.mcp.call_tool(fn_name, fn_args)
                    except Exception as exc:
                        tool_out = f"MCP tool error: {exc}"
                else:
                    tool_out = await self._run_local_tool(fn_name, fn_args)

                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": str(tc.get("id", "")),
                        "content": tool_out,
                    }
                )

        return "检索工具调用轮次过多，请尝试简化问题。"
