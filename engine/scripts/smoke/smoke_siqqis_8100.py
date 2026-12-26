#!/usr/bin/env python3
"""
Smoke: Siqqis core endpoint matrix on SIQQIS_CORE Admin (8888).

Usage:
  python scripts/smoke/smoke_siqqis_8100.py
  python scripts/smoke/smoke_siqqis_8100.py --base http://127.0.0.1:8888

Exit 0 only when all required endpoints return 200.
"""

from __future__ import annotations

import argparse
import sys
import urllib.error
import urllib.request

REQUIRED_200_PATHS = [
    "/static/index.html",
    "/api/siqqis/genome",
    "/api/siqqis/execution-stability",
    "/api/siqqis/situation",
    "/api/siqqis/evolution-timeline",
    "/api/siqqis/code-facts",
]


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
    ap = argparse.ArgumentParser(description="Smoke Siqqis 8100 core endpoints")
    ap.add_argument("--base", default="http://127.0.0.1:8888", help="SIQQIS_CORE serve base URL (fixed port 8888)")
    args = ap.parse_args()

    base = args.base.rstrip("/")
    failed: list[tuple[str, int]] = []
    for path in REQUIRED_200_PATHS:
        code = _code(base + path)
        print(f"{code:4d}  {path}")
        if code != 200:
            failed.append((path, code))

    if failed:
        print("FAIL:", failed, file=sys.stderr)
        return 1
    print("OK all required endpoints are 200")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
