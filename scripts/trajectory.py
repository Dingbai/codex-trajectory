#!/usr/bin/env python3
"""
codex-trajectory: unified CLI. One plugin, every convenient form:

  trajectory fold   <rollout.jsonl> [-o out.json]   fold a transcript
  trajectory html   [<model.json> | --latest] [-o out.html] [--open]
                                                    self-contained HTML ledger
  trajectory term   [<model.json> | --latest] [--no-color] [--lines N]
                                                    ANSI terminal ledger
  trajectory serve  [--port 8000] [--open]          local web app: list all
                                                    sessions + view any as
                                                    trajectory HTML

Every mode can consume either a folded model JSON or a raw rollout JSONL
(which is folded on the fly), so the plugin works from a terminal, a browser,
or a skill prompt with the same data path.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import fold_trajectory as fold  # noqa: E402
import render_trajectory as render  # noqa: E402


def load_any(path: str) -> dict:
    """Load a session model from a folded JSON or a raw rollout JSONL."""
    with open(path, "r", encoding="utf-8") as f:
        text = f.read()
    try:
        raw = json.loads(text)
        if isinstance(raw, dict) and "turns" in raw:
            return raw  # already folded
    except json.JSONDecodeError:
        pass
    events = fold.load_events(path)
    if not events:
        print(f"error: empty transcript: {path}", file=sys.stderr)
        sys.exit(1)
    return fold.fold_session(events)


def resolve_input(args) -> dict:
    """Load a folded session model from either a model JSON or a raw rollout."""
    if args.latest:
        root = os.path.expanduser("~/.codex/sessions")
        transcript = render.find_latest_session(root)
        if transcript is None:
            print(f"error: no rollout transcripts under {root}", file=sys.stderr)
            sys.exit(1)
        model = load_any(transcript)
        print(f"folded {transcript} -> {model['turn_count']} turns", file=sys.stderr)
        return model

    path = args.input
    if not path or not os.path.exists(path):
        print("error: input not found (use a path or --latest)", file=sys.stderr)
        sys.exit(1)
    return load_any(path)


def cmd_fold(args) -> int:
    if not os.path.exists(args.input):
        print(f"error: no such file: {args.input}", file=sys.stderr)
        return 1
    with open(args.input, "r", encoding="utf-8") as f:
        text = f.read()
    try:
        raw = json.loads(text)
        if isinstance(raw, dict) and "turns" in raw:
            print("error: input is already a folded model; fold expects a raw rollout JSONL",
                  file=sys.stderr)
            return 1
    except json.JSONDecodeError:
        pass
    events = fold.load_events(args.input)
    if not events:
        print("error: empty transcript", file=sys.stderr)
        return 1
    model = fold.fold_session(events)
    out = args.output or (args.input.rsplit(".", 1)[0] + ".trajectory.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(model, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(f"wrote {out} ({os.path.getsize(out)} bytes)")
    return 0


def cmd_html(args) -> int:
    model = resolve_input(args)
    out = args.output or "/tmp/trajectory.html"
    with open(out, "w", encoding="utf-8") as f:
        f.write(render.render_page(model))
    print(f"wrote {out} ({os.path.getsize(out)} bytes)")
    if args.open:
        open_in_browser(out)
    return 0


def open_in_browser(path: str) -> None:
    import subprocess
    try:
        if sys.platform == "darwin":
            subprocess.Popen(["open", path])
        elif os.name == "nt":
            os.startfile(path)  # type: ignore[attr-defined]
        else:
            subprocess.Popen(["xdg-open", path])
    except Exception as exc:
        print(f"note: could not auto-open: {exc}", file=sys.stderr)


# ---------------------------------------------------------------------------
# terminal mode
# ---------------------------------------------------------------------------
class Term:
    """Minimal ANSI color helper (no third-party deps)."""

    def __init__(self, color: bool):
        self.color = color

    def paint(self, code: str, text: str) -> str:
        if not self.color:
            return text
        return f"\x1b[{code}m{text}\x1b[0m"

    def amber(self, t): return self.paint("33", t)
    def green(self, t): return self.paint("32", t)
    def blue(self, t): return self.paint("34", t)
    def gray(self, t): return self.paint("90", t)
    def red(self, t): return self.paint("91", t)
    def bold(self, t): return self.paint("1", t)


def term_preview(rec: dict, limit: int = 88) -> str:
    if rec["kind"] == "tool":
        tool = rec["tool"] or {}
        args = tool.get("arguments")
        if isinstance(args, dict):
            shown = ", ".join(
                f"{k}={str(v)[:18]}" for k, v in list(args.items())[:2]
            )
            more = f" +{len(args) - 2}" if len(args) > 2 else ""
            return f"{tool.get('name', '')} {shown}{more}".strip()
        return f"{tool.get('name', '')} {str(args or '')[:60]}"
    text = str(rec.get("content", "")).replace("\r", " ")
    one = " ".join(text.split())
    return one[:limit] + ("…" if len(one) > limit else "")


def cmd_term(args) -> int:
    model = resolve_input(args)
    t = Term(not args.no_color)
    lines = []
    out = sys.stdout
    sid = model.get("session_id", "?")[:13]
    n_turns = model.get("turn_count", 0)
    n_rows = model.get("record_count", 0)
    usage = model.get("total_usage", {})
    lines.append(t.bold(" 轨迹 Trajectory ") + t.amber(sid))
    lines.append(t.gray(f" {n_turns} turns · {n_rows} records · "
                        f"in {usage.get('input', 0):,} · out {usage.get('output', 0):,}"))

    idx = 0
    for turn in model.get("turns", []):
        turn_rows = turn.get("records", [])
        if not turn_rows:
            continue
        t0 = turn.get("start", 0)
        head = (f"┌─ Turn {str(turn.get('id', ''))[:13]} · "
                f"{render.fmt_ms(turn.get('elapsed_ms'))} · {len(turn_rows)} rows")
        u = turn.get("usage") or {}
        if u.get("input") or u.get("output"):
            head += f" · in {u.get('input', 0):,} out {u.get('output', 0):,}"
        if turn.get("error"):
            head += " " + t.red("✗ " + str(turn["error"])[:40])
        lines.append(t.amber(head + " " + "─" * max(2, 68 - len(head))))
        for rec in turn_rows:
            idx += 1
            rel = max(0, (rec.get("time", 0) or t0) - t0)
            kind = rec["kind"]
            label = {"user": "user", "assistant": "asst", "tool": "tool",
                     "tool-result": "res ", "patch": "patch"}.get(kind, kind[:5])
            color = {"user": t.green, "assistant": t.amber, "tool": t.blue,
                     "patch": t.gray}.get(kind, t.gray)
            preview = term_preview(rec)
            lines.append(
                f" {idx:>4} {color(f'{label:<5}')} {t.gray(render.fmt_ms(rel) + ' ')} "
                f"{preview}"
            )
            if args.lines and idx >= args.lines:
                lines.append(t.gray(f" … ({n_rows - idx} more rows hidden)"))
                break
        if args.lines and idx >= args.lines:
            break

    text = "\n".join(lines)
    if text and not text.endswith("\n"):
        text += "\n"
    out.write(text)
    return 0


# ---------------------------------------------------------------------------
# serve mode
# ---------------------------------------------------------------------------
def list_rollouts(root: str) -> list[dict]:
    rows = []
    for dirpath, _dirs, files in os.walk(root):
        for fn in files:
            if fn.startswith("rollout-") and fn.endswith(".jsonl"):
                p = os.path.join(dirpath, fn)
                try:
                    st = os.stat(p)
                except OSError:
                    continue
                rows.append({
                    "path": p,
                    "name": fn,
                    "mtime": st.st_mtime,
                    "size": st.st_size,
                })
    rows.sort(key=lambda r: r["mtime"], reverse=True)
    return rows


INDEX_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<title>轨迹 Trajectory — Codex 会话</title>
<style>
:root {{ --bg:#101316; --panel:#171b1e; --fg:#f2efe6; --amber:#ffb000;
         --blue:#4aa8e0; --green:#63d68f; --muted:#98a1a6; --rule:#2c3336; }}
* {{ margin:0; padding:0; box-sizing:border-box; }}
body {{ background:var(--bg); color:var(--fg); font-family:"PingFang SC","Noto Sans SC",sans-serif;
       padding:40px 48px; }}
h1 {{ font-size:28px; margin-bottom:6px; }} h1 .accent {{ color:var(--amber); }}
p.sub {{ color:var(--muted); margin-bottom:26px; font-size:14px; }}
table {{ width:100%; border-collapse:collapse; font-size:14px; }}
th {{ text-align:left; color:var(--amber); font-weight:600; padding:8px 12px;
     border-bottom:1px solid var(--rule); }}
td {{ padding:8px 12px; border-bottom:1px solid rgba(44,51,54,.5); }}
tr:hover td {{ background:rgba(255,176,0,.05); }}
a {{ color:var(--blue); text-decoration:none; }} a:hover {{ text-decoration:underline; }}
.mono {{ font-family:"JetBrains Mono","SF Mono",Menlo,monospace; font-size:12px; }}
.muted {{ color:var(--muted); }}
</style>
</head>
<body>
<h1>轨迹 <span class="accent">Trajectory</span></h1>
<p class="sub">codex-trajectory · 选择一个 Codex 会话查看其轨迹账本（点击行查看详情）</p>
<table>
<tr><th>会话</th><th>开始时间</th><th>大小</th><th></th></tr>
{rows}
</table>
</body>
</html>
"""


def fmt_mtime(ts: float) -> str:
    from datetime import datetime
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")


class ServeState:
    """Shared state for the auto-refresh web app: revision counter, rollouts
    snapshot for watch detection, SSE subscriber list."""

    def __init__(self, root: str):
        self.root = root
        self.revision = 0
        self.subscribers: list = []          # list of {queue, closed}
        self.snapshot: dict[str, tuple[float, int]] = {}  # path -> (mtime, size)

    def bump(self, reason: str = "update") -> int:
        self.revision += 1
        self._notify(reason)
        return self.revision

    def _notify(self, reason: str) -> None:
        for sub in list(self.subscribers):
            try:
                sub["queue"].put(reason)
            except Exception:  # noqa: BLE001
                pass

    def add_subscriber(self, q) -> None:
        self.subscribers.append({"queue": q})

    def drop_subscriber(self, q) -> None:
        self.subscribers = [s for s in self.subscribers if s["queue"] is not q]

    def refresh_rollouts(self) -> list[str]:
        """Re-scan the sessions tree; return paths whose (mtime,size) changed."""
        current = {}
        changed = []
        for r in list_rollouts(self.root):
            current[r["path"]] = (r["mtime"], r["size"])
            prev = self.snapshot.get(r["path"])
            if prev is None or prev != (r["mtime"], r["size"]):
                changed.append(r["path"])
        self.snapshot = current
        return changed


INDEX_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<title>轨迹 Trajectory — Codex 会话</title>
<style>
:root {{ --bg:#101316; --panel:#171b1e; --fg:#f2efe6; --amber:#ffb000;
         --blue:#4aa8e0; --green:#63d68f; --muted:#98a1a6; --rule:#2c3336; }}
* {{ margin:0; padding:0; box-sizing:border-box; }}
body {{ background:var(--bg); color:var(--fg); font-family:"PingFang SC","Noto Sans SC",sans-serif;
       padding:40px 48px; }}
h1 {{ font-size:28px; margin-bottom:6px; }} h1 .accent {{ color:var(--amber); }}
p.sub {{ color:var(--muted); margin-bottom:26px; font-size:14px; }}
#status {{ float:right; color:var(--green); font-size:13px; }}
#status.stale {{ color:var(--amber); }}
table {{ width:100%; border-collapse:collapse; font-size:14px; }}
th {{ text-align:left; color:var(--amber); font-weight:600; padding:8px 12px;
     border-bottom:1px solid var(--rule); }}
td {{ padding:8px 12px; border-bottom:1px solid rgba(44,51,54,.5); }}
tr:hover td {{ background:rgba(255,176,0,.05); }}
a {{ color:var(--blue); text-decoration:none; }} a:hover {{ text-decoration:underline; }}
.mono {{ font-family:"JetBrains Mono","SF Mono",Menlo,monospace; font-size:12px; }}
.muted {{ color:var(--muted); }}
</style>
</head>
<body>
<h1>轨迹 <span class="accent">Trajectory</span> <span id="status">● 自动刷新中</span></h1>
<p class="sub">codex-trajectory · 选择一个 Codex 会话查看其轨迹账本（会话更新后自动刷新）</p>
<table>
<tr><th>会话</th><th>开始时间</th><th>大小</th><th></th></tr>
{rows}
</table>
<script>
/* live reload: SSE from /events; on update, re-fetch the list */
const statusEl = document.getElementById('status');
function connect() {{
  const es = new EventSource('/events');
  es.onopen = () => {{ statusEl.textContent = '● 自动刷新中'; statusEl.classList.remove('stale'); }};
  es.onmessage = (e) => {{
    statusEl.textContent = '↻ 会话已更新，正在刷新…';
    statusEl.classList.add('stale');
    setTimeout(() => location.reload(), 400);
  }};
  es.onerror = () => {{ statusEl.textContent = '○ 连接中断，等待重连'; statusEl.classList.add('stale'); }};
}}
connect();
</script>
</body>
</html>
"""


def serve(args) -> int:
    import http.server
    import queue
    import socketserver
    import threading
    import urllib.parse

    root = os.path.expanduser(args.root or "~/.codex/sessions")
    port = args.port
    state = ServeState(root)
    state.refresh_rollouts()  # initial snapshot

    # ---- watch thread: poll the sessions tree, bump revision on changes ----
    def watch_loop():
        while True:
            time.sleep(args.watch_interval)
            try:
                changed = state.refresh_rollouts()
                if changed:
                    state.bump("watch:" + os.path.basename(changed[-1]))
            except Exception:  # noqa: BLE001
                pass

    if args.watch:
        threading.Thread(target=watch_loop, daemon=True).start()

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):  # quieter
            pass

        def _send(self, body: bytes, ctype: str, code: int = 200):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            q = urllib.parse.parse_qs(parsed.query)
            if parsed.path == "/" or parsed.path == "":
                rows = []
                for r in list_rollouts(root):
                    rows.append(
                        f"<tr><td class='mono'><a href='/view?p={urllib.parse.quote(r['path'])}'>"
                        f"{r['name']}</a></td>"
                        f"<td class='mono muted'>{fmt_mtime(r['mtime'])}</td>"
                        f"<td class='mono muted'>{r['size'] // 1024} KB</td>"
                        f"<td class='mono muted'>{r['path']}</td></tr>"
                    )
                self._send(INDEX_HTML.format(rows="\n".join(rows)).encode("utf-8"),
                           "text/html; charset=utf-8")
                return
            if parsed.path == "/view":
                p = q.get("p", [""])[0]
                if not p or not p.startswith(root) or "rollout-" not in os.path.basename(p) \
                        or not p.endswith(".jsonl") or not os.path.exists(p):
                    self._send(b"bad path", "text/plain", 400)
                    return
                try:
                    events = fold.load_events(p)
                    model = fold.fold_session(events)
                    body = render.render_page(model).encode("utf-8")
                    # inject live-reload: poll /api/rev and reload on change
                    if args.watch:
                        rev_script = (
                            "<script>"
                            "(function(){var last=null;"
                            "function poll(){fetch('/api/rev').then(function(r){return r.json()})"
                            ".then(function(d){if(last===null){last=d.revision;return;}"
                            "if(d.revision!==last){last=d.revision;"
                            "location.reload();}}).catch(function(){});"
                            "setTimeout(poll,1500);}poll();})();"
                            "</script>"
                        ).encode("utf-8")
                        body = body[:-15] + rev_script + body[-15:]  # before </body>
                    self._send(body, "text/html; charset=utf-8")
                except Exception as exc:  # noqa: BLE001
                    self._send(f"render error: {exc}".encode("utf-8"), "text/plain", 500)
                return
            if parsed.path == "/api/refresh":
                # force re-scan + revision bump (called by hooks script)
                changed = state.refresh_rollouts()
                rev = state.bump("refresh" if changed else "ping")
                self._send(f'{{"revision":{rev},"changed":{len(changed)}}}'.encode(),
                           "application/json")
                return
            if parsed.path == "/api/rev":
                self._send(f'{{"revision":{state.revision}}}'.encode(), "application/json")
                return
            if parsed.path == "/events":
                # Server-Sent Events: notify clients on revision bumps
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "keep-alive")
                self.end_headers()
                q_ev = queue.Queue()
                state.add_subscriber(q_ev)
                try:
                    self.wfile.write(f"event: revision\ndata: {state.revision}\n\n".encode())
                    self.wfile.flush()
                    while True:
                        try:
                            reason = q_ev.get(timeout=15)
                            self.wfile.write(f"event: revision\ndata: {state.revision} "
                                             f"({reason})\n\n".encode())
                            self.wfile.flush()
                        except queue.Empty:
                            self.wfile.write(b": keepalive\n\n")
                            self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError):
                    pass
                finally:
                    state.drop_subscriber(q_ev)
                return
            self._send(b"not found", "text/plain", 404)

    class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
        daemon_threads = True
        allow_reuse_address = True

    try:
        httpd = Server(("127.0.0.1", port), Handler)
    except OSError as exc:
        print(f"error: cannot bind 127.0.0.1:{port}: {exc}", file=sys.stderr)
        return 1
    url = f"http://127.0.0.1:{port}/"
    watch_note = " · watch 自动刷新已开启" if args.watch else ""
    print(f"trajectory serve → {url}{watch_note}  (Ctrl+C to stop)")
    if args.open:
        open_in_browser(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


def cmd_install(args) -> int:
    """Install this tool as a global Codex skill (idempotent).

    Copies scripts/ + skills/ + hooks.json + READMEs into
    $CODEX_HOME/skills/trajectory (default ~/.codex/skills/trajectory),
    rewriting <plugin>/scripts/ placeholders in SKILL.md to absolute paths.
    Mirrors install.sh, so either install path is equivalent.
    """
    import shutil
    import stat

    codex_home = os.path.expanduser(args.codex_home or "~/.codex")
    dest = os.path.join(codex_home, "skills", "trajectory")
    pkg_root = os.path.dirname(HERE)  # scripts/ .. -> package root

    # python version check
    if sys.version_info < (3, 9):
        print(f"error: Python >= 3.9 required (got {sys.version.split()[0]})", file=sys.stderr)
        return 1

    os.makedirs(os.path.join(dest, "scripts"), exist_ok=True)
    for fn in ("fold_trajectory.py", "render_trajectory.py", "trajectory.py",
               "refresh_trajectory.sh"):
        src = os.path.join(pkg_root, "scripts", fn)
        if not os.path.exists(src):
            print(f"error: package is missing scripts/{fn} (not running from an npx-installed copy?)",
                  file=sys.stderr)
            return 1
        shutil.copy(src, os.path.join(dest, "scripts", fn))

    # SKILL.md: copy from skills/trajectory/SKILL.md, rewrite placeholders
    skill_src = os.path.join(pkg_root, "skills", "trajectory", "SKILL.md")
    if os.path.exists(skill_src):
        with open(skill_src, encoding="utf-8") as f:
            content = f.read()
        content = content.replace("<plugin>/scripts/", dest + "/scripts/")
        with open(os.path.join(dest, "SKILL.md"), "w", encoding="utf-8") as f:
            f.write(content)

    for fn in ("README.md", "README.zh.md", "hooks.json"):
        src = os.path.join(pkg_root, fn)
        if os.path.exists(src):
            shutil.copy(src, os.path.join(dest, fn))

    # executable bits
    for fn in ("trajectory.py", "fold_trajectory.py", "render_trajectory.py",
               "refresh_trajectory.sh"):
        p = os.path.join(dest, "scripts", fn)
        st = os.stat(p)
        os.chmod(p, st.st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    print(f"✓ installed to {dest}")
    print("Use `npx codex-trajectory serve --watch --open` or ask Codex:")
    print('  "把最近一次 codex 会话生成轨迹视图"')
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(
        prog="trajectory",
        description="codex-trajectory: fold Codex transcripts into a DSH-style trajectory view "
                    "(html / terminal / web / fold / install).",
    )
    sub = ap.add_subparsers(dest="command", required=True)

    p_install = sub.add_parser("install", help="install as a global Codex skill (idempotent)")
    p_install.add_argument("--codex-home", help="override install root (default ~/.codex)")
    p_install.set_defaults(func=cmd_install)

    p_fold = sub.add_parser("fold", help="fold a rollout JSONL into a trajectory model JSON")
    p_fold.add_argument("input")
    p_fold.add_argument("-o", "--output")
    p_fold.set_defaults(func=cmd_fold)

    p_html = sub.add_parser("html", help="render a self-contained HTML trajectory ledger")
    p_html.add_argument("input", nargs="?")
    p_html.add_argument("-o", "--output", default="/tmp/trajectory.html")
    p_html.add_argument("--latest", action="store_true")
    p_html.add_argument("--open", action="store_true")
    p_html.set_defaults(func=cmd_html)

    p_term = sub.add_parser("term", help="print an ANSI terminal trajectory ledger")
    p_term.add_argument("input", nargs="?")
    p_term.add_argument("--latest", action="store_true")
    p_term.add_argument("--no-color", action="store_true")
    p_term.add_argument("--lines", type=int, default=0, help="cap printed rows")
    p_term.set_defaults(func=cmd_term)

    p_serve = sub.add_parser("serve", help="run a local web app over all Codex sessions")
    p_serve.add_argument("--port", type=int, default=8899)
    p_serve.add_argument("--open", action="store_true")
    p_serve.add_argument("--root", default="~/.codex/sessions",
                         help="sessions directory to watch/serve (default ~/.codex/sessions)")
    p_serve.add_argument("--watch", action="store_true",
                         help="auto-refresh when sessions change (default: on for serve)")
    p_serve.add_argument("--watch-interval", type=float, default=1.0,
                         help="sessions re-scan interval in seconds (default 1.0)")
    p_serve.set_defaults(func=serve)

    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
