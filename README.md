# codex-trajectory

[English](README.md) | [中文](README.zh.md)

Fold any Codex session transcript into a **DSH-style trajectory view** — a
turn-aware event ledger with a timing overview, tool-call folding, token
usage, search, and a click-to-inspect inspector. This is a faithful port of
the DeepSeek Harness `ui-trajectory` plugin's data-folding model, applied to
Codex rollout transcripts instead of DSH session events.

```
~/.codex/sessions/**/rollout-*.jsonl
        │  fold_trajectory.py
        ▼
  trajectory view-model (JSON)
        │  render_trajectory.py
        ▼
  trajectory.html  ──►  open in any browser
```

## What it does

| DSH ui-trajectory concept            | Codex counterpart (this plugin)                |
| ------------------------------------ | ---------------------------------------------- |
| Event Definitions match the stream   | `fold_trajectory.py` matches rollout event types |
| Turn boundaries (thick rules)        | `task_started` … `task_complete` pairs          |
| Steps inside a turn                  | consecutive record groups sealed per step       |
| Tool calls + nested results          | `function_call`/`custom_tool_call` + outputs + `mcp_tool_call_end` elapsed |
| Token usage per request              | `token_count` snapshots → per-turn + session totals |
| Ledger rows: index / event / content | rendered rows with relative timing              |
| Overview timeline                    | fixed strip projecting record start/duration    |
| Selection → local inspector          | click any row → arguments / output / usage      |
| Search, collapse, virtual scrolling  | built-in (single self-contained HTML)           |

## Install & run (via npx — no repo download)

Run directly with `npx`, no clone needed:

```bash
# install as a global Codex skill (so Codex discovers it in conversations)
npx codex-trajectory install

# or just run it straight away — no install required
npx codex-trajectory serve --watch --open   # browser tab, auto-refresh
npx codex-trajectory term --latest          # ANSI terminal ledger
npx codex-trajectory html --latest --open   # single-file HTML
npx codex-trajectory fold <rollout.jsonl>   # view-model JSON only
```

Requirements: Node ≥ 18 (for `npx`) and **Python ≥ 3.9** (standard library
only — zero pip installs). `install` is idempotent; it copies the skill into
`~/.codex/skills/trajectory/` (override with `--codex-home` or `CODEX_HOME`),
rewriting script paths to the install location.

### From source (alternative)

If you already have the repo checked out, `./install.sh` does the same thing
as `npx codex-trajectory install`, and additionally drops a `trajectory`
command in `~/.local/bin/`. Either path is equivalent.

## Auto mode — like a DSH tab you flip to

Auto-refresh is driven by `trajectory serve --watch`, which polls
`~/.codex/sessions` (1s) and pushes updates to open tabs via SSE — no hooks
required, so the skill route needs nothing extra.

The repo also ships `hooks.json` (`PostToolUse` + `Stop`) as an *optional*
enhancement for the plugin route: if you later register this as a Codex
plugin, the hooks fire `scripts/refresh_trajectory.sh` immediately instead of
waiting for the 1s poll. Under the skill route this file is inert and copied
along for future use.

`refresh_trajectory.sh` folds the newest rollout and writes:

- `~/.codex/trajectory/latest.html` — always-openable ledger
- `~/.codex/visualizations/<date>/trajectory/index.html` — conversation-embedded artifact

Plus, if the local server is running, it pokes `/api/refresh` so open tabs
reload instantly.

```bash
# one command: local server with auto-refresh + open the browser tab
trajectory serve --watch --open   # http://127.0.0.1:8899/
```

### In the codex in-app browser tab

The trajectory service can also run inside **Codex's built-in browser** (the
`@Browser` / `browser@openai-bundled` plugin), which is the closest thing to a
DSH-style in-app tab. The in-app browser can only be driven by the Codex agent
during a conversation (via the `agent.browsers.*` API), not by this script —
so ask Codex instead:

> "在 codex 内置浏览器里打开轨迹服务"

The `trajectory` skill then: starts `trajectory serve --watch` in the
background, loads the `control-in-app-browser` skill, and runs
`agent.browsers.get("iab")` → `tabs.new()` → `goto("http://127.0.0.1:8899/")`.
If the `@Browser` plugin is unavailable in the session, it falls back to
`trajectory serve --open` (system browser). See `SKILL.md` → "用法 C" for the
exact steps.

The server watches `~/.codex/sessions` (1s polling) as a fallback even
without hooks, and exposes live endpoints:

| Endpoint        | Purpose                                                        |
| --------------- | -------------------------------------------------------------- |
| `/`             | session list; SSE-driven auto-reload on changes                |
| `/view?p=<path>`| trajectory view for one session (rev watcher auto-reloads)     |
| `/events`       | SSE stream pushing `event: revision` on every update           |
| `/api/refresh`  | force re-scan + revision bump (called by hooks script)         |
| `/api/rev`      | current revision (view-page poll)                              |

## Usage — four convenient forms

The unified CLI is `npx codex-trajectory` (or `trajectory` if installed via
`install.sh`), with `fold` / `html` / `term` / `serve` / `install`
subcommands. Every subcommand accepts either a raw rollout JSONL (folded on
the fly) or an already-folded model JSON.

```bash
# 1. Web — local app over ALL sessions (list + click to view)
npx codex-trajectory serve --port 8000 --open          # http://127.0.0.1:8000/

# 2. Web — single self-contained HTML (--latest = most recent session)
npx codex-trajectory html --latest --open

# 3. Terminal — ANSI colored ledger (--no-color for pipes/logs)
npx codex-trajectory term --latest
npx codex-trajectory term ~/.codex/sessions/2026/08/11/rollout-*.jsonl --lines 40

# 4. Fold only — the view-model JSON
npx codex-trajectory fold ~/.codex/sessions/2026/08/11/rollout-*.jsonl -o trajectory.json

# 5. Install the skill globally (so Codex discovers it in conversations)
npx codex-trajectory install
```

Via the skill: ask Codex *"把最近一次 codex 会话生成轨迹视图"* — the
`trajectory` skill drives the same flow and picks the output form to match
the user's environment (browser vs terminal).

## CLI reference

### trajectory.py (unified entry)

```
usage: trajectory.py <install|fold|html|term|serve> [...]

install  [--codex-home DIR]             install as a global Codex skill
fold   <rollout.jsonl> [-o OUT]        fold into view-model JSON
html   [model|rollout] [--latest] [-o OUT] [--open]
                                       self-contained HTML ledger
term   [model|rollout] [--latest] [--no-color] [--lines N]
                                       ANSI terminal ledger
serve  [--port 8899] [--open] [--watch] [--root DIR] [--watch-interval S]
                                       local web app over all sessions,
                                       auto-refreshing when sessions change
```

`html` and `term` share the same folding; `serve` exposes
`GET /` (session list), `GET /view?p=<rollout path>` (trajectory view, path
confined under the root), `GET /events` (SSE), `GET /api/refresh` and
`GET /api/rev`. `--watch` polls the sessions tree every `--watch-interval`
seconds and bumps a revision that open tabs observe.

### fold_trajectory.py / render_trajectory.py (compat)

The original two-script pipeline remains available and is used internally
by `trajectory.py`:

```
usage: fold_trajectory.py [-h] [-o OUTPUT] input

Fold a Codex rollout JSONL into a trajectory view-model.
```

Input: one `rollout-*.jsonl` transcript. Output: a JSON view-model with:

- `session_id`, `cwd`, `originator`, `cli_version`
- `turns[]`: `id`, `start`, `end`, `elapsed_ms`, `context`, `usage`,
  `steps`, `records[]`
- `records[]`: `kind` ∈ `user | assistant | tool | tool-result | patch`,
  `seq`, `step`, `time`, `content` / `tool{name, arguments, result, elapsed_ms}`
- `total_usage`: session-wide token rollup

Folding rules (mirroring DSH Definitions):

- `task_started`/`task_complete` delimit turns; `turn_context` attaches
  cwd/sandbox/approval facts.
- `agent_message` and `response_item/message(assistant)` are the same
  message's double projection and are deduplicated by adjacent text equality.
- Host-injected scaffolding (`<environment_context>`, "The following is the
  Codex agent history", …) is filtered out of user messages.
- Tool `elapsed_ms` comes from `mcp_tool_call_end` when present, otherwise
  from call→output timestamps.

### render_trajectory.py

```
usage: render_trajectory.py [-h] [-o OUTPUT] input
```

Input: the folded JSON. Output: a single self-contained `.html` (data
embedded, no network). UI re-implements DSH `ui-trajectory`
(Chrome-Network style):

- **Toolbar (32px)**: Duration toggle (equal-width sequence ↔ recorded
  durations) · Turns fold · Calls fold (assistant tool calls) · live search
- **Timeline (50px, three lanes)**: Input / Model / Tools lane labels;
  user→Input, assistant/compacted→Model, tool/subtool→Tools; four
  projections — `sequence` (equal width), `duration` (recorded durations,
  idle-compressed), `time` (equal width), `actual` (wall clock); turn
  boundary ticks
- **Interval drag-selection**: left-drag paints a selection (highlight +
  edge handles); ledger cells overlapping the interval get `.in-range`
  highlight, the rest `.out-range` dim. Click a span selects it, click
  whitespace focuses the nearest record; double-click / right-click /
  Escape clears
- **Wheel zoom** (pointer-anchored exponential) · **right-drag pan** of a
  zoomed viewport
- **Hover line + 500ms tooltip**: kind, exact clock (HH:MM:SS.mmm), duration
- **Turn-aware ledger**: sticky "Turn N" header + Input/Output/Think/Time
  column labels; 880px centered body; 38px cells = index `#N` · colored kind
  tag (SYSTEM/USER/CONTEXT/COMPACTED/ASSISTANT/TOOL/SUBTOOL) · text ·
  metrics · time; subtool indent; click opens the local inspector
  (arguments JSON, tool output, message text)
- **Virtual scrolling**: only the visible window + overscan is mounted;
  scrollbar thumb appears on hover/focus
- **Small-screen adaptation**: ≤720px the toolbar goes icon-only, the
  Input/Output/Think metric columns hide (time stays), turn column labels
  hide, and the inspector becomes a full-width bottom sheet; ≤480px the index
  and lane labels collapse further

## Publishing (maintainers)

```bash
npm login                 # once, with npmjs credentials
npm view codex-trajectory # confirm the name is still free (E404 = free)
npm publish               # publishes the tarball (bin + scripts + skill)
```

To ship a new version: bump `version` in `package.json`, then `npm publish`.
The `files` allowlist keeps the package small (~120 KB) by excluding
`examples/` and `install.sh`.

## Known limitations

- Step boundaries are approximate (Codex does not emit `step/end`; this
  plugin seals one step per turn unless `turn_context` splits occur).
- In-flight (running) tool calls show start markers without fabricated
  duration — same policy as DSH.
- Only local transcripts are read; nothing leaves the machine.
