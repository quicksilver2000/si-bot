# SI-Bot — 《明日方舟：终末地》QQ 官方机器人

基于 **QQ 官方机器人 API v2（WebSocket 长连接）** 从零构建的轻量级《明日方舟：终末地》多功能机器人，面向 **家用 ARM64 NAS（Docker Compose + GitHub Actions 自动构建镜像）** 场景设计。

---

## 核心特性

1. **QQ 官方 API v2 原生 WebSocket 接入**
   - 无需公网域名与备案，内网 NAS 直接连 QQ 网关；
   - 自动刷新 `AppAccessToken`、WebSocket `Identify` / `Resume` / 心跳保活、断线指数退避重连；
   - **启动自动初始化菜单与指令面板**：默认开机自动下发单聊底部自定义菜单（`PUT /v2/menu`）及群聊/单聊 `/` 快捷指令面板（`POST/PUT /v2/panels`），免去后台手动逐条配置；
   - 群聊富媒体使用 `file_data`（Base64）直传并严格递增 `msg_seq`，规避群聊外链拦截。
2. **终末地工业风 Pillow 轻量渲染**
   - 暗色终端协议 UI 卡片，ARM64 镜像体积小、内存占用低（无需浏览器内核）。
3. **全方位终末地生态集成**
   - **游戏百科（Warfarin Wiki + EndfieldData）**：干员立绘、满级属性、战斗技能、天赋、潜能 1~5、基建技能、武器词条、装备套装、物品及武器基质刷取点；自动对接 [终末地华法琳Wiki](https://warfarin.wiki/cn) 与 [rmxlinux/EndfieldData](https://github.com/rmxlinux/EndfieldData)（卡片底部标明数据来源）；
   - **电路拼图解析（EFSIM）**：根据游戏内左上角拼图 ID（如 `V40001-1`）生成彩色摆法方案图；支持 `/数据更新` 从 [HetmesAskalana/efsim](https://github.com/HetmesAskalana/efsim) 同步全部预设；
   - **森空岛终端全套**：扫码/Token 绑定、每日定时自动签到、理智查询、干员练度面板、帝江号建设、地区建设、影拓丰碑、危机合约；
   - **寻访分析与模拟**：个人寻访同步与分析、全服匿名寻访统计、本群欧非榜、真实 80 小保底 / 120 大保底寻访模拟器；
   - **AIC 产线配平 & 群蓝图库**：递归配平设备数/总功耗/原料速率树，共享蓝图码增删查；
   - **跑商拼车板**：群友每日报物价、全群最高卖/最低买差价榜（支持配置 `OCR_API_URL`）；
   - **官方资讯与群管理**：官方公告查询、活动日历倒计时、分群模块开关控制；
   - **AI 百科问答**：对接任意 OpenAI 兼容模型，自带本地配方工具并可挂载 `Endfield-MCP`。

---

## 指令一览

> 群聊中需 `@机器人` 后触发（私聊可直接发送），支持 `/` 或 `!` 前缀。

| 分类 | 指令 | 说明 |
| --- | --- | --- |
| 系统核心 | `/帮助` | 生成双栏指令总览卡片 |
| 系统核心 | `/状态` | 查看协议核心运行状态（架构、内存、时长、统计，仅超管） |
| 系统核心 | `/数据更新` | 同步最新 `EndfieldData` 游戏表与 `EFSIM` 拼图预设（仅超管） |
| 系统核心 | `/我的ID` | 查看当前账号的 `OpenID`（用于配置管理员） |
| 游戏百科 | `/干员查询 <名称>` | 查询干员基础属性、职业、武器类型与定位 |
| 游戏百科 | `/武器查询 <名称>` | 查询武器详情及适配基质刷取点 |
| 游戏百科 | `/装备查询 <套装>` | 查询装备套装效果与包含部位 |
| 游戏百科 | `/物品查询 <物品>` | 查询物品说明及关联合成配方 |
| 游戏百科 | `/基质查询 <武器/词条>` | 查询武器基质刷取点及可顺带刷取的副产物武器 |
| 工业产线 | `/合成查询 <物品> [速率]` | 查询合成途径与 AIC 产线设备/功耗配平（别名 `/产线`） |
| 工业产线 | `/配方 <物品>` | 查看单条合成配方详情 |
| 工业产线 | `/蓝图查询 [关键词]` | 搜索本群共享工业蓝图（别名 `/蓝图查`） |
| 工业产线 | `/蓝图存 <名称> <代码> [说明]` | 保存蓝图至本群蓝图库 |
| 工业产线 | `/蓝图删 <名称>` | 删除指定蓝图 |
| 工业产线 | `/拼图查询 <拼图ID>` | 按左上角拼图 ID 计算并绘制电路修复摆法 |
| 森空岛终端 | `/森空岛管理` | 查看绑定状态、自动签到开关与快捷操作指引 |
| 森空岛终端 | `/绑定 [Token]` | 无参数生成扫码二维码；也可直接传入通行证 Token |
| 森空岛终端 | `/解绑` | 解除绑定并清除本地凭证 |
| 森空岛终端 | `/签到` / `/自动签到 <开\|关>` | 手动签到或开关每日定时自动签到 |
| 森空岛终端 | `/理智查询` | 查看实时理智恢复时间与日常任务（别名 `/便签`） |
| 森空岛终端 | `/面板` | 查看绑定账号的干员练度面板图 |
| 森空岛终端 | `/帝江号查询` | 查询帝江号舱室等级与驻守干员 |
| 森空岛终端 | `/地区查询` | 查询各地区建设进度与调度等级 |
| 森空岛终端 | `/影拓丰碑` | 查询影拓丰碑通关记录 |
| 森空岛终端 | `/危机合约` | 查询危机合约挑战分数与任务 |
| 寻访分析 | `/抽卡同步 <Token或链接>` | 同步角色寻访历史记录 |
| 寻访分析 | `/寻访分析` | 生成个人六星统计与垫抽卡片（别名 `/抽卡分析`） |
| 寻访分析 | `/全服寻访分析` | 查看终端全服匿名汇总寻访统计 |
| 寻访分析 | `/欧非榜` | 查看本群抽卡平均出金排行榜 |
| 寻访分析 | `/寻访模拟 [1\|10\|重置]` | 按 80 小保底 / 120 大保底规则模拟抽卡 |
| 资讯与活动 | `/公告查询 [序号]` | 查询终末地官方公告列表或单条公告详情 |
| 资讯与活动 | `/日历查询` | 查看活动日历与剩余天数进度条 |
| 跑商拼车 | `/报物价 <商品> <价格> [区域]` | 申报今日物价（或发截图配合 OCR） |
| 跑商拼车 | `/跑商 [商品]` / `/物价清空` | 查看今日全群最高卖/最低买差价榜 |
| 群管理 | `/群管理 [子指令]` | 管理本群模块开关、公告订阅与群管理员 |
| AI 百科 | `/问 <问题>` | 结合配方工具与 `Endfield-MCP` 进行问答 |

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

### 3. 在家用 ARM64 NAS 上使用 Docker Compose 单文件部署

**无需克隆仓库，也无需单独准备 `.env` 文件**：直接把本仓库的 [docker-compose.yml](docker-compose.yml) 导入 NAS（群晖 Container Manager / 飞牛 / 极空间 / 绿联等 Docker Compose 管理面板），在 `environment` 中填好 `QQ_APP_ID` 与 `QQ_CLIENT_SECRET` 即可直接拉取镜像启动：

```yaml
    environment:
      QQ_APP_ID: "你的AppID"
      QQ_CLIENT_SECRET: "你的AppSecret"
      QQ_SANDBOX: "false"
```

如果使用 NAS SSH 终端，也只需保存这一份 `docker-compose.yml` 后执行：

```bash
docker compose pull
docker compose up -d
docker compose logs -f si-bot
```

> 镜像已将默认配方与基础游戏/拼图数据内置在 `/app/defaults`，`./data:/app/data` 会把 SQLite 数据库与 `/数据更新` 缓存直接持久化到 Compose 同级 `data/` 目录，可在 NAS 文件管理中随时查看和备份。

启动后在 QQ 群里 `@机器人 /数据更新`，即可在线同步最新 `EndfieldData` 游戏数据与 `EFSIM` 拼图库。

> **大陆外访问代理说明（可选）**：如果 NAS 访问 GitHub API 较慢或超时，可在 `docker-compose.yml` 的 `environment` 中设置 `OVERSEAS_PROXY: "http://你的代理IP:端口"`。程序内置智能分流：**仅 GitHub、海外大模型及国际服抽卡接口走该代理**，QQ 官方接口、森空岛、国服接口及内网地址始终强制直连，不会影响 QQ 开放平台 IP 白名单校验。

如需同时启用 `Endfield-MCP` 侧车服务，将 `docker-compose.yml` 中 `ENDFIELD_MCP_URL` 设为 `http://endfield-mcp:3000/mcp` 并使用：

```bash
docker compose --profile mcp up -d
```

---

## 本地开发与测试

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
pip install -e ".[dev]"
ruff check src tests
pytest -v
```
