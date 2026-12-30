#!/usr/bin/env bash
# [LEGACY] stop 8099 + 8888 legacy listeners (desktop pet does not require these ports)
# Stop 8099 and 8888 listeners (idempotent: no-op when ports are free) · 8888 = SIQQIS_CORE Admin 固定端口（2026-09-04 定调）
# SOP: bundle/docs/sop/RELEASE_PACKAGE_STARTUP_SOP.md (3 contract)
set -u
cd "$(dirname "$0")"

killed=0
for port in 8099 8888; do
    if command -v lsof >/dev/null 2>&1; then
        pids=$(lsof -tiTCP:${port} -sTCP:LISTEN 2>/dev/null || true)
    elif command -v fuser >/dev/null 2>&1; then
        pids=$(fuser -n tcp ${port} 2>/dev/null | tr -s ' ' '\n' | grep -E '^[0-9]+$' || true)
    else
        echo "[stop] neither lsof nor fuser available; cannot locate listeners on :${port}"
        continue
    fi
    for pid in $pids; do
        if kill -15 "$pid" 2>/dev/null; then
            echo "[stop] killed PID $pid (port $port)"
            killed=$((killed + 1))
        fi
    done
done

if [ "$killed" = "0" ]; then
    echo "[stop] no siqqisSIQQIS_CORE listeners on 8099/8888."
else
    echo "[stop] killed $killed process(es)."
fi
exit 0
