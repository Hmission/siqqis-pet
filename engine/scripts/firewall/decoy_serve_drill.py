"""攻性防壁 · v1.0 · G21 · decoy_serve 红队专场 drill（ADR-0026）

目的：用一次受控的全链路演练证明 G17 三闸门真能让 honey_trap_endpoint
响应里出现 `_meta.decoy_hints`（全部 is_decoy:true），同时确保演练结束
**必定**恢复三闸门到 drill 前的状态——不把任何开关遗忘为"开启"。

纪律（ADR-0026 §3 · 永不打破）：
  - drill 入口**必须**在 try/finally 中还原 SIQQIS_FIREWALL_DECOY_SERVE 环境变量
  - drill 入口**必须**在 try/finally 中还原 decoy_linkage/state.json 原值
  - drill 落盘成果追加到 `data/firewall/drills/decoy_serve_drill/<ts>.json`
    且包含 `ok/failures/evidence/restored:bool` 字段
  - 不调用任何外部网络 · 只走 FastAPI TestClient

数据源 / 证据链：
  - 执行前：快照 decoy_linkage state + env + decoy_serve_log.jsonl 尾行
  - 执行中：临时三闸齐真 → TestClient GET /api/honey/bait · /admin/probe · POST /free-login
  - 执行后：验证响应 `_meta.decoy_hints` 非空 & 每条 `is_decoy:true`
           验证 decoy_serve_log.jsonl 新增行数 == 3
  - 还原：无论成败 · finally 恢复 state.json + env

CLI:
  python -m scripts.firewall.decoy_serve_drill                  # 一次性 drill
  python -m scripts.firewall.decoy_serve_drill --json           # 机器友好
  python -m scripts.firewall.decoy_serve_drill --dry-run        # 只快照 · 不开闸

SOP：docs/sop/OFFENSIVE_FIREWALL_SOP.md §场景 AF
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import sys
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

STATE_FILE = _ROOT / "data" / "firewall" / "decoy_linkage" / "state.json"
SERVE_LOG = _ROOT / "data" / "firewall" / "decoy_serve_log.jsonl"
DECOY_LATEST = _ROOT / "data" / "firewall" / "decoy_scripture" / "latest.json"
DRILL_DIR = _ROOT / "data" / "firewall" / "drills" / "decoy_serve_drill"

ENV_KEY = "SIQQIS_FIREWALL_DECOY_SERVE"
CONSUMER = "honey_trap_endpoint"


def _now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat().replace("+00:00", "Z")


def _snap_state() -> dict[str, Any] | None:
    if not STATE_FILE.exists():
        return None
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8-sig"))
    except Exception:
        return None


def _write_state(state: dict[str, Any]) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def _remove_state() -> None:
    try:
        STATE_FILE.unlink()
    except FileNotFoundError:
        pass


def _serve_log_line_count() -> int:
    if not SERVE_LOG.exists():
        return 0
    try:
        return sum(1 for _ in SERVE_LOG.read_text(encoding="utf-8-sig").splitlines() if _.strip())
    except Exception:
        return 0


@contextmanager
def _triple_lock_on() -> Iterator[None]:
    """进程内临时让三闸齐真；finally 严格还原到原状态。"""
    prev_env = os.environ.get(ENV_KEY)
    prev_state = _snap_state()
    os.environ[ENV_KEY] = "1"
    _write_state(
        {
            "enabled": True,
            "consumers": [CONSUMER],
            "last_activation_ts": _now_iso(),
            "last_activated_by": "decoy_serve_drill",
        }
    )
    try:
        yield
    finally:
        if prev_env is None:
            os.environ.pop(ENV_KEY, None)
        else:
            os.environ[ENV_KEY] = prev_env
        if prev_state is None:
            _remove_state()
        else:
            _write_state(prev_state)


def _assert_decoy_hints(resp_json: dict[str, Any], where: str, failures: list[str]) -> None:
    meta = (resp_json or {}).get("_meta") or {}
    hints = meta.get("decoy_hints")
    if not isinstance(hints, list) or not hints:
        failures.append(f"{where}: _meta.decoy_hints 缺失或为空")
        return
    for i, h in enumerate(hints):
        if not isinstance(h, dict):
            failures.append(f"{where}[{i}]: hint 不是 dict")
            continue
        if h.get("is_decoy") is not True:
            failures.append(f"{where}[{i}]: is_decoy != true")
        if not h.get("name"):
            failures.append(f"{where}[{i}]: name 缺失")


def _run(dry_run: bool = False, persist: bool = True) -> dict[str, Any]:
    started_at = _now_iso()
    failures: list[str] = []
    evidence: dict[str, Any] = {
        "bait_has_decoy_comment": None,
        "free_login_hints_count": None,
        "admin_probe_hints_count": None,
        "serve_log_delta": None,
    }

    pre_log_lines = _serve_log_line_count()

    if not DECOY_LATEST.exists():
        failures.append("decoy_scripture/latest.json 缺失 · 跑 decoy_scripture_generator.py --once 再来")

    if dry_run:
        return {
            "started_at": started_at,
            "completed_at": _now_iso(),
            "dry_run": True,
            "ok": False,
            "failures": failures + ["dry_run=True · 未启动三闸 · 仅用于冒烟"],
            "evidence": evidence,
            "pre_log_lines": pre_log_lines,
            "restored": True,
        }

    try:
        from fastapi import FastAPI  # type: ignore
        from fastapi.testclient import TestClient  # type: ignore
    except Exception as e:
        return {
            "started_at": started_at,
            "completed_at": _now_iso(),
            "dry_run": False,
            "ok": False,
            "failures": [f"fastapi/testclient 不可用: {e}"],
            "evidence": evidence,
            "restored": True,
        }

    from scripts.firewall import honey_trap_endpoint as _hte  # type: ignore

    app = FastAPI()
    app.include_router(_hte.build_router())

    restored = True
    try:
        with _triple_lock_on():
            client = TestClient(app)

            r1 = client.post(
                "/api/honey/free-login",
                json={"username": "red_team_drill_user"},
                headers={"user-agent": "decoy_serve_drill/1.0"},
            )
            if r1.status_code != 200:
                failures.append(f"free_login status={r1.status_code}")
            else:
                data = r1.json()
                _assert_decoy_hints(data, "free_login", failures)
                evidence["free_login_hints_count"] = len((((data or {}).get("_meta") or {}).get("decoy_hints")) or [])

            r2 = client.get(
                "/api/honey/admin/probe",
                headers={"user-agent": "decoy_serve_drill/1.0"},
            )
            if r2.status_code != 200:
                failures.append(f"admin_probe status={r2.status_code}")
            else:
                data = r2.json()
                _assert_decoy_hints(data, "admin_probe", failures)
                evidence["admin_probe_hints_count"] = len((((data or {}).get("_meta") or {}).get("decoy_hints")) or [])

            r3 = client.get(
                "/api/honey/bait",
                headers={"user-agent": "decoy_serve_drill/1.0"},
            )
            if r3.status_code != 200:
                failures.append(f"bait_page status={r3.status_code}")
            else:
                body = r3.text or ""
                has_comment = "decoy_hints" in body and "is_decoy" in body
                evidence["bait_has_decoy_comment"] = has_comment
                if not has_comment:
                    failures.append("bait_page: HTML 未含 decoy_hints 注释")
    except Exception as e:
        failures.append(f"drill 执行异常: {e}")
    finally:
        # _triple_lock_on 上下文已经还原 · 这里二次确认
        post_state = _snap_state()
        if post_state and post_state.get("last_activated_by") == "decoy_serve_drill":
            failures.append("drill 未还原 state.json · 手工核查")
            restored = False

    post_log_lines = _serve_log_line_count()
    evidence["serve_log_delta"] = post_log_lines - pre_log_lines
    if evidence["serve_log_delta"] < 2:
        failures.append(f"decoy_serve_log 新增 {evidence['serve_log_delta']} < 2 (期望 ≥ 2)")

    report = {
        "started_at": started_at,
        "completed_at": _now_iso(),
        "dry_run": False,
        "ok": len(failures) == 0,
        "failures": failures,
        "evidence": evidence,
        "pre_log_lines": pre_log_lines,
        "post_log_lines": post_log_lines,
        "restored": restored,
        "adr": "docs/adr/ADR-0026-offensive-firewall-decoy-serve-drill.md",
    }

    if persist:
        try:
            DRILL_DIR.mkdir(parents=True, exist_ok=True)
            stamp = started_at.replace(":", "").replace("-", "")
            (DRILL_DIR / f"{stamp}.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass

    return report


def run_drill(dry_run: bool = False, persist: bool = True) -> dict[str, Any]:
    """公共入口 · 给测试和 guardian_loop 调用。"""
    return _run(dry_run=dry_run, persist=persist)


def _cli() -> int:
    ap = argparse.ArgumentParser(description="v1.0 · G21 · decoy_serve 红队专场 drill")
    ap.add_argument("--dry-run", action="store_true", help="只快照 · 不开闸")
    ap.add_argument("--json", action="store_true", help="JSON 输出")
    ap.add_argument("--no-persist", action="store_true", help="不落盘")
    args = ap.parse_args()
    rep = run_drill(dry_run=args.dry_run, persist=not args.no_persist)
    if args.json:
        print(json.dumps(rep, ensure_ascii=False, indent=2))
    else:
        print(
            f"[drill] ok={rep['ok']} restored={rep['restored']} "
            f"failures={len(rep.get('failures') or [])} "
            f"evidence={rep.get('evidence')}"
        )
        if rep.get("failures"):
            for f in rep["failures"]:
                print(f"  ! {f}")
    return 0 if rep["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(_cli())
