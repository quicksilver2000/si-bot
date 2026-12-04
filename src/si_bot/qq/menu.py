"""Startup initialization for QQ Official Bot custom menu and command panels."""

from __future__ import annotations

import logging
from typing import Any

from .api import QQRestClient

logger = logging.getLogger(__name__)


def build_default_c2c_menu() -> list[dict[str, Any]]:
    """Build C2C global bottom custom menu (<=10 top items, <=5 sub-items each)."""
    return [
        {
            "type": "menu",
            "name": "森空岛",
            "sub_menu_items": [
                {"type": "send_message", "name": "森空岛管理", "send_message": "/森空岛管理"},
                {"type": "send_message", "name": "理智查询", "send_message": "/理智查询"},
                {"type": "send_message", "name": "每日签到", "send_message": "/签到"},
                {"type": "send_message", "name": "干员面板", "send_message": "/面板"},
                {"type": "send_message", "name": "帝江号查询", "send_message": "/帝江号查询"},
            ],
        },
        {
            "type": "menu",
            "name": "游戏百科",
            "sub_menu_items": [
                {"type": "send_message", "name": "干员查询", "send_message": "/干员查询"},
                {"type": "send_message", "name": "武器查询", "send_message": "/武器查询"},
                {"type": "send_message", "name": "基质查询", "send_message": "/基质查询"},
                {"type": "send_message", "name": "装备查询", "send_message": "/装备查询"},
                {"type": "send_message", "name": "物品查询", "send_message": "/物品查询"},
            ],
        },
        {
            "type": "menu",
            "name": "工业拼图",
            "sub_menu_items": [
                {"type": "send_message", "name": "合成查询", "send_message": "/合成查询"},
                {"type": "send_message", "name": "蓝图查询", "send_message": "/蓝图查询"},
                {"type": "send_message", "name": "拼图查询", "send_message": "/拼图查询"},
                {"type": "send_message", "name": "配方查询", "send_message": "/配方"},
            ],
        },
        {
            "type": "menu",
            "name": "寻访资讯",
            "sub_menu_items": [
                {"type": "send_message", "name": "寻访分析", "send_message": "/寻访分析"},
                {"type": "send_message", "name": "寻访模拟", "send_message": "/寻访模拟"},
                {"type": "send_message", "name": "全服寻访", "send_message": "/全服寻访分析"},
                {"type": "send_message", "name": "官方公告", "send_message": "/公告查询"},
                {"type": "send_message", "name": "活动日历", "send_message": "/日历查询"},
            ],
        },
        {
            "type": "send_message",
            "name": "帮助",
            "send_message": "/帮助",
        },
    ]


def build_default_panel_items(scope: str) -> list[dict[str, Any]]:
    """Build slash command panel items (max 20 items) for `group` or `c2c`."""
    items: list[dict[str, Any]] = [
        {"type": "command", "name": "/理智查询", "desc": "查询游戏内理智数据", "only_admin": False},
        {"type": "command", "name": "/森空岛管理", "desc": "绑定森空岛账户与自动签到设置", "only_admin": False},
        {"type": "command", "name": "/干员查询", "desc": "查询游戏内干员详细数据", "only_admin": False},
        {"type": "command", "name": "/武器查询", "desc": "查询游戏内武器详细数据", "only_admin": False},
        {"type": "command", "name": "/基质查询", "desc": "查询武器基质刷新点与副产物", "only_admin": False},
        {"type": "command", "name": "/装备查询", "desc": "查询游戏内装备套装数据", "only_admin": False},
        {"type": "command", "name": "/物品查询", "desc": "查询游戏内物品与配方数据", "only_admin": False},
        {"type": "command", "name": "/合成查询", "desc": "查询完整合成途径与产线配平", "only_admin": False},
        {"type": "command", "name": "/蓝图查询", "desc": "搜索指定蓝图或展示群蓝图", "only_admin": False},
        {"type": "command", "name": "/拼图查询", "desc": "使用左上角拼图ID查询解析", "only_admin": False},
        {"type": "command", "name": "/帝江号查询", "desc": "查询游戏内帝江号建设信息", "only_admin": False},
        {"type": "command", "name": "/地区查询", "desc": "查询游戏内地区建设信息", "only_admin": False},
        {"type": "command", "name": "/影拓丰碑", "desc": "查询绑定角色的影拓丰碑记录", "only_admin": False},
        {"type": "command", "name": "/危机合约", "desc": "查询危机合约分数与挑战记录", "only_admin": False},
        {"type": "command", "name": "/寻访分析", "desc": "查询并分析游戏内寻访数据", "only_admin": False},
        {"type": "command", "name": "/全服寻访分析", "desc": "查询源源庄全服寻访统计数据", "only_admin": False},
        {"type": "command", "name": "/寻访模拟", "desc": "以相同概率模拟游戏内寻访", "only_admin": False},
        {"type": "command", "name": "/公告查询", "desc": "查询终末地官方公告", "only_admin": False},
        {"type": "command", "name": "/日历查询", "desc": "查询游戏活动安排时间", "only_admin": False},
    ]
    if scope == "group":
        items.append(
            {"type": "command", "name": "/群管理", "desc": "管理群功能开关与管理员", "only_admin": True}
        )
    else:
        items.append(
            {"type": "command", "name": "/帮助", "desc": "查看所有可用终端指令", "only_admin": False}
        )
    return items


def _normalize_panel_items(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "type": str(it.get("type", "command")),
            "name": str(it.get("name", "")),
            "desc": str(it.get("desc", "")),
            "only_admin": bool(it.get("only_admin", False)),
        }
        for it in items
    ]


async def sync_menu_and_panels(rest: QQRestClient) -> dict[str, str]:
    """Idempotently initialize QQ C2C custom menu and group/c2c command panels on boot."""
    outcomes: dict[str, str] = {}

    # 1. C2C global custom menu
    desired_menu = build_default_c2c_menu()
    try:
        current_menu = await rest.get_menu()
        existing_items = ((current_menu.get("menu") or {}).get("items")) or []
        if existing_items == desired_menu:
            outcomes["menu"] = "unchanged"
        else:
            await rest.put_menu(desired_menu)
            outcomes["menu"] = "updated"
            logger.info("Initialized QQ C2C custom menu (%d top items)", len(desired_menu))
    except Exception as exc:
        outcomes["menu"] = f"skipped ({exc})"
        logger.warning("Skipping QQ C2C custom menu auto-init: %s", exc)

    # 2. Group & C2C slash command panels
    for scope in ("group", "c2c"):
        remark = f"si-bot-{scope}-panel"
        desired_items = build_default_panel_items(scope)
        try:
            panels = await rest.list_panels(scope)
            target_panel = next(
                (
                    p
                    for p in panels
                    if p.get("remark") == remark or p.get("target_type") == "all"
                ),
                None,
            )
            if target_panel is None:
                await rest.create_panel(scope, desired_items, remark=remark, target_type="all")
                outcomes[f"panel_{scope}"] = "created"
                logger.info("Created QQ %s command panel (%d items)", scope, len(desired_items))
            else:
                panel_id = str(target_panel.get("panel_id") or target_panel.get("id") or "")
                existing_items = _normalize_panel_items(target_panel.get("items") or [])
                if existing_items == _normalize_panel_items(desired_items):
                    outcomes[f"panel_{scope}"] = "unchanged"
                elif panel_id:
                    await rest.update_panel(panel_id, desired_items, remark=remark)
                    outcomes[f"panel_{scope}"] = "updated"
                    logger.info("Updated QQ %s command panel (%s)", scope, panel_id)
                else:
                    await rest.create_panel(scope, desired_items, remark=remark, target_type="all")
                    outcomes[f"panel_{scope}"] = "created"
        except Exception as exc:
            outcomes[f"panel_{scope}"] = f"skipped ({exc})"
            logger.warning("Skipping QQ %s command panel auto-init: %s", scope, exc)

    return outcomes
