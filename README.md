# SI-Bot — 《明日方舟：终末地》QQ 官方机器人

基于 **QQ 官方机器人 API v2（WebSocket 长连接）** 从零构建的轻量级《明日方舟：终末地》多功能机器人，面向 **家用 ARM64 NAS（Docker Compose + GitHub Actions 自动构建镜像）** 场景设计。

---

## 核心特性

1. **QQ 官方 API v2 原生 WebSocket 接入**
   - 无需公网域名与备案，内网 NAS 直接连 QQ 网关；
   - 自动刷新 `AppAccessToken`、WebSocket `Identify` / `Resume` / 心跳保活、断线指数退避重连；
   - 群聊富媒体使用 `file_data`（Base64）直传并严格递增 `msg_seq`，规避群聊外链拦截。
2. **终末地工业风 Pillow 轻量渲染**
   - 暗色终端协议 UI 卡片，ARM64 镜像体积小、内存占用低（无需浏览器内核）。
3. **五大终末地实用模块**
   - **森空岛终端**：扫码绑定 / Token 绑定、每日定时自动签到、实时理智便签卡、干员练度面板卡；
   - **寻访分析 & 欧非榜**：支持国服 / 国际服抽卡链接或 `u8_token` 同步、出金均值/垫抽统计、本群欧非榜；
   - **跑商拼车板**：群友每日申报物资调度价格，自动计算全群最高卖价与最低买价差价（支持配置 `OCR_API_URL` 识图申报）；
   - **AIC 产线计算 & 群蓝图库**：递归配平设备数/总功耗/原料需求树，支持群内共享蓝图码增删改查；
   - **AI 百科问答**：对接任意 OpenAI 兼容模型，自带本地配方工具调用，并可通过 Docker Compose `mcp` profile 一键挂载 `Endfield-MCP`。

---

## 指令一览

> 群聊中需 `@机器人` 后触发（私聊可直接发送），支持 `/` 或 `!` 前缀。

| 分类 | 指令 | 说明 |
| --- | --- | --- |
| 系统核心 | `/帮助` | 生成终末地指令总览卡片 |
| 系统核心 | `/状态` | 生成协议核心运行状态（架构、内存、时长、统计） |
| 森空岛终端 | `/绑定 [Token]` | 无参数生成扫码二维码；也可直接传入通行证 Token |
| 森空岛终端 | `/解绑` | 解除绑定并清除本地凭证 |
| 森空岛终端 | `/签到` | 手动执行一次终末地森空岛签到 |
| 森空岛终端 | `/自动签到 <开\|关>` | 开关每日定时自动签到 |
| 森空岛终端 | `/便签` (`/理智`) | 查看实时理智恢复时间与日常任务 |
| 森空岛终端 | `/面板` | 查看绑定账号的干员练度面板图 |
| 寻访分析 | `/抽卡同步 <Token或链接>` | 同步角色寻访历史记录 |
| 寻访分析 | `/抽卡分析` | 生成个人六星统计与垫抽卡片 |
| 寻访分析 | `/欧非榜` | 查看本群抽卡平均出金排行榜 |
| 跑商拼车 | `/报物价 <商品> <价格> [区域]` | 申报今日物价（或发截图配合 OCR） |
| 跑商拼车 | `/跑商 [商品]` | 查看今日全群最高卖 / 最低买价差价榜 |
| 跑商拼车 | `/物价清空` | 清空本群今日物价数据 |
| 工业产线 | `/产线 <物品> [速率]` | 计算 AIC 产线设备台数、功耗与链路树 |
| 工业产线 | `/配方 <物品>` | 查询单条合成配方 |
| 工业产线 | `/蓝图存 <名称> <代码> [说明]` | 保存蓝图到本群蓝图库 |
| 工业产线 | `/蓝图查 [关键词]` | 检索并获取本群共享蓝图 |
| 工业产线 | `/蓝图删 <名称>` | 删除指定蓝图 |
| AI 百科 | `/问 <问题>` | 结合配方工具与 Endfield-MCP 进行问答 |

---

## 部署指南（GitHub Actions + 家用 ARM64 NAS）

### 1. QQ 开放平台配置
1. 登录 QQ 开放平台创建机器人，获取 `AppID` 与 `ClientSecret`；
2. 在「开发设置」中开启 **WebSocket 接入方式**，确认订阅群/私聊事件（代码已配置 `intents = 33554432` 即 `GROUP_AND_C2C_EVENT`）；
3. 若处于开发测试阶段，可将 `.env` 中的 `QQ_SANDBOX=true` 并将测试群加入沙箱。

### 2. 推送代码触发 ARM64 镜像构建
将代码推送到 `main` 分支后，GitHub Actions（[.github/workflows/docker-publish.yml](.github/workflows/docker-publish.yml)）会自动运行测试，并构建 `linux/arm64` 与 `linux/amd64` 多架构镜像推送至：

```text
ghcr.io/quicksilver2000/si-bot:latest
```

> 若 GHCR 仓库为私有，请先在 GitHub Package 设置为 Public，或在 NAS 上执行 `docker login ghcr.io`。

### 3. 在家用 ARM64 NAS 上使用 Docker Compose 启动
在 NAS 上新建目录（例如 `/volume1/docker/si-bot`），上传本仓库的 `docker-compose.yml` 与 `.env.example`（重命名为 `.env` 并填写 `QQ_APP_ID`、`QQ_CLIENT_SECRET` 等配置）：

```bash
mkdir -p data
cp .env.example .env
# 编辑 .env 填入 QQ_APP_ID 和 QQ_CLIENT_SECRET

docker compose pull
docker compose up -d
docker compose logs -f si-bot
```

如需同时启用 `Endfield-MCP` 侧车服务，在 `.env` 中设置 `ENDFIELD_MCP_URL=http://endfield-mcp:3000/mcp` 并使用：

```bash
docker compose --profile mcp up -d
```

> 挂载目录 `./data` 中包含持久化数据库 `si_bot.db` 与工业配方 `recipes.json`，可随时自行扩充配方无需重新构建镜像。

---

## 本地开发与测试

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
pip install -e ".[dev]"
ruff check src tests
pytest -v
```
