#!/usr/bin/env python3
"""
Smoke: Siqqis endpoint matrix on SIQQIS_CORE Admin (8888).

Usage (from repo root, 8888 already up):
  python scripts/smoke/smoke_siqqis_8100_endpoints.py
  python scripts/smoke/smoke_siqqis_8100_endpoints.py --base http://127.0.0.1:8888

Exit 0 if all GET paths return 200; non-zero otherwise.
Does not start servers; does not test WebSocket or POST stream (see RELEASE_PACKAGE_STARTUP_SOP).
"""

from __future__ import annotations

import argparse
import sys
import urllib.error
import urllib.request


def _code(url: str) -> int:
    try:
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=15) as resp:
            return int(resp.status)
    except urllib.error.HTTPError as e:
        return int(e.code)
    except Exception:
        return -1


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--base", default="http://127.0.0.1:8888", help="SIQQIS_CORE serve base URL (fixed port 8888)")
    args = p.parse_args()
    base = args.base.rstrip("/")
    paths = [
        "/static/index.html",
        "/siqqis",
        "/static/siqqis_endpoint_manifest.json",
        "/api/siqqis/genome",
        "/api/siqqis/situation",
        "/api/siqqis/blocks/stats",
        "/api/siqqis/vitals",
        "/api/siqqis/mind-health",
        "/api/siqqis/skyeye",
        "/api/siqqis/evolution/loop-status",
        "/api/siqqis/model-health",
        "/api/siqqis/organization-health",
        "/api/siqqis/north-star/unified",
    ]
    failed = []
    for path in paths:
        url = base + path
        c = _code(url)
        print(f"{c:4d}  {path}")
        if c != 200:
            failed.append((path, c))
    if failed:
        print("FAIL:", failed, file=sys.stderr)
        return 1
    print("OK all 200")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
