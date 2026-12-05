# SI-Bot 开发与 AI 协作引导手册

本手册用于在**新电脑 / 新 AI 对话**中快速接手开发、调试与发布 `si-bot`。建议每次开启新对话时，直接引导 AI 先阅读本文档与 [PROJECT_OVERVIEW.md](PROJECT_OVERVIEW.md)。

---

## 1. 给新机器 AI 助手的开场提示词（可直接复制）

```text
请先阅读仓库中的 docs/PROJECT_OVERVIEW.md 和 docs/DEVELOPMENT_GUIDE.md 了解项目架构、约定和历史踩坑点。
然后根据我的具体需求定位相关模块开展开发，修改完成后务必运行 `ruff check src tests` 和 `pytest -v` 确认全部通过再回复我。
```

---

## 2. 本地开发环境搭建与常用命令

### 2.1 环境要求
- **Python**: `>= 3.12`（CI 使用 Python 3.12）
- **依赖安装**:
  ```bash
  python -m venv .venv
  # Windows PowerShell: .\.venv\Scripts\Activate.ps1
  # Linux / macOS:      source .venv/bin/activate
  pip install -e ".[dev]"
  ```
- **环境变量**: 复制 `.env.example` 为 `.env` 并填入本地测试凭证（`.env`、本地 `cache/`、`*.db` 均已加入 `.gitignore`，严禁提交）。

### 2.2 质量检查与测试（每次提交前必跑）
```bash
ruff check src tests
pytest -v
```
`pyproject.toml` 中的关键检查约定：
- `target-version = "py312"`、`line-length = 100`
- `ruff` 启用规则集：`E, F, I, UP, B`（注意 `B905` 要求 `zip(..., strict=True|False)`，`UP` 要求使用 Python 3.12 现代类型语法 `dict[...]` / `X | None`）
- `pytest` 配置了 `asyncio_mode = "auto"`，异步测试直接写 `async def test_...` 即可，无需手动 `@pytest.mark.asyncio`。

---

## 3. 核心扩展模式与开发约定

### 3.1 新增指令或插件模块
1. 在 `src/si_bot/plugins/` 下修改已有插件，或新建 `<name>_plugin.py` 并导出 `register_<name>_plugin(router, [scheduler])`，随后在 [src/si_bot/plugins/__init__.py](../src/si_bot/plugins/__init__.py) 的 `register_all_plugins()` 中注册。
2. 指令注册示例（`category` 会自动成为 `/菜单` 与群管理开关的分类名）：
   ```python
   @router.command(
       "demo",
       aliases=("示例", "测试示例"),
       usage="/示例 <参数>",
       summary="一句话功能说明",
       category="通用工具",
   )
   async def cmd_demo(ctx: CommandContext) -> None:
       service = ctx.services["planner"]
       await ctx.reply_text("回复文本")
       # 或发送图片：await ctx.reply_image(png_bytes)
   ```
3. **公共依赖注入**：任何跨模块客户端/缓存对象统一在 [src/si_bot/__main__.py](../src/si_bot/__main__.py) 的 `build_app()` 中创建并放入 `services` 字典，在插件内通过 `ctx.services[...]` 获取；共享同一个 `aiohttp.ClientSession(trust_env=False)`。
4. **群管理拦截**：只要插件使用 `@router.command(..., category="...")`，`group_admin_plugin.py` 注册的群模块开关就能按分类自动生效。

### 3.2 新增定时或启动任务
- 通过传入的 `scheduler: DailyScheduler`（[src/si_bot/framework/scheduler.py](../src/si_bot/framework/scheduler.py)）：
  - `scheduler.add_daily_job(name, hour=..., minute=..., func=...)`：按 `TZ`（默认 `Asia/Shanghai`）每日触发。
  - `scheduler.add_startup_job(name, delay_seconds=..., func=...)`：容器启动延迟执行（适合启动补同步缓存）。
- 若定时任务与手动指令会写同一个文件/状态（如 `/数据更新` 与自动同步），务必共用模块级 `asyncio.Lock`（参考 `core.py` 中的 `_SYNC_LOCK`）。

### 3.3 SQLite 数据库扩展规范（`src/si_bot/db.py`）
- 建表写在 `Database._init_schema()` 的 `CREATE TABLE IF NOT EXISTS ...` 中，并配合 `WAL` 与 `foreign_keys=ON`。
- **增量加字段必须做幂等迁移**（因为 NAS 通过 `./data:/app/data` 挂载持久化旧库）：使用 `PRAGMA table_info(<table>)` 检查列名不存在后再执行 `ALTER TABLE ... ADD COLUMN ...` 并 `commit()`（可参考 `gacha_records` 的 `pool_id` / `pool_name` 迁移逻辑）。

### 3.4 Pillow 视觉卡片渲染规范（`src/si_bot/render/`）
- 所有配色与基础原语复用 [theme.py](../src/si_bot/render/theme.py)：`create_canvas`、`draw_header`、`draw_footer`、`draw_panel`、`draw_progress_bar`、`wrap_text_px`、`get_font`、`image_to_png_bytes`。
- 贴入外部图标/立绘请复用 [cards.py](../src/si_bot/render/cards.py) 中的 `_paste_contained_image()`（支持 PNG/WebP/JPG + RGBA 透明通道混合）。
- **必须向后兼容签名**：新传入的图标字典参数应设关键字默认值（如 `*, item_icons: dict[str, bytes] | None = None`），确保 [tests/test_render.py](../tests/test_render.py) 及调用方稳定。
- **修改视觉布局后强烈建议本地出图检查**：在仓库外临时目录生成真实数据 PNG 卡片并直接查看图像，确认没有文字截断、元素重叠或图标错配（注意不要把临时图片/脚本留进仓库根目录）。

---

## 4. 关键业务规则与历史踩坑备忘录（必读）

> 下面每一条都是实战中实际踩过坑并已修复的硬性约束，修改相关模块时请勿回退或破坏：

### 4.1 Docker Linux 中文字体缺字约束（重要）
- 运行镜像（`Dockerfile`）仅安装了 `fonts-wqy-zenhei`（文泉驿正黑），而本地 Windows 开发机用 `msyh.ttc`（微软雅黑）。
- **`wqy-zenhei` 缺少 `•`（U+2022）字形**，在 NAS 容器中渲染会变成方块/乱码！
- **约定**：在 `src/si_bot/render/cards.py` 中绘图时**严禁使用 `•`**，统一使用 `·`、`◆`、`×`、`|` 或 Pillow 几何图形。

### 4.2 QQ 官方 API v2 协议红线
- **群聊禁止纯文本发裸 URL**，且长连接/富媒体必须遵守 `qq/api.py` 现有策略：图片通过 `file_data`（Base64）上传发送，且同一被动事件回复必须严格递增 `msg_seq`（已由 `CommandContext.next_msg_seq()` 维护，不要绕开它直接发请求）。
- `SYNC_MENU_PANEL`（`qq/menu.py`）受 QQ 开放平台面板与菜单按钮数量上限限制，修改指令列表后注意检查 `tests/test_qq_protocol.py`。

### 4.3 网络请求与代理分流（`src/si_bot/config.py`）
- 全局 `ClientSession` 强制设置了 `trust_env=False`，**所有出站 `aiohttp` 请求（尤其是海外请求）都必须显式传 `proxy=proxy_for_url(url, proxy_url, direct_domains)`**。
- `OVERSEAS_PROXY` 仅用于 GitHub、`warfarin.wiki`、海外大模型与国际服抽卡接口；`qq.com`、`skland.com`、`hypergryph.com`、`*.cn`、国产 LLM、内网 IP 与容器 hostname 必须保持直连，否则会触发 QQ 白名单或森空岛风控失败。

### 4.4 终末地工业产线计算（`production.py` + `gamedata.py`）
修改工业配方编译或规划器时，注意以下终末地真实游戏机制（已全部在代码中处理，勿破坏）：
1. **`gasEnv` 环境标识**：`FactoryMachineCraftTable` 的 `gasEnv=1` 代表需要**稳定环境**（例如 `息壤: 碳块 + 清水 -> 息壤`，无需耗材做 `稳定碳块`）。规划器采用全链路加权成本寻优（稀缺权重：气体矿井 `4.0` > 矿石 `3.0` > 作物 `1.0` > 清水/流体 `0.5`），从而自动优先选用最高效工艺并过滤拆解机逆向配方。
2. **可再生作物处理**：仅由 `种植机`（`planter_1`）产出的作物（如 `锦草`、`芽针`、`荞花`、`柑实`、`砂叶`、`酮化灌木`）在作为下游原料时直接停在基础原料层，防止 `作物 <-> 种子` 死循环。
3. **`formation_magic_*` 阵列映射**：官方原始表 `FactoryMachineCraftTable` 把阵列转化（`明状息壤`、`晦状息壤`、`衡息壤`、`明状赤铜`、`晦状赤铜`、`衡铜`）占位写成了 `magic_balancer_1`（平衡炉，10s）。实际游戏中它们是由 **`明晦炉`（`magic_spawner_1`，`0 kW`）** 或双面共用的 **`分影明晦炉`（`magic_spawner_2`，`0 kW`）** 投影传送带转化，并在 `gamedata.py` / `production.py` 中统一归一化：
   - **阵列等阶与概率**：`阵列·明` / `阵列·晦` 为 1~4 阶（`20% / 40% / 60% / 100%`，对应 1~4 台炉层）；`阵列·衡` 为 1~2 阶（`40% / 80%`，对应 `1明+1晦=2` / `2明+2晦=4` 台层）。
   - **息壤气消耗与绘制区分**：每台明晦炉 / 分影明晦炉消耗 **`息壤气 6 /min`**；同一产线同时需要 `明` 与 `晦`（如 `重息壤`）时，自动配对合并为 `分影明晦炉`（双面共用，省一半气）；**必须严格区分「设备气驱息壤气」与「配方原料息壤气」**：用于驱动炉子的息壤气不得在框图中与炉子节点连线，而是在机器节点中直接标出 `气驱: 息壤气` 并汇总到最终总消耗；仅当配方自身需要息壤气作为原料（如 `气态灼铜`）时，才在框图中作为原料节点连线（均按地图气体收集泵采集计，不展开工业合成公式）。
4. **`powerConsume: 0` 解析**：编译建筑功耗时不能用 `or 20`，必须显式判断 `is not None`，否则 `0 kW` 设施会被误算为 `20 kW`。
5. **物品图标防错配**：`data/recipes.json` 含部分早期别名（如 `源石矿` 对应正式名 `源矿`、`初级源石电池` 对应 `低容谷地电池`）。匹配图标时不可用 `EndfieldDataStore.find_item` 的模糊子串结果直接作 `icon_id`（否则 `源石矿` 会匹配成 `便携源石矿机`），仅精确命中时才信任，否则交给 `WarfarinWikiClient.fetch_item_icon()`（内部过滤了蓝图/装备/设备并带 `_ITEM_NAME_ALIASES`）。

### 4.5 游戏数据同步与缓存兼容（`EndfieldDataStore.needs_sync`）
- 每次我们在 `compile_tables()` 新增或修复字段（例如卡池表 `gacha_pools`、真实淤积点地名、`recipes.machines`、`gas_env`、`formation_magic_*` 修复），都必须在 `EndfieldDataStore.needs_sync()` 中增加对应的新旧结构检测，这样 NAS 上的旧 `cache/gamedata_index.json` 无需人工删除，下次启动或 05:30 自动同步就会自动重编升级。

### 4.6 寻访分析与森空岛凭证（`gacha.py` + `skland.py`）
- **凭证链路**：扫码或绑定获得 `hg_token` 后，经 `oauth2/v2/grant(appCode="be36d44aa36bfb5b")` 换取抽卡授权再拿 `u8_token_by_uid`，同时覆盖角色池与独立接口的武器池。
- **保底统计**：`is_free`（赠送十连等）不计入小保底垫抽与平均出金计算；期次名称与 UP 干员/武器优先从 `GachaCharPoolTable` / `GachaWeaponPoolTable` 与官网接口补齐；再次 `/抽卡同步` 会自动回填历史空白的 `pool_id` / `pool_name`。

### 4.7 Git 与安全注意事项
- 仓库内永远不保留任何个人凭证、`hg_token`、`cred`、`AppSecret` 或测试截图。
- **已知 Git SSH 端口问题**：若当前网络屏蔽了 SSH 22 端口，可临时使用 443 端口推送而不必修改全局 `~/.ssh/config`：
  - PowerShell：`$env:GIT_SSH_COMMAND = "ssh -o HostName=ssh.github.com -o Port=443 -o HostKeyAlias=github.com"; git push origin main`
  - Bash：`GIT_SSH_COMMAND="ssh -o HostName=ssh.github.com -o Port=443 -o HostKeyAlias=github.com" git push origin main`

---

## 5. 发布流程与后续可演进方向

### 5.1 标准改码提交流程
1. 在独立分支或 `main` 上修改代码并更新对应 `tests/test_*.py`。
2. 运行 `ruff check src tests` 与 `pytest -v` 确认零警告/零失败（当前基线为 **55 个测试全部通过**）。
3. 推送 `main` 后，等待 GitHub Actions `docker-publish.yml` 构建完成（通常数分钟），在 NAS 执行 `docker compose pull && docker compose up -d`。

### 5.2 后续可继续迭代的方向（供下一阶段参考）
- **未满 100% 阵列分流回流细节**：目前低阶阵列仅在流程图底部文字提示「未满 100% 转化需分流回流」，未来可进一步标出回流传送带速率。
- **产线框图跨列/同列连线避让精细化**：极复杂多叉工业链下，同列相邻节点与气驱管道仍有进一步减少交叉与分道优化的空间。
- **产线目标默认指定双路径/自定义开关**：例如允许用户指定只看「纯矿物路线」或「植物碳路线」对比。
