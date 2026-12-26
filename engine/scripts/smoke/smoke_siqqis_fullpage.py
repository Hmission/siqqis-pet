#!/usr/bin/env python3
"""
Smoke: Siqqis fullpage projection in the release bundle.

Checks the route, key HTML anchors, critical static assets, and API payloads.
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request


HTML_ANCHORS = [
    "genome-container",
    "dws-proprioceptive-card",
    "dws-vitals-monitor",
    "dws-mind-monitor",
]

STATIC_PATHS = [
    "/static/css/base.css",
    "/static/css/server_pulse.css",
    "/static/css/settings_siqqis.css",
    "/static/js/siqqis_kernel_feed.js",
    "/static/js/siqqis_capability_page.js",
    "/static/js/siqqis_vitals.js",
    "/static/js/siqqis_mind_vitals.js",
    "/static/js/panels/index.js",
    "/static/js/orrery/index.js",
]

API_PATHS = [
    "/api/siqqis/genome",
    "/api/siqqis/situation",
    "/api/siqqis/evolution-timeline",
    "/api/siqqis/code-facts",
    "/api/siqqis/firewall/situation",
    "/api/siqqis/thinking_framework/status",
    "/api/siqqis/context-gain/snapshot",
]


def _fetch(url: str) -> tuple[int, bytes, str]:
    try:
        req = urllib.request.Request(url, method="GET", headers={"Accept": "*/*"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            return int(resp.status), resp.read(), resp.headers.get("content-type", "")
    except urllib.error.HTTPError as e:
        return int(e.code), e.read(), e.headers.get("content-type", "")
    except Exception as e:
        return -1, str(e).encode("utf-8", errors="replace"), ""


def main() -> int:
    ap = argparse.ArgumentParser(description="Smoke Siqqis fullpage projection")
    ap.add_argument("--base", default="http://127.0.0.1:8888", help="SIQQIS_CORE serve base URL (fixed port 8888)")
    args = ap.parse_args()

    base = args.base.rstrip("/")
    failures: list[str] = []

    code, body, ctype = _fetch(base + "/siqqis")
    print(f"{code:4d}  /siqqis  {ctype}")
    text = body.decode("utf-8", errors="replace")
    if code != 200:
        failures.append(f"/siqqis expected 200 got {code}")
    for anchor in HTML_ANCHORS:
        if anchor not in text:
            failures.append(f"html anchor missing: {anchor}")

    for path in STATIC_PATHS:
        code, body, _ctype = _fetch(base + path)
        print(f"{code:4d}  {path}")
        if code != 200 or not body:
            failures.append(f"static failed: {path} code={code} bytes={len(body)}")

    for path in API_PATHS:
        code, body, _ctype = _fetch(base + path)
        print(f"{code:4d}  {path}")
        if code != 200:
            failures.append(f"api failed: {path} code={code}")
            continue
        try:
            json.loads(body.decode("utf-8"))
        except Exception as e:
            failures.append(f"api non-json: {path} {e}")

    if failures:
        print("Siqqis fullpage smoke FAIL")
        for item in failures:
            print(f"- {item}")
        return 1
    print("Siqqis fullpage smoke PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

