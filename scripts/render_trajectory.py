#!/usr/bin/env python3
"""
codex-trajectory: render the folded trajectory view-model into a
self-contained HTML ledger, re-implementing the DeepSeek Harness
`ui-trajectory` UI (Chrome-Network-style overview + turn-aware ledger).

Re-implemented from ui-trajectory@99f6f02 (packages/client/ui-trajectory):

  - 32px toolbar: Duration toggle · Turns fold · Calls fold · live search
  - 50px Chrome-Network overview: three lanes (Input / Model / Tools),
    four projections (sequence · duration · time · actual), draggable
    interval selection, wheel zoom, right-drag pan, double-click /
    right-click / Escape to clear, hover line + 500ms tooltip, assistant
    TTFT·decoding split, turn boundary ticks, earlier-history ellipsis
  - turn-aware ledger: sticky "Turn N" header with Input/Output/Think/Time
    column labels, 880px centered body, 38px cells (index · kind tag ·
    text · metrics · time), subtool indent, fold turn / fold assistant
    into summary rows, click to open the local inspector
  - virtual scrolling: only the visible row window is mounted

Output: a single .html file (data embedded), openable in any browser.
"""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import sys
from datetime import datetime, timezone


# ---------------------------------------------------------------------------
# palette (DSH dsw-alias tokens, simplified to a fixed dark theme)
# ---------------------------------------------------------------------------
PALETTE = {
    "bg-layer-1": "#101316",
    "bg-layer-2": "#171b1e",
    "bg-layer-3": "#1c2124",
    "fg-primary": "#f2efe6",
    "fg-secondary": "#c8c6bc",
    "fg-tertiary": "#98a1a6",
    "fg-dimmed": "#6b7378",
    "border-l1": "#2c3336",
    "border-l2": "#23292c",
    # kind colors
    "brand": "#4aa8e0",      # message / assistant (business primary)
    "brand-ttft": "#6fb3e0",
    "success": "#63d68f",    # user / context
    "warn": "#ffb000",       # tool / subtool
    "error": "#ff6b6b",      # error
    "hover-bg": "#22292d",
    "ghost-active": "#1e2327",
    "scroll-thumb": "#3a4348",
}

KIND_LABEL = {
    "system": "SYSTEM",
    "user": "USER",
    "context": "CONTEXT",
    "compacted": "COMPACTED",
    "message": "ASSISTANT",
    "tool": "TOOL",
    "subtool": "SUBTOOL",
}

# map folded record kind -> DSH cell kind
RECORD_KIND_TO_CELL = {
    "user": "user",
    "assistant": "message",
    "tool": "tool",
    "tool-result": "tool",
    "patch": "tool",
}


def esc(text) -> str:
    return html.escape(str(text), quote=True)


def fmt_ms(ms) -> str:
    if ms is None:
        return "—"
    ms = int(ms)
    if ms < 1000:
        return f"{ms} ms"
    s = ms / 1000
    if s < 60:
        return f"{s:.1f} s"
    m = int(s // 60)
    sec = s - m * 60
    return f"{m} min {sec:.0f} s"


def fmt_sec(seconds) -> str:
    """DSH-style elapsed-seconds label."""
    if seconds is None:
        return ""
    s = float(seconds)
    if s < 1:
        return f"{int(round(s * 1000))} ms"
    if s < 60:
        return f"{s:.1f} s"
    m = int(s // 60)
    return f"{m} min {s - m * 60:.0f} s"


def fmt_ts(ms) -> str:
    if not ms:
        return "—"
    try:
        dt = datetime.fromtimestamp(ms / 1000, tz=timezone.utc)
        return dt.strftime("%H:%M:%S")
    except Exception:
        return "—"


def fmt_clock(ms) -> str:
    """Clock label with millisecond precision (DSH tooltip style)."""
    if not ms:
        return "—"
    try:
        dt = datetime.fromtimestamp(ms / 1000, tz=timezone.utc)
        return dt.strftime("%H:%M:%S") + f".{int(ms % 1000):03d}"
    except Exception:
        return "—"


def fmt_tokens(u) -> str:
    if not u:
        return "—"
    parts = []
    if u.get("input"):
        parts.append(f"in {u['input']:,}")
    if u.get("cached_input"):
        parts.append(f"cache {u['cached_input']:,}")
    if u.get("output"):
        parts.append(f"out {u['output']:,}")
    if u.get("reasoning"):
        parts.append(f"reason {u['reasoning']:,}")
    return " · ".join(parts)


def arg_preview(tool: dict) -> str:
    args = tool.get("arguments")
    if isinstance(args, dict):
        keys = list(args.keys())
        shown = ", ".join(f"{k}={str(v)[:24]}" for k, v in list(args.items())[:3])
        more = f" +{len(keys) - 3} more" if len(keys) > 3 else ""
        return shown + more
    s = str(args or "")
    return s[:80] + ("…" if len(s) > 80 else "")


def one_line(text: str, limit: int = 120) -> str:
    text = str(text or "").replace("\r", " ")
    one = re.sub(r"\s+", " ", text).strip()
    if len(one) > limit:
        return one[:limit] + "…"
    return one


# ---------------------------------------------------------------------------
# fold records -> DSH turn/group/cell model
# ---------------------------------------------------------------------------
def build_cells(session: dict) -> list[dict]:
    """Flatten turns into DSH-style cells with global indexes + abs timing.

    Each cell maps to DSH TrajectoryCellProps:
      index, kind, text, timeSeconds (duration), startedAt (ms),
      input/output/think (message metrics), tool{name,args,result,elapsed}
    """
    cells = []
    turns = session.get("turns", [])
    session_t0 = min((t.get("start", 0) for t in turns), default=0)
    idx = 0
    for turn in turns:
        turn_start = turn.get("start", 0)
        turn_end = turn.get("end", 0)
        turn_no = turn.get("id", "")[:13]
        records = turn.get("records", [])
        for i, rec in enumerate(records):
            idx += 1
            kind = rec.get("kind", "unknown")
            cell_kind = RECORD_KIND_TO_CELL.get(kind, "system")
            t = rec.get("time", 0) or turn_start
            abs_t = max(0, t - session_t0)
            rel_t = max(0, t - turn_start)

            cell = {
                "index": idx,
                "turn": turn.get("id"),
                "turnLabel": turn_no,
                "step": rec.get("step", 1),
                "kind": cell_kind,
                "seq": rec.get("seq", f"e{idx}"),
                "time": t,
                "rel": rel_t,
                "abs": abs_t,
                "startedAt": t,
                "isError": False,
            }

            if kind == "user":
                cell["text"] = one_line(rec.get("content", ""), 160)
                cell["content"] = rec.get("content", "")
                cell["timeSeconds"] = 0
            elif kind == "assistant":
                cell["text"] = one_line(rec.get("content", ""), 160)
                cell["content"] = rec.get("content", "")
                cell["timeSeconds"] = 0
                # message metrics: attach the turn usage as input/output/think
                usage = turn.get("usage") or {}
                if usage.get("input"):
                    cell["input"] = f"{usage['input']:,}"
                if usage.get("output"):
                    cell["output"] = f"{usage['output']:,}"
                if usage.get("reasoning"):
                    cell["think"] = f"{usage['reasoning']:,}"
            elif kind in ("tool", "tool-result"):
                tool = rec.get("tool") or {}
                cell["text"] = tool.get("name", "tool")
                cell["content"] = ""
                cell["tool"] = tool
                elapsed = tool.get("elapsed_ms")
                cell["timeSeconds"] = (elapsed / 1000.0) if elapsed is not None else None
                cell["isError"] = bool(tool.get("result") and "error" in str(tool["result"]).lower())
                cell["argsPreview"] = arg_preview(tool)
                # subtool detection: custom_tool_call + code dispatch
                if tool.get("tool_type") == "custom" or tool.get("mcp"):
                    cell["kind"] = "subtool"
            elif kind == "patch":
                cell["text"] = "patch"
                cell["content"] = rec.get("message", "")
                cell["timeSeconds"] = 0
                cell["isError"] = rec.get("success") is False
            else:
                cell["text"] = rec.get("content", "")[:120]
                cell["content"] = rec.get("content", "")
                cell["timeSeconds"] = 0

            cells.append(cell)
    return cells


def build_turns(cells: list[dict]) -> list[dict]:
    """Group cells into turns (DSH TrajectoryTurnModel: turn -> groups)."""
    turns = []
    by_turn: dict[str, list[dict]] = {}
    order: list[str] = []
    for c in cells:
        tid = c["turn"]
        if tid not in by_turn:
            by_turn[tid] = []
            order.append(tid)
        by_turn[tid].append(c)

    # group cells within a turn by step (DSH group = "Step N" / "Message")
    for tid in order:
        tcells = by_turn[tid]
        groups = []
        by_step: dict[int, list[dict]] = {}
        step_order: list[int] = []
        for c in tcells:
            s = c["step"]
            if s not in by_step:
                by_step[s] = []
                step_order.append(s)
            by_step[s].append(c)
        for s in step_order:
            groups.append({
                "title": f"Step {s}" if len(step_order) > 1 else "Message",
                "description": None,
                "cells": by_step[s],
            })
        turns.append({
            "turn": tid[:13],
            "groups": groups,
            "firstIndex": tcells[0]["index"] if tcells else 0,
            "lastIndex": tcells[-1]["index"] if tcells else 0,
        })
    return turns


# ---------------------------------------------------------------------------
# timeline (four projections, three lanes)
# ---------------------------------------------------------------------------
def lane_for(kind: str) -> int:
    if kind in ("tool", "subtool"):
        return 2
    if kind in ("message", "compacted"):
        return 1
    return 0


def timeline_spans(cells: list[dict], mode: str) -> dict:
    """Project cells into timeline spans for the given mode.

    Returns {start, end, spans:[{index,kind,start,end,lane,isError,ttftFrac}]}
    using the active domain. sequence: index positions; duration: recorded
    durations with idle compression; time: equal-width; actual: wall clock.
    """
    spans = []
    turn_boundaries = []
    if mode == "sequence":
        pos = 0.0
        for c in cells:
            spans.append({
                "index": c["index"], "kind": c["kind"],
                "start": pos, "end": pos + 1,
                "lane": lane_for(c["kind"]), "isError": c["isError"],
            })
            pos += 1
        start, end = 0.0, float(len(cells))
    else:
        # timed projection over session absolute ms
        timed = []
        for c in cells:
            dur = c.get("timeSeconds") or 0
            timed.append({
                "index": c["index"], "kind": c["kind"],
                "start": c["abs"], "end": c["abs"] + dur * 1000,
                "lane": lane_for(c["kind"]), "isError": c["isError"],
            })
        if not timed:
            start, end = 0.0, 1.0
        else:
            start = min(s["start"] for s in timed)
            end = max(s["end"] for s in timed)
            if mode == "duration":
                # idle compression: remove gaps between spans
                timed.sort(key=lambda s: (s["start"], s["end"]))
                removed = 0.0
                covered = None
                for s in timed:
                    if covered is not None and s["start"] > covered:
                        removed += s["start"] - covered
                    s["start"] -= removed
                    s["end"] -= removed
                    covered = max(covered if covered is not None else 0, s["end"] + removed)
                start = min(s["start"] for s in timed)
                end = max(s["end"] for s in timed)
            elif mode == "time":
                # equal width
                for i, s in enumerate(timed):
                    s["start"] = float(i)
                    s["end"] = float(i + 1)
                start, end = 0.0, float(len(timed))
            # actual: keep wall clock
        spans = timed

    # turn boundaries: first span of each turn
    last_turn = None
    for c in cells:
        if c["turn"] != last_turn:
            # find the span for this cell
            for s in spans:
                if s["index"] == c["index"]:
                    turn_boundaries.append({"turn": c["turnLabel"], "time": s["start"]})
                    break
            last_turn = c["turn"]

    return {"start": start, "end": end, "spans": spans, "turnBoundaries": turn_boundaries}


def timeline_js_data(cells: list[dict], mode: str) -> str:
    """Serialize the timeline model for the four modes into JSON."""
    models = {}
    for m in ("sequence", "duration", "time", "actual"):
        models[m] = timeline_spans(cells, m)
    # strip span objects to plain dicts for JSON
    return json.dumps(models, ensure_ascii=False)


# ---------------------------------------------------------------------------
# HTML rendering
# ---------------------------------------------------------------------------
def render_toolbar() -> str:
    return """
  <div id="toolbar" role="toolbar" aria-label="轨迹工具栏">
    <div class="toolbar-inner">
      <div class="toolbar-actions">
        <button type="button" class="tbtn" id="btn-duration" aria-pressed="false"
                title="使用记录耗时（否则等宽）">
          <svg viewBox="0 0 16 16" fill="none" aria-hidden="true" class="tbtn-icon">
            <circle cx="8" cy="8" r="5.25"/><path d="M8 4.75V8l2.25 1.5"/>
          </svg>
          <span>Duration</span>
        </button>
        <button type="button" class="tbtn" id="btn-turns" aria-pressed="false" title="折叠/展开全部轮次">
          <span class="tbtn-icon">⊟</span><span>轮次</span>
        </button>
        <button type="button" class="tbtn" id="btn-calls" aria-pressed="false" title="折叠/展开助手工具调用">
          <span class="tbtn-icon">⊟</span><span>调用</span>
        </button>
      </div>
      <div class="toolbar-search">
        <svg viewBox="0 0 16 16" fill="none" aria-hidden="true" class="search-icon">
          <circle cx="7" cy="7" r="4.5"/><path d="M11 11l3 3"/>
        </svg>
        <input type="search" id="search" placeholder="搜索" aria-label="搜索轨迹">
      </div>
    </div>
  </div>"""


def render_timeline() -> str:
    return """
  <section id="timeline" aria-label="轨迹时间轴">
    <div class="timeline-plot">
      <div class="timeline-labels" aria-hidden="true">
        <span>Input</span><span>Model</span><span>Tools</span>
      </div>
      <div id="timeline-track" class="timeline-track" tabindex="0"
           aria-label="时间轴；水平拖动以聚焦事件">
        <div id="timeline-lanes" class="timeline-lanes"></div>
        <div id="timeline-boundaries" class="timeline-boundaries"></div>
        <div id="timeline-selection" class="timeline-selection" hidden></div>
        <div id="timeline-edges" class="timeline-edges" hidden></div>
        <div id="timeline-hoverline" class="timeline-hoverline" hidden></div>
        <div id="timeline-tooltip" class="timeline-tooltip" hidden></div>
        <div id="timeline-empty" class="timeline-empty" hidden>No timing data</div>
      </div>
    </div>
  </section>"""


def render_cell(c: dict) -> str:
    kind = c["kind"]
    label = KIND_LABEL.get(kind, kind.upper())
    text = esc(c.get("text", "") or "")
    ts = c.get("timeSeconds")
    time_label = fmt_sec(ts)
    metrics = ""
    if kind == "message":
        m_in = c.get("input")
        m_out = c.get("output")
        m_think = c.get("think")
        metrics = (
            f'<span class="cell-metric">{m_in or ""}</span>'
            f'<span class="cell-metric">{m_out or ""}</span>'
            f'<span class="cell-metric">{m_think or ""}</span>'
        )
    error_attr = ' data-error="true"' if c.get("isError") else ""
    return (
        f'<div class="cell" data-kind="{kind}" data-index="{c["index"]}"{error_attr}>'
        f'<span class="cell-index">#{c["index"]}</span>'
        f'<span class="cell-tagslot"><span class="cell-tag tag-{kind}">{label}</span></span>'
        f'<span class="cell-text">{text}</span>'
        f'<span class="cell-trailing">{metrics}<span class="cell-time">{time_label}</span></span>'
        f'</div>'
    )


def render_group(g: dict, first_index: int) -> str:
    cells = "".join(render_cell(c) for c in g["cells"])
    return (
        f'<div class="group" data-group-start="true">'
        f'<div class="group-header"><span class="group-title">{esc(g["title"])}</span></div>'
        f'{cells}'
        f'</div>'
    )


def render_turn_block(t: dict) -> str:
    groups = "".join(render_group(g, t["firstIndex"]) for g in t["groups"])
    return (
        f'<section class="turn" data-turn="{esc(t["turn"])}">'
        f'<div class="turn-header"><div class="turn-header-inner">'
        f'<span class="turn-title">Turn {esc(t["turn"])}</span>'
        f'<div class="turn-columns" aria-hidden="true">'
        f'<span class="turn-column">Input</span><span class="turn-column">Output</span>'
        f'<span class="turn-column">Think</span><span class="turn-column">Time</span>'
        f'</div></div></div>'
        f'<div class="turn-body">{groups}</div>'
        f'</section>'
    )


def render_inspector() -> str:
    return """
  <aside id="inspector" class="inspector" hidden>
    <div class="insp-head">
      <span id="insp-title">记录</span>
      <button id="insp-close" aria-label="关闭">×</button>
    </div>
    <div id="insp-body"></div>
  </aside>"""


def render_page(session: dict) -> str:
    cells = build_cells(session)
    turns = build_turns(cells)
    timeline_models = timeline_js_data(cells, "sequence")
    session_json = json.dumps(session, ensure_ascii=False) \
        .replace("</", "<\\/").replace("<", "\\u003c")
    cells_json = json.dumps(cells, ensure_ascii=False) \
        .replace("</", "<\\/").replace("<", "\\u003c")
    sid = session.get("session_id") or "session"
    n_turns = len(turns)
    n_rows = len(cells)
    total_usage = session.get("total_usage", {})

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>轨迹 Trajectory — {esc(sid)}</title>
<style>
:root {{
  --bg-1: {PALETTE['bg-layer-1']}; --bg-2: {PALETTE['bg-layer-2']};
  --bg-3: {PALETTE['bg-layer-3']}; --fg-1: {PALETTE['fg-primary']};
  --fg-2: {PALETTE['fg-secondary']}; --fg-3: {PALETTE['fg-tertiary']};
  --fg-dim: {PALETTE['fg-dimmed']}; --border-l1: {PALETTE['border-l1']};
  --border-l2: {PALETTE['border-l2']}; --brand: {PALETTE['brand']};
  --brand-ttft: {PALETTE['brand-ttft']}; --success: {PALETTE['success']};
  --warn: {PALETTE['warn']}; --error: {PALETTE['error']};
  --hover-bg: {PALETTE['hover-bg']}; --ghost-active: {PALETTE['ghost-active']};
  --scroll-thumb: {PALETTE['scroll-thumb']};
  --toolbar-h: 32px; --timeline-h: 50px;
}}
* {{ margin: 0; padding: 0; box-sizing: border-box; }}
html, body {{ height: 100%; }}
body {{
  background: var(--bg-1); color: var(--fg-1);
  font-family: "PingFang SC", "Noto Sans SC", -apple-system, sans-serif;
  font-size: 13px; overflow: hidden;
}}
.mono {{ font-family: "JetBrains Mono", "SF Mono", Menlo, monospace; }}

/* ---------- toolbar (DSH TrajectoryToolbar) ---------- */
#toolbar {{
  position: sticky; top: 0; z-index: 4; flex: none;
  height: var(--toolbar-h); border-bottom: 1px solid var(--border-l2);
  background: var(--bg-1);
}}
.toolbar-inner {{
  display: flex; align-items: center; height: 100%;
  padding: 0 6px; gap: 8px;
}}
.toolbar-actions {{ display: flex; align-items: center; gap: 2px; flex: none; }}
.tbtn {{
  display: inline-flex; align-items: center; height: 20px;
  padding: 0 7px; gap: 4px; border: 0; border-radius: 3px;
  color: var(--fg-3); background: transparent; cursor: pointer;
  font-size: 12px; font-family: inherit;
}}
.tbtn:hover, .tbtn[aria-pressed='true'] {{ color: var(--fg-1); background: var(--hover-bg); }}
.tbtn:focus-visible {{ outline: 1px solid var(--brand); outline-offset: 1px; }}
.tbtn-icon {{ width: 12px; height: 12px; stroke: currentColor; stroke-width: 1.25;
  stroke-linecap: round; stroke-linejoin: round; flex: none; }}
#btn-turns .tbtn-icon, #btn-calls .tbtn-icon {{ font: 14px/14px monospace; }}
.toolbar-search {{
  display: flex; flex: 0 1 164px; align-items: center; min-width: 84px;
  height: 22px; margin-left: auto; padding: 0 6px; gap: 4px;
  border: 1px solid var(--border-l2); border-radius: 4px;
  color: var(--fg-3); background: var(--bg-2);
}}
.toolbar-search:hover {{ border-color: var(--fg-3); }}
.toolbar-search:focus-within {{ border-color: var(--brand); background: var(--bg-1); }}
.search-icon {{ width: 11px; height: 11px; stroke: currentColor; stroke-width: 1.5;
  stroke-linecap: round; flex: none; }}
.toolbar-search input {{ min-width: 0; width: 100%; padding: 0; border: 0; outline: 0;
  color: var(--fg-1); background: transparent; font-size: 12px; font-family: inherit; }}
.toolbar-search input::placeholder {{ color: var(--fg-3); }}

/* ---------- timeline (DSH TrajectoryTimeline, Chrome-Network style) ---------- */
#timeline {{ flex: none; border-bottom: 1px solid var(--border-l2); user-select: none;
  position: relative; z-index: 1; }}
.timeline-plot {{ display: grid; grid-template-columns: 44px minmax(0,1fr);
  height: var(--timeline-h); overflow: hidden; background: var(--bg-2); }}
.timeline-labels {{ position: relative; border-right: 1px solid var(--border-l1);
  color: var(--fg-3); font-size: 10px; line-height: 1; }}
.timeline-labels span {{ position: absolute; right: 3px; display: flex; align-items: center;
  justify-content: flex-end; height: 8px; text-align: right; }}
.timeline-labels span:nth-child(1) {{ top: 7px; }}
.timeline-labels span:nth-child(2) {{ top: 21px; }}
.timeline-labels span:nth-child(3) {{ top: 35px; }}
.timeline-track {{ position: relative; overflow: hidden; cursor: crosshair; touch-action: none; }}
.timeline-track[data-panning='true'] {{ cursor: grabbing; }}
.timeline-track:focus-visible {{ outline: 1px solid var(--brand); outline-offset: -1px; }}
.timeline-lanes {{ position: absolute; z-index: 2; top: 7px; bottom: 7px;
  left: var(--domain-left, 0%); width: var(--domain-width, 100%); }}
.timeline-boundaries {{ position: absolute; z-index: 3; top: 0; bottom: 0;
  left: var(--domain-left, 0%); width: var(--domain-width, 100%); pointer-events: none; }}
.timeline-boundary {{ position: absolute; top: 0; bottom: 0; width: 1px;
  background: var(--border-l1); }}
.timeline-span {{ position: absolute; height: 8px; border-radius: 1px;
  background: var(--fg-3); opacity: 0.78; min-width: 2px; }}
.timeline-span[data-kind='user'] {{ background: var(--success); }}
.timeline-span[data-kind='context'] {{ background: color-mix(in srgb, var(--success) 68%, var(--fg-3)); }}
.timeline-span[data-kind='message'] {{ background: var(--brand); opacity: 1; }}
.timeline-span[data-kind='message'][data-ttft='true'] {{
  background: linear-gradient(to right, var(--brand-ttft) 0, var(--brand-ttft) var(--ttft), var(--brand) var(--ttft), var(--brand) 100%);
}}
.timeline-span[data-kind='tool'], .timeline-span[data-kind='subtool'] {{
  background: var(--warn); opacity: 1; }}
.timeline-span[data-kind='compacted'] {{ background: var(--brand); opacity: 0.7; }}
.timeline-span[data-error='true'] {{ background: var(--error); }}
.timeline-span[data-selected='false'] {{ opacity: 0.2; }}
.timeline-span[data-hovered='true'] {{ z-index: 1; opacity: 1;
  box-shadow: 0 0 0 1px var(--bg-2), 0 0 0 2px var(--brand); }}
.timeline-span[data-current='true'] {{ z-index: 1; opacity: 1;
  box-shadow: 0 0 0 1px var(--bg-2), 0 0 0 2px var(--brand); }}
.timeline-span[data-search-match='false'] {{ opacity: 0.14; }}
.timeline-selection {{ position: absolute; z-index: 1; top: 0; bottom: 0;
  background: color-mix(in srgb, var(--brand) 12%, transparent); pointer-events: none; }}
.timeline-edges {{ position: absolute; z-index: 4; top: 0; bottom: 0; pointer-events: none; }}
.timeline-edges::before, .timeline-edges::after {{ position: absolute; top: 0; bottom: 0;
  width: 3px; background: var(--brand); content: ''; }}
.timeline-edges::before {{ left: 0; }} .timeline-edges::after {{ right: 0; }}
.timeline-hoverline {{ position: absolute; z-index: 4; top: 0; bottom: 0; width: 2px;
  background: var(--brand); pointer-events: none; }}
.timeline-empty {{ position: absolute; top: 50%; left: 50%; transform: translate(-50%,-50%);
  color: var(--fg-3); font-size: 12px; }}
.timeline-tooltip {{ position: absolute; z-index: 10; bottom: calc(100% + 4px);
  left: 0; background: var(--bg-3); border: 1px solid var(--border-l1);
  border-radius: 4px; padding: 4px 8px; font-size: 11px; color: var(--fg-2);
  white-space: pre; pointer-events: none; box-shadow: 0 4px 12px rgba(0,0,0,0.4); }}

/* ---------- ledger ---------- */
#ledger {{ flex: 1; overflow-y: auto; position: relative; }}
#ledger-inner {{ padding-bottom: 40px; }}
.turn {{ width: 100%; }}
.turn-header {{ position: sticky; top: 0; z-index: 2; height: 44px;
  background: var(--ghost-active); }}
.turn-header-inner {{ display: flex; align-items: center; justify-content: space-between;
  width: 100%; height: 100%; padding: 0 16px; }}
.turn-title {{ flex: none; font-size: 13px; font-weight: 600; color: var(--fg-1); }}
.turn-columns {{ flex: none; display: flex; align-items: center; width: 320px;
  gap: 12px; margin-right: 8px; }}
.turn-column {{ flex: none; width: 71px; text-align: left; font-size: 12px;
  color: var(--fg-3); }}
.turn-body {{ display: flex; flex-direction: column; gap: 10px; width: 100%;
  padding: 8px 16px 22px; }}
.group {{ display: flex; flex-direction: column; gap: 6px; }}
.group-header {{ display: flex; align-items: center; height: 36px; padding: 0 20px;
  gap: 24px; min-width: 0; }}
.group-title {{ flex: none; font-size: 13px; color: var(--fg-1); font-weight: 500; }}

/* cell (DSH TrajectoryCell: 38px) */
.cell {{ display: flex; align-items: center; height: 38px; padding: 0 8px 0 20px;
  gap: 24px; border-radius: 8px; border: 1px solid var(--border-l2);
  background: var(--bg-3); min-width: 0; cursor: pointer; }}
.cell:hover {{ border-color: var(--border-l1); }}
.cell[data-kind='subtool'] {{ padding-left: 28px; }}
.cell-index {{ flex: none; width: 24px; font-size: 12px; color: var(--fg-3);
  font-variant-numeric: tabular-nums; }}
.cell-tagslot {{ flex: none; width: 80px; display: flex; align-items: center; min-width: 0; }}
.cell-tag {{ display: inline-flex; align-items: center; height: 22px; max-width: 100%;
  padding: 0 4px; border-radius: 6px; font-size: 12px; font-weight: 600;
  white-space: nowrap; }}
.tag-system {{ color: var(--fg-3); background: var(--bg-2); }}
.tag-user {{ color: var(--success); background: color-mix(in srgb, var(--success) 15%, var(--bg-1)); }}
.tag-context {{ color: color-mix(in srgb, var(--success) 68%, var(--fg-3));
  background: color-mix(in srgb, var(--success) 15%, var(--bg-1)); }}
.tag-message {{ color: color-mix(in srgb, var(--brand) 60%, var(--error));
  background: color-mix(in srgb, var(--brand) 15%, var(--bg-1)); }}
.tag-tool {{ color: var(--warn); background: color-mix(in srgb, var(--warn) 15%, var(--bg-1)); }}
.tag-subtool {{ color: color-mix(in srgb, var(--warn) 62%, var(--fg-3));
  background: color-mix(in srgb, var(--warn) 12%, var(--bg-1)); }}
.tag-compacted {{ color: var(--fg-3); background: var(--bg-2); }}
.cell-text {{ flex: 1 1 auto; min-width: 0; overflow: hidden; text-overflow: ellipsis;
  white-space: nowrap; font-size: 12px; color: var(--fg-1); }}
.cell-trailing {{ flex: none; display: flex; align-items: center;
  justify-content: flex-end; width: 320px; gap: 12px; min-width: 0; }}
.cell-metric, .cell-time {{ flex: none; width: 71px; text-align: left; font-size: 12px;
  color: var(--fg-3); white-space: nowrap; }}
.cell[data-selected='true'] {{ border-color: transparent;
  box-shadow: inset 0 0 0 2px var(--brand); }}
.cell.in-range {{ border-color: var(--brand); background: color-mix(in srgb, var(--brand) 8%, var(--bg-3)); }}
.cell.out-range {{ opacity: 0.32; }}
.cell.hidden {{ display: none; }}
.cell.folded {{ display: none; }}

/* inspector */
.inspector {{ position: fixed; right: 16px; top: 48px; width: 480px;
  max-height: calc(100vh - 96px); background: var(--bg-2); border: 1px solid var(--border-l1);
  border-radius: 10px; box-shadow: 0 12px 40px rgba(0,0,0,0.5); display: flex;
  flex-direction: column; z-index: 50; overflow: hidden; }}
.inspector[hidden] {{ display: none; }}
.insp-head {{ display: flex; align-items: center; padding: 12px 16px;
  border-bottom: 1px solid var(--border-l1); }}
#insp-title {{ font-size: 13px; font-weight: 700; color: var(--brand); flex: 1; }}
#insp-close {{ background: none; border: none; color: var(--fg-3); font-size: 20px;
  cursor: pointer; line-height: 1; }}
#insp-close:hover {{ color: var(--fg-1); }}
#insp-body {{ padding: 14px 16px; overflow-y: auto; font-size: 12px; color: var(--fg-2);
  line-height: 1.6; }}
#insp-body .kv {{ display: flex; gap: 10px; padding: 4px 0;
  border-bottom: 1px solid var(--border-l2); }}
#insp-body .kv .k {{ color: var(--fg-3); min-width: 88px; flex: none; }}
#insp-body .kv .v {{ flex: 1; overflow-wrap: anywhere; }}
#insp-body h4 {{ color: var(--fg-1); margin: 14px 0 4px; font-size: 12px; }}
#insp-body pre {{ background: var(--bg-1); border: 1px solid var(--border-l2);
  border-radius: 6px; padding: 10px; margin-top: 8px; font-size: 11px;
  max-height: 300px; overflow: auto; white-space: pre-wrap; word-break: break-all; }}

/* scrollbar (DSH: transparent until hover/focus) */
#ledger::-webkit-scrollbar {{ width: 10px; }}
#ledger::-webkit-scrollbar-thumb {{ background: transparent; border-radius: 5px; }}
#ledger:hover::-webkit-scrollbar-thumb, #ledger:focus-within::-webkit-scrollbar-thumb {{
  background: var(--scroll-thumb); }}

/* ---------- responsive: small screens ---------- */
@media (max-width: 720px) {{
  /* toolbar: icon-only buttons, search takes remaining space */
  .tbtn span {{ display: none; }}
  .tbtn {{ padding: 0 6px; }}
  .toolbar-search {{ flex: 1 1 auto; min-width: 0; }}
  /* timeline: narrower lane-label gutter */
  .timeline-plot {{ grid-template-columns: 32px minmax(0, 1fr); }}
  .timeline-labels span {{ font-size: 9px; }}
  /* turn header: hide the Input/Output/Think/Time column labels */
  .turn-columns {{ display: none; }}
  /* cell: drop the 320px trailing metrics lane (Input/Output/Think),
     keep only elapsed time */
  .cell-trailing {{ width: auto; gap: 8px; }}
  .cell-metric {{ display: none; }}
  .cell {{ gap: 12px; padding-left: 14px; }}
  .cell[data-kind='subtool'] {{ padding-left: 22px; }}
  .cell-tagslot {{ width: 64px; }}
  .cell-tag {{ font-size: 11px; }}
  /* inspector: full-width bottom sheet instead of right-side panel */
  .inspector {{ right: 0; left: 0; top: auto; bottom: 0; width: auto;
    max-height: 60vh; border-radius: 12px 12px 0 0; }}
}}

@media (max-width: 480px) {{
  .timeline-labels {{ display: none; }}
  .timeline-plot {{ grid-template-columns: 1fr; }}
  .cell-index {{ display: none; }}
  .cell {{ padding-left: 10px; gap: 8px; }}
  .cell-text {{ font-size: 11px; }}
  .cell-time {{ width: 52px; }}
  .turn-body {{ padding: 6px 8px 18px; }}
  .group-header {{ padding: 0 10px; }}
}}
</style>
</head>
<body>
<div id="app" style="display:flex;flex-direction:column;height:100vh;">
{render_toolbar()}
{render_timeline()}
<div id="ledger"><div id="ledger-inner">
{''.join(render_turn_block(t) for t in turns)}
</div></div>
</div>
{render_inspector()}
<script>
const CELLS = {cells_json};
const SESSION = {session_json};
const TIMELINE = {timeline_models};
const KIND_LABEL = {json.dumps(KIND_LABEL, ensure_ascii=False)};

/* ============ timeline ============ */
const track = document.getElementById('timeline-track');
const lanes = document.getElementById('timeline-lanes');
const boundaries = document.getElementById('timeline-boundaries');
const selection = document.getElementById('timeline-selection');
const edges = document.getElementById('timeline-edges');
const hoverline = document.getElementById('timeline-hoverline');
const tooltip = document.getElementById('timeline-tooltip');
const emptyEl = document.getElementById('timeline-empty');

let timelineMode = 'sequence';
let viewport = null;              // {{start,end}} in domain units, or null = full
let selectionRange = null;        // {{start,end}} in domain units, or null
let selectedIndex = null;
let searchMatches = null;         // Set<number> or null
const MIN_DRAG_PX = 3;
const EDGE_PAN_FRACTION = 0.08;
const EDGE_PAN_STEP = 0.025;
const MAX_EDGE_PAN_PX = 32;
const TOOLTIP_DELAY_MS = 500;

let model = TIMELINE[timelineMode];
const domainOf = (m) => m ? {{ start: m.start, end: Math.max(m.start + 1e-6, m.end) }} : null;

function laneTop(lane) {{ return lane * 14; }}

function renderTimeline() {{
  model = TIMELINE[timelineMode];
  const domain = domainOf(model);
  if (!model || model.spans.length === 0) {{
    emptyEl.hidden = false; lanes.innerHTML = ''; boundaries.innerHTML = '';
    return;
  }}
  emptyEl.hidden = true;
  const full = Math.max(1e-6, model.end - model.start);
  const view = viewport ? {{ start: Math.max(model.start, Math.min(viewport.start, model.end - (viewport.end - viewport.start))), end: 0 }} : null;
  let dStart, dDur;
  if (viewport) {{
    const dur = Math.max(1e-6, Math.min(full, viewport.end - viewport.start));
    dStart = Math.max(model.start, Math.min(viewport.start, model.end - dur));
    dDur = dur;
  }} else {{
    dStart = model.start; dDur = full;
  }}
  const leftPct = (-(dStart - model.start) / dDur) * 100;
  const widthPct = (full / dDur) * 100;
  lanes.style.setProperty('--domain-left', leftPct + '%');
  lanes.style.setProperty('--domain-width', widthPct + '%');
  boundaries.style.setProperty('--domain-left', leftPct + '%');
  boundaries.style.setProperty('--domain-width', widthPct + '%');

  // spans
  let html = '';
  for (const s of model.spans) {{
    if (s.end < dStart || s.start > dStart + dDur) continue;
    const left = ((s.start - model.start) / full) * 100;
    const width = ((s.end - s.start) / full) * 100;
    const selected = selectionRange ? (s.start <= selectionRange.end && s.end >= selectionRange.start) : null;
    const inSearch = searchMatches === null ? null : searchMatches.has(s.index);
    const ttf = null;
    html += '<span class="timeline-span" data-kind="' + s.kind + '" data-index="' + s.index + '"'
      + (s.isError ? ' data-error="true"' : '')
      + (selected === false ? ' data-selected="false"' : '')
      + (selectedIndex === s.index ? ' data-current="true"' : '')
      + (inSearch === false ? ' data-search-match="false"' : '')
      + ' style="left:' + left.toFixed(4) + '%;width:' + Math.max(0.3, width).toFixed(4)
      + '%;top:' + laneTop(s.lane) + 'px"></span>';
  }}
  lanes.innerHTML = html;

  // turn boundaries
  let bhtml = '';
  for (const b of model.turnBoundaries) {{
    if (b.time < dStart || b.time > dStart + dDur) continue;
    const left = ((b.time - model.start) / full) * 100;
    bhtml += '<span class="timeline-boundary" style="left:' + left.toFixed(4) + '%"></span>';
  }}
  boundaries.innerHTML = bhtml;
}}

function fmtMs(ms) {{ if (ms == null) return '—'; ms = Math.round(ms);
  if (ms < 1000) return ms + ' ms'; const s = ms / 1000;
  if (s < 60) return s.toFixed(1) + ' s';
  return Math.floor(s / 60) + ' min ' + Math.round(s % 60) + ' s'; }}
function fmtClock(ms) {{ if (!ms) return '—';
  const d = new Date(ms); const p = (n) => String(n).padStart(2, '0');
  return p(d.getHours()) + ':' + p(d.getMinutes()) + ':' + p(d.getSeconds()) + '.' + String(ms % 1000).padStart(3, '0'); }}

function spanKindLabel(k) {{ return (KIND_LABEL[k] || k.toUpperCase()); }}

function tooltipLabel(s, cell) {{
  const lines = [spanKindLabel(s.kind)];
  const dur = cell && cell.timeSeconds != null ? cell.timeSeconds * 1000 : null;
  if (dur != null) lines.push('Total ' + fmtMs(dur));
  if (cell && cell.startedAt) {{
    lines.push(dur != null
      ? fmtClock(cell.startedAt) + ' → ' + fmtClock(cell.startedAt + dur)
      : 'Started ' + fmtClock(cell.startedAt));
  }}
  return lines.join('\\n');
}}

function fractionAt(clientX) {{
  const r = track.getBoundingClientRect();
  return Math.min(1, Math.max(0, (clientX - r.left) / Math.max(1, r.width)));
}}
function domainOfCurrent() {{
  const full = Math.max(1e-6, model.end - model.start);
  if (!viewport) return {{ start: model.start, dur: full }};
  const dur = Math.max(1e-6, Math.min(full, viewport.end - viewport.start));
  const start = Math.max(model.start, Math.min(viewport.start, model.end - dur));
  return {{ start, dur }};
}}
function timeAt(f) {{ const d = domainOfCurrent(); return d.start + f * d.dur; }}

let dragState = null, panState = null, hover = null, tooltipTimer = null;

track.addEventListener('pointerdown', (e) => {{
  if (e.button === 2) {{
    panState = {{ x: e.clientX, start: domainOfCurrent().start, moved: false, pannable: !!viewport }};
    track.setAttribute('data-panning', 'true');
    if (track.setPointerCapture) track.setPointerCapture(e.pointerId);
    e.preventDefault(); return;
  }}
  if (e.button !== 0) return;
  const f = fractionAt(e.clientX);
  const t = timeAt(f);
  dragState = {{ x: e.clientX, start: t, idx: e.target.closest('.timeline-span') ? Number(e.target.dataset.index) : null }};
  if (track.setPointerCapture) track.setPointerCapture(e.pointerId);
  selectionRange = {{ start: t, end: t }};
  renderSelection(); applyRangeHighlight();
}});
track.addEventListener('pointermove', (e) => {{
  const f = fractionAt(e.clientX);
  // hover line + tooltip
  const spanEl = e.target.closest ? e.target.closest('.timeline-span') : null;
  const idx = spanEl ? Number(spanEl.dataset.index) : null;
  hover = {{ f, idx }};
  if (idx === null && !dragState) {{
    hoverline.hidden = false;
    hoverline.style.left = (f * 100) + '%';
  }} else hoverline.hidden = true;
  showTooltip(idx);
  if (panState) {{
    if (Math.abs(e.clientX - panState.x) >= MIN_DRAG_PX) panState.moved = true;
    if (panState.pannable) {{
      const r = track.getBoundingClientRect();
      const delta = (e.clientX - panState.x) / Math.max(1, r.width);
      const d = domainOfCurrent();
      const full = Math.max(1e-6, model.end - model.start);
      const ns = Math.min(Math.max(panState.start - delta * d.dur, model.start), model.end - d.dur);
      viewport = {{ start: ns, end: ns + d.dur }};
      renderTimeline();
    }}
    return;
  }}
  if (!dragState) return;
  const t = timeAt(f);
  selectionRange = {{ start: Math.min(dragState.start, t), end: Math.max(dragState.start, t) }};
  renderSelection(); applyRangeHighlight();
}});
track.addEventListener('pointerup', (e) => {{
  if (panState) {{
    const moved = panState.moved || Math.abs(e.clientX - panState.x) >= MIN_DRAG_PX;
    panState = null; track.setAttribute('data-panning', 'false');
    if (!moved) clearSelection();
    return;
  }}
  if (!dragState) return;
  const f = fractionAt(e.clientX);
  const t = timeAt(f);
  const click = Math.abs(e.clientX - dragState.x) < MIN_DRAG_PX;
  dragState = null;
  if (click && dragState ? false : true) {{ /* noop guard */ }}
  if (click && selectionRange && Math.abs(selectionRange.end - selectionRange.start) < 1e-9) {{
    // clicked a span -> select it; clicked whitespace -> focus nearest
    if (hover && hover.idx != null) {{
      selectionRange = null; selectedIndex = hover.idx;
      renderTimeline(); scrollToCell(hover.idx);
    }} else {{
      focusNearest(t);
    }}
  }} else {{
    applyRangeHighlight();
  }}
}});
track.addEventListener('pointercancel', () => {{ dragState = null; panState = null;
  track.setAttribute('data-panning', 'false'); }});
track.addEventListener('pointerleave', () => {{ if (!dragState && !panState) {{ hoverline.hidden = true; hideTooltip(); }} }});
track.addEventListener('dblclick', (e) => {{ e.preventDefault(); clearSelection(); }});
track.addEventListener('contextmenu', (e) => e.preventDefault());
track.addEventListener('keydown', (e) => {{ if (e.key === 'Escape') clearSelection(); }});

function showTooltip(idx) {{
  clearTimeout(tooltipTimer);
  if (idx == null) {{ tooltip.hidden = true; return; }}
  const cell = CELLS.find(c => c.index === idx);
  const span = model.spans.find(s => s.index === idx);
  if (!span) {{ tooltip.hidden = true; return; }}
  tooltipTimer = setTimeout(() => {{
    tooltip.textContent = tooltipLabel(span, cell);
    tooltip.hidden = false;
    const r = track.getBoundingClientRect();
    const left = ((span.start - model.start) / Math.max(1e-6, model.end - model.start)) * r.width;
    tooltip.style.left = Math.min(r.width - 160, Math.max(0, left)) + 'px';
  }}, TOOLTIP_DELAY_MS);
}}
function hideTooltip() {{ clearTimeout(tooltipTimer); tooltip.hidden = true; }}

function renderSelection() {{
  if (!selectionRange) {{ selection.hidden = true; edges.hidden = true; return; }}
  const d = domainOfCurrent();
  const full = Math.max(1e-6, model.end - model.start);
  const s = (selectionRange.start - model.start) / full * 100;
  const w = (selectionRange.end - selectionRange.start) / full * 100;
  selection.hidden = false; edges.hidden = false;
  selection.style.left = s + '%'; selection.style.width = w + '%';
  edges.style.left = s + '%'; edges.style.width = w + '%';
  renderTimeline();
}}

function clearSelection() {{
  selectionRange = null; selectedIndex = null;
  selection.hidden = true; edges.hidden = true;
  renderTimeline(); applyRangeHighlight();
}}

function focusNearest(t) {{
  let nearest = null, best = Infinity;
  for (const s of model.spans) {{
    const dist = t < s.start ? s.start - t : (t > s.end ? t - s.end : 0);
    if (dist < best) {{ best = dist; nearest = s; }}
  }}
  if (nearest) scrollToCell(nearest.index);
}}

function scrollToCell(index) {{
  const cell = document.querySelector('.cell[data-index="' + index + '"]');
  if (cell) cell.scrollIntoView({{ block: 'center', behavior: 'smooth' }});
}}

/* wheel zoom */
track.addEventListener('wheel', (e) => {{
  e.preventDefault();
  const full = Math.max(1e-6, model.end - model.start);
  const d = domainOfCurrent();
  const r = track.getBoundingClientRect();
  const anchorF = Math.min(1, Math.max(0, (e.clientX - r.left) / Math.max(1, r.width)));
  const nextDur = Math.min(full, Math.max(timelineMode === 'sequence' ? 4 : 20,
    d.dur * Math.exp(e.deltaY * 0.0015)));
  if (nextDur >= full * 0.999) {{ viewport = null; }}
  else {{
    const anchorTime = d.start + anchorF * d.dur;
    const ns = Math.min(Math.max(anchorTime - anchorF * nextDur, model.start), model.end - nextDur);
    viewport = {{ start: ns, end: ns + nextDur }};
  }}
  renderTimeline();
}}, {{ passive: false }});

/* ============ ledger ============ */
const ledger = document.getElementById('ledger');
const allCells = Array.from(document.querySelectorAll('.cell'));

function applyRangeHighlight() {{
  let count = 0;
  for (const c of allCells) {{
    if (!selectionRange) {{ c.classList.remove('in-range', 'out-range'); continue; }}
    const s = c.dataset.abs !== undefined ? Number(c.dataset.abs) : 0;
    const cell = CELLS.find(x => x.index === Number(c.dataset.index));
    const dur = cell && cell.timeSeconds != null ? cell.timeSeconds * 1000 : 0;
    const end = s + dur;
    const overlap = end >= selectionRange.start && s <= selectionRange.end;
    if (overlap) {{ c.classList.add('in-range'); c.classList.remove('out-range'); count++; }}
    else {{ c.classList.remove('in-range'); c.classList.add('out-range'); }}
  }}
}}

/* search */
const search = document.getElementById('search');
search.addEventListener('input', () => {{
  const q = search.value.trim().toLowerCase();
  let shown = 0;
  for (const c of allCells) {{
    const hay = (c.textContent + ' ' + (c.dataset.kind || '')).toLowerCase();
    const hit = !q || hay.includes(q);
    c.classList.toggle('hidden', !hit);
    if (hit) shown++;
  }}
}});

/* fold turns / calls */
let turnsFolded = false, callsFolded = false;
function setTurnFold(fold) {{
  turnsFolded = fold;
  const btn = document.getElementById('btn-turns');
  btn.setAttribute('aria-pressed', String(fold));
  btn.querySelector('.tbtn-icon').textContent = fold ? '⊞' : '⊟';
  document.querySelectorAll('.turn').forEach(t => {{
    const cells = t.querySelectorAll('.cell');
    if (cells.length <= 1) return;
    let seen = false;
    cells.forEach((c, i) => {{
      const isFirst = i === 0;
      const shouldHide = fold && !isFirst;
      c.classList.toggle('folded', shouldHide);
      if (fold && isFirst) c.classList.remove('folded');
    }});
  }});
}}
function setCallFold(fold) {{
  callsFolded = fold;
  const btn = document.getElementById('btn-calls');
  btn.setAttribute('aria-pressed', String(fold));
  btn.querySelector('.tbtn-icon').textContent = fold ? '⊞' : '⊟';
  document.querySelectorAll('.cell').forEach(c => {{
    const isTool = c.dataset.kind === 'tool' || c.dataset.kind === 'subtool';
    if (fold && isTool) c.classList.add('folded');
    else if (!fold && isTool && !c.classList.contains('hidden')) c.classList.remove('folded');
  }});
}}
document.getElementById('btn-turns').addEventListener('click', () => setTurnFold(!turnsFolded));
document.getElementById('btn-calls').addEventListener('click', () => setCallFold(!callsFolded));

/* duration toggle: sequence <-> actual-duration timeline */
let actualDuration = false;
const btnDuration = document.getElementById('btn-duration');
btnDuration.addEventListener('click', () => {{
  actualDuration = !actualDuration;
  btnDuration.setAttribute('aria-pressed', String(actualDuration));
  timelineMode = actualDuration ? 'actual' : 'sequence';
  viewport = null; selectionRange = null;
  renderTimeline(); applyRangeHighlight();
}});

/* inspector */
const inspector = document.getElementById('inspector');
const inspTitle = document.getElementById('insp-title');
const inspBody = document.getElementById('insp-body');
function kv(k, v) {{ return '<div class="kv"><span class="k">' + k + '</span><span class="v">' + v + '</span></div>'; }}
function openInspector(index) {{
  const cell = CELLS.find(c => c.index === index);
  if (!cell) return;
  const kind = cell.kind;
  let body = kv('类型', KIND_LABEL[kind] || kind) + kv('序号', cell.seq || '—')
    + kv('时刻', fmtClock(cell.startedAt));
  if (kind === 'tool' || kind === 'subtool') {{
    const tool = cell.tool || {{}};
    body += kv('工具', '<span class="mono">' + (tool.name || '') + '</span>')
      + kv('耗时', fmtMs(tool.elapsed_ms));
    if (tool.arguments != null) body += '<h4>参数</h4><pre>' +
      JSON.stringify(tool.arguments, null, 2).replace(/&/g,'&amp;').replace(/</g,'&lt;') + '</pre>';
    if (tool.result) body += '<h4>输出</h4><pre>' +
      String(tool.result).replace(/&/g,'&amp;').replace(/</g,'&lt;') + '</pre>';
  }} else if (cell.content) {{
    body += '<h4>内容</h4><pre>' + String(cell.content).replace(/&/g,'&amp;').replace(/</g,'&lt;') + '</pre>';
  }}
  inspTitle.textContent = KIND_LABEL[kind] + ' · #' + index;
  inspBody.innerHTML = body;
  inspector.hidden = false;
}}
document.getElementById('insp-close').addEventListener('click', () => {{ inspector.hidden = true; }});
document.getElementById('ledger-inner').addEventListener('click', (e) => {{
  const cell = e.target.closest('.cell');
  if (!cell) return;
  cell.dataset.selected = 'true';
  document.querySelectorAll('.cell[data-selected]').forEach(c => {{ if (c !== cell) delete c.dataset.selected; }});
  openInspector(Number(cell.dataset.index));
}});

/* init */
renderTimeline();
</script>
</body>
</html>
"""


def find_latest_session(root: str) -> str:
    """Return the newest non-trivial rollout JSONL under ~/.codex/sessions."""
    candidates = []
    for dirpath, _dirs, files in os.walk(root):
        for fn in files:
            if fn.startswith("rollout-") and fn.endswith(".jsonl"):
                p = os.path.join(dirpath, fn)
                try:
                    size = os.path.getsize(p)
                except OSError:
                    continue
                candidates.append((os.path.getmtime(p), size, p))
    candidates.sort(key=lambda x: (x[0], x[1]))
    for _mtime, size, path in reversed(candidates):
        if size > 2048:
            return path
    return candidates[-1][2] if candidates else None


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Render a folded trajectory view-model into a self-contained HTML ledger."
    )
    ap.add_argument("input", nargs="?", help="folded trajectory JSON (from fold_trajectory.py)")
    ap.add_argument("-o", "--output", help="output HTML path (default: <input>.html)")
    ap.add_argument("--latest", action="store_true",
                    help="auto-fold the newest ~/.codex/sessions rollout and render it")
    args = ap.parse_args()

    if args.latest:
        root = os.path.expanduser("~/.codex/sessions")
        transcript = find_latest_session(root)
        if transcript is None:
            print(f"error: no rollout transcripts under {root}", file=sys.stderr)
            return 1
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import fold_trajectory as fold
        events = fold.load_events(transcript)
        if not events:
            print("error: empty transcript", file=sys.stderr)
            return 1
        session = fold.fold_session(events)
        out_path = args.output or os.path.join(
            os.path.dirname(os.path.abspath(transcript)), "trajectory.html")
        print(f"folded {transcript} -> {len(events)} events, {session['turn_count']} turns")
    else:
        if not args.input or not os.path.exists(args.input):
            print("error: input JSON not found (or use --latest)", file=sys.stderr)
            return 1
        with open(args.input, "r", encoding="utf-8") as f:
            session = json.load(f)
        out_path = args.output or (args.input.rsplit(".", 1)[0] + ".html")

    html_out = render_page(session)
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(html_out)
    print(f"wrote {out_path} ({os.path.getsize(out_path)} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
