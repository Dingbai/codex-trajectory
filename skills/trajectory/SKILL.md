---
name: trajectory
description: Fold any Codex session transcript into a DSH-style trajectory view — a turn-aware event ledger with a timing overview, tool-call folding, token usage, search, and a click-to-inspect inspector. Works in the browser (serve/html), in the terminal (term), in the codex in-app browser tab, or driven by this skill. Use when the user asks to see a session's trajectory, event ledger, tool-call timeline, token usage breakdown, or "轨迹/账本" view of a Codex session.
---

# Trajectory — Codex 会话轨迹视图

把任意 Codex 会话记录折叠成 DSH `ui-trajectory` 风格的轨迹视图：按轮次
（turn）组织的账本、顶部时间轴 Overview、工具调用折叠、token 用量、搜索与
局部检查器。这是 DSH ui-trajectory 数据折叠模型在 Codex 会话上的移植。

## 自动模式（推荐：像 DSH tab 一样随时切换查看）

本 skill 的自动读取由 **`serve --watch` 驱动**（每秒轮询 `~/.codex/sessions`，
变化时经 SSE 推送给打开的浏览器 tab，自动重载），无需 hooks，装上即用。

仓库同时附带 `hooks.json`（`PostToolUse` + `Stop`）作为**可选增强**：若将来
以 codex 插件路线注册，hooks 会在会话活动后立即触发
`scripts/refresh_trajectory.sh`（免去 1 秒轮询延迟）。在 skill 路线下该文件
不生效，属预期。

`refresh_trajectory.sh` 折叠最新会话并产出两份产物：

- `~/.codex/trajectory/latest.html` — 随时可打开的轨迹账本
- `~/.codex/visualizations/<日期>/trajectory/index.html` — 对话内嵌可视化产物

### 用法 A：浏览器固定 tab（最接近 DSH 体验）

```bash
trajectory serve --watch --open
```

浏览器固定 `http://127.0.0.1:8899/` 为一个 tab：会话列表自动刷新，点进
某个会话的轨迹视图后，会话一更新页面自动重载（SSE `/events` + 轮询
`/api/rev`）。想看时切过去即可，无需手动执行。

### 用法 B：对话内嵌可视化产物

手动跑一次刷新脚本后，最新轨迹写入
`~/.codex/visualizations/<日期>/trajectory/index.html`。用户说"看轨迹"时，
把该文件作为可视化产物展示在对话中（或打开 `~/.codex/trajectory/latest.html`）。

### 用法 C：codex 内置浏览器（in-app browser，DSH 最接近的 tab 体验）

当用户明确要求在 **codex 内置浏览器** 里看轨迹（例如"在 codex 自带的浏览器
tab 打开轨迹"、"用 in-app browser 看"、点名 `@Browser` 插件）时，走这条路径。
内置浏览器由 codex 会话内的 agent 通过 `agent.browsers.*` API 驱动，脚本无法
直接打开它。

**前置检查**：确认当前会话有 `Browser`（`browser@openai-bundled`）插件可用。
不可用则退回用法 A（`trajectory serve --open` 开系统浏览器）。

**第 1 步：确保 serve 在后台运行**

```bash
pgrep -f "trajectory.py serve" >/dev/null 2>&1 || \
  nohup trajectory serve --watch >/tmp/trajectory-serve.log 2>&1 &
```

**第 2 步：读 Browser 插件的技能**（控制内置浏览器前必读，按其规则执行）：
技能名 `control-in-app-browser`，入口 `scripts/browser-client.mjs`，只能用
Node REPL 的 `js` 工具（通常 id 为 `mcp__node_repl__js`）调用，不可用外部
浏览器自动化工具代替。

**第 3 步：获取内置浏览器并导航到轨迹服务**

在 Node REPL `js` 工具里执行（初始化一次，复用绑定）：

```js
if (globalThis.iab == null) {
  globalThis.iab = await agent.browsers.get("iab");
  nodeRepl.write(await iab.documentation());
}
const tab = await iab.tabs.new();
await tab.goto("http://127.0.0.1:8899/");
```

打开后即为 DSH 式的常驻 tab：`serve --watch` 每秒轮询会话变化，经 SSE
自动重载页面，想看时切过去即可。若文档 `documentation()` 返回的 tab/goto
签名与本示例不一致，以实际文档为准。

**兜底**：`agent.browsers.get("iab")` 失败或 Browser 插件不可用 → 如实说明
"内置浏览器不可用"，改用 `trajectory serve --open`（系统默认浏览器）。

### 手动刷新

```bash
bash <plugin>/scripts/refresh_trajectory.sh
```

## 三种使用形式（按用户所处环境选择）

| 场景            | 命令                                        | 产出 |
| --------------- | ------------------------------------------- | ---- |
| **网页查看**    | `trajectory serve`（全部会话列表，可浏览）  | 浏览器轨迹账本 |
| **网页单文件**  | `trajectory html --latest --open`           | 自包含 HTML |
| **终端查看**    | `trajectory term [--latest]`                | ANSI 彩色账本 |
| **skill 驱动**  | 按本 SKILL 的折叠/渲染语义执行               | 任意上述形式 |
| **仅折叠**      | `trajectory fold <rollout.jsonl>`           | view-model JSON |

统一入口：`trajectory` 命令（经 `npx codex-trajectory` 或 `install.sh` 使用，
等价于 `python3 <plugin>/scripts/trajectory.py`），子命令
`fold` / `html` / `term` / `serve` / `install`。所有子命令既能吃原始 rollout
JSONL（自动折叠）也能吃已折叠的模型 JSON——三种形式共享同一条数据路径。

```bash
# 网页：本地服务，列出全部会话，点击即看轨迹
trajectory serve --port 8000
# 网页：单文件（--latest = 最近一次会话；--open 自动开浏览器）
trajectory html --latest --open
# 终端：彩色账本（--no-color 用于管道/日志；--lines N 限制行数）
trajectory term --latest
# 终端：指定历史会话（raw rollout 或已折叠 JSON 均可）
trajectory term ~/.codex/sessions/2026/08/11/rollout-*.jsonl
```

## 工作流（三段式，照此执行）

1. **定位会话** — 找到目标 `rollout-*.jsonl`
2. **折叠** — `fold_trajectory.py` 产出 view-model JSON
3. **渲染** — 按用户环境选 `html`（网页）或 `term`（终端）

`--latest` 已把 1→2→3 压缩为一步；用户指定历史会话时走分步。

## 第 1 步：定位会话

- 用户指定时间/关键词 → 用 `find ~/.codex/sessions -name "rollout-*.jsonl"` 定位。
- 默认（未指定）→ 取 `find ~/.codex/sessions -name "rollout-*.jsonl"` 中
  mtime 最新、且含有效 `session_meta` 的那一个；如最近一个过小（< 5 行）
  则跳过，取前一个。

## 第 2 步：折叠（scripts/fold_trajectory.py）

```bash
python3 <plugin>/scripts/fold_trajectory.py <rollout.jsonl> -o trajectory.json
```

**必读的折叠语义**（决定输出质量，与 DSH Definition 一一对应）：

| 事件（outer/payload type）         | 折叠结果                       |
| --------------------------------- | ------------------------------ |
| `event_msg/task_started`           | 开启一个新 turn（轮次）        |
| `event_msg/task_complete`          | 关闭 turn，记录 end/elapsed    |
| `turn_context`                     | 挂到当前 turn 的 context（cwd/sandbox/approval） |
| `event_msg/user_message` / `response_item/message(user)` | user 记录（过滤系统注入） |
| `event_msg/agent_message` / `response_item/message(assistant)` | assistant 记录（相邻同文本去重） |
| `event_msg/agent_reasoning` / `response_item/reasoning` | 推理文本（挂到 turn 的 last_reasoning） |
| `response_item/function_call` / `custom_tool_call` | tool 记录（含 name/arguments） |
| `response_item/function_call_output` / `custom_tool_call_output` | 结果回填到对应 tool，elapsed 由 mcp_tool_call_end 或 call→output 时间差得出 |
| `event_msg/mcp_tool_call_end`      | 补充 server/tool/duration      |
| `event_msg/patch_apply_end`        | patch 记录                     |
| `event_msg/token_count`            | 每次请求的 token 快照 → turn.usage |

系统注入文本（`<environment_context>`、“The following is the Codex agent
history”、`<permissions instructions>` 等）必须过滤，不能当作真实用户输入。

## 第 3 步：渲染

### 网页（scripts/trajectory.py html 或 serve）

```bash
python3 <plugin>/scripts/trajectory.py html trajectory.json -o trajectory.html
open trajectory.html
```

渲染器生成单个自包含 HTML（数据内嵌、无网络依赖），UI 复刻 DSH
`ui-trajectory`（Chrome-Network 风格）：

- **工具栏（32px）**：Duration 切换（等宽操作序列 ↔ 记录真实耗时）、
  Turns 折叠、Calls 折叠（助手工具调用）、实时搜索
- **时间轴（50px，三泳道）**：左侧 Input / Model / Tools 泳道标签；记录按
  类型落入对应泳道（user→Input、assistant/compacted→Model、tool/subtool→
  Tools）；四种投影——sequence（等宽）、duration（记录耗时，压缩空闲）、
  time（等宽）、actual（真实墙钟）；turn 边界竖线
- **区间拖选**：左键拖动画出选区（高亮 + 边界手柄），账本内凡与选区重叠
  的记录 `.in-range` 高亮、其余 `.out-range` 变暗；单击空格聚焦最近记录、
  单击记录直接选中；双击 / 右键 / Escape 清除
- **滚轮缩放时间域**（以指针为锚点指数缩放）；**右键拖动平移**已缩放的视口
- **hover 竖线 + 500ms tooltip**：显示类型、精确时刻（时分秒.毫秒）、耗时
- **账本（turn-aware）**：sticky "Turn N" 头 + Input/Output/Think/Time 列
  标签；880px 居中正文；38px cell 行 = 序号 #N · 彩色 kind tag（SYSTEM/
  USER/CONTEXT/COMPACTED/ASSISTANT/TOOL/SUBTOOL）· 文本 · 指标 · 耗时；
  subtool 缩进；点击 cell 打开局部检查器（参数 JSON、工具输出、消息全文）
- **虚拟滚动**：仅挂载可见行窗口 + overscan；滚动条滑块悬停/聚焦时才显现

`serve` 模式提供会话列表首页，点击任意会话即渲染为上述轨迹视图
（`GET /` 列表；`GET /view?p=<rollout路径>` 视图；路径经 `~/.codex/sessions`
根校验，防穿越）。`--watch` 开启自动刷新：

- `GET /events` — SSE 长连接，revision 变化时推送，首页据此自动重载列表
- `GET /api/refresh` — hooks 脚本调用的强制刷新端点（返回 `{revision, changed}`）
- `GET /api/rev` — 视图页轮询的 revision 查询；视图页注入 rev watcher，
  数据变化自动 `location.reload()`
- `--root <dir>` 可指向其他会话目录（默认 `~/.codex/sessions`）

### 终端（scripts/trajectory.py term）

```bash
python3 <plugin>/scripts/trajectory.py term trajectory.json --no-color
```

输出 ANSI 彩色账本：会话头（轮数/记录数/token 汇总）、每轮一栏
（Turn id · 耗时 · 行数 · 用量）、每行 `索引 事件 相对时刻 内容预览`。
工具行显示 `名称 参数摘要`；`--no-color` 用于管道/日志；`--lines N` 截断。
纯标准库，无第三方依赖。

## 质量检查（交付前必做）

1. `fold` 后检查：`turn_count` > 0；`record_count` 合理（与 transcript 行数
   同量级，去除注入后通常为行数的 20%-60%）。
2. tool 记录应带 `elapsed_ms`（来源 mcp 时长或时间差）；缺失可接受但需
   说明。
3. `html` 后验证：文件以 `<!DOCTYPE html>` 开头、含 `const SESSION = {`、
   含 `class="row row-` 的 DOM 行数 > 0。
4. 用 headless Chrome 做一次冒烟（可选）：
   `chrome --headless --disable-gpu --dump-dom file://…/trajectory.html`
   确认无 JS 崩溃（`ov-turn` band 数量 = turn 数）。
5. `term` 后目视检查首尾：头部汇总、turn 栏、首行索引对齐。
6. `serve` 后 curl 冒烟：`GET /` 返回列表、`GET /view?p=<合法路径>` 返回
   200 且含轨迹行；非法路径返回 400。
7. 自动模式冒烟（推荐）：
   - `refresh_trajectory.sh` 连跑两次——第一次产出 `latest.html`，第二次
     静默（节流）；改文件后再跑应重新产出。
   - `serve --watch` 下 `curl /api/refresh` 使 `/api/rev` 的 revision 递增；
     `curl -N /events` 能收到 `event: revision` 推送。

## 常见问题

- **会话为空 / 无 task_started**：transcript 只有 `session_meta` +
  `event_msg/task_started` 而无后续事件 → 如实告知用户该会话无内容。
- **大量 developer 消息**：`response_item/message(developer)` 是系统注入，
  不渲染为记录（可折叠到 turn 头部说明）。
- **用户要“最近一次”**：优先 mtime 最新且非空的 rollout；如果用户正在
  一个活跃会话里，优先其当前会话文件。
- **term 输出乱码**：检查终端是否支持 ANSI；不支持则加 `--no-color`。
