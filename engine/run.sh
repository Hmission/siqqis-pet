#!/usr/bin/env bash
# [LEGACY] siqqis engine diagnostic launcher (NOT required by desktop pet)
# Desktop pet is the only primary UI: npm start (core 127.0.0.1:8899 auto-started).
set -u
cd "$(dirname "$0")"
while true; do
    clear
    cat <<'RUNLEGACY'
============================================================
  LEGACY diagnostic launchers (desktop pet does not need these)
============================================================

  [1] full profile API on 8888 (no admin UI page)
  [2] King Console on 8099 (legacy)
  [3] King Daemon background (legacy)
  [4] Stop 8099 + 8888 listeners
  [q] Quit

RUNLEGACY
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
