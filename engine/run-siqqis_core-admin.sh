#!/usr/bin/env bash
# [LEGACY] direct launch: full profile on port 8888 (no admin UI assets shipped; desktop pet does NOT need 8888)
# SOP: bundle/docs/sop/RELEASE_PACKAGE_STARTUP_SOP.md (2.1)
set -u
cd "$(dirname "$0")"

if ! command -v python3 >/dev/null 2>&1 && ! command -v python >/dev/null 2>&1; then
    echo "[run-siqqis_core-admin] python not found in PATH. Install Python 3.10+ and retry."
    exit 3
fi
PY=$(command -v python3 || command -v python)
export PYTHONPATH="$(pwd)${PYTHONPATH:+:$PYTHONPATH}"
if ! "$PY" scripts/siqqis_core/ensure_siqqis_core_bundle_data_seeds.py; then
    echo "[run-siqqis_core-admin] data seed init failed."
    exit 6
fi

# advisory port probe
if command -v lsof >/dev/null 2>&1; then
    if lsof -iTCP:8888 -sTCP:LISTEN -P >/dev/null 2>&1; then
        echo "[run-siqqis_core-admin] WARNING: port 8888 is already in use. uvicorn may fail to bind."
        echo "                Run ./stop.sh to kill previous instance, or pass a different --port."
    fi
fi

echo "[run-siqqis_core-admin] Starting: $PY -m siqqis_core.api.serve --port 8888"
exec "$PY" -m siqqis_core.api.serve --port 8888
