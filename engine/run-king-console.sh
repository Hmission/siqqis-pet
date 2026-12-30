#!/usr/bin/env bash
# [LEGACY] King Console Web UI on 8099 (NOT required by desktop pet; no UI maintenance)
# B-tier direct launch: King Console on port 8099
# Behavior: probe Node 18+ -> npm install + build (first run) -> start app.py
#           Node missing or build failed -> fall back to static/index.html (app.py handles)
# SOP: bundle/docs/sop/RELEASE_PACKAGE_STARTUP_SOP.md (2.2, 3 fallback)
set -u
cd "$(dirname "$0")"

if ! command -v python3 >/dev/null 2>&1 && ! command -v python >/dev/null 2>&1; then
    echo "[run-king-console] python not found. Install Python 3.10+ and retry."
    exit 3
fi
PY=$(command -v python3 || command -v python)
export PYTHONPATH="$(pwd)${PYTHONPATH:+:$PYTHONPATH}"
if ! "$PY" scripts/siqqis_core/ensure_siqqis_core_bundle_data_seeds.py; then
    echo "[run-king-console] data seed init failed."
    exit 6
fi

if [ ! -f "king_console/app.py" ]; then
    echo "[run-king-console] king_console/app.py not found. Run siqqis-siqqis_core init first."
    exit 5
fi

needs_build=0
if [ -f "king_console/web_ui/package.json" ] && [ ! -f "king_console/web_ui/dist/index.html" ]; then
    needs_build=1
fi

if [ "$needs_build" = "1" ]; then
    if ! command -v node >/dev/null 2>&1; then
        echo "[run-king-console] Node.js not found. Falling back to static minimal UI."
        echo "                  Install Node.js 18+ then rerun to build the React UI."
    elif ! command -v npm >/dev/null 2>&1; then
        echo "[run-king-console] npm not found. Falling back to static minimal UI."
    else
        echo "[run-king-console] First-run React build: npm install + npm run build (one-time)"
        pushd king_console/web_ui >/dev/null
        if [ ! -d "node_modules" ]; then
            if ! npm install; then
                echo "[run-king-console] npm install failed; falling back to static UI."
                popd >/dev/null
                goto_start=1
            fi
        fi
        if [ -z "${goto_start:-}" ]; then
            if ! npm run build; then
                echo "[run-king-console] npm run build failed; falling back to static UI."
            else
                echo "[run-king-console] React build OK; serving dist/"
            fi
            popd >/dev/null
        fi
    fi
fi

if command -v lsof >/dev/null 2>&1; then
    if lsof -iTCP:8099 -sTCP:LISTEN -P >/dev/null 2>&1; then
        echo "[run-king-console] WARNING: port 8099 is already in use."
    fi
fi

echo "[run-king-console] Starting: $PY king_console/app.py"
exec "$PY" king_console/app.py
