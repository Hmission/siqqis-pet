"""AI 自愈编排器 — EXP-034 L3-4 (2026-06-19)

每个 guardian tick 的 AI 诊断完成后，将诊断结果中的 recommended_actions
按风险等级分流：低风险自动执行，中/高风险推送 outbox 等待大王决策。

流程:
  AI 诊断 → 风险分级 → low: 自动修复+验证+记账
                      → medium/high: 推送 outbox pending_king_decision

原则:
  - 零 tokens（纯规则分类，不调用 LLM）
  - 低风险操作必须可逆或可审计
  - 中/高风险操作绝不自动执行
  - 每次修复写 self_heal ledger
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# ── 路径 ────────────────────────────────────────────────────────────────────
_ROOT = Path(__file__).resolve().parents[3]

# C11 修复（2026-09-19）：独立运行时确保仓根在 sys.path 且 env 已 bootstrap（幂等）
import sys as _sys  # noqa: E402

if str(_ROOT) not in _sys.path:
    _sys.path.insert(0, str(_ROOT))
from utils.env_bootstrap import bootstrap as _env_bootstrap  # noqa: E402

_env_bootstrap(verbose=False)

_GUARDIAN_DATA = _ROOT / "data" / "guardian"
_TICK_DIR = _GUARDIAN_DATA / "ticks"
_LEDGER_PATH = _ROOT / "data" / "self_heal" / "ledger.jsonl"
_GUARDIAN_YAML_PATH = _ROOT / "config" / "guardian" / "guardian.yaml"
_SUB_BRAIN_PATH = _ROOT / "config" / "sub_brain.py"

# ── 风险分类关键词 ──────────────────────────────────────────────────────────
_LOW_RISK_KEYWORDS = [
    "align", "sync", "refresh cache", "clean log", "clean cache", "rotate",
    "update timestamp", "verify config", "check", "validate",
    "reload config", "reconcile", "lint", "format",
    "sync.*config", "align.*config", "fix.*config",
    "clean.*cache", "clear.*cache", "archive", "compress",
]

_MEDIUM_RISK_KEYWORDS = [
    "restart", "reload", "kill", "stop", "start",
    "reset", "rebuild index", "reindex",
    "restart.*service", "restart.*daemon",
]

_HIGH_RISK_KEYWORDS = [
    "delete", "remove", "drop", "migrate", "schema",
    "truncate", "purge", "modify database", "repartition",
    "backup.*delete", "drop.*table",
]


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _classify_risk(action: str) -> str:
    """纯规则分类: low | medium | high。"""
    al = action.lower()
    for kw in _HIGH_RISK_KEYWORDS:
        if re.search(kw, al):
            return "high"
    for kw in _MEDIUM_RISK_KEYWORDS:
        if re.search(kw, al):
            return "medium"
    for kw in _LOW_RISK_KEYWORDS:
        if re.search(kw, al):
            return "low"
    # 默认保守策略：未知 → medium
    return "medium"


def _load_latest_tick() -> dict[str, Any] | None:
    """读取最新的 guardian tick 记录。"""
    # 2026-09-18 血证修复：原按文件名倒序取 tick_*.json，化石 tick_001065
    # （2026-09-10 死会话）在文件名数值上永远压过重启后的活跃序列（tick_1..999），
    # 导致 self_heal 每 tick 读 8 天前的诊断推裁决通知刷屏 outbox。
    # 改按 mtime 倒序：最近落盘的 tick 才是“最新”，跨会话 tick 号回绕不再误判。
    try:
        tick_files = sorted(
            _TICK_DIR.glob("tick_*.json"),
            key=lambda p: (p.stat().st_mtime, p.name),
            reverse=True,
        )
    except Exception:
        return None
    if not tick_files:
        return None
    try:
        return json.loads(tick_files[0].read_text(encoding="utf-8"))
    except Exception:
        return None


def _read_ai_diagnosis() -> dict[str, Any] | None:
    """从最新 tick 中提取 AI 诊断结果。"""
    tick = _load_latest_tick()
    if not tick:
        return None
    ai_step = tick.get("steps", {}).get("ai_health_diagnosis")
    if not ai_step or not ai_step.get("called"):
        return None
    diag = ai_step.get("diagnosis") or {}
    return {
        "severity": diag.get("severity", ai_step.get("severity", "normal")),
        "summary": diag.get("summary", ""),
        "root_cause_hypothesis": diag.get("root_cause_hypothesis", ""),
        "recommended_actions": diag.get("recommended_actions", []),
        "affected_modules": diag.get("affected_modules", []),
        "confidence": diag.get("confidence"),
        "tick_no": tick.get("tick_no"),
        "tick_time": tick.get("tick_time"),
    }


# ── 低风险修复动作 ──────────────────────────────────────────────────────────

def _fix_guardian_config_alignment() -> dict[str, Any]:
    """低风险：对齐 guardian.yaml 的 api_config_id 与 sub_brain.py。

    sub_brain.py 中的 CEREBELLUM_CONFIG_ID 是 OneTake 所有智能体共享的
    免费模型 config。如果 guardian.yaml 引用了已废弃的 config_id，
    自动对齐到 sub_brain.py 的当前值。
    """
    result = {"action": "config_alignment", "fixed": False, "details": ""}
    try:
        import yaml

        if not _GUARDIAN_YAML_PATH.exists():
            result["details"] = "guardian.yaml 不存在"
            return result
        if not _SUB_BRAIN_PATH.exists():
            result["details"] = "sub_brain.py 不存在"
            return result

        cfg_text = _GUARDIAN_YAML_PATH.read_text(encoding="utf-8")
        cfg = yaml.safe_load(cfg_text) or {}
        remote = cfg.get("remote_heartbeat") or {}
        current_config_id = remote.get("api_config_id", "")

        # 从 sub_brain.py 提取最新 config_id
        # 支持两种格式:
        #   FOO = "value"
        #   FOO = os.environ.get("ENV", "value")
        sb_text = _SUB_BRAIN_PATH.read_text(encoding="utf-8")
        m = re.search(
            r'CEREBELLUM_CONFIG_ID\s*='
            r'\s*(?:os\.environ\.get\([^,]+,\s*)?'
            r'["\']([^"\']+)["\']',
            sb_text,
        )
        if not m:
            result["details"] = "无法从 sub_brain.py 提取 CEREBELLUM_CONFIG_ID"
            return result
        expected_id = m.group(1)

        if current_config_id == expected_id:
            result["fixed"] = True
            result["details"] = f"已对齐 (both={expected_id})"
            return result

        # 执行对齐
        new_text = cfg_text.replace(
            f"api_config_id: {current_config_id}",
            f"api_config_id: {expected_id}",
        )
        if new_text == cfg_text:
            new_text = cfg_text.replace(
                f"api_config_id: \"{current_config_id}\"",
                f"api_config_id: \"{expected_id}\"",
            )
        if new_text == cfg_text:
            new_text = cfg_text.replace(
                f"api_config_id: '{current_config_id}'",
                f"api_config_id: '{expected_id}'",
            )

        if new_text == cfg_text:
            result["details"] = (
                f"替换失败: 未在 YAML 中找到 {current_config_id}"
            )
            return result

        # 备份后写入
        backup_path = _GUARDIAN_YAML_PATH.with_suffix(".yaml.bak")
        _GUARDIAN_YAML_PATH.rename(backup_path)
        _GUARDIAN_YAML_PATH.write_text(new_text, encoding="utf-8")

        result["fixed"] = True
        result["details"] = (
            f"已对齐 guardian.yaml api_config_id: "
            f"{current_config_id} → {expected_id} (备份: {backup_path.name})"
        )
    except Exception as e:
        result["details"] = f"对齐失败: {e}"
    return result


def _fix_clean_stale_pending() -> dict[str, Any]:
    """低风险：清理超过 24h 的陈旧的 outbox_pending 文件到 archive。"""
    result = {"action": "clean_stale_pending", "fixed": False, "details": ""}
    try:
        from utils.storage_roots import get_data_root

        data_root = get_data_root()
        pending_dir = data_root / "king_evolution" / "outbox_pending"
        if not pending_dir.exists():
            result["details"] = "pending 目录不存在"
            result["fixed"] = True  # 没事就是修复了
            return result

        archive_dir = data_root / "king_evolution" / "outbox_pending_archive"
        archive_dir.mkdir(parents=True, exist_ok=True)

        cutoff = datetime.now(timezone.utc).timestamp() - 86400  # 24h
        moved = 0
        for f in pending_dir.glob("*.json"):
            if f.stat().st_mtime < cutoff:
                try:
                    f.rename(archive_dir / f.name)
                    moved += 1
                except Exception:
                    pass

        result["fixed"] = True
        result["details"] = f"归档了 {moved} 个超过24h的 pending 文件"
    except Exception as e:
        result["details"] = f"清理失败: {e}"
    return result


# ── 低风险修复注册表 ────────────────────────────────────────────────────────

_LOW_RISK_REPAIRS: dict[str, Any] = {
    "config_alignment": _fix_guardian_config_alignment,
    "clean_stale_pending": _fix_clean_stale_pending,
}

# ── 自动修复关键词 → 修复函数映射 ───────────────────────────────────────────

_REPAIR_KEYWORD_MAP: dict[str, str] = {
    "config.*align": "config_alignment",
    "align.*config": "config_alignment",
    "api_config_id": "config_alignment",
    "config.*drift": "config_alignment",
    "stale.*pending": "clean_stale_pending",
    "clean.*pending": "clean_stale_pending",
    "pending.*clean": "clean_stale_pending",
}


def _match_repair(action: str) -> str | None:
    """根据动作描述匹配可自动执行的修复函数。"""
    al = action.lower()
    for pattern, repair_id in _REPAIR_KEYWORD_MAP.items():
        if re.search(pattern, al):
            return repair_id
    return None


def _append_ledger(entry: dict[str, Any]) -> None:
    """写 self_heal ledger（append-only JSONL）。"""
    _LEDGER_PATH.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(entry, ensure_ascii=False) + "\n"
    with open(_LEDGER_PATH, "a", encoding="utf-8") as f:
        f.write(line)


def _push_outbox_decision(
    action: str, risk: str, diagnosis_summary: str
) -> None:
    """将中/高风险操作推送到 outbox 作为 pending_king_decision。"""
    try:
        # 2026-09-05 P0 断链修复: 真实模块是 agent_inbox_utils，API 是 write_message
        from scripts.agent.agent_inbox_utils import write_message

        question = (
            f"[AI自愈|{risk.upper()}风险] {diagnosis_summary}\n\n"
            f"建议操作: {action}\n\n"
            f"风险等级: {risk}\n"
            f"是否执行？"
        )
        write_message(
            source="ai_repair_orchestrator",
            title=f"AI自愈待裁决({risk.upper()}风险): {action[:40]}",
            body=question,
            priority="high" if risk == "high" else "normal",
            action_required="pending_king_decision",
            payload={"options": ["执行", "跳过", "了解更多"], "severity": risk},
        )
    except ImportError:
        # 降级：直接写 outbox
        try:
            from scripts.guardian._steps_outbox import (
                SeverityLevel,
                _build_alert,
                _write_pending_files,
            )

            sev = (
                SeverityLevel.CRITICAL
                if risk == "high"
                else SeverityLevel.IMPORTANT
            )
            alert = _build_alert(
                source="AI 自愈",
                title=f"[需决策|{risk.upper()}风险] {diagnosis_summary[:80]}",
                body=action,
                severity=sev,
                priority="urgent",
            )
            _write_pending_files([alert])
        except Exception:
            pass


# ── 主入口 ──────────────────────────────────────────────────────────────────

def run_self_heal_cycle(
    ctx: dict[str, Any] | None = None,
    record: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """执行一次自愈周期。

    在 guardian tick 的 AI 诊断之后调用。
    读取 AI 诊断结果 → 风险分级 → 低风险自动修复 → 中高风险推送 outbox。

    Returns:
        {
            "ran": bool,
            "low_repairs": [{"action": str, "risk": "low", "result": dict}],
            "pending_decisions": [{"action": str, "risk": "medium|high"}],
            "errors": [str],
        }
    """
    result: dict[str, Any] = {
        "ran": False,
        "low_repairs": [],
        "pending_decisions": [],
        "errors": [],
    }

    diagnosis = _read_ai_diagnosis()
    if not diagnosis:
        return result

    result["ran"] = True
    result["severity"] = diagnosis["severity"]
    result["summary"] = diagnosis["summary"]

    actions = diagnosis.get("recommended_actions", [])
    if not actions:
        return result

    for action in actions:
        risk = _classify_risk(action)

        if risk == "low":
            repair_id = _match_repair(action)
            repair_result: dict[str, Any] = {
                "action": action,
                "risk": risk,
                "repair_id": repair_id,
                "executed": False,
            }

            if repair_id and repair_id in _LOW_RISK_REPAIRS:
                try:
                    fix_result = _LOW_RISK_REPAIRS[repair_id]()
                    repair_result["result"] = fix_result
                    repair_result["executed"] = True

                    # 记账
                    _append_ledger({
                        "ts": _now_iso(),
                        "type": "auto_repair",
                        "risk": "low",
                        "action": action,
                        "repair_id": repair_id,
                        "result": fix_result,
                        "tick_no": diagnosis.get("tick_no"),
                        "diagnosis_summary": diagnosis.get("summary"),
                    })
                except Exception as e:
                    repair_result["error"] = str(e)
                    result["errors"].append(f"low_repair_failed: {action} → {e}")
            else:
                repair_result["reason"] = "no_matching_repair"

            result["low_repairs"].append(repair_result)

        else:
            # 中/高风险 → 推送 outbox
            result["pending_decisions"].append({
                "action": action,
                "risk": risk,
            })
            try:
                _push_outbox_decision(
                    action, risk, diagnosis.get("summary", "")
                )
            except Exception as e:
                result["errors"].append(f"push_outbox_failed: {action} → {e}")

    return result


# ── Guardian 步骤适配 ───────────────────────────────────────────────────────

def step_self_heal(
    ctx: dict[str, Any], record: dict[str, Any]
) -> dict[str, Any]:
    """Guardian 步骤接口：供 guardian_loop.py 调用。

    在 step_ai_health_diagnosis 之后调用，基于 AI 诊断执行自愈。
    """
    return run_self_heal_cycle(ctx, record)


# ── CLI ─────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import sys

    if "--dry-run" in sys.argv:
        diag = _read_ai_diagnosis()
        if not diag:
            print("无 AI 诊断数据")
            sys.exit(0)
        print(f"严重等级: {diag.get('severity', '?')}")
        print(f"摘要: {diag.get('summary', '无')}")
        actions = diag.get("recommended_actions", [])
        if not actions:
            print("无建议操作")
            sys.exit(0)
        print(f"\n建议操作 ({len(actions)} 条):")
        for a in actions:
            risk = _classify_risk(a)
            repair_id = _match_repair(a)
            status = (
                f"[AUTO: {repair_id}]" if risk == "low" and repair_id
                else f"[{risk.upper()} 需决策]"
            )
            print(f"  {status} {a}")
    else:
        result = run_self_heal_cycle()
        print(json.dumps(result, ensure_ascii=False, indent=2))
