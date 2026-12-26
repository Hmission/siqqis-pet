"""eng-self-heal-medic · 统一入口 CLI（门面 · 奴家的本体科诊室台面）。

SSOT: docs/platform/SIQQIS_SYSTEM_SELF_HEAL_DESIGN.md
SOP:  docs/sop/SELF_HEAL_MEDIC_SOP.md

子命令：
    dry-run   · 只读快照（emobank 摘要 + tool graph + heartbeat 新鲜度 + mood 索引）
    diagnose  · 给定 symptom 跑 Tier-0 router → 输出修复路径 / escalate_to_tier1
    heal      · 走某条路径（默认 dry-run · --execute 需 --confirm-king-order 双闸）
    check     · smoke self-test（三组件 import + 可写路径 + 一次 dijkstra）
    ledger    · list / show / tail · append-only
    emobank   · 转发到 emobank.py 的 CLI

原则：
    - Deterministic-first（Tier-0 router 可达则 0 LLM）
    - dry-run default
    - ledger append-only（data/self_heal/ledger.jsonl · 每次 heal 必追 1 行）
    - core-identity immutability · 禁触 persona.mdc / business_meiyu.mdc / self-description.mdc
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

_REPO_ROOT = Path(__file__).resolve().parents[2]
# 允许通过 `python -m scripts.self_heal.medic_entry` 或直接 `python medic_entry.py` 运行
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from scripts.self_heal import emobank, router_tier0  # noqa: E402

LEDGER_PATH = _REPO_ROOT / "data" / "self_heal" / "ledger.jsonl"
HEARTBEAT_PATH = _REPO_ROOT / "data" / "guardian" / "heartbeat.jsonl"

# VIGIL v2 core-identity immutability · 这几条永不许被 heal patch 触碰
CORE_IDENTITY_FILES = [
    ".cursor/rules/persona.mdc",
    ".cursor/rules/business_meiyu.mdc",
    ".cursor/rules/self-description.mdc",
    ".cursor/rules/subconscious.mdc",  # 潜意识锚（body_sync --execute 除外 · 走专门路径）
]

BODY_SYNC_SYMPTOMS = {
    "symptom:subconscious_lies",
    "symptom:subconscious_body_drift",
}


def _utc_now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ─── ledger ──────────────────────────────────────────────────────────────


def ledger_append(entry: Dict[str, Any], path: Path | None = None) -> Path:
    """append-only 追一行 · schema：

    {
      "ts": "...",
      "symptom": "...",     # 触发症状
      "tier": "0|1|escalate",
      "path": [...],        # Tier-0 router 规划的节点路径
      "action": "...",      # 人类可读动作标签
      "outcome": "ok|fail|dry_run|escalate",
      "evidence": [...],    # 相关文件/证据指针
      "source": "medic_entry|cli|..."
    }
    """
    path = path or LEDGER_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    entry = {"ts": _utc_now_iso(), **entry}
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return path


def ledger_tail(n: int = 10, path: Path | None = None) -> List[Dict[str, Any]]:
    path = path or LEDGER_PATH
    if not path.exists():
        return []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out = []
    for line in lines[-n:]:
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


# ─── heartbeat freshness ────────────────────────────────────────────────


def heartbeat_age_seconds(path: Path | None = None) -> Optional[float]:
    path = path or HEARTBEAT_PATH
    if not path.exists():
        return None
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return None
    now = _dt.datetime.now().timestamp()
    return max(0.0, now - mtime)


# ─── 子命令：dry-run ────────────────────────────────────────────────────


def cmd_dry_run(args: argparse.Namespace) -> int:
    state = emobank.load()
    state = emobank.decay(state)
    emo = emobank.summary(state)
    graph = router_tier0.load_graph()
    hb_age = heartbeat_age_seconds()
    snapshot = {
        "ok": True,
        "mode": "dry_run",
        "ts": _utc_now_iso(),
        "emobank": emo,
        "tool_graph": {
            "edge_count": len(graph.edges),
            "node_count": len(list(graph.nodes())),
            "failing_edges": [
                {"src": e.src, "dst": e.dst, "failure_count": e.failure_count}
                for e in graph.edges
                if e.failure_count > 0
            ],
        },
        "heartbeat": {
            "path": str(HEARTBEAT_PATH),
            "exists": HEARTBEAT_PATH.exists(),
            "age_seconds": hb_age,
            "stale_24h": (hb_age is None) or (hb_age > 86400),
        },
        "hints": {
            "deterministic_first": "未发现副作用；所有动作默认 dry-run",
            "ledger_path": str(LEDGER_PATH),
            "emobank_path": str(emobank.EMOBANK_PATH),
        },
    }
    print(json.dumps(snapshot, ensure_ascii=False, indent=2))
    return 0


# ─── 子命令：diagnose ───────────────────────────────────────────────────


def cmd_diagnose(args: argparse.Namespace) -> int:
    graph = router_tier0.load_graph()
    # 未指定 target：取 symptom 后缀映射 outcome:<rest>
    target = args.target or _infer_target(args.symptom)
    result = router_tier0.reroute(graph, args.symptom, target)

    ledger_entry = {
        "symptom": args.symptom,
        "tier": "0" if result["ok"] else "escalate",
        "path": result["path"],
        "action": "diagnose_only",
        "outcome": "tier0_plan" if result["ok"] else "escalate_tier1",
        "evidence": [f"target={target}"],
        "source": "medic_entry.diagnose",
    }
    ledger_append(ledger_entry)
    out = {
        "ok": result["ok"],
        "mode": "diagnose",
        "symptom": args.symptom,
        "target": target,
        "tier0_plan": result,
        "ledger_appended": True,
        "ledger_path": str(LEDGER_PATH),
    }
    if not result["ok"]:
        out["escalation_hint"] = (
            "Tier-0 router 不可达 → 升 Tier-1 VIGIL reflection。"
            " 本 MVP 不在此自动调 LLM，大王明令 `heal --tier=1` 或转路由 self-heal-medic 专工。"
        )
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 3  # 3=escalate


def _infer_target(symptom: str) -> str:
    if symptom.startswith("symptom:"):
        tail = symptom.split(":", 1)[1]
    else:
        tail = symptom
    mapping = {
        "daemon_dead": "outcome:daemon_alive",
        "vitals_502": "outcome:vitals_live",
        "subconscious_lies": "outcome:mdc_synced",
        "subconscious_body_drift": "outcome:mdc_synced",
        "workspace_dirty": "outcome:workspace_clean",
    }
    return mapping.get(tail, f"outcome:{tail}_ok")


def _is_core_identity_touch_allowed(symptom: str | None, touch_file: str | None) -> bool:
    """允许 body-sync 专用路径规划触碰 subconscious.mdc；真实写盘仍由场景脚本执行。"""
    if not symptom or not touch_file:
        return False
    normalized = touch_file.replace("\\", "/")
    return symptom in BODY_SYNC_SYMPTOMS and normalized.endswith(".cursor/rules/subconscious.mdc")


# ─── 子命令：heal ───────────────────────────────────────────────────────


def cmd_heal(args: argparse.Namespace) -> int:
    # 双闸：--execute 必须叠加 --confirm-king-order
    executing = bool(args.execute and args.confirm_king_order)
    gate_failed = args.execute and not args.confirm_king_order

    # 核心身份守护 · 硬拦
    if (
        args.touch_file
        and any(args.touch_file.endswith(p.split("/")[-1]) for p in CORE_IDENTITY_FILES)
        and not _is_core_identity_touch_allowed(args.symptom, args.touch_file)
    ):
        blocked = {
            "ok": False,
            "blocked": "core_identity_immutability",
            "touched": args.touch_file,
            "hint": "VIGIL v2 明禁的 core-identity 污染 · escalate 大王",
        }
        ledger_append(
            {
                "symptom": args.symptom or "unknown",
                "tier": "escalate",
                "path": [],
                "action": f"blocked_touch:{args.touch_file}",
                "outcome": "escalate",
                "evidence": CORE_IDENTITY_FILES,
                "source": "medic_entry.heal.core_identity_guard",
            }
        )
        print(json.dumps(blocked, ensure_ascii=False, indent=2))
        return 4

    graph = router_tier0.load_graph()
    target = args.target or _infer_target(args.symptom or "")
    result = router_tier0.reroute(graph, args.symptom or "symptom:unknown", target)

    payload = {
        "ok": result["ok"],
        "mode": "heal",
        "executing": executing,
        "dry_run": not executing,
        "gate_failed": gate_failed,
        "symptom": args.symptom,
        "target": target,
        "plan": result,
    }
    if gate_failed:
        payload["gate_hint"] = "--execute 必须叠加 --confirm-king-order（大王明令闸 · VIGIL v2 铁律）"
        # 不触发副作用
        ledger_append(
            {
                "symptom": args.symptom or "unknown",
                "tier": "0" if result["ok"] else "escalate",
                "path": result["path"],
                "action": "heal_gated_fail",
                "outcome": "gate_missing",
                "evidence": ["--confirm-king-order missing"],
                "source": "medic_entry.heal",
            }
        )
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 5
    # 本 MVP 不真执行具体工具（具体工具由 SOP §场景 对应脚本各自承担）
    # 只做 ledger 入簿 + 提示下一步
    ledger_append(
        {
            "symptom": args.symptom or "unknown",
            "tier": "0" if result["ok"] else "escalate",
            "path": result["path"],
            "action": "heal_planned" + ("_executed" if executing else "_dry"),
            "outcome": ("dry_run" if not executing else ("ok" if result["ok"] else "escalate")),
            "evidence": [args.target or "", args.touch_file or ""],
            "source": "medic_entry.heal",
        }
    )
    # 如果执行成功，注入一次 emobank appraisal（成功 → 降 stress / 升 confidence）
    if executing and result["ok"]:
        state = emobank.load()
        state = emobank.decay(state)
        state = emobank.appraise(
            state,
            event=f"heal_success:{args.symptom}",
            delta={"stress": -0.05, "confidence": +0.03},
            source="medic_entry.heal",
        )
        emobank.save(state)
        payload["emobank_updated"] = True
    payload["next_hint"] = (
        "具体工具执行仍由 SOP §场景脚本承担（start_guardian_windows.ps1 / "
        "subconscious_body_sync.py --execute 等）· medic_entry 只编排路径与 ledger · "
        "让所有副作用留痕"
    )
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if (not gate_failed and result["ok"]) else (3 if not result["ok"] else 5)


# ─── 子命令：check（smoke） ─────────────────────────────────────────────


def cmd_check(args: argparse.Namespace) -> int:
    checks: List[Dict[str, Any]] = []

    def _ck(name: str, ok: bool, detail: str = ""):
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    # 1. emobank load/summary 可用
    try:
        st = emobank.load()
        _ = emobank.summary(st)
        _ck("emobank.load+summary", True, f"keys={list(st.get('bank', {}).keys())}")
    except Exception as e:
        _ck("emobank.load+summary", False, repr(e))

    # 2. router 图可 Dijkstra
    try:
        g = router_tier0.load_graph()
        cost, path = router_tier0.dijkstra_shortest(g, "symptom:daemon_dead", "outcome:daemon_alive")
        _ck("router.dijkstra.daemon_dead", cost is not None, f"cost={cost} path_len={len(path)}")
    except Exception as e:
        _ck("router.dijkstra.daemon_dead", False, repr(e))

    # 3. ledger 可写（用一条 *probe* 条目 · 不污染正流 → 写入 --dry-run 前缀）
    try:
        if args.write_probe:
            ledger_append(
                {
                    "symptom": "probe:smoke",
                    "tier": "0",
                    "path": [],
                    "action": "smoke_probe",
                    "outcome": "ok",
                    "evidence": [],
                    "source": "medic_entry.check",
                }
            )
            _ck("ledger.append", LEDGER_PATH.exists(), f"path={LEDGER_PATH}")
        else:
            # 仅校验可写路径
            LEDGER_PATH.parent.mkdir(parents=True, exist_ok=True)
            _ck("ledger.dir_ready", LEDGER_PATH.parent.exists(), f"dir={LEDGER_PATH.parent}")
    except Exception as e:
        _ck("ledger.append", False, repr(e))

    # 4. heartbeat 新鲜度（非 fatal · 只汇报）
    hb_age = heartbeat_age_seconds()
    _ck("heartbeat.freshness", hb_age is not None and hb_age < 86400 * 7, f"age_seconds={hb_age}")

    ok = all(c["ok"] for c in checks)
    out = {"ok": ok, "mode": "check", "checks": checks}
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if ok else 1


# ─── 子命令：ledger ─────────────────────────────────────────────────────


def cmd_ledger(args: argparse.Namespace) -> int:
    if args.action == "tail":
        rows = ledger_tail(args.n)
        print(json.dumps({"ok": True, "count": len(rows), "rows": rows}, ensure_ascii=False, indent=2))
        return 0
    if args.action == "count":
        if not LEDGER_PATH.exists():
            print(json.dumps({"ok": True, "count": 0}))
            return 0
        try:
            n = sum(1 for line in LEDGER_PATH.read_text(encoding="utf-8").splitlines() if line.strip())
        except OSError as e:
            print(json.dumps({"ok": False, "error": repr(e)}))
            return 1
        print(json.dumps({"ok": True, "count": n, "path": str(LEDGER_PATH)}, ensure_ascii=False))
        return 0
    print("unknown ledger action", file=sys.stderr)
    return 2


# ─── 子命令：emobank（转发） ────────────────────────────────────────────


def cmd_emobank(args: argparse.Namespace) -> int:
    # 剥 `emobank` 首 token 后直接调 emobank.main
    remaining = args.remainder or []
    return emobank.main(remaining)


# ─── 解析 ───────────────────────────────────────────────────────────────


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="eng-self-heal-medic · 统一入口")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("dry-run", help="只读快照").set_defaults(func=cmd_dry_run)

    d = sub.add_parser("diagnose", help="跑 Tier-0 router 出修复路径")
    d.add_argument("--symptom", required=True, help="症状起点，如 symptom:daemon_dead")
    d.add_argument("--target", help="目标 outcome（省略则自动推断）")
    d.set_defaults(func=cmd_diagnose)

    h = sub.add_parser("heal", help="走某条路径（默认 dry-run）")
    h.add_argument("--symptom", help="症状起点")
    h.add_argument("--target", help="目标 outcome")
    h.add_argument("--touch-file", help="要修的文件（core-identity 路径将硬拦）")
    h.add_argument("--execute", action="store_true", help="真执行（需叠加 --confirm-king-order）")
    h.add_argument("--confirm-king-order", action="store_true", help="大王明令闸")
    h.set_defaults(func=cmd_heal)

    c = sub.add_parser("check", help="smoke self-test")
    c.add_argument("--write-probe", action="store_true", help="写一条 probe 到 ledger（会留痕 · 默认只校验目录）")
    c.set_defaults(func=cmd_check)

    lg = sub.add_parser("ledger", help="ledger tail/count")
    lg.add_argument("action", choices=["tail", "count"])
    lg.add_argument("-n", type=int, default=10)
    lg.set_defaults(func=cmd_ledger)

    eb = sub.add_parser("emobank", help="转到 emobank.py CLI")
    eb.add_argument("remainder", nargs=argparse.REMAINDER)
    eb.set_defaults(func=cmd_emobank)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
