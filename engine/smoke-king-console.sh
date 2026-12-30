#!/usr/bin/env bash
# [LEGACY] 8099 smoke test (diagnostic only)
# B-tier smoke: 8099 实启烟测 · v0.9.5 W5 · ADR-0016
# Behavior: spawn 8099 -> wait listen -> 9 assertions -> kill -> exit code
# SOP: bundle/docs/sop/RELEASE_PACKAGE_STARTUP_SOP.md §四.6
# SSOT: bundle/scripts/smoke/smoke_king_console_8099.py
set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

if ! command -v python3 >/dev/null 2>&1 && ! command -v python >/dev/null 2>&1; then
  echo "[smoke-king-console] Python not found in PATH. Install Python 3.10+ and retry."
  exit 3
fi

PY="$(command -v python3 || command -v python)"

if [[ ! -f "king_console/app.py" ]]; then
  echo "[smoke-king-console] king_console/app.py not found. Run siqqis-siqqis_core init first."
  exit 5
fi

if [[ ! -f "scripts/smoke/smoke_king_console_8099.py" ]]; then
  echo "[smoke-king-console] scripts/smoke/smoke_king_console_8099.py not found. Bundle not refreshed."
  exit 5
fi

echo "[smoke-king-console] Running 9-assertion smoke test on 8099 (auto-start/stop) ..."
"$PY" scripts/smoke/smoke_king_console_8099.py --bundle-root "$PWD" --port 8099
EC=$?

if [[ $EC -eq 0 ]]; then
  echo "[smoke-king-console] 9/9 PASS . release-ready"
elif [[ $EC -eq 1 ]]; then
  echo "[smoke-king-console] FAIL . some assertions failed . see output above"
else
  echo "[smoke-king-console] INFRA error . app.py spawn or 8099 bind failed (exit $EC)"
fi

exit $EC
