#!/usr/bin/env bash
# [LEGACY] background daemon (desktop pet uses in-process core_scheduler instead)
# C-tier direct launch: King Agent Daemon (background, no UI)
# SOP: bundle/docs/sop/RELEASE_PACKAGE_STARTUP_SOP.md (2.3)
set -u
cd "$(dirname "$0")"

if ! command -v python3 >/dev/null 2>&1 && ! command -v python >/dev/null 2>&1; then
    echo "[run-king-daemon] python not found. Install Python 3.10+ and retry."
    exit 3
fi
PY=$(command -v python3 || command -v python)
export PYTHONPATH="$(pwd)${PYTHONPATH:+:$PYTHONPATH}"
if ! "$PY" scripts/siqqis_core/ensure_siqqis_core_bundle_data_seeds.py; then
    echo "[run-king-daemon] data seed init failed."
    exit 6
fi

if [ ! -f "king_agent_daemon.py" ]; then
    echo "[run-king-daemon] king_agent_daemon.py not found. Run siqqis-siqqis_core init first."
    exit 5
fi

echo "[run-king-daemon] Starting: $PY king_agent_daemon.py"
exec "$PY" king_agent_daemon.py
