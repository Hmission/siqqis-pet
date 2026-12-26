#!/usr/bin/env python3
"""eng-sharingan · 反思线 v0.1 · LLM-free 结构化反思

SSOT: docs/platform/SHARINGAN_ENGINE_SSOT.md
SOP:  docs/sop/SHARINGAN_SOP.md
Schema: data/sharingan/sharingan.schema.json

用法：
  python scripts/agent/sharingan_reflect.py --source transcript --latest
  python scripts/agent/sharingan_reflect.py --source rule_draft --path docs/proposals/rule_drafts/draft_X.md
  python scripts/agent/sharingan_reflect.py --source self_heal_ledger --latest-n 3

设计：
  · Actor / Evaluator / Reflector 三角色由独立 pure-python 函数承担（零 LLM）
  · Evaluator 走独立 raw metrics（file_ref/commit_sha/failure_count），满足 GVU SNR(V)>SNR(G)
  · 异常捕获 · 绝不抛错影响主流程
"""

from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional
# Windows 管道/PowerShell 重定向下 stdout 回落 GBK，打印 ✅/❌/🔒/↔ 等字符即 UnicodeEncodeError；
# 本脚本判成败只信退出码 → 崩溃会把全绿伪装成失败（家规先例: safe_stage.py / hook_health.py /
# check_code_norms.py）。自含导入 + 异常不抛：补保护绝不反碎宿主脚本。
try:
    import sys as _siqqis_core_guard_sys
    for _siqqis_core_guard_s in (_siqqis_core_guard_sys.stdout, _siqqis_core_guard_sys.stderr):
        if hasattr(_siqqis_core_guard_s, "reconfigure"):
            _siqqis_core_guard_s.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = Path(__file__).resolve().parents[2]
REFL_DIR = ROOT / "data" / "sharingan" / "reflections"
SELF_HEAL_LEDGER = ROOT / "data" / "self_heal" / "ledger.jsonl"
ATTACK_SESSIONS = ROOT / "data" / "firewall" / "attack_sessions.jsonl"
BRIDGE_TEST_RESULTS = ROOT / "data" / "bridge_test_results"
BRIDGE_INJECT_AUDIT = ROOT / "data" / "bridge_inject_audit.jsonl"
TRANSCRIPTS = Path(os.environ.get("AGENT_TRANSCRIPTS_ROOT") or ROOT / "agent-transcripts")

CORE_IDENTITY = {
    ".cursor/rules/persona.mdc",
    ".cursor/rules/business_meiyu.mdc",
    ".cursor/rules/self-description.mdc",
    ".cursor/rules/subconscious.mdc",
}

CORRECTION_SIGNALS = re.compile(
    r"(跑偏|又错|错了|漏掉|漏了|忘了|我笑了|哭笑|不是这|不是我|不对|"
    r"回到了|又回到|重新来|重来|脑补|瞎猜|胡编|自己加戏|"
    r"停下|停手|别再|没按|没有按|没听|不行|重做|重新想)"
)
FAILURE_SIGNALS = re.compile(
    r"(Traceback|SyntaxError|error:|FAIL|AssertionError|ImportError|"
    r"fatal:|command not found|permission denied|conflict)"
)


def _utc_now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _mk_id() -> str:
    ts = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    h = hashlib.sha1(os.urandom(16)).hexdigest()[:8]
    return f"{ts}_{h}"


def actor_extract(text: str, source_ref: str) -> Dict[str, Any]:
    lines = text.splitlines()
    corrections = [l.strip() for l in lines if CORRECTION_SIGNALS.search(l)]
    failures = [l.strip() for l in lines if FAILURE_SIGNALS.search(l)]
    return {
        "source_ref": source_ref,
        "correction_hits": corrections[:5],
        "failure_hits": failures[:5],
        "line_count": len(lines),
    }


def evaluator_score(actor_out: Dict[str, Any], text: str) -> Dict[str, Any]:
    cc = len(actor_out.get("correction_hits") or [])
    fc = len(actor_out.get("failure_hits") or [])
    has_file = bool(re.search(r"\.(py|mdc|md|json|js|ts|css)\b", text))
    has_sha = bool(re.search(r"\b[0-9a-f]{7,40}\b", text))
    specificity = min(5, (2 if has_file else 0) + (2 if has_sha else 0) + (1 if fc else 0))
    actionability = min(5, (1 if cc else 0) + (2 if fc else 0) + (2 if has_file else 0))
    return {
        "specificity": specificity,
        "actionability": actionability,
        "novelty": 3,
        "conflict_score": 0,
    }


def reflector_synthesize(actor_out: Dict[str, Any], scores: Dict[str, Any]) -> Dict[str, Any]:
    """Reflector 角色 · 2026-09-17 P0 根因修正。

    旧版把原文首条直接拼进 thorns 与 candidate_topic（`…条：{hit[:120]}`），
    与 `_is_raw_dump_topic` 形态门正面对撞 ⇒ 凡有纠偏/失败信号的会话 100% 被自己的门拒
    （实测 written=0/5 rc=3，学习线断粮）。现改为：
      · thorns / candidate_topic 只出「<类别> N 条/次」人话短句（learn 聚类可复用）
      · 原文首条证据落 topic_evidence（保证据，不进主题通道）
    """
    roses: List[str] = []
    buds: List[str] = []
    thorns: List[str] = []
    evidence: List[str] = []
    if not actor_out["correction_hits"] and not actor_out["failure_hits"]:
        roses.append("本窗口零纠偏零失败 · 主线跑通")
    if actor_out["failure_hits"]:
        thorns.append(f"工具/命令失败 {len(actor_out['failure_hits'])} 条")
        evidence.append(str(actor_out["failure_hits"][0])[:200])
    if actor_out["correction_hits"]:
        thorns.append(f"大王纠偏 {len(actor_out['correction_hits'])} 次")
        evidence.append(str(actor_out["correction_hits"][0])[:200])
    if scores["specificity"] >= 4 and scores["actionability"] >= 4:
        buds.append("证据完整 · 可进入 learn → promote 流程")
    if thorns:
        topic = thorns[0][:80]
    elif buds:
        topic = buds[0][:80]
    else:
        topic = "本窗口无显著信号"
    return {
        "rbt": {"roses": roses, "buds": buds, "thorns": thorns},
        "candidate_topic": topic,
        "topic_evidence": evidence,
    }


# 拒写标记：JSON/代码残渣的结构字符。含 '\\' 是因 json.dumps 转义后的路径/换行必带反斜杠；
# 旧版只认 '{"' / '\"role\"'，主题先 [:80] 截断恰好切掉标记时门会放行（09-17 实测漏料）。
_RAW_DUMP_MARKS = ('{', '}', '"', "\\", "\n")


def _is_raw_dump_topic(topic: str) -> bool:
    """形态门：candidate_topic 必须是“人话主题”，不是原文转储。

    2026-09-09 复查波实跑抓到：transcript 线曾产出 topic=`工具/命令失败 5 条：{"role": "assistant"...`
    并直接进入 learn 聚类 → promote ready（唯一一条）。旧行为下“恒 0”不是安全，
    是质量门根本没建。按形态门拒写（不调阈值、不在下游打字符串补丁）。
    2026-09-17 双向修正：
      a) 生成器侧根因见 `reflector_synthesize`（不再把原文拼进主题）；
      b) 门自身加固：旧标记 ('{"', '"role"', …) 会被主题 [:80] 截断切掉而从缝里漏过
         （实测 09-12 一条残渣主题靠截断洗白进面）→ 改按结构字符判定，截断不再能洗白。
    """
    t = (topic or "").strip()
    if not t or len(t) > 160:
        return True
    return any(mark in t for mark in _RAW_DUMP_MARKS)


def load_transcript_sessions(latest_n: int = 1, limit_bytes: int = 200_000) -> list[tuple[str, str]]:
    """按 mtime 取最近 latest_n 个已物化会话目录，逐个返回 (输入文本, 来源标记)。

    2026-09-09 复查波：`--latest-n` 旧写法只被 self_heal 线使用，transcript 线恒取 1 个会话
    → 周链一周只蒸 1 条反思，本仓 23 个会话得 5 周才过一遍（V1 台账脐带下半截堵着）。
    本函数把**已有旗标**接到 transcript 线，不新增参数面。
    """
    if not TRANSCRIPTS.exists():
        return []
    out: list[tuple[str, str]] = []
    convos = sorted(TRANSCRIPTS.glob("*"), key=lambda p: p.stat().st_mtime, reverse=True)
    for convo_dir in convos:
        if len(out) >= max(1, int(latest_n or 1)):
            break
        if not convo_dir.is_dir():
            continue
        jsonl = convo_dir / f"{convo_dir.name}.jsonl"
        if not jsonl.exists():
            continue
        try:
            with jsonl.open("r", encoding="utf-8", errors="replace") as f:
                f.seek(0, 2)
                size = f.tell()
                f.seek(max(0, size - limit_bytes))
                data = f.read()
        except OSError:
            continue
        if data.strip():
            out.append((data, f"transcript:{convo_dir.name}"))
    return out


def load_transcript_latest(limit_bytes: int = 200_000) -> tuple[str, str]:
    if not TRANSCRIPTS.exists():
        return ("", "transcripts_not_found")
    convos = sorted(TRANSCRIPTS.glob("*"), key=lambda p: p.stat().st_mtime, reverse=True)
    for convo_dir in convos[:3]:
        if not convo_dir.is_dir():
            continue
        jsonl = convo_dir / f"{convo_dir.name}.jsonl"
        if jsonl.exists():
            with jsonl.open("r", encoding="utf-8", errors="replace") as f:
                f.seek(0, 2)
                size = f.tell()
                f.seek(max(0, size - limit_bytes))
                data = f.read()
            return (data, f"transcript:{convo_dir.name}")
    return ("", "transcripts_empty")


def load_rule_draft(path: Path) -> tuple[str, str]:
    if not path.exists():
        return ("", f"draft_not_found:{path}")
    return (path.read_text(encoding="utf-8", errors="replace"), f"rule_draft:{path.name}")


def load_self_heal_tail(n: int) -> tuple[str, str]:
    if not SELF_HEAL_LEDGER.exists():
        return ("", "ledger_not_found")
    lines = SELF_HEAL_LEDGER.read_text(encoding="utf-8", errors="replace").splitlines()
    tail = "\n".join(lines[-n:])
    return (tail, f"self_heal_ledger:tail{n}")


def _parse_ts_any(ts: str) -> _dt.datetime | None:
    try:
        return _dt.datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except Exception:
        return None


def load_self_heal_escalates(window_hours: float = 24 * 7) -> tuple[str, str]:
    """W3 · 最近 window 内疑似未闭环 / 需上报的 ledger 行（outcome 或 action 含 ESCALATE 等）。"""
    if not SELF_HEAL_LEDGER.exists():
        return ("", "ledger_not_found")
    now = _dt.datetime.now(_dt.timezone.utc)
    cutoff = now - _dt.timedelta(hours=window_hours)
    picked: List[Dict[str, Any]] = []
    for line in SELF_HEAL_LEDGER.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            o = json.loads(line)
        except Exception:
            continue
        ts = _parse_ts_any(str(o.get("ts", "")))
        if ts is None or ts < cutoff:
            continue
        outcome = str(o.get("outcome", "")).upper()
        action = str(o.get("action", "")).upper()
        tier = str(o.get("tier", "")).upper()
        if "ESCALATE" in outcome or "ESCALATE" in action or "ESCALATE" in tier:
            picked.append(o)
        elif outcome in ("OPEN", "UNRESOLVED", "PENDING", "FAIL", "FAILED"):
            picked.append(o)
    if not picked:
        return ("", f"self_heal:no_escalate_in_{window_hours}h")
    lines = [json.dumps(x, ensure_ascii=False)[:800] for x in picked[:25]]
    body = "self_heal ledger signals (escalate / pending):\n" + "\n---\n".join(lines)
    return (body, f"self_heal:escalate_rows_{len(picked)}")


def load_attack_session_escapes(window_hours: float = 24 * 7) -> tuple[str, str]:
    """W3 · 最近 window 内 misled=false 的攻性防壁会话（攻击方未被误导）· 供反思。"""
    sys.path.insert(0, str(ROOT))
    from scripts.firewall.attack_sessions import iter_sessions  # noqa: E402

    if not ATTACK_SESSIONS.exists():
        return ("", "attack_sessions_ledger_not_found")
    now = _dt.datetime.now(_dt.timezone.utc)
    win = window_hours * 3600.0
    out_rows: List[Dict[str, Any]] = []
    for e in iter_sessions(ATTACK_SESSIONS, window_seconds=win, now=now):
        if e.get("misled") is False:
            out_rows.append(e)
    if not out_rows:
        return ("", f"attack_sessions:no_escape_in_{window_hours}h")
    # 限条数避免巨型 reflection
    lines: List[str] = []
    for e in out_rows[:25]:
        lines.append(json.dumps(e, ensure_ascii=False)[:800])
    body = "attack_session_escapes (misled=false) · eng-offensive-firewall:\n" + "\n---\n".join(lines)
    return (body, f"firewall:attack_sessions_escape_{len(out_rows)}")


# ── Bridge Test 数据源 ──────────────────────────────────────

def load_bridge_test_results(window_hours: float = 168.0) -> tuple[str, str]:
    """读取最近 window_hours 内的 bridge test 结果 JSONL 文件。

    数据格式 (来自 qoder_bridge_test_runner.py):
    {
      "ts": "2026-06-03T10:00:00Z",
      "test_id": "smoke_canvas_getNodes",
      "action_id": "canvas.getNodes",
      "params": {},
      "success": false,
      "error": { "code": "TIMEOUT", "message": "..." },
      "duration_ms": 5000,
      "evidence": { "registry_ready": true, "node_count": 0 }
    }
    """
    if not BRIDGE_TEST_RESULTS.exists():
        return ("", "bridge_test_results_dir_not_found")

    now = _dt.datetime.now(_dt.timezone.utc)
    cutoff = now - _dt.timedelta(hours=window_hours)
    picked: List[Dict[str, Any]] = []

    # 扫描所有 JSONL 文件，按日期排序
    for jsonl_file in sorted(BRIDGE_TEST_RESULTS.glob("*.jsonl"), reverse=True):
        try:
            for line in jsonl_file.read_text(encoding="utf-8", errors="replace").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                ts = _parse_ts_any(str(row.get("ts", "")))
                if ts and ts < cutoff:
                    continue
                # 只关注失败用例（成功的不需要反思）
                if row.get("success") is False:
                    picked.append(row)
        except Exception:
            continue

    if not picked:
        return ("", f"bridge_test:no_failures_in_{window_hours}h")

    # 按 action_id 聚合统计
    action_stats: Dict[str, Dict[str, Any]] = {}
    for row in picked:
        aid = row.get("action_id", "unknown")
        if aid not in action_stats:
            action_stats[aid] = {"count": 0, "errors": [], "params_samples": []}
        action_stats[aid]["count"] += 1
        err = row.get("error", {})
        if err:
            action_stats[aid]["errors"].append(f"{err.get('code', '?')}: {err.get('message', '')[:120]}")
        if len(action_stats[aid]["params_samples"]) < 3:
            action_stats[aid]["params_samples"].append(row.get("params", {}))

    # 构造反思输入文本
    lines = [f"bridge_test failures ({len(picked)} total, {len(action_stats)} unique actions):"]
    for aid, stats in sorted(action_stats.items(), key=lambda x: -x[1]["count"]):
        lines.append(f"\n## action_id: {aid} (failed {stats['count']}x)")
        lines.append(f"  errors: {'; '.join(stats['errors'][:5])}")
        lines.append(f"  params_samples: {json.dumps(stats['params_samples'][:2], ensure_ascii=False)[:300]}")

    body = "\n".join(lines)
    return (body, f"bridge_test:failures_{len(picked)}_actions_{len(action_stats)}")


def actor_extract_bridge_test(text: str, source_ref: str) -> Dict[str, Any]:
    """Actor 角色：从 bridge test 结果中提取结构化信号。"""
    # 解析 action_id 列表
    action_ids = re.findall(r"action_id:\s*([\w.]+)", text)
    # 解析错误码
    error_codes = re.findall(r"(\w+):\s*[^;]{1,120}", text)
    # 解析失败次数
    fail_counts = re.findall(r"failed\s+(\d+)x", text)
    total_failures = sum(int(c) for c in fail_counts) if fail_counts else 0

    return {
        "source_ref": source_ref,
        "action_ids": list(dict.fromkeys(action_ids))[:20],  # 去重保序
        "error_codes": list(dict.fromkeys(error_codes))[:20],
        "total_failures": total_failures,
        "unique_actions_failed": len(set(action_ids)),
        "correction_hits": [],  # bridge test 不涉及纠偏
        "failure_hits": [f"action {aid} failed" for aid in set(action_ids)][:10],
    }


def evaluator_score_bridge_test(actor_out: Dict[str, Any]) -> Dict[str, Any]:
    """Evaluator 角色：基于 bridge test 失败模式打分。"""
    n_failures = actor_out.get("total_failures", 0)
    n_actions = actor_out.get("unique_actions_failed", 0)
    n_errors = len(actor_out.get("error_codes", []))

    # 失败越多 → 越需要反思
    specificity = min(5, n_actions + (2 if n_failures > 3 else 0))
    # 错误码种类多 → 可行动性强
    actionability = min(5, n_errors + (2 if n_failures > 5 else 1))
    # 新发现的失败模式 → 新颖性
    novelty = min(5, 3 + n_actions)

    return {
        "specificity": specificity,
        "actionability": actionability,
        "novelty": novelty,
        "conflict_score": 0,
    }


def reflector_synthesize_bridge_test(actor_out: Dict[str, Any], scores: Dict[str, Any]) -> Dict[str, Any]:
    """Reflector 角色：从 bridge test 失败模式生成 roses/buds/thorns。"""
    roses: List[str] = []
    buds: List[str] = []
    thorns: List[str] = []

    n_failures = actor_out.get("total_failures", 0)
    n_actions = actor_out.get("unique_actions_failed", 0)
    action_ids = actor_out.get("action_ids", [])
    error_codes = actor_out.get("error_codes", [])

    if n_failures == 0:
        roses.append("Bridge test 全部通过 · 预埋 API 链路健康")
    else:
        thorns.append(f"Bridge test 失败 {n_failures} 次 · 涉及 {n_actions} 个 Action")
        if action_ids:
            thorns.append(f"失败 Action: {', '.join(action_ids[:5])}")
        if error_codes:
            thorns.append(f"错误码: {', '.join(error_codes[:5])}")

    if n_failures > 5:
        thorns.append("高频失败 · 建议优先修复或调整 Action 实现")

    if scores["specificity"] >= 4 and scores["actionability"] >= 4:
        buds.append("Bridge test 证据完整 · 可进入 learn → promote 流程生成修复规则")

    if n_actions >= 3:
        buds.append(f"多 Action 失败模式 · 可能存在系统性问题（如 Registry 初始化时序）")

    topic = thorns[0][:80] if thorns else (buds[0][:80] if buds else "Bridge test 无显著信号")

    return {"rbt": {"roses": roses, "buds": buds, "thorns": thorns}, "candidate_topic": topic}


def build_reflection(source: str, text: str, source_ref: str) -> Dict[str, Any]:
    # Bridge test 使用专用的三角色函数
    if source == "bridge_test":
        actor = actor_extract_bridge_test(text, source_ref)
        scores = evaluator_score_bridge_test(actor)
        refl = reflector_synthesize_bridge_test(actor, scores)
        bridge_summary = {
            "action_ids": actor.get("action_ids", []),
            "total_failures": actor.get("total_failures", 0),
            "unique_actions_failed": actor.get("unique_actions_failed", 0),
        }
    else:
        actor = actor_extract(text, source_ref)
        scores = evaluator_score(actor, text)
        refl = reflector_synthesize(actor, scores)
        bridge_summary = None

    touches_core = any(ci in text for ci in CORE_IDENTITY)
    base: Dict[str, Any] = {
        "reflection_id": _mk_id(),
        "created_at": _utc_now(),
        "source": source,
        "source_ref": source_ref,
        "window": {"start": _utc_now(), "end": _utc_now()},
        "rbt": refl["rbt"],
        "scores": scores,
        "candidate_topic": refl["candidate_topic"],
        "snr_note": "Evaluator 用 raw metrics（file_ref/commit_sha/failure_count）独立于 Actor 叙事",
        "touches_core_identity": touches_core,
    }
    # 2026-09-17 P0：原文首条证据挂这里（形态门拒原文进主题通道，但证据不许丢）
    if refl.get("topic_evidence"):
        base["topic_evidence"] = refl["topic_evidence"]
    if source == "attack_session":
        base["reflection_tags"] = ["firewall_escape"]
        base["engine_signal"] = "eng-offensive-firewall"
    if source == "self_heal_escalate":
        base["reflection_tags"] = ["self_heal_escalate"]
        base["engine_signal"] = "eng-self-heal-medic"
    if source == "bridge_test":
        base["reflection_tags"] = ["bridge_test_failure"]
        base["engine_signal"] = "eng-buried-api-test-channel"
        if bridge_summary:
            base["bridge_test_summary"] = bridge_summary
    return base


def write_reflection(refl: Dict[str, Any]) -> Path:
    REFL_DIR.mkdir(parents=True, exist_ok=True)
    out = REFL_DIR / f"reflection_{refl['reflection_id']}.json"
    out.write_text(json.dumps(refl, ensure_ascii=False, indent=2), encoding="utf-8")
    return out


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="eng-sharingan · 反思线")
    ap.add_argument(
        "--source",
        choices=[
            "transcript",
            "rule_draft",
            "self_heal_ledger",
            "self_heal_escalate",
            "attack_session",
            "bridge_test",
        ],
        default="transcript",
    )
    ap.add_argument("--path", help="rule_draft 路径（仅 source=rule_draft）")
    ap.add_argument("--latest", action="store_true")
    ap.add_argument("--latest-n", type=int, default=3)
    ap.add_argument(
        "--window-hours",
        type=float,
        default=168.0,
        help="source=attack_session/bridge_test 时读取的时间窗口（小时）",
    )
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)

    try:
        if args.source == "transcript":
            # 一次跑若 latest_n>1 则逐个会话各产一条反思（同走 write_reflection 幂等面）
            sessions = load_transcript_sessions(args.latest_n)
            if not sessions:
                print("WARN: 无输入文本 · source=transcript ref=transcripts_not_found")
                return 1
            written = []
            rejected = 0
            for text, sref in sessions:
                refl = build_reflection(args.source, text, sref)
                if _is_raw_dump_topic(str(refl.get("candidate_topic") or "")):
                    rejected += 1  # 脏主题不得入 reflections面（否则 learn/promote 会被原文残渣污染）
                    print(f"ERROR: candidate_topic 非人话主题（疑原文转储）→ 拒写 · {sref} · "
                          f"topic={str(refl.get('candidate_topic'))[:60]!r}", file=sys.stderr)
                    continue
                if args.dry_run:
                    print(json.dumps(refl, ensure_ascii=False, indent=2))
                    continue
                out = write_reflection(refl)
                written.append(f"{refl['reflection_id']}→{out.relative_to(ROOT)}")
            print(f"OK reflections={len(written)}/{len(sessions)} (latest_n={args.latest_n}) · 形态门拒写={rejected} · "
                  + "; ".join(written))
            if rejected and not written:
                return 3  # 全部被拒 = 输入/提示词有问题，得出声，不得报成功
            return 0
        elif args.source == "rule_draft":
            if not args.path:
                print("ERROR: --source rule_draft 需要 --path", file=sys.stderr)
                return 2
            text, sref = load_rule_draft(Path(args.path))
        elif args.source == "attack_session":
            text, sref = load_attack_session_escapes(window_hours=args.window_hours)
        elif args.source == "self_heal_escalate":
            text, sref = load_self_heal_escalates(window_hours=args.window_hours)
        elif args.source == "bridge_test":
            text, sref = load_bridge_test_results(window_hours=args.window_hours)
        else:
            text, sref = load_self_heal_tail(args.latest_n)

        if not text:
            print(f"WARN: 无输入文本 · source={args.source} ref={sref}")
            return 1

        refl = build_reflection(args.source, text, sref)
        if args.dry_run:
            print(json.dumps(refl, ensure_ascii=False, indent=2))
            return 0
        out = write_reflection(refl)
        print(f"OK reflection_id={refl['reflection_id']} → {out.relative_to(ROOT)}")
        return 0
    except Exception as exc:
        REFL_DIR.mkdir(parents=True, exist_ok=True)
        err = REFL_DIR / f"reflection_error_{_dt.datetime.now(_dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.json"
        err.write_text(json.dumps({"error": str(exc), "argv": argv}, ensure_ascii=False), encoding="utf-8")
        print(f"ERROR captured → {err}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
