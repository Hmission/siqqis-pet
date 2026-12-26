"""PATROL-22：弃用路由 `/api/editing/*` 流量巡检。

目的
----
本次（2026-04-17 剪辑台四波治理 A3）把 ``/api/editing/*`` 标为 DEPRECATED，
并通过 ASGI 中间件对**所有响应**（含 4xx/5xx）注入 ``Deprecation: true``
/ ``Sunset`` / ``Link`` / ``X-OneTake-Deprecated-Route`` 头，同时打 WARNING 日志：

    [editing_endpoints.middleware] DEPRECATED route hit: {METHOD} {PATH}, migrate to /api/review/editing/*

本脚本按日扫 ``logs/app.log`` + 滚动归档，聚合命中次数、method、path、来源 UA/IP（可用字段）。
产出 ``data/governance/deprecated_route_traffic.json``（24h / 7d / all 三窗），供：

- PATROL-22（本脚本） 2h 巡检时读取决定是否告警；
- 运营侧评估 ``/api/editing/*`` 下线进度（越接近 0 越可下线）。

写入策略
--------
- 所有写出均走 ``utils.storage_roots.get_data_root`` 以免 NAS 根切换时漂移。
- 告警阈值：24h 命中 >= ``alert_threshold_24h``（默认 50）按日去重写 ``agent_inbox``
  （priority=normal，source=``patrol_deprecated_route_traffic``）。

非目标
------
- 不截流/不改路由，仅统计；下线动作由后续 wave 专门决策。
- 不读取 access.log（8099 Nginx 风格），只读 app.log 中我们自己的 WARNING 行。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

BASE_DIR = Path(__file__).resolve().parent.parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from utils.env_bootstrap import bootstrap; bootstrap(verbose=False)  # C11-fix

try:
    from utils.storage_roots import get_data_root  # type: ignore

    _DATA_ROOT = get_data_root()
except Exception:
    _DATA_ROOT = BASE_DIR / "data"

LOG_DIR = BASE_DIR / "logs"
OUTPUT_PATH = _DATA_ROOT / "governance" / "deprecated_route_traffic.json"
ALERT_PATH = _DATA_ROOT / "agent_inbox" / "pending"

# WARNING 行样式（editing_endpoints.DeprecatedEditingHeaderMiddleware 和旧 handler 各一条格式）：
#   2026-04-17 20:33:01 [WARNING] [onetake_vace] ... DEPRECATED route hit: GET /api/editing/project/xxx/assets, migrate...
_HIT_RE = re.compile(
    r"^(?P<ts>\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:[\.,]\d+)?Z?)"
    r".*?DEPRECATED route hit:\s*"
    r"(?:(?P<method>GET|POST|PUT|DELETE|PATCH|HEAD|OPTIONS)\s+)?"
    r"(?P<path>/api/editing/\S*?)(?:[\s,]|$)",
    re.IGNORECASE,
)


def _parse_log_line(line: str) -> Optional[Tuple[datetime, str, str]]:
    m = _HIT_RE.search(line)
    if not m:
        return None
    ts_raw = m.group("ts").replace(",", ".").replace(" ", "T")
    if ts_raw.endswith("Z"):
        ts_raw = ts_raw[:-1] + "+00:00"
    if "+" not in ts_raw and "T" in ts_raw:
        ts_raw = ts_raw + "+00:00"
    try:
        ts = datetime.fromisoformat(ts_raw)
    except ValueError:
        return None
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    method = (m.group("method") or "-").upper()
    path = m.group("path").rstrip(",;:")
    return ts, method, path


def _iter_hits(log_paths: Iterable[Path]) -> Iterable[Tuple[datetime, str, str]]:
    for p in log_paths:
        if not p.exists() or not p.is_file():
            continue
        try:
            with p.open("r", encoding="utf-8", errors="ignore") as fh:
                for line in fh:
                    if "DEPRECATED route hit" not in line:
                        continue
                    parsed = _parse_log_line(line)
                    if parsed:
                        yield parsed
        except (OSError, PermissionError):
            continue


def _resolve_log_files() -> List[Path]:
    candidates: List[Path] = []
    if LOG_DIR.exists():
        candidates.append(LOG_DIR / "app.log")
        for rotated in sorted(LOG_DIR.glob("app.log.*")):
            candidates.append(rotated)
    return [p for p in candidates if p.exists()]


def aggregate(now: Optional[datetime] = None) -> Dict:
    now_utc = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    cutoff_24h = now_utc - timedelta(hours=24)
    cutoff_7d = now_utc - timedelta(days=7)

    buckets: Dict[str, Counter] = defaultdict(Counter)  # window -> Counter(path)
    method_buckets: Dict[str, Counter] = defaultdict(Counter)  # window -> Counter(method)
    total: Dict[str, int] = defaultdict(int)
    per_day: Counter = Counter()

    for ts, method, path in _iter_hits(_resolve_log_files()):
        per_day[ts.date().isoformat()] += 1
        total["all"] += 1
        buckets["all"][path] += 1
        method_buckets["all"][method] += 1
        if ts >= cutoff_7d:
            total["7d"] += 1
            buckets["7d"][path] += 1
            method_buckets["7d"][method] += 1
        if ts >= cutoff_24h:
            total["24h"] += 1
            buckets["24h"][path] += 1
            method_buckets["24h"][method] += 1

    def _top(c: Counter, n: int = 10) -> List[Dict]:
        return [{"path": p, "count": v} for p, v in c.most_common(n)]

    def _methods(c: Counter) -> Dict[str, int]:
        return dict(c.most_common())

    return {
        "generated_at": now_utc.isoformat().replace("+00:00", "Z"),
        "health": "healthy" if total["24h"] == 0 else "needs_attention",
        "totals": {k: total[k] for k in ("24h", "7d", "all")},
        "top_paths": {k: _top(buckets[k]) for k in ("24h", "7d", "all")},
        "methods": {k: _methods(method_buckets[k]) for k in ("24h", "7d", "all")},
        "per_day_last_14": [{"date": d, "count": c} for d, c in sorted(per_day.items(), reverse=True)[:14]],
        "source_files": [str(p) for p in _resolve_log_files()],
        "migration_target": "/api/review/editing/*",
        "chain_id": "BC-07",
    }


def write_report(report: Dict) -> Path:
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = OUTPUT_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(OUTPUT_PATH)
    return OUTPUT_PATH


def _maybe_write_alert(report: Dict, alert_threshold_24h: int) -> Optional[Path]:
    if report["totals"].get("24h", 0) < alert_threshold_24h:
        return None
    ALERT_PATH.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    dedup_key = f"patrol_deprecated_route_traffic_{datetime.now(timezone.utc).date().isoformat()}"
    payload = {
        "id": f"patrol22_{ts}",
        "source": "patrol_deprecated_route_traffic",
        "priority": "normal",
        "title": f"[PATROL-22] /api/editing/* 24h 命中 {report['totals']['24h']} 次（>= {alert_threshold_24h}）",
        "body": (
            f"弃用路由 /api/editing/* 在最近 24h 被调用 {report['totals']['24h']} 次，"
            f"top: {report['top_paths'].get('24h', [])[:3]}。迁移目标：/api/review/editing/*。"
        ),
        "action_required": "排查调用方并迁移到 /api/review/editing/*",
        "related_chains": ["BC-07"],
        "related_docs": [
            "docs/platform/PATROL_TASKS_REF.md#patrol-21",
            "docs/api/API_REVIEW_EDITING_ENDPOINTS.md",
        ],
        "created_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "expires_at": (datetime.now(timezone.utc) + timedelta(days=7)).isoformat().replace("+00:00", "Z"),
        "dedup_key": dedup_key,
    }
    out = ALERT_PATH / f"{ts}_patrol22_deprecated_route_{dedup_key[-8:]}.json"
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description="PATROL-22 弃用路由流量巡检")
    parser.add_argument("--json", action="store_true", help="stdout JSON 输出，不写文件")
    parser.add_argument("--alert-threshold-24h", type=int, default=50)
    parser.add_argument("--no-alert", action="store_true", help="跳过 agent_inbox 告警写入")
    args = parser.parse_args()

    report = aggregate()
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    write_report(report)
    if not args.no_alert:
        alert = _maybe_write_alert(report, args.alert_threshold_24h)
        if alert:
            print(f"[patrol22] alert written: {alert}")
    print(
        f"[patrol22] health={report['health']} "
        f"24h={report['totals']['24h']} 7d={report['totals']['7d']} all={report['totals']['all']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
