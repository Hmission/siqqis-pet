# D-FORMAT:v1
"""
认知蒸馏引擎 — 从 feedback_events 中自动发现重复模式，利用小脑模型生成规则草案，供人审核后纳入 .cursor/rules/。

Usage:
    # 程序化调用
    from siqqis_core.src.siqqis_core.scripts.cognitive_distill import distill_patterns
    result = distill_patterns(hours=720, min_frequency=3, max_drafts=5)

    # 命令行（项目根目录执行）
    python -m siqqis_core.src.siqqis_core.scripts.cognitive_distill --hours 720 --min-freq 3 --max-drafts 5

修改前置条件:
- siqqis_core.feedback_events 表 + SiqqisCoreDataService.get_feedback 可用
- services.local_llm_client.call_vllm_general_sync 可用（小脑模型路由）

修改约束:
- 数据库或小脑模型不可用时返回 ok=False，不崩溃
- 规则草案仅写入 data/cognitive_distill/drafts/，不直接修改 .cursor/rules/
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

# 项目根：从 siqqis_core/src/siqqis_core/scripts 向上 4 级到 OneTakeMVP
_SCRIPT_DIR = Path(__file__).resolve().parent
_PROJECT_ROOT = _SCRIPT_DIR.parent.parent.parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

logger = logging.getLogger(__name__)

__siqqis_core_manifest__ = {
    "dimension": "self_programming",
    "capabilities": [
        {
            "id": "cognitive_distill",
            "type": "script",
            "tier": "core",
            "health_probe": {"method": "file_exists", "target": "siqqis_core/src/siqqis_core/scripts/cognitive_distill.py"},
            "upstream": ["siqqis_core.feedback_events", "services.local_llm_client"],
            "downstream": ["data/cognitive_distill/drafts/"],
        }
    ],
}

# 规则草案输出目录
DRAFTS_DIR = _PROJECT_ROOT / "data" / "cognitive_distill" / "drafts"
LOG_ARCHIVE_SUMMARY_INDEX = _PROJECT_ROOT / "data" / "cognitive_distill" / "log_archive_summaries.jsonl"

# 用于生成 pattern_id 的合法字符
_PATTERN_ID_RE = re.compile(r"[^a-zA-Z0-9_-]+")


def _get_data_service():
    """延迟导入 SiqqisCoreDataService，避免循环依赖。"""
    from siqqis_core.data_service import SiqqisCoreDataService

    return SiqqisCoreDataService()


def _safe_pattern_id(s: str) -> str:
    """将字符串转为安全的 pattern_id（用于文件名）。"""
    return _PATTERN_ID_RE.sub("_", s).strip("_") or "unknown"


def _read_log_archive_summary_candidates(hours: int, limit: int = 400) -> List[dict]:
    """
    将日志归档摘要映射为蒸馏候选事件；只消费摘要索引，不读取原始归档正文。
    """
    if not LOG_ARCHIVE_SUMMARY_INDEX.exists():
        return []
    try:
        lines = LOG_ARCHIVE_SUMMARY_INDEX.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    cutoff = datetime.now(timezone.utc) - timedelta(hours=max(1, int(hours)))
    out: List[dict] = []
    for raw in reversed(lines):
        if len(out) >= limit:
            break
        line = (raw or "").strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(row, dict):
            continue
        ts = row.get("created_at")
        if not isinstance(ts, str) or not ts:
            continue
        try:
            dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
        if dt < cutoff:
            continue
        summary = row.get("jsonl_summary") or {}
        out.append(
            {
                "feedback_type": "log_archive_summary_candidate",
                "timestamp": ts,
                "trace_id": row.get("archive", ""),
                "agent_id": "log_governance",
                "severity": "normal",
                "data": {
                    "source_file": row.get("source_file", ""),
                    "archive": row.get("archive", ""),
                    "summary_file": row.get("summary_file", ""),
                    "archived_lines": row.get("archived_lines", 0),
                    "kept_lines": row.get("kept_lines", 0),
                    "top_keys": summary.get("top_keys", []),
                    "top_event_markers": summary.get("top_event_markers", []),
                },
            }
        )
    return out


def _extract_example_summary(event: dict) -> str:
    """从单条 feedback 事件提取可读摘要，供 LLM 理解。"""
    data = event.get("data") or {}
    feedback_type = event.get("feedback_type", "")
    agent_id = event.get("agent_id", "")
    severity = event.get("severity", "")

    parts = [f"type={feedback_type}", f"agent={agent_id}", f"severity={severity}"]

    if feedback_type == "spot_check":
        results = data.get("results") or {}
        parts.append(f"T1={results.get('T1','')} T2={results.get('T2','')} T2.5={results.get('T2.5','')}")
        details = data.get("details", data.get("overall", ""))
        if details:
            parts.append(str(details)[:150])
    elif feedback_type == "deviation":
        rule_file = data.get("rule_file") or data.get("rule_path") or data.get("rule", "")
        if rule_file:
            parts.append(f"rule={rule_file}")
        findings = data.get("findings") or []
        if findings:
            parts.append("; ".join(str(f)[:80] for f in findings[:3]))
    elif feedback_type == "thinking_quality":
        dims = data.get("dimensions") or data.get("scores") or {}
        parts.append(f"dims={json.dumps(dims, ensure_ascii=False)[:100]}")
    elif feedback_type == "pitfall":
        pitfall = data.get("pitfall") or data.get("summary", "")
        if pitfall:
            parts.append(str(pitfall)[:150])
    elif feedback_type == "log_archive_summary_candidate":
        src = data.get("source_file", "")
        archived = data.get("archived_lines", 0)
        keys = data.get("top_keys", [])
        parts.append(f"source={src} archived_lines={archived}")
        if keys:
            parts.append(f"keys={json.dumps(keys[:4], ensure_ascii=False)}")

    return " | ".join(parts)


def generate_rule_draft(pattern: dict, examples: list) -> str:
    """用小脑模型生成单条规则草案。

    Args:
        pattern: {"feedback_type": str, "frequency": int, "pattern_summary": str}
        examples: 来自 feedback_events 的示例列表（每条含 data/trace_id/agent_id 等）

    Returns:
        规则草案 markdown 文本，失败时返回空字符串。
    """
    try:
        from services.local_llm_client import call_vllm_general_sync
    except ImportError as e:
        logger.warning("call_vllm_general_sync 导入失败: %s", e)
        return ""

    pattern_summary = pattern.get("pattern_summary", pattern.get("feedback_type", "unknown"))
    frequency = pattern.get("frequency", 0)
    feedback_type = pattern.get("feedback_type", "")

    example_texts = []
    for i, ex in enumerate(examples[:5], 1):
        example_texts.append(f"示例{i}: {_extract_example_summary(ex)}")
    examples_block = "\n".join(example_texts)

    date_range = "近30天"  # 可后续从 pattern 传入
    system_prompt = """你是 SIQQIS_CORE 规则起草助手。根据 feedback_events 中的重复模式，生成一条 Cursor 规则草案（.mdc 格式）。
规则需简洁、可执行，包含：触发条件、规则内容、来源证据。输出纯 markdown，不要解释。"""

    prompt = f"""## 模式摘要
- feedback_type: {feedback_type}
- 出现频次: {frequency} 次
- 模式描述: {pattern_summary}

## 典型案例
{examples_block}

请生成一条 Cursor 规则草案，格式如下（保持 YAML frontmatter 和 markdown 结构）：

---
description: "[DRAFT] {{pattern_summary}}"
alwaysApply: false
---
# {{pattern_title}}
## 触发条件
{{when_to_apply}}
## 规则内容
{{rule_body}}
## 来源证据
- 来自 {{n}} 条 feedback_events
- 时间范围: {date_range}
- 典型案例: {{example}}
"""

    try:
        result = call_vllm_general_sync(
            prompt=prompt,
            system_prompt=system_prompt,
            max_tokens=1024,
            temperature=0.2,
        )
        if result.ok and result.content:
            raw = result.content.strip()
            if "<think>" in raw:
                raw = re.sub(r"<think>[\s\S]*?(?:</think>|$)", "", raw, flags=re.DOTALL | re.IGNORECASE).strip()
            return raw
        logger.warning("小脑生成规则草案失败: ok=%s error=%s", result.ok, getattr(result, "error", ""))
        return ""
    except Exception as e:
        logger.exception("call_vllm_general_sync 异常: %s", e)
        return ""


def distill_patterns(
    hours: int = 720,
    min_frequency: int = 3,
    max_drafts: int = 5,
) -> dict:
    """从 feedback_events 中蒸馏认知模式。

    Args:
        hours: 查询时间范围（默认 720 = 30 天）
        min_frequency: 最小频次阈值，≥此值才生成草案
        max_drafts: 最多生成的草案数量

    Returns:
        {
            "ok": bool,
            "patterns_found": int,
            "drafts_generated": int,
            "drafts": [
                {"pattern": str, "frequency": int, "rule_draft": str, "file": str},
                ...
            ],
            "error": str  # 仅当 ok=False 时存在
        }
    """
    empty_ok = {
        "ok": True,
        "patterns_found": 0,
        "drafts_generated": 0,
        "drafts": [],
    }
    empty_fail = {
        "ok": False,
        "patterns_found": 0,
        "drafts_generated": 0,
        "drafts": [],
        "error": "",
    }

    db_error = ""
    db_events: List[dict] = []
    try:
        svc = _get_data_service()
        db_events = svc.get_feedback(hours=hours, limit=2000)
    except Exception as e:
        db_error = str(e)
        logger.warning("feedback_events 读取失败，降级读取 log archive 摘要候选: %s", e)

    summary_events = _read_log_archive_summary_candidates(hours=hours)
    events = (db_events or []) + summary_events
    if not events:
        if db_error:
            empty_fail["error"] = f"读取 feedback_events 失败: {db_error}"
            return empty_fail
        return empty_ok

    # 按 feedback_type 分组统计频次
    by_type: Dict[str, List[dict]] = defaultdict(list)
    for e in events:
        ft = e.get("feedback_type") or "unknown"
        by_type[ft].append(e)

    # 筛选频次 >= min_frequency 的模式
    patterns_to_process: List[tuple] = []
    for ft, evts in by_type.items():
        threshold = 1 if ft == "log_archive_summary_candidate" else min_frequency
        if len(evts) >= threshold:
            patterns_to_process.append((ft, len(evts), evts))

    # 按频次降序，取前 max_drafts 个
    patterns_to_process.sort(key=lambda x: -x[1])
    patterns_to_process = patterns_to_process[:max_drafts]

    patterns_found = len(patterns_to_process)
    if patterns_found == 0:
        return empty_ok

    # 确保输出目录存在
    DRAFTS_DIR.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")

    drafts: List[dict] = []
    for ft, freq, evts in patterns_to_process:
        pattern_summary = f"{ft}_repeated_{freq}times"
        pattern_info = {
            "feedback_type": ft,
            "frequency": freq,
            "pattern_summary": pattern_summary,
        }
        rule_draft = generate_rule_draft(pattern_info, evts)
        if not rule_draft:
            continue

        pattern_id = _safe_pattern_id(ft)
        filename = f"draft_{pattern_id}_{timestamp}.mdc"
        filepath = DRAFTS_DIR / filename
        try:
            filepath.write_text(rule_draft, encoding="utf-8")
        except Exception as e:
            logger.warning("写入草案文件失败 %s: %s", filepath, e)
            continue

        try:
            rel_path = filepath.relative_to(_PROJECT_ROOT)
            file_str = rel_path.as_posix()
        except ValueError:
            file_str = str(filepath)

        drafts.append(
            {
                "pattern": pattern_summary,
                "frequency": freq,
                "rule_draft": rule_draft[:500] + "..." if len(rule_draft) > 500 else rule_draft,
                "file": file_str,
            }
        )

    return {
        "ok": True,
        "patterns_found": patterns_found,
        "drafts_generated": len(drafts),
        "drafts": drafts,
        "input_sources": {
            "feedback_events": len(db_events or []),
            "log_archive_summaries": len(summary_events),
        },
    }


# ---------------------------------------------------------------------------
# 审批闭环：review / approve / reject（v2 新增 — 人在回路铁律）
# ---------------------------------------------------------------------------

REVIEW_STATE_FILE = DRAFTS_DIR / "_review_state.json"
RULES_DIR = _PROJECT_ROOT / ".cursor" / "rules"
AUDIT_FILE = _PROJECT_ROOT / "data" / "cognitive_distill" / "audit.jsonl"

_MAX_PREVIEW_SLICE = 300
_MAX_META_READ = 65536

# 控制台「分类 / 情境 / 处置建议」— 对齐人在回路，不默认把源码当摘要（大王可读）
_KIND_META: Dict[str, tuple[str, str]] = {
    "deviation": (
        "偏差模式",
        "来自重复偏差/反馈聚类。审：是否真覆盖问题域、与现有 auto-distilled 是否重复；拿不准先预览再批。",
    ),
    "spot_check": (
        "Spot 抽检",
        "来自 Spot Check 归纳。审：门禁表述是否过宽/过窄，是否与 spot_check 流程一致。",
    ),
    "thinking_quality": (
        "思维质量",
        "审：维度与扣分是否可执行，是否与治理文档冲突。",
    ),
    "embodied": (
        "具身状态",
        "审：状态提示是否适合长期挂载。",
    ),
    "subconscious": (
        "潜意识 / 会话",
        "审：与会话记忆、路由规范是否一致。",
    ),
    "pitfall": (
        "陷阱复盘",
        "审：避坑条款是否可验证、是否过拟合单次事故。",
    ),
    "spot": (
        "Spot 相关",
        "审：同上 Spot 抽检原则。",
    ),
}


def _parse_frontmatter_dict(text: str) -> Dict[str, Any]:
    """解析 .mdc 顶部 YAML frontmatter（失败则返回空 dict）。"""
    m = re.match(r"^---\s*\r?\n(.*?)\r?\n---\s*\r?\n", text, re.DOTALL)
    if not m:
        return {}
    block = m.group(1)
    try:
        import yaml  # type: ignore

        loaded = yaml.safe_load(block)
        return loaded if isinstance(loaded, dict) else {}
    except Exception:
        out: Dict[str, Any] = {}
        for line in block.splitlines():
            ls = line.strip()
            if ls.startswith("description:"):
                out["description"] = ls.split(":", 1)[1].strip().strip("\"'")
            elif re.match(r"^alwaysApply\s*:", ls):
                out["alwaysApply"] = "true" in ls.lower()
        return out


def _first_markdown_title(text: str) -> str:
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("#"):
            return s.lstrip("#").strip()
    return ""


def _pattern_kind_from_filename(filename: str) -> str:
    stem = Path(filename).stem
    parts = stem.split("_")
    if len(parts) >= 3 and parts[0] == "draft":
        return "_".join(parts[1:-1]) if len(parts) > 3 else parts[1]
    return "unknown"


def _resolve_kind_key(raw_kind: str) -> str:
    if not raw_kind or raw_kind == "unknown":
        return "unknown"
    for key in sorted(_KIND_META.keys(), key=len, reverse=True):
        if raw_kind == key or raw_kind.startswith(key + "_"):
            return key
    head = raw_kind.split("_")[0]
    return head if head in _KIND_META else head


def _build_draft_ui(path: Path, preview_short: str) -> Dict[str, Any]:
    try:
        raw = path.read_text(encoding="utf-8")[:_MAX_META_READ]
    except OSError:
        raw = preview_short or ""
    fm = _parse_frontmatter_dict(raw)
    title = _first_markdown_title(raw)
    raw_kind = _pattern_kind_from_filename(path.name)
    kind_key = _resolve_kind_key(raw_kind)
    label, guide = _KIND_META.get(
        kind_key,
        (
            "通用规则蒸馏",
            "先读情境与标题；批准后写入 .cursor/rules/ 下 auto-distilled-<pattern>.mdc。不确定则预览全文或先驳回。",
        ),
    )
    desc = str(fm.get("description") or "").replace("[DRAFT]", "").strip()
    always_apply = bool(fm.get("alwaysApply") or fm.get("always_apply"))
    situation_parts: List[str] = [f"【{label}】"]
    if desc:
        d = desc[:240] + ("…" if len(desc) > 240 else "")
        situation_parts.append(d)
    elif title:
        situation_parts.append(f"标题：{title[:180]}{'…' if len(title) > 180 else ''}")
    else:
        situation_parts.append("未解析到描述行，请用「预览」查看正文再批。")
    situation = " ".join(situation_parts)
    guidance = guide
    if always_apply:
        guidance += " （注意：alwaysApply 为 true 时批准后全局挂载规则链。）"
    return {
        "category_label": label,
        "pattern_kind": raw_kind,
        "pattern_kind_resolved": kind_key,
        "situation": situation,
        "guidance": guidance,
        "title_line": title,
        "always_apply": always_apply,
        "technical_file": path.name,
    }


def _append_distill_audit(record: Dict[str, Any]) -> None:
    """审批审计：追加 JSONL，供控制台与复盘读取。"""
    try:
        AUDIT_FILE.parent.mkdir(parents=True, exist_ok=True)
        line = dict(record)
        line.setdefault("ts", datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"))
        with open(AUDIT_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(line, ensure_ascii=False) + "\n")
    except OSError as e:
        logger.warning("distill 审计写入失败: %s", e)


def _load_review_state() -> Dict[str, Any]:
    """加载审批状态文件。"""
    if REVIEW_STATE_FILE.exists():
        try:
            return json.loads(REVIEW_STATE_FILE.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            pass
    return {"approved": {}, "rejected": {}}


def _save_review_state(state: Dict[str, Any]) -> None:
    """保存审批状态文件。"""
    REVIEW_STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    REVIEW_STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def review_drafts() -> Dict[str, Any]:
    """列出所有待审批的规则草案。

    Returns:
        {"ok": bool, "pending": [...], "approved": [...], "rejected": [...]}
        每条含 ``ui``：分类标签、情境句、处置建议（大王可读），``preview`` 仅作展开预览用。
    """
    if not DRAFTS_DIR.exists():
        return {"ok": True, "pending": [], "approved": [], "rejected": [], "schema": "distill_review_v2"}

    state = _load_review_state()
    approved_set = set(state.get("approved", {}).keys())
    rejected_set = set(state.get("rejected", {}).keys())

    pending, approved, rejected = [], [], []
    for f in sorted(DRAFTS_DIR.glob("draft_*.mdc")):
        name = f.name
        preview = f.read_text(encoding="utf-8")[:_MAX_PREVIEW_SLICE]
        ui = _build_draft_ui(f, preview)
        entry: Dict[str, Any] = {"file": name, "preview": preview, "path": str(f), "ui": ui}
        if name in approved_set:
            entry["approved_at"] = state["approved"][name].get("at", "")
            entry["target"] = state["approved"][name].get("target", "")
            approved.append(entry)
        elif name in rejected_set:
            entry["rejected_at"] = state["rejected"][name].get("at", "")
            entry["reason"] = state["rejected"][name].get("reason", "")
            rejected.append(entry)
        else:
            pending.append(entry)

    return {
        "ok": True,
        "pending": pending,
        "approved": approved,
        "rejected": rejected,
        "schema": "distill_review_v2",
    }


def approve_draft(draft_name: str) -> Dict[str, Any]:
    """批准一条规则草案，复制到 .cursor/rules/ 生效。

    Args:
        draft_name: 草案文件名（如 draft_spot_check_20260319014721.mdc）

    Returns:
        {"ok": bool, "target": str, "error": str}
    """
    src = DRAFTS_DIR / draft_name
    if not src.exists():
        return {"ok": False, "target": "", "error": f"草案不存在: {draft_name}"}

    content = src.read_text(encoding="utf-8")

    # 去掉 [DRAFT] 标记
    content = content.replace("[DRAFT] ", "")

    # 生成目标文件名：auto-distilled-{pattern_id}.mdc
    stem = src.stem  # draft_spot_check_20260319014721
    pattern_id = stem.replace("draft_", "").rsplit("_", 1)[0]  # spot_check_20260319014721 → spot_check
    if "_202" in pattern_id:
        pattern_id = pattern_id.split("_202")[0]
    target_name = f"auto-distilled-{pattern_id}.mdc"

    RULES_DIR.mkdir(parents=True, exist_ok=True)
    target = RULES_DIR / target_name

    # 写入带版本追踪的规则
    version_comment = f"<!-- DISTILLED_FROM: {draft_name} | APPROVED: {datetime.now().isoformat()} -->\n"
    target.write_text(version_comment + content, encoding="utf-8")

    state = _load_review_state()
    state.setdefault("approved", {})[draft_name] = {
        "at": datetime.now().isoformat(),
        "target": target_name,
    }
    _save_review_state(state)

    _append_distill_audit(
        {
            "action": "approve",
            "draft": draft_name,
            "target_rule": target_name,
        }
    )

    return {"ok": True, "target": target_name, "error": ""}


def reject_draft(draft_name: str, reason: str = "") -> Dict[str, Any]:
    """驳回一条规则草案。

    Args:
        draft_name: 草案文件名
        reason: 驳回理由

    Returns:
        {"ok": bool, "error": str}
    """
    src = DRAFTS_DIR / draft_name
    if not src.exists():
        return {"ok": False, "error": f"草案不存在: {draft_name}"}

    state = _load_review_state()
    state.setdefault("rejected", {})[draft_name] = {
        "at": datetime.now().isoformat(),
        "reason": reason,
    }
    _save_review_state(state)

    _append_distill_audit(
        {
            "action": "reject",
            "draft": draft_name,
            "reason": (reason or "")[:500],
        }
    )

    return {"ok": True, "error": ""}


def approve_drafts_batch(draft_names: List[str]) -> Dict[str, Any]:
    """批量批准；逐条调用 approve_draft，汇总成功/失败。"""
    results: List[Dict[str, Any]] = []
    ok_n = 0
    for name in draft_names:
        name = str(name).strip()
        if not name:
            continue
        r = approve_draft(name)
        r["draft"] = name
        results.append(r)
        if r.get("ok"):
            ok_n += 1
    return {
        "ok": ok_n > 0 or len(results) == 0,
        "approved_count": ok_n,
        "failed_count": len(results) - ok_n,
        "results": results,
    }


def reject_drafts_batch(draft_names: List[str], reason: str = "") -> Dict[str, Any]:
    """批量驳回。"""
    results: List[Dict[str, Any]] = []
    ok_n = 0
    for name in draft_names:
        name = str(name).strip()
        if not name:
            continue
        r = reject_draft(name, reason=reason)
        r["draft"] = name
        results.append(r)
        if r.get("ok"):
            ok_n += 1
    return {
        "ok": ok_n > 0 or len(results) == 0,
        "rejected_count": ok_n,
        "failed_count": len(results) - ok_n,
        "results": results,
    }


def _main() -> None:
    """命令行入口（v2: 子命令模式）。"""
    parser = argparse.ArgumentParser(
        description="认知蒸馏：从 feedback_events 发现重复模式并生成规则草案",
    )
    sub = parser.add_subparsers(dest="command", help="子命令")

    # distill（默认行为 + 显式子命令）
    p_distill = sub.add_parser("distill", help="执行蒸馏：扫描→聚类→生成草案")
    p_distill.add_argument("--hours", type=int, default=720)
    p_distill.add_argument("--min-freq", type=int, default=3)
    p_distill.add_argument("--max-drafts", type=int, default=5)

    # review
    sub.add_parser("review", help="列出所有草案及其审批状态")

    # approve
    p_approve = sub.add_parser("approve", help="批准草案 → 写入 .cursor/rules/")
    p_approve.add_argument("draft", help="草案文件名（如 draft_spot_check_20260319014721.mdc）")

    # reject
    p_reject = sub.add_parser("reject", help="驳回草案")
    p_reject.add_argument("draft", help="草案文件名")
    p_reject.add_argument("--reason", default="", help="驳回理由")

    args = parser.parse_args()

    # 无子命令时默认执行 distill（向后兼容）
    if args.command is None or args.command == "distill":
        hours = getattr(args, "hours", 720)
        min_freq = getattr(args, "min_freq", 3)
        max_drafts = getattr(args, "max_drafts", 5)
        result = distill_patterns(hours=hours, min_frequency=min_freq, max_drafts=max_drafts)
    elif args.command == "review":
        result = review_drafts()
    elif args.command == "approve":
        result = approve_draft(args.draft)
    elif args.command == "reject":
        result = reject_draft(args.draft, reason=args.reason)
    else:
        parser.print_help()
        return

    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    _main()
