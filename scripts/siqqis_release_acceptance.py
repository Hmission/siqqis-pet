"""硅炁产品本机验收（产品侧 · 8 项实测，诚实失败态，不补绿）。

1. core_loopback         ← core 仅暴露在 127.0.0.1:8899 且 /healthz profile=siqqis-core
2. pet_connected         ← 桌宠本机 /api/pet/embodiment 报 connected 且 base_url 指向 core
3. forbidden_ports_closed ← 禁驻端口 5432/8099/8888 无监听
4. resource_budget       ← 资源预算探针 PASS
5. backup_restore        ← DB 副本可读 + 哨兵在副本上 clean（8 表）
6. honest_failure        ← 缺库哨兵不装绿 + 不可达端口健康检查不装绿
7. single_instance       ← 单实例锁 owner 存活 + 第二实例被拒绝
8. scheduler_freshness   ← 调度 state cycles≥1 / 24h 内 / RSI 五相位 rc=0

用法：python scripts/siqqis_release_acceptance.py [--json]
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import tempfile
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))
import siqqis_release_preflight as pf  # noqa: E402

ROOT = _HERE.parent
ENGINE = ROOT / "engine"
DEFAULT_REPORT = ENGINE / "data" / "governance" / "siqqis_release_acceptance_report.json"
FORBIDDEN_PORTS = (5432, 8099, 8888)
SUPERVISOR = ENGINE / "scripts" / "ops" / "siqqis_core_supervisor.py"
CHECK_IDS = (
    "core_loopback",
    "pet_connected",
    "forbidden_ports_closed",
    "resource_budget",
    "backup_restore",
    "honest_failure",
    "single_instance",
    "scheduler_freshness",
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _port_listening(port: int, timeout: float = 0.3) -> bool:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        return s.connect_ex(("127.0.0.1", int(port))) == 0
    except OSError:
        return False
    finally:
        s.close()


def _check_core_loopback() -> Dict[str, Any]:
    h = pf.get_health()
    ok = h.get("status_code") == 200 and (h.get("data") or {}).get("profile") == "siqqis-core"
    non_loop = []
    if ok:
        try:
            import psutil

            for c in psutil.net_connections(kind="tcp"):
                if c.status == "LISTEN" and c.laddr and c.laddr.port == pf.CORE_PORT:
                    if c.laddr.ip not in ("127.0.0.1", "::1"):
                        non_loop.append(c.laddr.ip)
        except Exception:  # noqa: BLE001
            non_loop = ["psutil_unavailable"]
            ok = False
    else:
        non_loop = ["healthz_unreachable"]
    ok = ok and not non_loop
    return {"id": "core_loopback", "ok": ok, "status": "pass" if ok else "fail",
            "detail": f"port={pf.CORE_PORT} healthz={h.get('status_code')} non_loopback={non_loop}"}


def _find_pet_response() -> Dict[str, Any]:
    op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for port in range(2456, 2466):
        try:
            with op.open(f"http://127.0.0.1:{port}/api/pet/embodiment", timeout=3) as r:
                data = json.loads(r.read().decode("utf-8"))
                return {"port": port, "status": r.status, "data": data}
        except Exception:  # noqa: BLE001
            continue
    return {"error": "pet_local_api_unreachable"}


def _check_pet_connected() -> Dict[str, Any]:
    r = _find_pet_response()
    if r.get("error"):
        return {"id": "pet_connected", "ok": False, "status": "fail", "detail": r["error"]}
    d = r.get("data") or {}
    state = str(d.get("state") or "")
    base = str(d.get("base_url") or "")
    ok = state == "connected" and base == f"http://127.0.0.1:{pf.CORE_PORT}"
    return {"id": "pet_connected", "ok": ok, "status": "pass" if ok else "fail",
            "detail": f"pet_port={r.get('port')} state={state} base_url={base}"}


def _check_forbidden_ports() -> Dict[str, Any]:
    listening = [p for p in FORBIDDEN_PORTS if _port_listening(p)]
    ok = not listening
    return {"id": "forbidden_ports_closed", "ok": ok, "status": "pass" if ok else "fail",
            "detail": f"listening={listening} forbidden={list(FORBIDDEN_PORTS)}"}


def _check_resource() -> Dict[str, Any]:
    res = pf._check_resource()
    res["id"] = "resource_budget"
    return res


def _check_backup_restore() -> Dict[str, Any]:
    r = pf.backup_restore_drill()
    return {"id": "backup_restore", "ok": bool(r.get("ok")), "status": "pass" if r.get("ok") else "fail",
            "detail": json.dumps(r, ensure_ascii=False)[:220]}


def _check_honest_failure() -> Dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="siqqis-honest-fail-") as tmp:
        missing = Path(tmp) / "missing.db"
        sent = pf.sentinel_evaluate(db_path=missing, live_mode=True)
        sent_honest = (sent.get("clean") is False) and sent.get("status") == "unknown"
    bad_health = pf.get_health(port=19999, timeout=0.5)
    health_honest = bad_health.get("status_code") != 200
    ok = sent_honest and health_honest
    return {"id": "honest_failure", "ok": ok, "status": "pass" if ok else "fail",
            "detail": f"missing_db_sentinel={sent.get('status')}/clean={sent.get('clean')} "
                      f"dead_port_healthz={bad_health.get('status_code')}"}


def _spawn_second_supervisor(port: int) -> Dict[str, Any]:
    cmd = [
        sys.executable, str(SUPERVISOR), "--port", str(port),
        "--lock-file", str(pf.LOCK_PATH),
    ]
    try:
        r = subprocess.run(cmd, cwd=str(ENGINE), capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=20)
    except subprocess.TimeoutExpired:
        return {"refused": False, "error": "second_supervisor_timeout"}
    try:
        rep = json.loads(r.stdout)
    except ValueError:
        return {"refused": False, "error": (r.stdout + r.stderr)[-160:]}
    return {"refused": (not rep.get("ok")) and "another siqqis-core supervisor is alive" in str(rep.get("error", "")),
            "error": rep.get("error")}


def _check_single_instance() -> Dict[str, Any]:
    base = pf._check_single_instance()
    if not base.get("ok"):
        return {"id": "single_instance", "ok": False, "status": "fail", "detail": base.get("detail")}
    info = pf.lock_info()
    second = _spawn_second_supervisor(int(info.get("port") or pf.CORE_PORT))
    ok = bool(second.get("refused"))
    return {"id": "single_instance", "ok": ok, "status": "pass" if ok else "fail",
            "detail": f"{base.get('detail')} second_refused={second.get('refused')} ({second.get('error')})"}


def _check_scheduler() -> Dict[str, Any]:
    res = pf._check_scheduler()
    res["id"] = "scheduler_freshness"
    return res


_BUILDERS = {
    "core_loopback": _check_core_loopback,
    "pet_connected": _check_pet_connected,
    "forbidden_ports_closed": _check_forbidden_ports,
    "resource_budget": _check_resource,
    "backup_restore": _check_backup_restore,
    "honest_failure": _check_honest_failure,
    "single_instance": _check_single_instance,
    "scheduler_freshness": _check_scheduler,
}


def build_report() -> Dict[str, Any]:
    results: List[Dict[str, Any]] = []
    for cid in CHECK_IDS:
        try:
            res = _BUILDERS[cid]()
            res["id"] = cid
        except Exception as exc:  # noqa: BLE001
            res = {"id": cid, "ok": False, "status": "error", "detail": f"{type(exc).__name__}: {exc}"}
        results.append(res)
    verdict = pf.evaluate(results)
    return {
        "ok": True,
        "schema": "siqqis.release_acceptance.v1",
        "generated_at": _now_iso(),
        **verdict,
    }


def run(report_path: Path | None = DEFAULT_REPORT) -> Dict[str, Any]:
    report = build_report()
    if report_path is not None:
        try:
            report_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = report_path.with_suffix(report_path.suffix + ".tmp")
            tmp.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, report_path)
        except OSError:
            pass
    return report


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="硅炁产品本机验收（8 项实测）")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--report", default=str(DEFAULT_REPORT))
    args = ap.parse_args(argv)
    rep = run(report_path=Path(args.report))
    if args.json:
        print(json.dumps(rep, ensure_ascii=False, indent=2))
    else:
        print(f"{str(rep.get('status')).upper()} checks={len(rep.get('checks') or [])} failed={rep.get('failed')}")
        for c in rep.get("checks") or []:
            print(f"  [{'OK' if c['ok'] else 'FAIL'}] {c['id']}: {c['detail']}")
    return 0 if not rep.get("failed") else 1


if __name__ == "__main__":
    raise SystemExit(main())
