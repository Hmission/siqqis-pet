# D-FORMAT:v1
"""守护进程：演化建议自动分拣（lineage 规则判 + 规则提案 32B/122B + auto_queue 升级）。"""
from __future__ import annotations

import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_DAEMON_DIR = Path(__file__).resolve().parent
_PROJECT_ROOT = _DAEMON_DIR.parent

if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from utils.env_bootstrap import bootstrap as _bootstrap
_bootstrap(verbose=False)
from utils.storage_roots import (
    dual_write_data_json as _dual_write_data_json,
    get_data_root as _get_data_root,
    get_king_evolution_root as _get_king_evolution_root,
    get_local_data_root as _get_local_data_root,
)

_DATA_ROOT = _get_data_root()
_TRIAGE_LOG = _DATA_ROOT / "king_evolution" / "triage_log.jsonl"
_AUTO_QUEUE = _DATA_ROOT / "governance" / "auto_rule_proposal_queue.jsonl"
_LOCAL_DATA_ROOT = _get_local_data_root()


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _append_triage_log(record: dict[str, Any]) -> None:
    line = dict(record)
    line.setdefault("ts", _now_iso())
    _append_jsonl_dual(Path("king_evolution") / "triage_log.jsonl", line)


def _append_jsonl_dual(relative_path: Path, row: dict[str, Any]) -> list[Path]:
    """Append 一行 JSONL 到 本地权威 + NAS 镜像 + king_evolution 热镜像三面。

    2026-09-17 修「双写冗余为零」：本部署 SIQQIS_STORAGE_ROOT=. 时 _LOCAL_DATA_ROOT
    与 _DATA_ROOT 解析为同一目录，旧二元组去重后只剩一个真目标，热根从未被写；
    而本域读者（daemon/auto_retrospective、orrery 演化链）按 ADR-0380 统一读热根
    → triage 在热根自 09-05 冻结、读侧永远看不到新分拣。补第三个真目标（热根）；
    热目标按 relative_path.parts[1:] 重挂，避免 "king_evolution/king_evolution" 双重嵌套。
    """
    payload = json.dumps(row, ensure_ascii=False) + "\n"
    written: list[Path] = []
    targets: list[Path] = [root / relative_path for root in (_LOCAL_DATA_ROOT, _DATA_ROOT)]
    if relative_path.parts and relative_path.parts[0] == "king_evolution":
        targets.append(_get_king_evolution_root() / Path(*relative_path.parts[1:]))
    for target in targets:
        try:
            if any(target.resolve() == p.resolve() for p in written):
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("a", encoding="utf-8") as fh:
                fh.write(payload)
            written.append(target)
        except OSError:
            continue
    return written


def _parse_json_obj(text: str) -> dict[str, Any] | None:
    if not text or not text.strip():
        return None
    text = text.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    m = re.search(r"```(?:json)?\s*\n?(.*?)\n?```", text, re.DOTALL)
    if m:
        try:
            return json.loads(m.group(1).strip())
        except json.JSONDecodeError:
            pass
    start, end = text.find("{"), text.rfind("}")
    if start >= 0 and end > start:
        try:
            return json.loads(text[start : end + 1])
        except json.JSONDecodeError:
            pass
    return None


def _spot_check_lineage_eligible(snap: dict[str, Any]) -> tuple[bool, str]:
    """spot_check_trace 条目是否可自动 accept+apply（唯一判据：rsi_validator.validate_spot_check）。"""
    from scripts.governance.rsi_validator import validate_spot_check

    verdict = str((validate_spot_check(snap if isinstance(snap, dict) else {}) or {}).get("verdict") or "")
    if verdict == "eligible":
        return True, "ok"
    if verdict == "needs_opus_review":
        return False, "needs_opus_review"
    if verdict == "overall_not_pass":
        return False, "overall_not_pass"
    if verdict.startswith("result_fail_"):
        return False, verdict
    # 缺 results / changed_files / 空 snap → 不自动拒绝也不自动接受（保持 pending 待复核）
    return False, f"incomplete_snapshot:{verdict or 'unknown'}"


def _triage_lineage_batch(limit: int = 24) -> dict[str, Any]:
    import scripts.agent.evolution_lineage as el

    entries = el._read_all()
    pending = [e for e in entries if e.get("status") == "pending"]
    pending.sort(key=lambda e: e.get("created_at", ""))
    actions: list[dict[str, Any]] = []
    for e in pending[:limit]:
        src = e.get("source", "")
        sid = e.get("suggestion_id", "")
        if not sid:
            continue
        snap = e.get("metrics_snapshot") or {}
        if src != "spot_check_trace":
            actions.append({"suggestion_id": sid, "action": "skip", "reason": "not_spot_check_trace"})
            continue
        ok, why = _spot_check_lineage_eligible(snap if isinstance(snap, dict) else {})
        if not ok:
            if why == "needs_opus_review":
                actions.append({"suggestion_id": sid, "action": "escalate_king", "reason": why})
                _append_triage_log({"kind": "lineage_escalate", "suggestion_id": sid, "reason": why})
            elif why == "overall_not_pass" or why.startswith("result_fail_"):
                rej = el.programmatic_reject(sid, reason=f"daemon_triage: {why}")
                actions.append({"suggestion_id": sid, "action": "auto_rejected", "reason": why, "reject": rej})
                _append_triage_log({"kind": "lineage_auto_reject", "suggestion_id": sid, "reason": why})
            else:
                actions.append({"suggestion_id": sid, "action": "skip", "reason": why})
            continue
        acc = el.programmatic_accept(sid, approved_by="daemon_triage_lineage")
        if not acc.get("ok"):
            actions.append({"suggestion_id": sid, "action": "error_accept", "error": acc.get("error")})
            continue
        apl = el.programmatic_apply(
            sid,
            execution_note="auto spot_check_trace pass (daemon_triage)",
            channel="daemon_triage",
        )
        obs_res: dict[str, Any] = {"ok": False, "error": "not_applied"}
        if apl.get("ok"):
            # EVO-VERIFY 接线（2026-12-23）：应用成功即开 72h 观察期，到期由 check_observations 评估。
            try:
                from scripts.governance.system_auto_apply_pilot import start_observation

                obs_res = start_observation(sid, source="spot_check_trace", type_="spot_check_trace")
            except Exception as _obs_err:  # noqa: BLE001
                obs_res = {"ok": False, "error": str(_obs_err)}
        actions.append(
            {
                "suggestion_id": sid,
                "action": "accepted_applied" if apl.get("ok") else "accept_only",
                "apply": apl,
                "observation": bool(obs_res.get("ok")),
            }
        )
        _append_triage_log(
            {
                "kind": "lineage_auto",
                "suggestion_id": sid,
                "result": "accepted_applied" if apl.get("ok") else "accept_failed_apply",
            }
        )
    return {"ok": True, "lineage_actions": actions, "count": len(actions)}


def _classify_rule_with_qwennext(file_path: str, prop: dict[str, Any]) -> tuple[str, str]:
    from services.local_llm_client import call_vllm_general_sync

    reason = (prop.get("reason") or "")[:400]
    old_c = (prop.get("old_content") or "")[:1200]
    new_c = (prop.get("new_content") or "")[:1200]
    st = prop.get("suggestion_type") or prop.get("type") or ""
    prompt = f"""Classify this Cursor rule edit proposal into exactly one label: safe, risky, or complex.
- safe: typo/format/whitespace/comments only; no behavior or policy change.
- risky: any logic or governance behavior change that should be human-reviewed first.
- complex: large or ambiguous diff needing deeper review before auto-apply.

Reply with JSON only: {{"classification":"safe"|"risky"|"complex","reason":"one short sentence"}}

file_path: {file_path}
suggestion_type: {st}
reason: {reason}
old_content (truncated):
{old_c}
new_content (truncated):
{new_c}
"""
    r = call_vllm_general_sync(
        prompt,
        system_prompt="You output only valid JSON objects.",
        max_tokens=256,
        temperature=0.1,
        usage_log_extra={"task": "evolution_triage_qwennext_classify"},
    )
    if not r.ok:
        return "risky", f"qwennext_unavailable:{r.error or 'fail'}"
    parsed = _parse_json_obj(r.content or "")
    if not parsed:
        return "risky", "qwennext_parse_fail"
    cls = str(parsed.get("classification", "")).lower().strip()
    if cls not in ("safe", "risky", "complex"):
        return "risky", "qwennext_bad_class"
    return cls, str(parsed.get("reason", ""))[:200]


def _complex_review_122b(file_path: str, prop: dict[str, Any]) -> tuple[bool, str]:
    from services.local_llm_client import call_sub_brain_sync

    old_c = (prop.get("old_content") or "")[:4000]
    new_c = (prop.get("new_content") or "")[:4000]
    prompt = f"""Compare OLD vs NEW for a repo rule file edit. Would you auto-apply this without human review?
Answer JSON only: {{"acceptable": true or false, "reason": "one sentence"}}

file_path: {file_path}

---OLD---
{old_c}
---NEW---
{new_c}
"""
    r = call_sub_brain_sync(
        prompt,
        system_prompt="Be conservative: acceptable=true only if change is clearly safe (docs/format/clarify).",
        max_tokens=400,
        temperature=0.15,
        usage_log_extra={"task": "evolution_triage_122b_review"},
    )
    if not r.ok:
        return False, f"122b_unavailable:{r.error or 'fail'}"
    parsed = _parse_json_obj(r.content or "")
    if not parsed:
        return False, "122b_parse_fail"
    return bool(parsed.get("acceptable")), str(parsed.get("reason", ""))[:300]


def _triage_rules_batch(limit: int = 5) -> dict[str, Any]:
    try:
        from utils.env_bootstrap import bootstrap

        bootstrap()
    except Exception:
        pass
    try:
        from siqqis_core.scripts.proposal_workflow import ProposalWorkflow
    except Exception as e:
        return {"ok": False, "skipped": True, "error": str(e)}

    try:
        wf = ProposalWorkflow()
        pending = wf.list_pending()
    except Exception as e:
        return {"ok": False, "skipped": True, "error": str(e)}

    results: list[dict[str, Any]] = []
    for row in pending[:limit]:
        pid = row.get("id") or ""
        fp = row.get("file_path") or ""
        prop = row.get("proposal") or {}
        if prop.get("type") == "automation":
            results.append({"id": pid, "action": "skip", "reason": "automation_manual"})
            continue
        cls, why = _classify_rule_with_qwennext(fp, prop if isinstance(prop, dict) else {})
        rec: dict[str, Any] = {"id": pid, "file_path": fp, "classification": cls, "classify_reason": why}

        if cls == "risky":
            rec["action"] = "skip_human_review"
            results.append(rec)
            _append_triage_log({"kind": "rule_triage", "proposal_id": pid, "classification": "risky"})
            continue

        if cls == "safe":
            try:
                wf.approve(pid)
                applied = wf.apply_approved(pid, dry_run=False, trigger_pitfall=True)
                rec["action"] = "approved_applied"
                rec["apply"] = applied
            except Exception as ex:
                rec["action"] = "error"
                rec["error"] = str(ex)
            results.append(rec)
            _append_triage_log({"kind": "rule_triage", "proposal_id": pid, "classification": "safe", "result": rec.get("action")})
            continue

        # complex -> 122B
        ok122, reason122 = _complex_review_122b(fp, prop if isinstance(prop, dict) else {})
        rec["122b_acceptable"] = ok122
        rec["122b_reason"] = reason122
        if ok122:
            try:
                wf.approve(pid)
                applied = wf.apply_approved(pid, dry_run=False, trigger_pitfall=True)
                rec["action"] = "approved_applied_after_122b"
                rec["apply"] = applied
            except Exception as ex:
                rec["action"] = "error_after_122b"
                rec["error"] = str(ex)
        else:
            rec["action"] = "skip_after_122b"
        results.append(rec)
        _append_triage_log(
            {
                "kind": "rule_triage",
                "proposal_id": pid,
                "classification": "complex",
                "122b_acceptable": ok122,
            }
        )

    return {"ok": True, "rules_results": results, "count": len(results)}


def _triage_auto_queue(threshold: int = 5) -> dict[str, Any]:
    if not _AUTO_QUEUE.exists():
        return {"ok": True, "promoted": [], "reason": "no_file"}

    import scripts.agent.evolution_lineage as el
    import uuid

    _KEYS_PATH = _DATA_ROOT / "king_evolution" / "promoted_auto_queue_keys.json"
    seen: set[str] = set()
    if _KEYS_PATH.exists():
        try:
            data = json.loads(_KEYS_PATH.read_text(encoding="utf-8"))
            if isinstance(data, list):
                seen = set(str(x) for x in data)
        except (json.JSONDecodeError, OSError):
            pass

    lines = [ln.strip() for ln in _AUTO_QUEUE.read_text(encoding="utf-8").splitlines() if ln.strip()]
    promoted: list[dict[str, Any]] = []
    new_keys: list[str] = []
    for ln in lines[-200:]:
        try:
            o = json.loads(ln)
        except json.JSONDecodeError:
            continue
        if o.get("status") != "pending":
            continue
        oc = int(o.get("observed_count") or 0)
        if oc < threshold:
            continue
        kind = o.get("kind") or "unknown"
        dedup_key = f"{kind}|{o.get('ts','')}|{str(o.get('hint',''))[:120]}"
        if dedup_key in seen:
            continue
        entry = {
            "suggestion_id": str(uuid.uuid4()),
            "parent_id": None,
            "created_at": el._now(),
            "source": "auto_queue_promote",
            "metrics_snapshot": {
                "kind": kind,
                "observed_count": oc,
                "hint": o.get("hint"),
                "ts": o.get("ts"),
                "raw": o,
            },
            "accepted": None,
            "accepted_at": None,
            "rejected_at": None,
            "applied_at": None,
            "metrics_after": None,
            "evaluated_at": None,
            "status": "pending",
        }
        el._append(entry)
        seen.add(dedup_key)
        new_keys.append(dedup_key)
        promoted.append({"kind": kind, "suggestion_id": entry["suggestion_id"]})
        _append_triage_log({"kind": "auto_queue_promote", "kind_key": kind, "suggestion_id": entry["suggestion_id"]})

    if new_keys:
        merged = sorted(seen)
        _dual_write_data_json(
            "king_evolution/promoted_auto_queue_keys.json",
            json.dumps(merged, ensure_ascii=False, indent=2),
        )

    return {"ok": True, "promoted": promoted, "count": len(promoted)}


def daemon_triage_pending_evolution() -> dict[str, Any]:
    """守护进程入口：分拣演化积压。失败时吞异常外层由调用方处理。"""
    summary: dict[str, Any] = {
        "ts": _now_iso(),
        "lineage": {},
        "rules": {},
        "auto_queue": {},
    }
    try:
        summary["lineage"] = _triage_lineage_batch()
    except Exception as e:
        summary["lineage"] = {"ok": False, "error": str(e)}
    try:
        summary["rules"] = _triage_rules_batch()
    except Exception as e:
        summary["rules"] = {"ok": False, "error": str(e)}
    try:
        summary["auto_queue"] = _triage_auto_queue()
    except Exception as e:
        summary["auto_queue"] = {"ok": False, "error": str(e)}
    _append_triage_log({"kind": "triage_run_summary", **summary})
    return summary
