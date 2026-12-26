#!/usr/bin/env python3
"""治理分单一真源受控实验（ADR-0376 · 2026-09-06 评分体检）。

回答的问题：quick 巡检（22 项）会不会把 full 全检（52 项）写下的权威字段覆写/抹掉？
历史病灶：quick 与 full 轮流写同一 `latest_check.json` 与 `system_state.json` 同名
字段且无 mode 标签 → 治理分在 66 / 71 之间抖动，下游 task_planner(<80) 与
drift-lock(<60) 踩在抖动值上。

做法（只动 data/ 运行时产物，不改判分码）：
  1) 备份 `system_state.json` / `latest_check.json`
  2) 种入"full 权威快照"（governance_score=71 / check_mode=full / yellow_*）
     + "full 口径 latest_check.json 基准体"
  3) 跑一次 `governance_health_check.py --quick`
  4) 断言权威面原封不动，quick 的产物落在独立文件与独立字段

用法：
  python scripts/governance/verify_governance_single_source.py
退出码：0=全部断言通过；1=存在 FAIL（双源回潮）

注意：本脚本会留下 .bak_single_source 备份；实验无论 PASS/FAIL 都会在 finally 里
从备份还原权威面（只还原“仍是本实验合成体”的文件，若期间被真实写入刷新则保留新值），
不得把合成基准留在生产观测面上。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

BASE = Path(__file__).resolve().parents[2]
STATE = BASE / "data" / "agent_inbox" / "system_state.json"
LATEST = BASE / "data" / "governance" / "latest_check.json"
QUICK = BASE / "data" / "governance" / "latest_quick_check.json"


def _read(p: Path) -> dict:
    with open(p, "r", encoding="utf-8") as f:
        return json.load(f)


def _write(p: Path, data: dict) -> None:
    with open(p, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


# 种入体自带的不变标识（用于收尾时认出“仍是本实验的合成体”）
_SEED_TS = "2026-09-06T03:51:28.589409Z"


def _looks_like_seed(p: Path) -> bool:
    """当前内容是否仍是本实验种入的合成体。

    是 → 从备份还原；否 → 说明实验期间有真实写入，绝不能拿旧备份把它盖掉。
    """
    try:
        d = _read(p)
    except Exception:
        return False
    if d.get("timestamp") == _SEED_TS or d.get("last_governance_check") == _SEED_TS:
        return True
    return d.get("governance_score") == 71 and d.get("mode") in ("full", None) and d.get("check_mode") in ("full", None)


def _restore_from_backups() -> tuple[list[str], list[str]]:
    """把实验种入的合成值洗回去（并只洗本实验写的那局部）。"""
    restored, kept = [], []
    for p in (STATE, LATEST):
        bak = Path(str(p) + ".bak_single_source")
        if not bak.is_file():
            kept.append(f"{p.name}(无备份)")
            continue
        if not _looks_like_seed(p):
            kept.append(f"{p.name}(已被真实写入刷新→保留)")
            continue
        shutil.copy2(bak, p)
        restored.append(p.name)
    return restored, kept


def main() -> int:
    for p in (STATE, LATEST):
        if not p.exists():
            print(f"缺前置文件: {p}")
            return 2
        shutil.copy2(p, str(p) + ".bak_single_source")
    print(f"备份已存: {STATE}.bak_single_source / {LATEST}.bak_single_source")
    try:
        return _run_experiment()
    finally:
        # 受控实验不得把合成值留在生产观测面上：种入的 mode=full/score=71 曾因“无 trace 且顶掉真值”
        # 被误判成「旧码 daemon 混写」（ADR-0376 L5→L19 自纠），而 71<80 会被 task_planner 当真值读。
        restored, kept = _restore_from_backups()
        print("已还原权威面（实验不留合成基准）:", ", ".join(restored) or "无")
        if kept:
            print("未还原（保护真实写入/无备份）:", ", ".join(kept))


def _run_experiment() -> int:
    old = _read(STATE)
    print("备份内 governance_score:", old.get("governance_score"))

    authoritative = dict(old)
    authoritative.update(
        {
            "governance_score": 71,
            "check_mode": "full",
            "last_governance_check": "2026-09-06T03:51:28.589409Z",
            "yellow_blocking_count": 0,
            "yellow_observational_count": 7,
            "yellow_strategy": "observation_only",
        }
    )
    authoritative.pop("governance_score_quick", None)
    _write(STATE, authoritative)
    print("已写入伪 full 权威快照 governance_score=71")

    # 种 full 口径基准体：上一轮残留的 quick 体必须先洗掉，
    # 否则实验只能证明"本次没写"，证明不了"旧体不被覆写"。
    seed = _read(LATEST)
    seed.update({"mode": "full", "governance_score": 71, "total_checks": 52})
    seed["timestamp"] = "2026-09-06T03:51:28.589409Z"
    _write(LATEST, seed)
    print("已向 latest_check.json 种入 mode=full / score=71 基准体")

    env = dict(os.environ, SIQQIS_WRITER_ID="verify_governance_single_source", PYTHONIOENCODING="utf-8")
    r = subprocess.run(
        [sys.executable, str(BASE / "scripts" / "governance" / "governance_health_check.py"), "--quick", "--json"],
        cwd=str(BASE),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=600,
        env=env,
    )
    print("quick rc=", r.returncode, "stderr尾部:", (r.stderr or "")[-160:])

    after = _read(STATE)
    checks = [
        ("governance_score 仍为 71（未被 quick 覆写/抹掉）", after.get("governance_score") == 71),
        ("check_mode 仍为 full", after.get("check_mode") == "full"),
        ("yellow_blocking_count 保留", after.get("yellow_blocking_count") is not None),
        ("quick 分数写入 governance_score_quick", isinstance(after.get("governance_score_quick"), (int, float))),
        ("latest_quick_check.json 存在", QUICK.exists()),
    ]
    if QUICK.exists():
        checks.append(("latest_quick_check.json 是 quick 口径", _read(QUICK).get("mode") == "quick"))
    lc = _read(LATEST)
    checks.append(("latest_check.json 仍为 full 口径（未被 quick 覆写）", lc.get("mode") == "full"))
    checks.append(("latest_check.json 分数仍为 71", lc.get("governance_score") == 71))

    for label, ok in checks:
        print(("  PASS " if ok else "  FAIL "), label)
    print("after:", {k: after.get(k) for k in ("governance_score", "governance_score_quick", "check_mode")})
    print("latest_check.json mode/score:", lc.get("mode"), lc.get("governance_score"))
    all_pass = all(ok for _, ok in checks)
    print("ALL PASS" if all_pass else "存在 FAIL（双源回潮）")
    return 0 if all_pass else 1


if __name__ == "__main__":
    sys.exit(main())
