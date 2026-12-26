"""Audit public UI -> engine route coverage.

Reads the built public UI for /api paths, creates the public app without
starting a server, and reports missing routes plus routes the UI does not use.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "engine"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ENGINE / "siqqis_core" / "src"))
sys.path.insert(0, str(ENGINE))
os.environ["SIQQIS_HOME"] = str(ENGINE)
os.environ["SIQQIS_STORAGE_ROOT"] = str(ENGINE)
os.environ["SIQQIS_STANDALONE"] = "1"


def main() -> int:
    import launch

    manifest = json.loads((ROOT / "docs" / "design" / "organ_manifest.json").read_text(encoding="utf-8"))
    declared_routes = set(manifest.get("api_routes") or [])
    app = launch.create_app({}, 8099, ENGINE)
    routes = {
        getattr(route, "path", "")
        for route in app.routes
        if getattr(route, "path", "").startswith("/api/")
    }
    ui_paths = set()
    for name in ("body.js", "chat.js"):
        text = (ROOT / "ui" / name).read_text(encoding="utf-8", errors="ignore")
        for match in re.finditer(r"/api/[A-Za-z0-9_./?=&%{}-]+", text):
            ui_paths.add(match.group(0).split("?", 1)[0].rstrip(".,;)'\""))
    missing = sorted(ui_paths - routes)
    unused = sorted(routes - ui_paths)
    manifest_missing = sorted(declared_routes - routes)
    print(json.dumps({
        "ui_paths": len(ui_paths),
        "engine_routes": len(routes),
        "manifest_routes": len(declared_routes),
        "missing_in_engine": missing,
        "manifest_missing_in_engine": manifest_missing,
        "engine_not_used_by_ui": unused,
    }, ensure_ascii=False, indent=2))
    return 1 if missing or manifest_missing else 0


if __name__ == "__main__":
    raise SystemExit(main())