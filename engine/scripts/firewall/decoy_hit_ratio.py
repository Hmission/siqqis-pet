"""攻性防壁 · v1.0 · G20 · 诱饵命中率看板聚合器

只读脚本 · 永不改任何配置 · 无副作用。

三个源：
  - data/firewall/honey_trap_catches.jsonl   — 诱饵页面/端点命中（分子 1 · 物理触陷）
  - data/firewall/decoy_serve_log.jsonl      — decoy_hints 真·注入次数（分子 2 · G17 运行时灰度）
  - data/firewall/attack_log.jsonl           — detector 扫描账本（分母 · verdict/alert 计数）

输出四个窗口：24h / 7d / 30d / 全量。每个窗口给出：
  - catches                  · 诱饵物理命中次数（独立 IP 去重）
  - catches_by_severity      · high/med/low
  - serves                   · decoy_hints 注入次数
  - serves_by_endpoint       · free_login/admin_probe/bait_page
  - scans                    · detector 扫描总次数
  - alerts                   · verdict 非 quiet 的扫描次数
  - hit_ratio_catches        · catches / max(1, scans) · 物理命中率
  - hit_ratio_serves         · serves / max(1, scans) · serve 曝光率
  - hit_ratio_alert_catches  · catches / max(1, alerts) · 警告时期命中率
  - last_catch_at            · 末一次诱饵命中 ts（快速"还活着吗"判断）

CLI:
  python -m scripts.firewall.decoy_hit_ratio --window 24h
  python -m scripts.firewall.decoy_hit_ratio --all                 # 全部窗口
  python -m scripts.firewall.decoy_hit_ratio --json                # 机器友好
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import sys
from pathlib import Path
from typing import Any, Iterable

_ROOT = Path(__file__).resolve().parents[2]
_FIREWALL = _ROOT / "data" / "firewall"
_CATCHES = _FIREWALL / "honey_trap_catches.jsonl"
_SERVES = _FIREWALL / "decoy_serve_log.jsonl"
_SCANS = _FIREWALL / "attack_log.jsonl"

_WINDOWS = {
    "24h": _dt.timedelta(hours=24),
    "7d": _dt.timedelta(days=7),
    "30d": _dt.timedelta(days=30),
    "all": None,
}


def _read_jsonl(p: Path) -> Iterable[dict[str, Any]]:
    if not p.exists():
        return
    try:
        with p.open("r", encoding="utf-8-sig") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    yield json.loads(line)
                except Exception:
                    continue
    except Exception:
        return


def _parse_ts(s: Any) -> _dt.datetime | None:
    if not isinstance(s, str):
        return None
    try:
        return _dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
    except Exception:
        return None


def _in_window(ts: _dt.datetime | None, now: _dt.datetime, delta: _dt.timedelta | None) -> bool:
    if delta is None:
        return True
    if ts is None:
        return False
    return (now - ts) <= delta


def compute_window(window: str) -> dict[str, Any]:
    """聚合指定窗口的命中率快照（只读 · 不改盘）。"""
    if window not in _WINDOWS:
        raise ValueError(f"unknown window: {window}")
    delta = _WINDOWS[window]
    now = _dt.datetime.now(_dt.timezone.utc)

    catches = 0
    catches_sev: dict[str, int] = {"high": 0, "medium": 0, "low": 0, "unknown": 0}
    catches_ips: set[str] = set()
    last_catch_at: str | None = None
    for rec in _read_jsonl(_CATCHES):
        ts = _parse_ts(rec.get("ts"))
        if not _in_window(ts, now, delta):
            continue
        catches += 1
        sev = str(rec.get("severity") or "unknown").lower()
        if sev not in catches_sev:
            sev = "unknown"
        catches_sev[sev] += 1
        ip = rec.get("client_ip")
        if ip:
            catches_ips.add(str(ip))
        if ts is not None:
            ts_str = rec.get("ts")
            if last_catch_at is None or (isinstance(ts_str, str) and ts_str > last_catch_at):
                last_catch_at = ts_str

    serves = 0
    serves_by_endpoint: dict[str, int] = {}
    for rec in _read_jsonl(_SERVES):
        ts = _parse_ts(rec.get("ts"))
        if not _in_window(ts, now, delta):
            continue
        serves += 1
        ep = str(rec.get("endpoint") or "unknown")
        serves_by_endpoint[ep] = serves_by_endpoint.get(ep, 0) + 1

    scans = 0
    alerts = 0
    for rec in _read_jsonl(_SCANS):
        ts = _parse_ts(rec.get("ts"))
        if not _in_window(ts, now, delta):
            continue
        scans += 1
        verdict = str(rec.get("verdict") or "quiet").lower()
        if verdict != "quiet":
            alerts += 1

    def _ratio(num: int, den: int) -> float:
        return round(float(num) / float(max(1, den)), 4)

    return {
        "window": window,
        "computed_at": now.isoformat().replace("+00:00", "Z"),
        "catches": catches,
        "catches_unique_ips": len(catches_ips),
        "catches_by_severity": catches_sev,
        "serves": serves,
        "serves_by_endpoint": serves_by_endpoint,
        "scans": scans,
        "alerts": alerts,
        "hit_ratio_catches": _ratio(catches, scans),
        "hit_ratio_serves": _ratio(serves, scans),
        "hit_ratio_alert_catches": _ratio(catches, alerts),
        "last_catch_at": last_catch_at,
    }


def snapshot_all() -> dict[str, Any]:
    """聚合四个窗口 · /situation 用它。"""
    out: dict[str, Any] = {
        "windows": {},
        "sources": {
            "catches": str(_CATCHES.relative_to(_ROOT)),
            "serves": str(_SERVES.relative_to(_ROOT)),
            "scans": str(_SCANS.relative_to(_ROOT)),
        },
        "sources_exist": {
            "catches": _CATCHES.exists(),
            "serves": _SERVES.exists(),
            "scans": _SCANS.exists(),
        },
    }
    for w in ("24h", "7d", "30d", "all"):
        out["windows"][w] = compute_window(w)
    return out


def _cli() -> int:
    ap = argparse.ArgumentParser(description="v1.0 · G20 · 诱饵命中率看板（只读）")
    ap.add_argument("--window", choices=list(_WINDOWS.keys()), default="24h")
    ap.add_argument("--all", action="store_true", help="聚合四个窗口")
    ap.add_argument("--json", action="store_true", help="JSON 输出（机器友好）")
    args = ap.parse_args()

    if args.all:
        data = snapshot_all()
    else:
        data = compute_window(args.window)

    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0

    if args.all:
        for w, snap in data["windows"].items():
            print(f"--- {w} ---")
            _print_snap(snap)
        return 0
    _print_snap(data)
    return 0


def _print_snap(snap: dict[str, Any]) -> None:
    print(
        f"[{snap['window']}] catches={snap['catches']} "
        f"(uniq_ip={snap['catches_unique_ips']}) "
        f"serves={snap['serves']} scans={snap['scans']} alerts={snap['alerts']}"
    )
    print(
        f"  hit_ratio: catches/scans={snap['hit_ratio_catches']} "
        f"serves/scans={snap['hit_ratio_serves']} "
        f"catches/alerts={snap['hit_ratio_alert_catches']}"
    )
    print(f"  severity: {snap['catches_by_severity']}")
    if snap["serves_by_endpoint"]:
        print(f"  serves_by_endpoint: {snap['serves_by_endpoint']}")
    if snap["last_catch_at"]:
        print(f"  last_catch_at: {snap['last_catch_at']}")


if __name__ == "__main__":
    raise SystemExit(_cli())
