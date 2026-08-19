#!/usr/bin/env node
// bin/codex-trajectory.js — cross-platform launcher for the trajectory CLI.
//
// npx execs THIS file (node is guaranteed present on every platform), then
// this shell forwards argv to the Python implementation living beside it.
// All real logic is in scripts/trajectory.py (standard library only).
"use strict";

const { spawnSync } = require("child_process");
const path = require("path");

const SCRIPT = path.join(__dirname, "..", "scripts", "trajectory.py");
const PY = process.env.PYTHON || "python3";

function pythonExists(cmd) {
  const r = spawnSync(cmd, ["--version"], { stdio: "ignore" });
  return r.status === 0;
}

// resolve a usable python interpreter
let interpreter = null;
for (const candidate of [process.env.PYTHON, "python3", "python"].filter(Boolean)) {
  if (pythonExists(candidate)) {
    interpreter = candidate;
    break;
  }
}

if (interpreter === null) {
  console.error("codex-trajectory: Python >= 3.9 is required but not found on PATH.");
  console.error("Install Python 3.9+ (or set the PYTHON env var) and retry.");
  process.exit(1);
}

const result = spawnSync(interpreter, [SCRIPT, ...process.argv.slice(2)], {
  stdio: "inherit",
});

if (result.error) {
  console.error("codex-trajectory: failed to run:", result.error.message);
  process.exit(1);
}
process.exit(result.status === null ? 1 : result.status);
