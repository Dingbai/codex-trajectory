#!/usr/bin/env bash
# install.sh — install codex-trajectory as a global Codex SKILL.
#
# Idempotent: safe to re-run. Installs into $CODEX_HOME/skills/trajectory
# (default ~/.codex/skills/trajectory) and creates a `trajectory` command in
# ~/.local/bin.
#
# Requirements: Python >= 3.9 (standard library only — no pip installs).
set -u

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CODEX_HOME="${CODEX_HOME:-$HOME/.codex}"
DEST="$CODEX_HOME/skills/trajectory"
BIN_DIR="$HOME/.local/bin"
CMD="$BIN_DIR/trajectory"

# --- 1. Python version check ------------------------------------------------
PY="${PYTHON:-python3}"
if ! command -v "$PY" >/dev/null 2>&1; then
  echo "error: $PY not found (trajectory needs Python >= 3.9)" >&2
  exit 1
fi
if ! "$PY" -c 'import sys; assert sys.version_info >= (3, 9)' 2>/dev/null; then
  echo "error: $PY is too old; Python >= 3.9 required" >&2
  exit 1
fi
echo "✓ $PY $($PY -c 'import sys; print("%d.%d" % sys.version_info[:2])')"

# --- 2. install skill files --------------------------------------------------
mkdir -p "$DEST/scripts"
cp "$HERE/scripts/fold_trajectory.py"   "$DEST/scripts/"
cp "$HERE/scripts/render_trajectory.py" "$DEST/scripts/"
cp "$HERE/scripts/trajectory.py"        "$DEST/scripts/"
cp "$HERE/scripts/refresh_trajectory.sh" "$DEST/scripts/"
cp "$HERE/skills/trajectory/SKILL.md"   "$DEST/SKILL.md"
cp "$HERE/README.md"                    "$DEST/README.md"
cp "$HERE/README.zh.md"                 "$DEST/README.zh.md"
# hooks.json is optional (only fires under the plugin route; the skill route
# auto-refreshes via `serve --watch`). Copy it so a future plugin install can
# pick it up, but it is not required for skill usage.
cp "$HERE/hooks.json"                   "$DEST/hooks.json" 2>/dev/null || true

# rewrite the <plugin>/scripts/ placeholder in SKILL.md to the absolute path
"$PY" - "$DEST/SKILL.md" "$DEST" <<'EOF'
import sys
p = sys.argv[1]; dest = sys.argv[2]
s = open(p, encoding="utf-8").read()
s = s.replace("<plugin>/scripts/", dest + "/scripts/")
open(p, "w", encoding="utf-8").write(s)
EOF

# --- 3. executable bits ------------------------------------------------------
chmod +x "$DEST/scripts/trajectory.py" \
         "$DEST/scripts/fold_trajectory.py" \
         "$DEST/scripts/render_trajectory.py" \
         "$DEST/scripts/refresh_trajectory.sh"
echo "✓ installed to $DEST"

# --- 4. PATH command ---------------------------------------------------------
mkdir -p "$BIN_DIR"
# a wrapper (not a symlink to the .py) so `trajectory --help` works cleanly
cat > "$CMD" <<EOF
#!/usr/bin/env bash
exec "\${PYTHON:-python3}" "$DEST/scripts/trajectory.py" "\$@"
EOF
chmod +x "$CMD"
echo "✓ command installed: $CMD"

# --- 5. PATH check -----------------------------------------------------------
case ":$PATH:" in
  *":$BIN_DIR:"*) echo "✓ $BIN_DIR is on PATH" ;;
  *) echo "⚠ add $BIN_DIR to your PATH to use the \`trajectory\` command" ;;
esac

echo
echo "Done. Try:"
echo "  trajectory serve --watch --open   # browser tab, auto-refresh"
echo "  trajectory term --latest          # ANSI terminal ledger"
echo "  trajectory html --latest --open   # single-file HTML"
echo
echo "Or ask Codex: \"把最近一次 codex 会话生成轨迹视图\""
