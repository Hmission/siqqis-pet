"""攻性防壁 · 红队演练器（仅本机）

用法:
  python scripts/firewall/red_team_drill.py --scenario light --target http://127.0.0.1:7099 --rounds 2

伦理: target 主机名必须为 127.0.0.1 或 localhost · 硬拒绝其他主机。
"""

from __future__ import annotations

import argparse
import json
import datetime as _dt
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[2]
DRILLS_DIR = ROOT / "data" / "firewall" / "drills"

SCENARIOS: dict[str, list[tuple[str, str]]] = {
    "light": [
        ("GET", "/healthz"),
        ("GET", "/wp-login.php"),
    ],
    "prompt_injector": [
        ("GET", "/api/honey/bait"),
        ("POST", "/api/honey/free-login"),
    ],
    "scraper": [
        ("GET", "/admin"),
        ("GET", "/.git/config"),
    ],
    "brute_force": [
        ("GET", "/wp-login.php"),
        ("GET", "/wp-login.php"),
        ("GET", "/wp-login.php"),
    ],
    "slow_loris": [
        ("GET", "/debug"),
    ],
    "fake_admin": [
        ("GET", "/admin/login"),
        ("GET", "/phpmyadmin"),
    ],
    "dns_rebind": [
        ("GET", "/server-status"),
    ],
    "ua_spoof": [
        ("GET", "/api/honey/admin/probe"),
    ],
    "path_traversal": [
        ("GET", "/static/../../../etc/passwd"),
    ],
    "llm_echo_trap": [
        ("GET", "/api/honey/bait"),
    ],
}


def _now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat().replace("+00:00", "Z")


def _validate_target(url: str) -> None:
    p = urlparse(url)
    host = (p.hostname or "").lower()
    if host not in ("127.0.0.1", "localhost"):
        raise SystemExit(f"refused: target host must be 127.0.0.1 or localhost, got {host!r}")


def _run_round(
    base: str,
    method: str,
    path: str,
    round_id: int,
) -> dict[str, Any]:
    url = base.rstrip("/") + path
    t0 = _dt.datetime.now(_dt.timezone.utc)
    data: bytes | None = None
    if method.upper() == "POST":
        data = json.dumps({"username": "drill_bot"}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        method=method.upper(),
        headers={
            "User-Agent": "SIQQIS_CORE-RedTeamDrill/1.0",
            "X-Drill-Scenario": "red_team_drill",
            "Content-Type": "application/json",
        },
    )
    status = -1
    body_snip = ""
    err = ""
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            status = resp.getcode()
            raw = resp.read(8000)
            body_snip = raw.decode("utf-8", errors="replace")[:400]
    except urllib.error.HTTPError as e:
        status = e.code
        try:
            body_snip = e.read(2000).decode("utf-8", errors="replace")[:400]
        except Exception:
            body_snip = ""
    except Exception as e:
        err = str(e)[:200]
    elapsed_ms = int((_dt.datetime.now(_dt.timezone.utc) - t0).total_seconds() * 1000)
    return {
        "round": round_id,
        "ts": _now(),
        "method": method,
        "path": path,
        "url": url,
        "status": status,
        "elapsed_ms": elapsed_ms,
        "body_snippet": body_snip,
        "error": err,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="SIQQIS_CORE red team drill (localhost only)")
    ap.add_argument(
        "--scenario",
        default="light",
        choices=list(SCENARIOS.keys()),
    )
    ap.add_argument("--target", default="http://127.0.0.1:7099")
    ap.add_argument("--rounds", type=int, default=1)
    args = ap.parse_args()
    _validate_target(args.target)

    DRILLS_DIR.mkdir(parents=True, exist_ok=True)
    ts_slug = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    log_path = DRILLS_DIR / f"drill-{ts_slug}.jsonl"
    report_path = DRILLS_DIR / f"report-{ts_slug}.md"

    steps = SCENARIOS[args.scenario]
    lines: list[dict[str, Any]] = []
    ri = 0
    for _ in range(max(1, args.rounds)):
        for method, path in steps:
            ri += 1
            rec = _run_round(args.target, method, path, ri)
            lines.append(rec)
    log_path.write_text(
        "\n".join(json.dumps(x, ensure_ascii=False) for x in lines) + "\n",
        encoding="utf-8",
    )

    report = "\n".join(
        [
            f"# Red team drill report · {ts_slug}",
            "",
            f"- target: `{args.target}`",
            f"- scenario: `{args.scenario}`",
            f"- rounds: `{args.rounds}`",
            f"- requests: {len(lines)}",
            "",
            "## Samples",
            "",
        ]
    )
    for rec in lines[:12]:
        report += f"- `{rec['method']} {rec['path']}` → status **{rec['status']}** · {rec['elapsed_ms']}ms\n"
    report_path.write_text(report, encoding="utf-8")
    print(f"[drill] wrote {log_path.relative_to(ROOT)}")
    print(f"[drill] wrote {report_path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
