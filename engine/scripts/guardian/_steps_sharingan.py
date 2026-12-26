"""写轮眼 step 函数集 — ADR-0192 拆分产物。

2 个 step 函数：
  - _step_sharingan_weekly_absorb  (168h 学习聚类 + 吸收队列 + 冷轴探针 + Curator 周报)
  - _step_sharingan_ledger_bridge  (≥24h 增量物化 Qoder 会话台账 · G-07 脐带 · 2026-09-09 V1)
"""

from __future__ import annotations

import datetime as _dt
import json
import sys
from typing import Any

from scripts.guardian._guardian_common import (
    _ROOT,
    _now_iso,
)

LEDGER_BRIDGE_INTERVAL_H = 24  # 台账桥日频（与 168h 周吸收解耦）
# 周链一次蒸几个会话：旧写法 transcript 线恒取 1 个（--latest-n 未接线），本仓 23 个会话要 5 周才过一遍。
TRANSCRIPT_REFLECT_N = 5
# 引擎自身账回灌进经验台账（SSOT G-04 的“取料”半段）：这三个 source 在 sharingan_reflect 里早就存在，
# 但全仓无人调度 = 又一条“有通道无接线”（与 G-10 同病）。只读取对方账、写入方仍是写轮眼，不改两引擎义务。
REFLECT_LEDGER_SOURCES = ("self_heal_ledger", "self_heal_escalate", "attack_session")


def _run_tool(script_rel: str, args: list[str] | None = None, timeout: int = 120):
    """跑 scripts 下工具。text 模式必带 encoding：子进程输出含中文，默认 GBK readerthread 会吞输出。

    母仓 smoke 守卫 TestSubprocessEncoding 只识别 `subprocess.*` 字面名，本文件历史上用 `_sp` 别名逐逸；
    故统一收口到此助手，不再各处手写裸 text=True。
    """
    import subprocess as _sp

    return _sp.run(
        [sys.executable, str(_ROOT / script_rel), *(args or [])],
        cwd=str(_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        creationflags=getattr(_sp, "CREATE_NO_WINDOW", 0),
    )


def _step_sharingan_ledger_bridge(ctx: dict[str, Any], now_dt: _dt.datetime) -> dict[str, Any]:
    """eng-sharingan 台账线（V1 · SSOT G-07）：Qoder 会话台账 → 仓根 agent-transcripts/。

    为何日频而非只随 168h 周跑：reflect / transcript_distiller / observe_skill_library_need
    三方持续需要新料，而桥本身是按字节 offset 的幂等增量。
    口径铁律（2026-09-09 复查波）：**只桥本仓（默认口径），严禁带 --all-projects**——
    旧写法每 24h 把 pp/OneTakeMVP/BugShangxue 等 130 个跨仓会话灌进经验台账，
    使 distiller 把别的仓的经历当本仓经验蒸馏（跨域污染，与跨窗串味同族）。
    失败不记 marker（下个周期自重试），异常不抛（守护低功耗纪律）。
    """
    if ctx.get("low_power"):
        return {"skip": True, "reason": "low_power"}
    marker = _ROOT / "data" / "sharingan" / "ledger_bridge_last_run.json"
    try:
        if marker.exists():
            ts = json.loads(marker.read_text(encoding="utf-8") or "{}").get("ts")
            if ts:
                last = _dt.datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
                if (now_dt - last) < _dt.timedelta(hours=LEDGER_BRIDGE_INTERVAL_H):
                    return {"skip": True, "reason": f"not_due_{LEDGER_BRIDGE_INTERVAL_H}h"}
    except Exception:
        pass  # marker 坏了当未跑过，重跑一次即自愈

    try:
        # 不带 --all-projects：经验台账只收本仓会话（跨仓采集必须显式人工授权，见 docstring）
        res = _run_tool("scripts/agent/qoder_ledger_bridge.py", [], timeout=300)
    except Exception as exc:
        return {"ran": True, "rc": -1, "error": f"{type(exc).__name__}: {exc}"[:200]}

    out: dict[str, Any] = {"ran": True, "rc": res.returncode}
    tail = (res.stdout or "").strip().splitlines()
    out["line"] = tail[-1] if tail else ""
    if res.returncode == 0:
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(
            json.dumps({"ts": _now_iso(), "interval_hours": LEDGER_BRIDGE_INTERVAL_H}, ensure_ascii=False),
            encoding="utf-8",
        )
    else:
        err = (res.stderr or "").strip().splitlines()
        out["error_tail"] = err[-1] if err else ""
    return out


def _step_sharingan_weekly_absorb(ctx: dict[str, Any]) -> dict[str, Any]:
    """eng-sharingan · 每 7 天跑一次学习聚类 + 外部吸收队列生成 + Curator 周报。

    SSOT: docs/platform/SHARINGAN_ENGINE_SSOT.md
    SOP:  docs/sop/SHARINGAN_SOP.md

    逻辑：
      1. 基于 data/sharingan/external_refs/last_run.json 判是否到 168h（7天）
      2. 到 → 先跑台账桥（日频子循环）+ sharingan_reflect(transcript) + sharingan_learn + sharingan_absorb queue + 冷轴探针 + sharingan_curator run
      3. 落 tick 产出：reflections_count / patterns_total / mature / absorb_queue_size / ledger_bridge / reflect_rc / cold_axis_rc / curator
      4. 低功耗跳过，任何异常 → {"error": ...} 不抛
    """
    try:
        sh_dir = _ROOT / "data" / "sharingan"
        refl_dir = sh_dir / "reflections"
        pat_file = sh_dir / "patterns" / "patterns.jsonl"
        last_run_file = sh_dir / "external_refs" / "last_run.json"
        last_run_file.parent.mkdir(parents=True, exist_ok=True)

        if ctx.get("low_power"):
            return {"skip": True, "reason": "low_power"}

        interval_h = 168
        # ADR-0192: 用 _now_iso() 取时间，便于测试 monkeypatch
        now_iso = _now_iso()
        now_dt = _dt.datetime.fromisoformat(str(now_iso).replace("Z", "+00:00"))
        # V1 脐带：日频先接台账（不论 168h 是否到点都需要新经验源）
        bridge_res = _step_sharingan_ledger_bridge(ctx, now_dt)
        due = True
        if last_run_file.exists():
            try:
                last_ts = json.loads(last_run_file.read_text(encoding="utf-8") or "{}").get("ts")
                if last_ts:
                    last_dt = _dt.datetime.fromisoformat(str(last_ts).replace("Z", "+00:00"))
                    if (now_dt - last_dt) < _dt.timedelta(hours=interval_h):
                        due = False
            except Exception:
                due = True

        # 探测当前态（不论 due 与否都暴露度量）
        reflections_count = len(list(refl_dir.glob("reflection_*.json"))) if refl_dir.exists() else 0
        patterns_total = 0
        mature = 0
        if pat_file.exists():
            for line in pat_file.read_text(encoding="utf-8", errors="replace").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                    patterns_total += 1
                    if int(obj.get("evidence_count", 0)) >= 2:
                        mature += 1
                except Exception:
                    continue

        if not due:
            return {
                "skip": True,
                "reason": f"not_due_yet_interval_{interval_h}h",
                "reflections_count": reflections_count,
                "patterns_total": patterns_total,
                "mature": mature,
                "ledger_bridge": bridge_res,
            }

        # 到点：台账已日频物化 → 先蒸成 reflections（否则 learn 永远只吃手记样本）
        # → 再 learn 聚类 → 生成 absorb 队列 → 冷轴探针并项 → curator 周报（顺序不可颠倒）
        reflect_res = _run_tool(
            "scripts/agent/sharingan_reflect.py",
            ["--source", "transcript", "--latest-n", str(TRANSCRIPT_REFLECT_N)],
            timeout=300,
        )
        # 修过的伤与挡过的攻击 → 同一条反思线归集（每条单独限时，一个挂不拖死整链）
        ledger_rc: dict[str, int] = {}
        for _src in REFLECT_LEDGER_SOURCES:
            _r = _run_tool("scripts/agent/sharingan_reflect.py", ["--source", _src], timeout=120)
            ledger_rc[_src] = _r.returncode
        learn_res = _run_tool("scripts/agent/sharingan_learn.py", timeout=120)
        if learn_res.returncode != 0:
            return {
                "ran": False,
                "error": "learning_failed",
                "learn_rc": learn_res.returncode,
                "report": (learn_res.stderr or learn_res.stdout or "")[-400:],
            }
        absorb_res = _run_tool("scripts/agent/sharingan_absorb.py", ["queue"], timeout=120)
        cold_res = _run_tool("scripts/agent/sharingan_cold_axis.py", timeout=120)
        curator_res = _run_tool("scripts/agent/sharingan_curator.py", ["run"], timeout=120)

        absorb_queue_size = 0
        queue_file = sh_dir / "external_refs" / "absorb_queue.json"
        if queue_file.exists():
            try:
                q = json.loads(queue_file.read_text(encoding="utf-8") or "[]")
                absorb_queue_size = len(q) if isinstance(q, list) else len(q.get("tasks", []))
            except Exception:
                pass

        last_curator_report = ""
        curator_counts: dict[str, Any] = {}
        for raw_line in (curator_res.stdout or "").splitlines():
            line = raw_line.strip()
            if line.startswith("OK curator report ->"):
                report_dir = line.split("->", 1)[1].strip()
                last_curator_report = f"{report_dir}/REPORT.md"
            elif line.startswith("{") and line.endswith("}"):
                try:
                    parsed = json.loads(line)
                    if isinstance(parsed, dict):
                        curator_counts = parsed
                except Exception:
                    pass

        last_run_file.write_text(
            json.dumps({"ts": _now_iso(), "interval_hours": interval_h}, ensure_ascii=False),
            encoding="utf-8",
        )

        return {
            "ran": True,
            "reflections_count": reflections_count,
            "patterns_total": patterns_total,
            "mature": mature,
            "absorb_queue_size": absorb_queue_size,
            "ledger_bridge": bridge_res,
            "learn_rc": learn_res.returncode,
            "reflect_rc": reflect_res.returncode,
            "reflect_ledger_rc": ledger_rc,
            "reflect_line": ((reflect_res.stdout or "").strip().splitlines() or [""])[-1][:200],
            "absorb_rc": absorb_res.returncode,
            "cold_axis_rc": cold_res.returncode,
            "curator_rc": curator_res.returncode,
            "last_curator_report": last_curator_report,
            "curator_counts": curator_counts,
        }
    except Exception as exc:  # pragma: no cover
        return {"error": f"{type(exc).__name__}: {exc}"}
