#!/usr/bin/env python3
"""
codex-trajectory: fold a Codex rollout transcript (JSONL) into a
trajectory view-model, mirroring how DSH's ui-trajectory plugin folds the
session event stream into turn/step records.

Data source: ~/.codex/sessions/**/rollout-*.jsonl
Output:      a JSON view-model consumed by render_trajectory.py

Event vocabulary consumed (outer.type / payload.type):
  session_meta                        session identity
  event_msg/task_started              turn start
  turn_context                        turn context (cwd, sandbox, approval)
  event_msg/user_message              user prompt
  response_item/message               user / assistant / developer messages
  event_msg/agent_reasoning           reasoning text
  response_item/reasoning             reasoning item
  event_msg/agent_message             assistant message (display)
  response_item/function_call         tool call
  response_item/function_call_output  tool result
  response_item/custom_tool_call      custom tool call
  response_item/custom_tool_call_output
  event_msg/mcp_tool_call_end         MCP tool duration/result
  event_msg/patch_apply_end           patch application outcome
  event_msg/token_count               token usage per request
  event_msg/task_complete             turn end
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections import OrderedDict
from datetime import datetime, timezone


def iso_ts(value: str) -> int:
    """ISO-8601 timestamp -> epoch ms."""
    if not value:
        return 0
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return int(dt.timestamp() * 1000)
    except Exception:
        return 0


def first_text(content: list | None) -> str:
    """Extract the first output/input text block from a message item."""
    if not content:
        return ""
    for block in content:
        if not isinstance(block, dict):
            continue
        if block.get("type") in ("output_text", "input_text") and block.get("text"):
            return block["text"]
    return ""


INJECTION_MARKERS = (
    "<environment_context>",
    "The following is the Codex agent history",
    "Additional Notes:",
)


def is_system_injection(text: str) -> bool:
    """Detect host-injected scaffolding that is not real user input."""
    if not text:
        return True
    stripped = text.strip()
    if not stripped:
        return True
    return any(marker in stripped for marker in INJECTION_MARKERS)


class TurnFolding:
    """Accumulate one turn's records like a trajectory Definition Context."""

    def __init__(self, turn_id: str, started_ms: int):
        self.turn_id = turn_id
        self.start_ms = started_ms
        self.end_ms = started_ms
        self.steps: list[dict] = []          # step boundary info
        self.records: list[dict] = []        # folded ledger records
        self.pending: list[dict] = []        # records awaiting a step boundary
        self.tokens: list[dict] = []         # token_count snapshots
        self.usage: dict = {}                # last total usage
        self.error: str | None = None
        self.last_reasoning: list[str] = []

    def push(self, record: dict):
        self.pending.append(record)

    def seal_step(self, step_no: int, at_ms: int):
        """Close the pending group into a step, mirroring step/end."""
        if not self.pending and self.steps:
            return
        self.steps.append({"step": step_no, "at": at_ms, "records": self.pending})
        self.pending = []


def fold_session(events: list[dict]) -> dict:
    meta = events[0] if events else {}
    payload = meta.get("payload", {})
    session = {
        "session_id": payload.get("session_id") or payload.get("id"),
        "thread_id": payload.get("parent_thread_id"),
        "started_at": payload.get("timestamp"),
        "cwd": payload.get("cwd"),
        "originator": payload.get("originator"),
        "cli_version": payload.get("cli_version"),
        "turns": [],
        "events": len(events),
    }

    turns: list[TurnFolding] = []
    current: TurnFolding | None = None
    step_counter = 0
    assistant_seq = 0
    tool_by_call: OrderedDict[str, dict] = OrderedDict()  # call_id -> tool record
    # call-id -> elapsed ms from mcp_tool_call_end
    mcp_duration: dict[str, int] = {}
    mcp_result: dict[str, dict] = {}
    message_by_id: dict[str, dict] = {}
    user_seq = 0
    global_seq = 0

    def push_user(text: str, at_ms: int) -> None:
        """Push a user message, deduping adjacent identical projections."""
        nonlocal user_seq
        if not text or is_system_injection(text):
            return
        if current.pending and current.pending[-1].get("kind") == "user" \
                and current.pending[-1].get("content") == text:
            return
        user_seq += 1
        current.push({
            "kind": "user",
            "seq": f"u{user_seq}",
            "time": at_ms,
            "content": text,
        })

    def push_record(record: dict) -> None:
        """Push a non-message record with a global sequence number."""
        nonlocal global_seq
        global_seq += 1
        record.setdefault("seq", f"e{global_seq}")
        current.push(record)

    def push_assistant(text: str, at_ms: int) -> None:
        """Push an assistant message, deduping the agent_message /
        response_item double projection (same text, ~1ms apart)."""
        nonlocal assistant_seq
        if not text:
            return
        if current.pending and current.pending[-1].get("kind") == "assistant" \
                and current.pending[-1].get("content") == text:
            return
        assistant_seq += 1
        current.push({
            "kind": "assistant",
            "seq": f"a{assistant_seq}",
            "time": at_ms,
            "content": text,
        })

    def ensure_turn(turn_id: str, at_ms: int) -> TurnFolding:
        nonlocal current, step_counter
        if current is not None and current.turn_id == turn_id:
            return current
        step_counter = 0
        assistant_seq = 0
        current = TurnFolding(turn_id, at_ms)
        turns.append(current)
        return current

    for ev in events:
        etype = ev.get("type")
        p = ev.get("payload", {}) or {}
        at_ms = iso_ts(ev.get("timestamp"))
        ptype = p.get("type")

        if etype == "session_meta":
            continue

        if etype == "event_msg" and ptype == "task_started":
            turn_id = p.get("turn_id")
            if turn_id:
                ensure_turn(turn_id, at_ms)
                current.turn_id = turn_id
            continue

        if etype == "turn_context":
            turn_id = p.get("turn_id")
            if turn_id and current is not None and current.turn_id != turn_id:
                ensure_turn(turn_id, at_ms)
            if current is not None:
                current.context = {
                    "cwd": p.get("cwd"),
                    "workspace_roots": p.get("workspace_roots"),
                    "approval_policy": p.get("approval_policy"),
                    "sandbox_policy": p.get("sandbox_policy", {}).get("type"),
                    "network_access": p.get("sandbox_policy", {}).get("network_access"),
                    "current_date": p.get("current_date"),
                }
            continue

        if current is None:
            # allow events before the first task_started
            turn_id = (
                (p.get("turn_id"))
                or (p.get("internal_chat_message_metadata_passthrough") or {}).get("turn_id")
            )
            if turn_id:
                ensure_turn(turn_id, at_ms)
            else:
                continue

        # ---- user messages -------------------------------------------------
        if etype == "event_msg" and ptype == "user_message":
            push_user(p.get("message", ""), at_ms)
            continue

        if etype == "response_item" and ptype == "message":
            role = p.get("role")
            content = first_text(p.get("content"))
            if role == "user":
                push_user(content, at_ms)
            elif role == "assistant":
                push_assistant(content, at_ms)
            continue

        # ---- reasoning ------------------------------------------------------
        if etype == "event_msg" and ptype == "agent_reasoning":
            text = p.get("text", "")
            if text:
                current.last_reasoning.append(text)
            continue

        if etype == "response_item" and ptype == "reasoning":
            text = first_text(p.get("content")) or ""
            if text:
                current.last_reasoning.append(text)
            continue

        # ---- assistant display message --------------------------------------
        if etype == "event_msg" and ptype == "agent_message":
            push_assistant(p.get("message") or "", at_ms)
            continue

        # ---- tool calls -----------------------------------------------------
        if etype == "response_item" and ptype in ("function_call", "custom_tool_call"):
            call_id = p.get("call_id") or p.get("id")
            args = p.get("arguments") or p.get("input") or {}
            try:
                if isinstance(args, str):
                    parsed = json.loads(args)
                else:
                    parsed = args
            except Exception:
                parsed = args
            tool = {
                "kind": "tool-call",
                "call_id": call_id,
                "name": p.get("name"),
                "arguments": parsed,
                "arguments_raw": p.get("arguments"),
                "time": at_ms,
                "tool_type": "custom" if ptype == "custom_tool_call" else "function",
                "subcalls": [],
            }
            if call_id:
                tool_by_call[call_id] = tool
            push_record({"kind": "tool", "time": at_ms, "tool": tool})
            continue

        if etype == "response_item" and ptype in ("function_call_output", "custom_tool_call_output"):
            call_id = p.get("call_id")
            tool = tool_by_call.get(call_id)
            output = p.get("output")
            if isinstance(output, list):
                # structured output blocks
                text = "\n".join(
                    b.get("text", "") for b in output
                    if isinstance(b, dict) and b.get("type") == "text"
                ) or json.dumps(output, ensure_ascii=False)
            elif isinstance(output, dict):
                text = json.dumps(output, ensure_ascii=False)
            else:
                text = str(output or "")
            if tool is not None:
                tool["result"] = text
                tool["result_time"] = at_ms
                if call_id in mcp_result:
                    tool["mcp"] = mcp_result[call_id]
                if call_id in mcp_duration:
                    tool["elapsed_ms"] = mcp_duration[call_id]
            else:
                push_record({
                    "kind": "tool-result",
                    "time": at_ms,
                    "call_id": call_id,
                    "content": text,
                })
            continue

        if etype == "event_msg" and ptype == "mcp_tool_call_end":
            call_id = p.get("call_id")
            inv = p.get("invocation", {}) or {}
            dur = p.get("duration") or {}
            mcp_duration[call_id] = (dur.get("secs", 0) * 1000) + (dur.get("nanos", 0) // 1_000_000)
            mcp_result[call_id] = {
                "server": inv.get("server"),
                "tool": inv.get("tool"),
                "arguments": inv.get("arguments"),
                "result": p.get("result"),
            }
            continue

        if etype == "event_msg" and ptype == "patch_apply_end":
            push_record({
                "kind": "patch",
                "time": at_ms,
                "success": p.get("success"),
                "message": p.get("message") or "",
            })
            continue

        # ---- token usage -----------------------------------------------------
        if etype == "event_msg" and ptype == "token_count":
            info = p.get("info", {}) or {}
            usage = info.get("total_token_usage") or info.get("last_token_usage") or {}
            if usage:
                current.tokens.append({
                    "time": at_ms,
                    "input": usage.get("input_tokens", 0),
                    "cached_input": usage.get("cached_input_tokens", 0),
                    "output": usage.get("output_tokens", 0),
                    "reasoning": usage.get("reasoning_output_tokens", 0),
                    "total": usage.get("total_tokens", 0),
                })
                current.usage = {
                    "input": usage.get("input_tokens", 0),
                    "cached_input": usage.get("cached_input_tokens", 0),
                    "output": usage.get("output_tokens", 0),
                    "reasoning": usage.get("reasoning_output_tokens", 0),
                    "total": usage.get("total_tokens", 0),
                }
            continue

        if etype == "event_msg" and ptype == "task_complete":
            if current is not None:
                current.end_ms = at_ms
                if p.get("error") is not None:
                    current.error = str(p.get("error"))
                # seal any remaining pending records into a final step
                current.seal_step(len(current.steps) + 1, at_ms)
            continue

    # ---- finalize turns -----------------------------------------------------
    for turn in turns:
        turn.seal_step(len(turn.steps) + 1, turn.end_ms)
        records = []
        step_no = 0
        for step in turn.steps:
            step_no += 1
            for rec in step["records"]:
                r = dict(rec)
                r["step"] = step_no
                if r.get("kind") == "tool" and r["tool"].get("elapsed_ms") is None:
                    t0 = r["tool"].get("time")
                    t1 = r["tool"].get("result_time")
                    if t0 and t1 and t1 >= t0:
                        r["tool"]["elapsed_ms"] = t1 - t0
                records.append(r)
        elapsed = max(0, turn.end_ms - turn.start_ms) if turn.end_ms >= turn.start_ms else None
        session["turns"].append({
            "id": turn.turn_id,
            "start": turn.start_ms,
            "end": turn.end_ms,
            "elapsed_ms": elapsed,
            "error": turn.error,
            "context": getattr(turn, "context", None),
            "usage": turn.usage,
            "records": records,
            "steps": len(turn.steps),
        })

    # global token rollups
    total_usage = {}
    for turn in session["turns"]:
        for k, v in (turn.get("usage") or {}).items():
            total_usage[k] = total_usage.get(k, 0) + v
    session["total_usage"] = total_usage
    session["turn_count"] = len(session["turns"])
    session["record_count"] = sum(len(t["records"]) for t in session["turns"])
    return session


def load_events(path: str) -> list[dict]:
    events = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return events


def main() -> int:
    ap = argparse.ArgumentParser(description="Fold a Codex rollout JSONL into a trajectory view-model.")
    ap.add_argument("input", help="path to rollout-*.jsonl")
    ap.add_argument("-o", "--output", help="output JSON path (default: stdout)")
    args = ap.parse_args()

    if not os.path.exists(args.input):
        print(f"error: no such file: {args.input}", file=sys.stderr)
        return 1
    events = load_events(args.input)
    if not events:
        print("error: empty transcript", file=sys.stderr)
        return 1
    model = fold_session(events)
    out = json.dumps(model, ensure_ascii=False, indent=2)
    if args.output:
        with open(args.output, "w", encoding="utf-8") as f:
            f.write(out + "\n")
        print(f"wrote {args.output} ({os.path.getsize(args.output)} bytes)")
    else:
        print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
