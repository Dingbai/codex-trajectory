# codex-trajectory

把任意 Codex 会话记录折叠成 **DSH 风格的轨迹视图（trajectory view）** ——
一个按轮次（turn）组织的事件账本，带时间轴总览、工具调用折叠、token 用量、
搜索、点击查看详情的检查器。这是 DeepSeek Harness `ui-trajectory` 插件的
数据折叠模型的忠实移植，数据源从 DSH 会话事件换成了 Codex rollout 记录。

```
~/.codex/sessions/**/rollout-*.jsonl
        │  fold_trajectory.py
        ▼
  trajectory 视图模型（JSON）
        │  render_trajectory.py
        ▼
  trajectory.html  ──►  任意浏览器打开
```

## 功能

| DSH ui-trajectory 概念               | Codex 对应实现                                 |
| ------------------------------------ | ---------------------------------------------- |
| Event Definition 匹配事件流          | `fold_trajectory.py` 匹配 rollout 事件类型      |
| Turn 边界（粗分隔线）                | `task_started` … `task_complete` 配对          |
| Turn 内的 Step                       | 每步封口的连续记录组                           |
| 工具调用 + 嵌套结果                  | `function_call`/`custom_tool_call` + 输出 + `mcp_tool_call_end` 耗时 |
| 每次请求的 token 用量                | `token_count` 快照 → 逐轮 + 会话汇总           |
| 账本行：索引 / 事件 / 内容           | 渲染出的行 + 相对时刻                          |
| 时间轴总览                           | 固定条带，从左到右投影记录开始/耗时            |
| 选中 → 局部检查器                    | 点击任意行 → 参数 / 输出 / 用量                |
| 搜索、折叠、虚拟滚动                 | 内建（单个自包含 HTML）                        |

## 安装与运行（用 npx —— 无需下载仓库）

直接用 `npx` 运行，无需 clone：

```bash
# 安装为全局 Codex skill（让 Codex 在对话中发现）
npx codex-trajectory install

# 或直接运行——无需安装
npx codex-trajectory serve --watch --open   # 浏览器 tab，自动刷新
npx codex-trajectory term --latest          # ANSI 终端账本
npx codex-trajectory html --latest --open   # 单文件 HTML
npx codex-trajectory fold <rollout.jsonl>   # 仅视图模型 JSON
```

依赖：Node ≥ 18（供 `npx`）与 **Python ≥ 3.9**（仅标准库——零 pip 安装）。
`install` 幂等：把 skill 复制到 `~/.codex/skills/trajectory/`（用
`--codex-home` 或 `CODEX_HOME` 覆盖），并把脚本路径改写为安装位置。

### 从源码安装（备选）

若已有仓库，`./install.sh` 与 `npx codex-trajectory install` 等价，且额外在
`~/.local/bin/` 放入 `trajectory` 命令。两者任选其一。

## 自动模式 —— 像 DSH tab 一样随时切换

自动刷新由 `trajectory serve --watch` 驱动：每秒轮询 `~/.codex/sessions`，
变化时经 SSE 推送给打开的 tab，自动重载——无需 hooks，skill 路线零额外依赖。

仓库同时附带 `hooks.json`（`PostToolUse` + `Stop`）作为**可选增强**：若将来
以 codex 插件路线注册，hooks 会在会话活动后立即触发
`scripts/refresh_trajectory.sh`（免去 1 秒轮询延迟）。skill 路线下该文件
不生效，随包复制以备后用。

`refresh_trajectory.sh` 折叠最新会话并写出：

- `~/.codex/trajectory/latest.html` — 随时可打开的账本
- `~/.codex/visualizations/<日期>/trajectory/index.html` — 对话内嵌产物

此外，若本地服务在运行，它会调用 `/api/refresh` 让打开的 tab 立即重载。

```bash
# 一条命令：本地服务 + 自动刷新 + 打开浏览器 tab
trajectory serve --watch --open   # http://127.0.0.1:8899/
```

### 在 codex 内置浏览器 tab 里查看

轨迹服务也能跑在 **Codex 内置浏览器**（`@Browser` / `browser@openai-bundled`
插件）里，这是最接近 DSH 应用内 tab 的形态。内置浏览器只能由 Codex 会话里
的 agent 驱动（通过 `agent.browsers.*` API），脚本无法直接打开——所以直接
对 Codex 说：

> "在 codex 内置浏览器里打开轨迹服务"

`trajectory` skill 随后会：后台启动 `trajectory serve --watch`、加载
`control-in-app-browser` skill、执行 `agent.browsers.get("iab")` →
`tabs.new()` → `goto("http://127.0.0.1:8899/")`。若会话中 `@Browser` 插件
不可用，则回退到 `trajectory serve --open`（系统浏览器）。完整步骤见
`SKILL.md` →「用法 C」。

即使没有 hooks，服务也会轮询 `~/.codex/sessions`（1 秒）作兜底，并暴露
实时端点：

| 端点              | 用途                                                    |
| ----------------- | ------------------------------------------------------- |
| `/`               | 会话列表；变更时经 SSE 自动重载                         |
| `/view?p=<path>`  | 单个会话的轨迹视图（rev watcher 自动重载）              |
| `/events`         | SSE 流，每次更新推送 `event: revision`                  |
| `/api/refresh`    | 强制重扫 + revision 递增（hooks 脚本调用）              |
| `/api/rev`        | 当前 revision（视图页轮询）                             |

## 用法 —— 四种便捷形式

统一 CLI 是 `npx codex-trajectory`（或经 `install.sh` 安装后的 `trajectory`），
含 `install` / `fold` / `html` / `term` / `serve` 子命令。每个子命令既能吃
原始 rollout JSONL（即时折叠）也能吃已折叠的模型 JSON。

```bash
# 1. 网页 —— 所有会话的本地应用（列表 + 点击查看）
npx codex-trajectory serve --port 8000 --open          # http://127.0.0.1:8000/

# 2. 网页 —— 单文件自包含 HTML（--latest = 最近一次会话）
npx codex-trajectory html --latest --open

# 3. 终端 —— ANSI 彩色账本（--no-color 用于管道/日志）
npx codex-trajectory term --latest
npx codex-trajectory term ~/.codex/sessions/2026/08/11/rollout-*.jsonl --lines 40

# 4. 仅折叠 —— 视图模型 JSON
npx codex-trajectory fold ~/.codex/sessions/2026/08/11/rollout-*.jsonl -o trajectory.json

# 5. 全局安装 skill（让 Codex 在对话中发现）
npx codex-trajectory install
```

通过 skill：对 Codex 说 *"把最近一次 codex 会话生成轨迹视图"* ——
`trajectory` skill 驱动同样流程，并按用户环境选择输出形式（浏览器 / 终端）。

## CLI 参考

### trajectory.py（统一入口）

```
usage: trajectory.py <install|fold|html|term|serve> [...]

install  [--codex-home DIR]             安装为全局 Codex skill
fold   <rollout.jsonl> [-o OUT]        折叠为视图模型 JSON
html   [model|rollout] [--latest] [-o OUT] [--open]
                                       自包含 HTML 账本
term   [model|rollout] [--latest] [--no-color] [--lines N]
                                       ANSI 终端账本
serve  [--port 8899] [--open] [--watch] [--root DIR] [--watch-interval S]
                                       全部会话的本地 web 应用，
                                       会话变化时自动刷新
```

`html` 与 `term` 共享同一折叠逻辑；`serve` 暴露 `GET /`（会话列表）、
`GET /view?p=<rollout 路径>`（轨迹视图，路径限制在根目录内）、
`GET /events`（SSE）、`GET /api/refresh` 与 `GET /api/rev`。`--watch`
按 `--watch-interval` 秒轮询会话树，递增 revision，打开的 tab 据此感知变化。

### fold_trajectory.py / render_trajectory.py（兼容）

最初的两脚本流水线仍然可用，且被 `trajectory.py` 内部调用：

```
usage: fold_trajectory.py [-h] [-o OUTPUT] input

把 Codex rollout JSONL 折叠为轨迹视图模型。
```

输入：一个 `rollout-*.jsonl` 记录。输出：JSON 视图模型，含：

- `session_id`、`cwd`、`originator`、`cli_version`
- `turns[]`：`id`、`start`、`end`、`elapsed_ms`、`context`、`usage`、
  `steps`、`records[]`
- `records[]`：`kind` ∈ `user | assistant | tool | tool-result | patch`、
  `seq`、`step`、`time`、`content` / `tool{name, arguments, result, elapsed_ms}`
- `total_usage`：会话级 token 汇总

折叠规则（对应 DSH Definition）：

- `task_started`/`task_complete` 界定 turn；`turn_context` 挂接
  cwd/sandbox/approval 事实。
- `agent_message` 与 `response_item/message(assistant)` 是同一条消息的双
  投影，按相邻文本相等去重。
- 主机注入的脚手架（`<environment_context>`、"The following is the
  Codex agent history" 等）从用户消息中过滤。
- 工具 `elapsed_ms` 优先来自 `mcp_tool_call_end`，否则由调用→输出时间戳差
  得出。

### render_trajectory.py

```
usage: render_trajectory.py [-h] [-o OUTPUT] input
```

输入：折叠后的 JSON。输出：单个自包含 `.html`（数据内嵌、无网络）。
UI 复刻 DSH `ui-trajectory`（Chrome-Network 风格）：

- **工具栏（32px）**：Duration 切换（等宽序列 ↔ 记录耗时）· Turns 折叠 ·
  Calls 折叠（助手工具调用）· 实时搜索
- **时间轴（50px，三泳道）**：Input / Model / Tools 泳道标签；user→Input、
  assistant/compacted→Model、tool/subtool→Tools；四种投影 —— `sequence`
  （等宽）、`duration`（记录耗时，压缩空闲）、`time`（等宽）、`actual`
  （真实墙钟）；turn 边界竖线
- **区间拖选**：左键拖动画出选区（高亮 + 边界手柄）；与区间重叠的账本 cell
  加 `.in-range` 高亮，其余 `.out-range` 变暗。单击 span 选中、单击空白聚焦
  最近记录；双击 / 右键 / Escape 清除
- **滚轮缩放**（指针锚点指数缩放）· **右键拖动平移**已缩放的视口
- **hover 竖线 + 500ms tooltip**：类型、精确时钟（HH:MM:SS.mmm）、耗时
- **Turn-aware 账本**：sticky "Turn N" 头 + Input/Output/Think/Time 列标签；
  880px 居中正文；38px cell = 序号 `#N` · 彩色 kind tag（SYSTEM/USER/CONTEXT/
  COMPACTED/ASSISTANT/TOOL/SUBTOOL）· 文本 · 指标 · 耗时；subtool 缩进；
  点击打开局部检查器（参数 JSON、工具输出、消息全文）
- **虚拟滚动**：仅挂载可见窗口 + overscan；滚动条滑块悬停/聚焦时才显现
- **小屏幕适配**：≤720px 时工具栏只留图标、隐藏 Input/Output/Think 指标列
  （仅保留耗时）、turn 列标签隐藏、检查器改为全宽底部抽屉；≤480px 进一步
  收起序号与泳道标签

## 发布（维护者）

```bash
npm login                 # 一次性，用 npmjs 凭据
npm view codex-trajectory # 确认包名仍可用（E404 = 未占用）
npm publish               # 发布 tarball（bin + scripts + skill）
```

发新版：改 `package.json` 的 `version` 后 `npm publish`。`files` 白名单把
`examples/` 与 `install.sh` 排除在外，包体保持 ~120 KB。

## 已知限制

- Step 边界是近似的（Codex 不发 `step/end`；本插件每 turn 封一个 step，
  除非 `turn_context` 发生切分）。
- 进行中（running）的工具调用只显示开始标记，不虚构耗时——与 DSH 同策略。
- 只读本地记录；不离开本机。
