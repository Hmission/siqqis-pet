"""ADR-0424 W5：硅炁系统资源预算探针（只读、可重跑、不补绿）。

口径（config/siqqis_resource_budget.json）：
- 只量硅炁系统自身进程族：pet_electron / core_serve / daemon / guardian / postgres；
- 检查 4 项硬预算：
  1) 常驻应用族 ≤1（当前分组数：活跃组数）
  2) 禁驻端口 5432/8099/8888 无监听
  3) 硅炁系统总 RSS ≤ 1228.8 MB（1.2GB）
  4) 待机 CPU ≤ 1%（系统份额，按逻辑核数归一）
- 缺进程/缺 psutil/缺测量 → 该项 fail 或 unknown，不补绿。
- W2 切流前 PG/daemon/admin/guardian 仍是现役 → 预期 fail；本探针给诚实基线，不改目标。

用法：python scripts/governance/siqqis_resource_budget_probe.py [--json] [--cpu-sample 1.0]
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

DEFAULT_BUDGET = PROJECT_ROOT / "config" / "siqqis_resource_budget.json"
DEFAULT_REPORT = PROJECT_ROOT / "data" / "governance" / "siqqis_resource_budget_report.json"

# 常驻「应用族」定义（ADR-0424 单软件）：桌宠 Electron 与其内嵌 core 同属 siqqis_app 一族；
# daemon / guardian / postgres 在 W2 切流后必须退出，各自算独立族（任一在跑即族数 >1 → fail）。
FAMILY_OF_GROUP = {
    "pet_electron": "siqqis_app",
    "core_serve": "siqqis_app",
    "daemon": "daemon",
    "guardian": "guardian",
    "postgres": "postgres",
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def evaluate(budget: Dict[str, Any], observed: Dict[str, Any]) -> Dict[str, Any]:
    """纯函数：预算 targets × 实测 observed → checks/status。"""
    targets = (budget or {}).get("targets") or {}
    checks: List[Dict[str, Any]] = []

    def add(cid: str, ok: bool, detail: str) -> None:
        checks.append({"id": cid, "ok": bool(ok), "detail": detail})

    groups = observed.get("groups") if isinstance(observed.get("groups"), dict) else {}
    family_members: Dict[str, List[str]] = {}
    for g, c in groups.items():
        if int(c or 0) > 0:
            fam = FAMILY_OF_GROUP.get(g, g)
            family_members.setdefault(fam, []).append(g)
    active_families = sorted(family_members)
    max_family = int(targets.get("resident_app_family_max") or 1)
    add(
        "resident_app_family",
        0 < len(active_families) <= max_family,
        f"active_families={active_families} members={ {k: sorted(v) for k, v in family_members.items()} } "
        f"count={len(active_families)} max={max_family}",
    )

    ports = observed.get("ports") if isinstance(observed.get("ports"), dict) else {}
    forbidden = [int(p) for p in (targets.get("forbidden_resident_ports") or [])]
    listening = [p for p in forbidden if bool(ports.get(str(p), ports.get(p, False)))]
    add("forbidden_ports_clear", not listening, f"listening={listening} forbidden={forbidden}")

    proc_total = int(observed.get("process_total") or 0)
    total_rss = observed.get("total_rss_mb")
    max_rss = float(targets.get("siqqis_rss_mb_max") or 0)
    rss_ok = proc_total > 0 and isinstance(total_rss, (int, float)) and 0 <= float(total_rss) <= max_rss
    add("siqqis_rss_total", rss_ok, f"total_rss_mb={total_rss} max={max_rss} processes={proc_total}")

    cpu = observed.get("idle_cpu_pct")
    max_cpu = float(targets.get("idle_cpu_pct_max") or 0)
    cpu_ok = proc_total > 0 and isinstance(cpu, (int, float)) and float(cpu) <= max_cpu
    add("idle_cpu", cpu_ok, f"idle_cpu_pct={cpu} max={max_cpu}")

    failed = [c["id"] for c in checks if not c["ok"]]
    return {
        "checks": checks,
        "failed": failed,
        "status": "pass" if not failed else "fail",
    }


def _port_listening(port: int, timeout: float = 0.3) -> bool:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        return s.connect_ex(("127.0.0.1", int(port))) == 0
    except OSError:
        return False
    finally:
        s.close()


def _classify(name: str, cmdline: str) -> str | None:
    n = (name or "").lower()
    c = (cmdline or "").lower()
    tokens = [t.strip('"\'') .replace("\\", "/") for t in (cmdline or "").split()]
    basenames = [t.rsplit("/", 1)[-1].lower() for t in tokens]
    if n.startswith("electron") and "siqqispet" in c:
        return "pet_electron"
    if n.startswith("python") and "siqqis_core.api.serve" in tokens:
        return "core_serve"
    if n.startswith("python") and "king_agent_daemon.py" in basenames:
        return "daemon"
    if n.startswith("python") and "guardian_loop.py" in basenames:
        return "guardian"
    if n.startswith("postgres"):
        return "postgres"
    return None


def collect_observed(budget: Dict[str, Any], *, cpu_sample_s: float = 1.0) -> Dict[str, Any]:
    """实测：进程族/端口/RSS/待机 CPU（只读）。缺 psutil → 返回 error 让 evaluate fail。"""
    targets = (budget or {}).get("targets") or {}
    ports_out: Dict[str, Any] = {}
    for p in targets.get("forbidden_resident_ports") or []:
        ports_out[str(p)] = _port_listening(int(p))
    try:
        import psutil
    except Exception as exc:  # noqa: BLE001
        return {"error": f"psutil_unavailable:{type(exc).__name__}", "ports": ports_out,
                "groups": {}, "process_total": 0, "total_rss_mb": None, "idle_cpu_pct": None}
    groups: Dict[str, int] = {g: 0 for g in ("pet_electron", "core_serve", "daemon", "guardian", "postgres")}
    rss_by: Dict[str, float] = {g: 0.0 for g in groups}
    matched = []
    for proc in psutil.process_iter(["pid", "name", "cmdline", "memory_info"]):
        try:
            info = proc.info
            cmd = " ".join(info.get("cmdline") or [])
            g = _classify(str(info.get("name") or ""), cmd)
            if not g:
                continue
            groups[g] += 1
            mem = info.get("memory_info")
            rss_mb = (float(mem.rss) / 1048576.0) if mem else 0.0
            rss_by[g] = round(rss_by.get(g, 0.0) + rss_mb, 2)
            matched.append(proc)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    total_rss = round(sum(rss_by.values()), 2)
    idle_cpu = 0.0
    if matched and cpu_sample_s > 0:
        try:
            for p in matched:
                p.cpu_percent(None)  # prime
            time.sleep(cpu_sample_s)
            cores = psutil.cpu_count(logical=True) or 1
            idle_cpu = round(sum(p.cpu_percent(None) for p in matched) / cores, 2)
        except Exception:  # noqa: BLE001
            idle_cpu = None
    return {
        "groups": groups,
        "rss_mb_by_group": rss_by,
        "process_total": sum(groups.values()),
        "total_rss_mb": total_rss,
        "ports": ports_out,
        "idle_cpu_pct": idle_cpu,
        "cpu_sample_s": cpu_sample_s,
        "processes": [
            {"pid": p.pid, "name": (p.info.get("name") or "")} for p in matched if p.info
        ],
    }


def build_report(*, budget_path: Path = DEFAULT_BUDGET, cpu_sample_s: float = 1.0) -> Dict[str, Any]:
    if not budget_path.exists():
        return {"ok": False, "schema": "siqqis.resource_budget_report.v1", "generated_at": _now_iso(),
                "status": "unknown", "error": f"budget_missing:{budget_path}"}
    budget = json.loads(budget_path.read_text(encoding="utf-8"))
    observed = collect_observed(budget, cpu_sample_s=cpu_sample_s)
    verdict = evaluate(budget, observed)
    return {
        "ok": True,
        "schema": "siqqis.resource_budget_report.v1",
        "generated_at": _now_iso(),
        "budget": budget,
        "observed": observed,
        **verdict,
        "note": "W2 切流前 PG/daemon/admin/guardian 仍现役 → 预算项预期 fail；不因预期失败而放宽目标。",
    }


def run(*, report_path: Path | None = DEFAULT_REPORT, cpu_sample_s: float = 1.0) -> Dict[str, Any]:
    report = build_report(cpu_sample_s=cpu_sample_s)
    if report_path is not None:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = report_path.with_suffix(report_path.suffix + ".tmp")
        tmp.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, report_path)
    return report


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="硅炁系统资源预算只读探针（W5 基线）")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--cpu-sample", type=float, default=1.0)
    ap.add_argument("--report", default=str(DEFAULT_REPORT))
    args = ap.parse_args(argv)
    rep = run(report_path=Path(args.report), cpu_sample_s=args.cpu_sample)
    if args.json:
        print(json.dumps(rep, ensure_ascii=False, indent=2))
    else:
        o = rep.get("observed") or {}
        print(
            f"{str(rep.get('status')).upper()} rss={o.get('total_rss_mb')}MB cpu={o.get('idle_cpu_pct')}% "
            f"groups={o.get('groups')} ports={o.get('ports')} failed={rep.get('failed')}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
