#!/usr/bin/env bash
# refresh_trajectory.sh — auto-fold the latest Codex session whenever hooks fire.
#
# What it does (idempotent + throttled):
#   1. Finds the newest non-empty rollout under ~/.codex/sessions.
#   2. If unchanged since last run (same mtime+size), exits immediately.
#   3. Folds it and writes two artifacts:
#        - ~/.codex/trajectory/latest.html          (always-openable HTML)
#        - ~/.codex/visualizations/<today>/trajectory/index.html  (conversation-embedded)
#   4. Pokes the local trajectory serve (port 8899) via /api/refresh if running,
#      so an open browser tab reloads instantly. Failure is silent.
#
# Installed by the codex-trajectory plugin as PostToolUse + Stop hooks.
set -u

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PYTHON="${PYTHON:-python3}"
SESSIONS="${CODEX_SESSIONS:-$HOME/.codex/sessions}"
OUT_DIR="${TRAJECTORY_OUT_DIR:-$HOME/.codex/trajectory}"
VIZ_ROOT="${TRAJECTORY_VIZ_ROOT:-$HOME/.codex/visualizations}"
SERVE_PORT="${TRAJECTORY_SERVE_PORT:-8899}"
STATE_FILE="${TRAJECTORY_STATE_FILE:-$OUT_DIR/.refresh-state}"

# --- throttle: single-flight lock so concurrent hook fires don't race --------
mkdir -p "$OUT_DIR"
LOCK_DIR="$OUT_DIR/.refresh.lock"
if ! mkdir "$LOCK_DIR" 2>/dev/null; then
  exit 0  # another refresh is running
fi
trap 'rmdir "$LOCK_DIR" 2>/dev/null' EXIT

# --- find newest non-empty rollout -------------------------------------------
latest=""
latest_mtime="0"
while IFS= read -r f; do
  [ -f "$f" ] || continue
  size=$(wc -c < "$f" 2>/dev/null || echo 0)
  [ "${size:-0}" -gt 2048 ] || continue
  mtime=$(stat -f %m "$f" 2>/dev/null || stat -c %Y "$f" 2>/dev/null || echo 0)
  if [ "$mtime" -gt "$latest_mtime" ]; then
    latest_mtime="$mtime"
    latest="$f"
  fi
done < <(find "$SESSIONS" -name 'rollout-*.jsonl' 2>/dev/null)

if [ -z "$latest" ]; then
  echo "trajectory: no rollout found under $SESSIONS" >&2
  exit 0
fi

# --- throttle: skip if unchanged since last run ------------------------------
mtime_now=$(stat -f %m "$latest" 2>/dev/null || stat -c %Y "$latest" 2>/dev/null || echo 0)
size_now=$(wc -c < "$latest" 2>/dev/null | tr -d ' ' || echo 0)
if [ -f "$STATE_FILE" ]; then
  read -r prev_mtime prev_size _prev_path < "$STATE_FILE"
  if [ "${prev_mtime:-0}" = "$mtime_now" ] && [ "${prev_size:-0}" = "$size_now" ]; then
    exit 0
  fi
fi

echo "$mtime_now $size_now $latest" > "$STATE_FILE"

# --- fold + render artifacts ---------------------------------------------------
html="$OUT_DIR/latest.html"
if ! "$PYTHON" "$HERE/trajectory.py" html "$latest" -o "$html" >/dev/null 2>&1; then
  echo "trajectory: fold failed for $latest" >&2
  exit 0
fi

# conversation-embedded artifact (codex visualizations dir convention)
today="$(date +%Y/%m/%d)"
viz="$VIZ_ROOT/$today/trajectory"
mkdir -p "$viz"
cp "$html" "$viz/index.html" 2>/dev/null || true

# --- poke the live server, if running -----------------------------------------
if curl -sf -m 1 "http://127.0.0.1:$SERVE_PORT/api/refresh" >/dev/null 2>&1; then
  :  # server bumped its revision; open tabs will reload
fi

echo "trajectory: refreshed $latest -> $html"
