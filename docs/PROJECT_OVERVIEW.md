# SI-Bot 项目介绍（项目架构与能力全景）

> **SI-Bot（源源庄）** 是一个面向《明日方舟：终末地》社群的轻量级 **QQ 官方机器人**，基于 **QQ 机器人开放平台 API v2（WebSocket 长连接）** 与 **Python 3.12+** 从零构建，采用 **GNU GPLv3** 协议开源，专为 **家用 ARM64/AMD64 NAS（Docker Compose + GitHub Actions 自动构建）** 部署场景设计。

---

## 1. 设计目标与核心特点

- **零公网域名接入**：通过 QQ 官方 API v2 WebSocket 长连接主动接入网关，内网 NAS 开箱即连，无需内网穿透或域名备案。
- **全 Pillow 轻量图像渲染**：所有图文卡片由 Python Pillow + 文泉驿正黑字体离线绘制为 PNG，通过 QQ Base64 `file_data` 接口发送（严格递增 `msg_seq`），不依赖无头浏览器，ARM64 容器内存占用极低。
- **开箱自带内置数据 + 自动热更新**：镜像将默认配方与基础游戏/拼图数据打包在 `/app/defaults`，同时每日定时（默认 `05:30` Asia/Shanghai）及启动滞后检测从上游开源仓库自动同步最新游戏表、卡池期次与拼图预设，也支持超管通过 `/数据更新` 手动触发。
- **国内外智能网络分流**：内置 `proxy_for_url()` 路由策略——仅 GitHub、华法琳 Wiki、海外大模型与国际服抽卡接口走 `OVERSEAS_PROXY`；QQ 官方接口、森空岛、鹰角国服、国内大模型、局域网与 Docker 内网服务始终强制直连。

---

## 2. 功能模块总览

项目共注册 **10 个功能插件**（入口：[plugins/__init__.py](../src/si_bot/plugins/__init__.py)）：

| 分类 | 插件模块 | 核心能力 |
| :--- | :--- | :--- |
| **系统核心** | `core.py` | 终端指令菜单卡片（`/菜单`）、NAS 运行状态监控（`/状态`）、超管触发 `/数据更新`、每日 `05:30` 与启动滞后自动同步、`/whoami` 获取 `user_openid` |
| **游戏百科** | `wiki_plugin.py` | 结合 **Warfarin Wiki + EndfieldData**：查询干员（立绘/满级属性/技能/天赋/潜能/基建）、武器（图标/基质词条/适用掉落淤积点）、装备套装、道具；基质反向检索（支持多属性筛选与真实地图淤积点地名，如 `四号谷地 · 枢纽区`、`武陵 · 武陵城`） |
| **工业产线** | `industry_plugin.py` | AIC 产线配平与视觉流程图（`/合成查询 <物品> [速率] [1-4阶]`）、配方浏览（`/配方`）、本群工业蓝图库增删查（`/蓝图存` / `/蓝图查询` / `/蓝图删`） |
| **电路拼图** | `puzzle_plugin.py` | 对接 EFSIM 拼图预设，按左上角拼图 ID（如 `V40001-1`）实时求解并绘制彩色摆法方案图 |
| **森空岛终端** | `skland_plugin.py` | 扫码 / Token 绑定、解除绑定、每日 `08:15` 定时自动签到与手动签到、实时理智便签、干员练度面板图（按星级/角色过滤 + 头像）、帝江号舱室与驻守详情、地区探索度、影拓丰碑、危机合约 |
| **寻访分析** | `gacha_plugin.py` | 扫码导入与已绑定账号一键 `/抽卡同步`（也支持直传链接 / `u8_token`）、角色与武器池分离/全池汇总（`/寻访分析 [限定\|常驻\|新手\|武器\|重构\|附加\|角色\|全部]`）、自动关联卡池期次与 UP 标签（`不歪` / `歪` / `大保底`）、大保底进度追踪、全服匿名统计、本群欧非榜、80/120 保底规则抽卡模拟器 |
| **官方资讯** | `news_plugin.py` | 拉取鹰角官方公告列表与单条图文详情（`/公告查询`）、拉取/拼接官方实景活动日历（断网降级本地卡片渲染） |
| **跑商拼车** | `market_plugin.py` | 群内每日物价申报（`/报物价`）、最高卖/最低买价差榜单（`/跑商`）、可选 HTTP OCR 截图识别物价 |
| **群管理** | `group_admin_plugin.py` | 分群模块开关、群管理员列表、欢迎语设置与公告订阅开关 |
| **AI 问答** | `ai_wiki_plugin.py` | 可选 OpenAI 兼容大模型兜底问答与 Tool Calling，可外接 `Endfield-MCP` 侧车服务 |

---

## 3. 系统架构与数据流

```mermaid
flowchart TD
    QQ["QQ 开放平台 API v2 (WebSocket / REST)"] -->|"MESSAGE_CREATE / AT_MESSAGE"| GW["qq/gateway.py (断线重连 / Resume / 心跳)"]
    GW --> RT["framework/router.py (前缀解析 / 别名 / 群开关拦截)"]
    SCH["framework/scheduler.py (Asia/Shanghai 定时与启动任务)"] -->|"05:30 数据同步 / 08:15 签到"| PLG

    RT --> PLG["plugins/*.py (10 个业务插件)"]
    PLG --> SVC["integrations/*.py (外部 API / 求解器 / 数据编译)"]
    PLG --> DB["db.py (aiosqlite WAL 持久化)"]
    PLG --> RND["render/cards.py + theme.py (Pillow PNG 渲染)"]

    SVC -->|"API 签名 / OAuth"| SKL["森空岛 & 鹰角通行证 / 抽卡 / 公告"]
    SVC -->|"proxy_for_url 分流"| EXT["EndfieldData / Warfarin Wiki / EFSIM / LLM / MCP"]
    RND -->|"Base64 file_data + 递增 msg_seq"| API["qq/api.py (QQRestClient)"]
    API --> QQ
```

### 应用启动生命周期（`src/si_bot/__main__.py`）
1. 加载 Pydantic `Settings`（读取 `.env` 或容器环境变量）。
2. 初始化全局共享 `aiohttp.ClientSession(trust_env=False)`（显式禁用隐式系统代理，全权交给 `proxy_for_url()` 控制）、SQLite WAL 数据库 `Database`、`QQTokenManager` 与 `QQRestClient`。
3. 构建并注入 `ctx.services` 服务字典：
   - `planner` (`ProductionPlanner`)：加载本地 `data/recipes.json` 并合并 `gamedata.get_synced_recipes()`
   - `gamedata` (`EndfieldDataStore`)：加载缓存 `gamedata_index.json` 或回退 `data/seed_gamedata.json`
   - `puzzle` (`PuzzleStore`)、`warfarin` (`WarfarinWikiClient`)、`news` (`EndfieldNewsClient`)
   - `skland` (`SklandClient`)、`gacha` (`EndfieldGachaClient`)、`ocr` (`OcrClient`)、`ai_wiki` (`AiWikiService`)
4. 创建 `BotRouter` 与 `DailyScheduler`，调用 `register_all_plugins(router, scheduler)` 注册所有指令与定时任务。
5. 若 `AUTO_SYNC_MENU_PANEL=true`，启动时自动同步单聊菜单与群聊/单聊斜杠指令面板，随后连接 `QQGatewayClient` 监听消息事件。

---

## 4. 代码目录结构

```text
si-bot/
├── .github/workflows/
│   └── docker-publish.yml      # CI：ruff + pytest 通过后构建推送 ARM64/AMD64 GHCR 镜像
├── data/                       # 内置兜底数据（构建镜像时打包进 /app/defaults）
│   ├── recipes.json            # 本地基础配方（谷地矿物/电池/胶囊等）
│   ├── seed_gamedata.json      # 游戏数据内置种子
│   └── seed_puzzles.json       # 电路拼图内置种子
├── docs/                       # 项目介绍与 AI 开发引导文档
├── src/si_bot/
│   ├── __main__.py             # build_app() 服务装配与 BotApplication 生命周期
│   ├── config.py               # Settings 环境变量配置 + proxy_for_url() 智能分流
│   ├── db.py                   # SQLite WAL 建表、自动列迁移与全异步 CRUD
│   ├── qq/                     # QQ 官方 API v2 协议层
│   │   ├── auth.py             # AppAccessToken 自动获取与刷新
│   │   ├── api.py              # REST 客户端（Base64 图片直传、严格 msg_seq）
│   │   ├── gateway.py          # WebSocket 网关（Identify / Heartbeat / Resume / Backoff）
│   │   ├── menu.py             # 启动自动注册 QQ 单聊菜单与斜杠面板
│   │   └── models.py           # 事件与用户模型
│   ├── framework/              # 机器人微内核
│   │   ├── router.py           # 指令装饰器、别名表、@提及剥离、帮助分类汇总
│   │   ├── context.py          # CommandContext（reply_text / reply_image / msg_seq 维护）
│   │   └── scheduler.py        # 每日定时任务与启动延迟任务调度器
│   ├── integrations/           # 外部数据源与核心算法
│   │   ├── gamedata.py         # EndfieldData TableCfg 同步、编译与地名/卡池解析
│   │   ├── warfarin.py         # warfarin.wiki `.data` 解码与立绘/干员/武器/物品/设备图标缓存
│   │   ├── production.py       # AIC 产线全链路效率寻优、DAG 分层、明晦炉阵列与息壤气求解
│   │   ├── puzzle.py           # EFSIM 拼图同步与电路回溯求解
│   │   ├── skland.py           # 森空岛签名、扫码登录、OAuth、签到、面板/帝江号/丰碑等接口
│   │   ├── gacha.py            # 抽卡链接解析、国服/国际服分池抓取、UP与大小保底分析
│   │   ├── news.py             # 鹰角官方公告与实景活动日历解析/拼接
│   │   ├── ocr.py              # 可选 HTTP OCR 物价识别
│   │   └── ai_mcp.py           # OpenAI 兼容问答 + Endfield-MCP 工具调用闭环
│   ├── plugins/                # 10 个业务插件模块
│   └── render/                 # Pillow 视觉主题与 20+ 卡片渲染器
│       ├── theme.py            # Endfield 暗色协议主题、字体加载、面板/进度条原语
│       └── cards.py            # 产线框图、抽卡报告、百科、拼图、森空岛、菜单等渲染函数
├── tests/                      # 11 个单元测试与协议集成测试文件
├── Dockerfile                  # Python 3.12-slim 多阶段构建 + wqy-zenhei 中文字体
├── docker-compose.yml          # 单文件 NAS 部署编排（含可选 endfield-mcp sidecar）
├── pyproject.toml              # 依赖、ruff 规则（line-length=100）与 pytest 配置
└── .env.example                # 本地开发环境变量模板
```

---

## 5. 外部数据源、缓存与数据库

### 5.1 外部数据源与本地缓存（默认 `CACHE_DIR=/app/data/cache`）
- **EndfieldData (`TableCfg/*.json`)**：编译生成 `cache/gamedata_index.json`，涵盖干员、武器、装备套装、物品、基质词条、真实地图淤积点、卡池 UP 期次表（`GachaCharPoolTable` / `GachaWeaponPoolTable`）、建筑功耗表与合成表。
- **Warfarin Wiki (`warfarin.wiki/cn/*.data`)**：解码 React Router v7 turbo-stream 数据，缓存至 `cache/warfarin/*.json`，并把干员立绘/方形头像、武器、物品、生产设施图标缓存至 `cache/warfarin/images/`。
- **EFSIM**：同步拼图关卡预设缓存至 `cache/puzzles_index.json`。
- **森空岛 & 鹰角通行证**：通过 `gen_scan/login -> hg_token -> oauth2/v2/grant -> cred/sign_token / u8_token_by_uid` 进行官方扫码或 Token 授权。

### 5.2 SQLite 数据库表（`DB_PATH=/app/data/si_bot.db`）
开启 `PRAGMA journal_mode=WAL` 与 `PRAGMA foreign_keys=ON`，包含 7 张核心表：
- `skland_accounts`：绑定用户凭证（`hg_token` / `cred` / `sign_token` / `role_id` / `auto_signin` 等）
- `gacha_records`：抽卡历史（按 `(user_openid, pool_type, seq_id)` 去重，含 `pool_id` / `pool_name` 自动迁移列）
- `market_prices`：按群与日期去重的每日跑商物价记录
- `blueprints`：群共享工业蓝图库
- `group_bindings`：活跃群聊与自动签到播报开关
- `gacha_sim_state`：用户个人抽卡模拟器保底状态
- `group_settings`：分群启用/禁用的功能分类、群管理员与欢迎语配置

---

## 6. 测试、构建与 NAS 部署

- **CI 流水线**（[docker-publish.yml](../.github/workflows/docker-publish.yml)）：推送 `main` 后自动运行 `ruff check src tests` 与 `pytest -v`；全部通过后通过 QEMU + Buildx 构建 `linux/arm64` 与 `linux/amd64` 镜像并推送至 `ghcr.io/quicksilver2000/si-bot:latest`。
- **NAS 运维**：仅需一份 [docker-compose.yml](../docker-compose.yml)（挂载 `./data:/app/data`），镜像更新后执行 `docker compose pull && docker compose up -d` 即可完成升级。
