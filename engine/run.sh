#!/usr/bin/env bash
# siqqisSIQQIS_CORE · Interactive Launcher (Linux / macOS)
# SSOT: siqqis_core/release_scripts/run.sh
# SOP: bundle/docs/sop/RELEASE_PACKAGE_STARTUP_SOP.md (3)
set -u
cd "$(dirname "$0")"
while true; do
    clear
    cat <<'EOF'
============================================================
  siqqisSIQQIS_CORE Launcher  -  v0.9.2
============================================================

  [1] SIQQIS_CORE Admin     (port 8100 · zero-npm · recommended)
  [2] King Console   (port 8099 · Node 18+ auto-build, fallback ok)
  [3] King Daemon    (background only, no UI)
  [4] Stop all       (kill port 8099 + 8100)
  [q] Quit

EOF
    read -r -p "Choose: " choice
    case "${choice}" in
        1) bash "$(dirname "$0")/run-siqqis_core-admin.sh"; exit $? ;;
        2) bash "$(dirname "$0")/run-king-console.sh"; exit $? ;;
        3) bash "$(dirname "$0")/run-king-daemon.sh"; exit $? ;;
        4) bash "$(dirname "$0")/stop.sh" ;;
        q|Q) exit 0 ;;
        *) ;;
    esac
done
