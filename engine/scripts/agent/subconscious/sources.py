"""subconscious_loader 的数据源加载层。

从 `scripts/agent/subconscious_loader.py` 拆出，负责：
- 从 siqqis_core 反馈事件、pitfalls、experiences、king_anchors、deep_memory、
  session_memory、spot_check 等数据源读取原料
- 解析 session-context、心跳、漂移信号
- 读取按需文档快照（frontmatter / 首行标题 / 摘要）
- 按任务关键词召回 knowledge_graph 锚点
- 聚合为 raw_signals，并提供 L1 缓存读写、signals hash

所有函数都对外部依赖做 try/except 包裹，保证数据源缺失时不崩溃。
常量一律从 `.constants` 模块取，避免多处重复定义。
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from .constants import (
    EXEC_CHAIN_SIGNAL,
    _HEARTBEAT_FILE,
    _KG_FILE,
    _ON_DEMAND_DOC_PACKS,
    get_cache_file,
    _PROJECT_ROOT,
)

sys.path.insert(0, str(_PROJECT_ROOT))

logger = logging.getLogger(__name__)


# ── 数据源加载 ────────────────────────────────────────────────────


def _load_feedback_events(hours: int = 168, limit: int = 20) -> List[Dict[str, Any]]:
    """从 feedback_events 读取近 N 小时 severity>=warning 的反馈。"""
    try:
        from siqqis_core.data_service import SiqqisCoreDataService

        svc = SiqqisCoreDataService()
        raw = svc.get_feedback(severity=None, hours=hours, limit=limit * 3)
        return [e for e in raw if (e.get("severity") or "").lower() in ("warning", "critical")][:limit]
    except Exception as e:
        logger.debug("feedback_events 不可用: %s", e)
        return []


def _load_pitfalls(agent_id: str) -> List[Dict[str, Any]]:
    """通过 memory_retrieval 合并 DB + 文件坑记录，按 specialist 过滤。"""
    try:
        from utils.memory_retrieval import load_pitfalls

        all_pitfalls = load_pitfalls()
        return [item for item in all_pitfalls if agent_id in (item.get("specialists") or [])]
    except Exception:
        try:
            p = _PROJECT_ROOT / "data" / "agent_memory" / "pitfalls.json"
            if not p.exists():
                return []
            data = json.loads(p.read_text(encoding="utf-8"))
            items = data if isinstance(data, list) else data.get("pitfalls", [])
            return [item for item in items if agent_id in (item.get("specialists") or [])]
        except Exception as e:
            logger.debug("pitfalls 不可用: %s", e)
            return []


def _load_experiences_for_inject(agent_id: str, limit: int = 2) -> List[Dict[str, Any]]:
    """读取 OEL 上下文层提取的经验，按 specialist 过滤（含 'all'）。

    对应 scripts/agent/experiential_self_extraction.py 的 commit 产物。
    注入原则：最近 commit 的优先，已 commit 即默认 on-policy 可信。
    """
    try:
        p = _PROJECT_ROOT / "data" / "agent_memory" / "experiences.json"
        if not p.exists():
            return []
        raw = json.loads(p.read_text(encoding="utf-8"))
        items = raw if isinstance(raw, list) else []

        def _match(item: Dict[str, Any]) -> bool:
            specs = item.get("specialists") or []
            if "all" in specs:
                return True
            return agent_id in specs

        filtered = [e for e in items if _match(e)]
        filtered.sort(key=lambda e: str(e.get("extracted_at", "")), reverse=True)
        return filtered[:limit]
    except Exception as e:
        logger.debug("experiences 不可用: %s", e)
        return []


def _load_king_anchors(limit: int = 5) -> List[Dict[str, Any]]:
    """从 king_anchors.json（主）、king_evolution/anchors.jsonl 与 data/king_anchors.jsonl（legacy）合并读取最近 N 条。

    Wave D 格式收敛: king_anchors.json 为唯一写入格式，jsonl 保留只读兼容。
    """
    items: List[Dict[str, Any]] = []

    # ── 主数据源: king_anchors.json (Wave D 唯一写入格式) ──
    json_path = _PROJECT_ROOT / "data" / "agent_memory" / "king_anchors.json"
    try:
        if json_path.exists():
            data = json.loads(json_path.read_text(encoding="utf-8"))
            anchors: list = []
            if isinstance(data, list):
                anchors = data
            elif isinstance(data, dict) and "anchors" in data:
                anchors = data.get("anchors", [])
            for entry in reversed(anchors[-limit:]):
                if isinstance(entry, dict):
                    items.append({
                        "ts": entry.get("ts", ""),
                        "anchor": entry.get("anchor", ""),
                        "context": entry.get("context", ""),
                        "precedence": entry.get("precedence", 5),
                        "source": entry.get("source", ""),
                    })
    except Exception as e:
        logger.debug("king_anchors.json 不可用: %s", e)

    # ── Legacy 数据源: jsonl 只读兼容 ──
    from utils.storage_roots import get_king_evolution_root  # P3 拆桥(2026-09-05): 热根统一寻址
    paths = [
        get_king_evolution_root() / "anchors.jsonl",
        _PROJECT_ROOT / "data" / "king_anchors.jsonl",
    ]
    try:
        for p in paths:
            if not p.exists():
                continue
            lines = [ln.strip() for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()]
            for ln in reversed(lines[-limit:]):
                try:
                    items.append(json.loads(ln))
                except json.JSONDecodeError:
                    continue
        seen: set[str] = set()
        uniq: List[Dict[str, Any]] = []
        for it in reversed(items):
            key = json.dumps(it, sort_keys=True, ensure_ascii=False)
            if key in seen:
                continue
            seen.add(key)
            uniq.append(it)
            if len(uniq) >= limit:
                break
        return list(reversed(uniq))
    except Exception as e:
        logger.debug("king_anchors 不可用: %s", e)
        return []


# ── Wave B1: 大王偏好信号关键词 ──
_KING_PREFERENCE_KEYWORDS = ["大王说", "大王偏好", "大王强调", "大王喜欢", "大王习惯"]


def _load_king_preference_signals(limit: int = 3) -> list[str]:
    """从 deep_memory verified_patterns 中提取大王偏好信号（Wave B1）。

    扫描 data/deep_memory/verified_patterns.jsonl，匹配大王关键词，
    提取为 king preference 信号供潜意识注入。
    """
    p = _PROJECT_ROOT / "data" / "deep_memory" / "verified_patterns.jsonl"
    if not p.exists():
        return []
    try:
        lines = [ln.strip() for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()]
        out: list[str] = []
        for ln in reversed(lines):
            try:
                o = json.loads(ln)
            except json.JSONDecodeError:
                continue
            sample = str(o.get("sample", "") or "")
            pk = o.get("pattern_key", "")[:12]
            # 关键词匹配
            matched = [kw for kw in _KING_PREFERENCE_KEYWORDS if kw in sample]
            if matched:
                out.append(f"👑[king_pref:{','.join(matched)}] {pk}… {sample[:120]}")
                if len(out) >= limit:
                    break
        return list(reversed(out))
    except Exception as e:
        logger.debug("king_preference_signals 不可用: %s", e)
        return []


def _load_deep_memory_verified(limit: int = 4) -> List[str]:
    """慢层：经多次验证的 pattern 摘要（data/deep_memory/verified_patterns.jsonl）。"""
    p = _PROJECT_ROOT / "data" / "deep_memory" / "verified_patterns.jsonl"
    if not p.exists():
        return []
    try:
        lines = [ln.strip() for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()]
        out: List[str] = []
        for ln in reversed(lines[-limit:]):
            try:
                o = json.loads(ln)
            except json.JSONDecodeError:
                continue
            pk = o.get("pattern_key", "")[:12]
            out.append(f"🧬[deep_memory] {pk}… {str(o.get('sample', ''))[:120]}")
        return list(reversed(out))
    except Exception as e:
        logger.debug("deep_memory 不可用: %s", e)
        return []


def _load_session_memory(session_id: str) -> List[str]:
    """从 session_memory/{session_id}/ 读取当天的 .md 文件内容。"""
    if not session_id:
        return []
    try:
        today = datetime.now().strftime("%Y-%m-%d")
        base = _PROJECT_ROOT / "data" / "session_memory" / session_id
        if not base.is_dir():
            return []
        md_file = base / f"{today}.md"
        if not md_file.exists():
            return []
        return [md_file.read_text(encoding="utf-8")]
    except Exception as e:
        logger.debug("session_memory 不可用: %s", e)
        return []


def _load_spot_check_failures(hours: int = 168, limit: int = 10) -> List[Dict[str, Any]]:
    """从 feedback_events 中 feedback_type=spot_check 提取最近失败的质检。"""
    try:
        from siqqis_core.data_service import SiqqisCoreDataService

        svc = SiqqisCoreDataService()
        raw = svc.get_feedback(
            feedback_type="spot_check",
            severity=None,
            hours=hours,
            limit=limit * 2,
        )
        failed = []
        for e in raw:
            data = e.get("data") or {}
            overall = (data.get("overall") or "").lower()
            if overall in ("fail", "partial"):
                failed.append(e)
            if len(failed) >= limit:
                break
        return failed
    except Exception as e:
        logger.debug("spot_check 不可用: %s", e)
        return []


def _parse_event_time(evt: Dict[str, Any]) -> Optional[datetime]:
    """解析 feedback event 时间戳。"""
    for k in ("timestamp", "created_at", "ts"):
        v = evt.get(k)
        if not v:
            continue
        try:
            dt = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc)
        except Exception:
            continue
    return None


def _load_task_context_from_session() -> Dict[str, Any]:
    """从 session-context.mdc 提取任务续接指针（近期决策 + 未完成事项）。

    供 carry-over 使用：大王说"继续"时，模型直接拿到上轮做到哪、下一步做什么。
    """
    result: Dict[str, Any] = {"decisions": [], "unfinished": [], "raw_excerpt": ""}
    try:
        ctx_file = _PROJECT_ROOT / ".cursor" / "rules" / "session-context.mdc"
        if not ctx_file.exists():
            return result
        text = ctx_file.read_text(encoding="utf-8")

        _ITEM_RE = re.compile(
            r"\d+\.\s+\*\*([^*]+)\*\*[：:](.+?)(?=\n\s*\d+\.|\n\s*\*\*|\Z)",
            re.DOTALL,
        )

        def _extract_section(header_keyword: str) -> List[str]:
            pattern = re.compile(
                r"\*\*[^*]*" + re.escape(header_keyword) + r"[^*]*\*\*",
                re.IGNORECASE,
            )
            m = pattern.search(text)
            if not m:
                return []
            after = text[m.end() :]
            boundary = re.search(r"\n\s*\*\*[^*]+\*\*", after)
            block = after[: boundary.start()] if boundary else after
            items = _ITEM_RE.findall(block)
            return [f"{t.strip()}: {b.strip()[:120]}" for t, b in items[:5]]

        result["decisions"] = _extract_section("关键决策")
        result["unfinished"] = _extract_section("未解决") or _extract_section("待办")

        excerpt_lines = []
        for line in text.splitlines():
            line_s = line.strip()
            if line_s.startswith(("1.", "2.", "3.")) and "**" in line_s:
                excerpt_lines.append(line_s[:150])
        result["raw_excerpt"] = "\n".join(excerpt_lines[:8])
    except Exception as e:
        logger.debug("session-context 读取失败: %s", e)
    return result


def _load_drift_signals() -> List[str]:
    """漂移监测：检测错误率上升/critical 聚集，产出预警信号。"""
    signals: List[str] = []
    try:
        events = _load_feedback_events(hours=48, limit=120)
        now = datetime.now(timezone.utc)
        recent_cutoff = now - timedelta(hours=24)
        prev_cutoff = now - timedelta(hours=48)

        recent_warn = recent_critical = prev_warn = prev_critical = 0
        for e in events:
            sev = (e.get("severity") or "").lower()
            t = _parse_event_time(e)
            if t is None:
                continue
            if t >= recent_cutoff:
                if sev == "critical":
                    recent_critical += 1
                elif sev == "warning":
                    recent_warn += 1
            elif prev_cutoff <= t < recent_cutoff:
                if sev == "critical":
                    prev_critical += 1
                elif sev == "warning":
                    prev_warn += 1

        recent_total = recent_warn + recent_critical
        prev_total = prev_warn + prev_critical
        if recent_critical >= 2:
            signals.append(f"⚠[drift] 近24h critical={recent_critical}，进入防漂移模式（先证据后执行）")
        if recent_total >= max(4, prev_total + 3):
            signals.append(f"⚠[drift] 近24h告警激增 {recent_total} vs 前24h {prev_total}")

        spot = _load_spot_check_failures(hours=48, limit=50)
        if len(spot) >= 3:
            signals.append(f"⚠[drift] 近48h spot_check失败/部分失败={len(spot)}，执行前必须自检")
    except Exception as e:
        logger.debug("drift_signals 不可用: %s", e)
    return signals


def _load_heartbeat_signal() -> List[str]:
    """心跳信号：系统运行状态用于执行前稳定性提醒。"""
    try:
        if not _HEARTBEAT_FILE.exists():
            return []
        hb = json.loads(_HEARTBEAT_FILE.read_text(encoding="utf-8"))
        status = str(hb.get("status", "unknown"))
        cycle = hb.get("cycle", "?")
        uptime = hb.get("uptime_seconds", 0)
        return [f"💓[heartbeat] status={status} cycle={cycle} uptime={uptime}s"]
    except Exception as e:
        logger.debug("heartbeat 信号不可用: %s", e)
        return []


def _extract_task_keywords(task_hint: str) -> List[str]:
    tokens = re.findall(r"[\u4e00-\u9fffA-Za-z0-9_]+", task_hint or "")
    out = []
    for t in tokens:
        t = t.strip()
        if len(t) < 2:
            continue
        if t.lower() in ("the", "and", "for", "with", "debug"):
            continue
        out.append(t)
    dedup: List[str] = []
    seen = set()
    for t in out:
        k = t.lower()
        if k in seen:
            continue
        seen.add(k)
        dedup.append(t)
    return dedup[:6]


def _parse_frontmatter_text(text: str) -> Dict[str, str]:
    """轻量解析 frontmatter 键值。"""
    match = re.match(r"^---\s*\n(.*?)\n---", text, re.DOTALL)
    if not match:
        return {}
    meta: Dict[str, str] = {}
    for raw in match.group(1).splitlines():
        line = raw.strip()
        kv = re.match(r"^(\w+)\s*:\s*(.*)$", line)
        if not kv:
            continue
        meta[kv.group(1)] = kv.group(2).strip().strip("\"'")
    return meta


def _extract_first_markdown_title(text: str) -> str:
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("# "):
            return line[2:].strip()
    return ""


def _extract_first_meaningful_line(text: str) -> str:
    body = re.sub(r"^---\s*\n.*?\n---\s*", "", text, count=1, flags=re.DOTALL)
    for raw in body.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith(("---", "<!--", "#", "§", "|")):
            continue
        if line.startswith(">"):
            line = line.lstrip(">").strip()
        if line:
            return line
    return ""


def _read_doc_snapshot(path: Path) -> Optional[Dict[str, str]]:
    try:
        if not path.exists():
            return None
        text = path.read_text(encoding="utf-8")
        meta = _parse_frontmatter_text(text)
        title = meta.get("description") or _extract_first_markdown_title(text) or path.stem
        status = meta.get("status") or ("active" if path.suffix == ".mdc" else "unknown")
        summary = _extract_first_meaningful_line(text) or meta.get("description", "")
        rel_path = path.relative_to(_PROJECT_ROOT).as_posix()
        return {
            "title": title,
            "status": status,
            "summary": summary,
            "path": rel_path,
        }
    except Exception as e:
        logger.debug("读取按需文档快照失败 %s: %s", path, e)
        return None


def _load_authoritative_doc_hints(task_hint: str, limit: int = 3) -> List[str]:
    """按任务关键词注入权威文档摘要，而不是只给知识图谱路径锚点。"""
    if not task_hint:
        return []
    task_low = task_hint.lower()
    hints: List[str] = []
    matched_docs = 0
    for pack in _ON_DEMAND_DOC_PACKS:
        keywords = pack.get("keywords") or ()
        if not any(str(kw).lower() in task_low for kw in keywords):
            continue
        snapshot = _read_doc_snapshot(pack["path"])
        if not snapshot:
            continue
        hints.append(f"📚[doc] {snapshot['title'][:60]} status={snapshot['status']} ({snapshot['path']})")
        if snapshot.get("summary"):
            hints.append(f"🧾[doc_summary] {snapshot['summary'][:140]}")
        for line in list(pack.get("focus_lines") or [])[:2]:
            hints.append(f"📌[constraint] {str(line)[:140]}")
        matched_docs += 1
        if matched_docs >= limit:
            break
    return hints


_KG_RECALL_TYPES = frozenset(
    {"doc", "doc_section", "code_unit", "module", "config", "data_artifact"}
)
_POTENTIAL_INDEX_FILE: Path = _PROJECT_ROOT / "data" / "potential_index.json"


def _load_potential_index() -> dict | None:
    """懒加载辛势索引缓存（56K 节点，含 coherence/tension）。"""
    try:
        if not _POTENTIAL_INDEX_FILE.exists():
            return None
        return json.loads(_POTENTIAL_INDEX_FILE.read_text(encoding="utf-8"))
    except Exception:
        return None


def _load_kg_hints(task_hint: str, limit: int = 5) -> List[str]:
    """知识图谱按需召回：从洋葱图谱提取与任务相关的多类型节点 + 辛势信号。

    召回维度:
    - doc/doc_section: 相关文档锚点
    - code_unit/module: 相关代码热点
    - config/data_artifact: 相关配置/数据
    - 辛势信号: 匹配节点的 coherence(和谐度)/tension(冲突度)
    """
    if not task_hint:
        return []
    try:
        if not _KG_FILE.exists():
            return []
        keywords = _extract_task_keywords(task_hint)
        if not keywords:
            return []
        kg = json.loads(_KG_FILE.read_text(encoding="utf-8"))
        nodes = kg.get("nodes") if isinstance(kg, dict) else []
        if not isinstance(nodes, list):
            return []
        # 加载辛势索引（可选，加载失败不影响主流程）
        pi = _load_potential_index()
        pi_states = (pi or {}).get("states") or {}
        hits: List[str] = []
        for n in nodes:
            if not isinstance(n, dict):
                continue
            node_type = (n.get("type") or "").lower()
            if node_type not in _KG_RECALL_TYPES:
                continue
            node_id = str(n.get("id", ""))
            label = str(n.get("label", ""))
            meta = n.get("meta") or {}
            path = str(meta.get("path", ""))
            text = f"{label} {path} {node_id}".lower()
            if not any(kw.lower() in text for kw in keywords):
                continue
            # 构建节点类型标记
            type_tag = {"doc": "doc", "doc_section": "doc", "code_unit": "code", "module": "mod",
                        "config": "cfg", "data_artifact": "data"}.get(node_type, node_type)
            hint = f"🕸[kg:{type_tag}] {label[:50]}"
            if path:
                hint += f" ({path[:60]})"
            # 注入辛势信号（coherence/tension）
            pi_entry = pi_states.get(node_id) if pi_states else None
            if pi_entry and isinstance(pi_entry, dict):
                coh = pi_entry.get("coherence")
                ten = pi_entry.get("tension")
                if coh is not None or ten is not None:
                    coh_str = f"coh={coh:.2f}" if isinstance(coh, (int, float)) else ""
                    ten_str = f"ten={ten:.2f}" if isinstance(ten, (int, float)) else ""
                    signal = " ".join(filter(None, [coh_str, ten_str]))
                    hint += f" ⚡{signal}"
                    # 高张力预警
                    if isinstance(ten, (int, float)) and ten > 1.0:
                        hint += " ⚠高冲突"
            hits.append(hint)
            if len(hits) >= limit:
                break
        return hits
    except Exception as e:
        logger.debug("kg_hints 不可用: %s", e)
        return []


# ── 信号聚合 ──────────────────────────────────────────────────────


def _load_cognitive_atoms(limit: int = 5) -> List[Dict[str, Any]]:
    """加载认知原子（cognitive_distiller 产出），按 evidence_count 降序取 top N。

    数据源: data/cognitive_distill/atoms.jsonl
    过期原子（expires_at < now）自动跳过。
    """
    try:
        p = _PROJECT_ROOT / "data" / "cognitive_distill" / "atoms.jsonl"
        if not p.exists():
            return []
        now_iso = datetime.now(timezone.utc).isoformat()
        atoms: List[Dict[str, Any]] = []
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                atom = json.loads(line)
            except json.JSONDecodeError:
                continue
            # 跳过已过期原子
            if atom.get("expires_at", "") < now_iso:
                continue
            atoms.append(atom)
        # 按 evidence_count 降序
        atoms.sort(key=lambda a: a.get("evidence_count", 0), reverse=True)
        return atoms[:limit]
    except Exception as e:
        logger.debug("cognitive_atoms 不可用: %s", e)
        return []


def _build_raw_signals(
    agent_id: str,
    session_id: str,
    task_hint: str = "",
) -> List[str]:
    """聚合多源信号列表（含漂移监测、知识图谱、执行链信号）。"""
    signals: List[str] = []
    signals.append(EXEC_CHAIN_SIGNAL)

    seen_feedback: set[str] = set()
    for e in _load_feedback_events(hours=168, limit=8):
        sev = (e.get("severity") or "").upper()
        ft = e.get("feedback_type") or "feedback"
        data = e.get("data") or {}
        msg = json.dumps(data, ensure_ascii=False)[:200] if data else ""
        line = f"⚠[feedback] {sev} {ft}: {msg}"
        if line in seen_feedback:
            continue
        seen_feedback.add(line)
        signals.append(line)
        if len(seen_feedback) >= 3:
            break

    for p in _load_pitfalls(agent_id)[:2]:
        title = p.get("title") or ""
        problem = (p.get("problem") or "")[:80]
        signals.append(f"💡[pitfall] {title}: {problem}")

    for e in _load_experiences_for_inject(agent_id, limit=2):
        cat = str(e.get("category", "insight"))
        title = str(e.get("title") or "")
        extraction = str(e.get("extraction") or "")[:100]
        icon = {"insight": "🧭", "highlight": "✨", "skill": "🪷", "scar": "🩹"}.get(cat, "💡")
        signals.append(f"{icon}[exp:{cat}] {title}: {extraction}")

    for a in _load_king_anchors(limit=5):
        if isinstance(a, dict):
            txt = json.dumps(a, ensure_ascii=False)[:100]
        else:
            txt = str(a)[:100]
        signals.append(f"🎯[anchor] {txt}")

    for ks in _load_king_preference_signals(limit=3):
        signals.append(ks)

    for dm in _load_deep_memory_verified(limit=4):
        signals.append(dm)

    for content in _load_session_memory(session_id):
        excerpt = content.strip()[:500].replace("\n", " ")
        if excerpt:
            signals.append(f"📋[session] {excerpt}")

    for e in _load_spot_check_failures(hours=168, limit=3):
        data = e.get("data") or {}
        results = data.get("results") or {}
        details = (data.get("details") or "")[:80]
        signals.append(f"⚠[spot_check] fail: {json.dumps(results, ensure_ascii=False)} {details}")

    for s in _load_drift_signals():
        signals.append(s)

    for s in _load_heartbeat_signal():
        signals.append(s)

    for s in _load_authoritative_doc_hints(task_hint, limit=3):
        signals.append(s)

    for s in _load_kg_hints(task_hint, limit=3):
        signals.append(s)

    # 认知原子信号（cognitive_distiller 产出）
    for atom in _load_cognitive_atoms(limit=5):
        severity = atom.get("severity", "bud")
        icon = {"thorn": "🌵", "bud": "🌱", "rose": "🌹"}.get(severity, "💡")
        topic = (atom.get("topic") or "")[:60]
        lesson = (atom.get("lesson") or "")[:100]
        hint = (atom.get("actionable_hint") or "")[:80]
        ev = atom.get("evidence_count", 0)
        signals.append(f"{icon}[atom:{severity}] {topic} | {lesson} → {hint} (ev={ev})")

    return signals


# ── L1 缓存层 ─────────────────────────────────────────────────────


def _signals_hash(signals: List[str]) -> str:
    """计算信号列表的 content hash，用于缓存失效判断。"""
    content = "\n".join(sorted(signals))
    return hashlib.sha256(content.encode("utf-8")).hexdigest()[:16]


def _load_cache() -> Dict[str, Any]:
    """加载缓存文件。"""
    try:
        cache_file = get_cache_file()
        if cache_file.exists():
            return json.loads(cache_file.read_text(encoding="utf-8"))
    except Exception:
        pass
    return {}


def _save_cache(cache: Dict[str, Any]) -> None:
    """保存缓存文件。"""
    try:
        cache_file = get_cache_file()
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        cache_file.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as e:
        logger.debug("缓存写入失败: %s", e)
