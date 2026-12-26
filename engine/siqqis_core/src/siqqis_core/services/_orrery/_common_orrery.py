"""
SIQQIS_CORE kernel orrery source of truth.

This module owns SIQQIS_CORE-side siqqis snapshot production:
- genome
- north star
- big dipper

API routers outside `siqqis_core/` should only act as thin compatibility shims.
"""

from __future__ import annotations

import json
import math
import socket
import time
from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Tuple

from siqqis_core.src.siqqis_core.services.kernel_orrery_code_facts import (
    _compute_code_facts_trend,
    _load_code_facts_history,
    compute_code_facts_signal,
    compute_code_facts_snapshot as _compute_code_facts_snapshot_impl,
)

PROJECT_ROOT = Path(__file__).resolve().parents[5]


def _safe_relative_to(path: Path, base: Path) -> str:
    """Return relative path string; fall back to path.name when on different roots (UNC vs local)."""
    try:
        return str(path.relative_to(base))
    except ValueError:
        return str(path.name)

# W6-1 · 跨链桥断裂根因修复（与 W5-4 cognitive_brief.json 同根因）：
# `governance_health_check.py` 在 env bootstrap 后把 `latest_check.json` 写到
# `get_data_root()` 指向的 NAS 挂载；而本 orrery 模块此前一直读
# `PROJECT_ROOT / "data" / "governance" / "latest_check.json"`（项目本地）。
# 读写分裂 → gov_check={} → gov_score=0 → eight_dim_eval/gate_enforcement/
# evo_evaluate 三节点 health=0 → cross_chain_bridge 4 条桥 health<60 → fail。
# 修复：所有运行时 artifact 读取统一走 DATA_ROOT（SSOT：utils.storage_roots）。
# 注意：必须 **lazy** 求值。env_bootstrap 可能在本模块 import 后才执行；
# 若用 import-time 快照，会固化到 PROJECT_ROOT/data（本地），bootstrap 注入的
# SIQQIS_DATA_PATH / SIQQIS_STORAGE_ROOT 不会被反应到本模块。
#
# W6-1 增强（F1）：caller 若是一次性诊断脚本 / 守护子线程，未手动 bootstrap，
# `get_data_root()` 会退回本地空 `PROJECT_ROOT/data`，导致 `latest_check.json`
# 读不到、`gov_check={}`、eight_dim_eval / gate_enforcement health=0、
# `cross_chain_bridge` 四桥弱。修复：首次 `_resolve()` 若在解析根下找不到
# sentinel 文件，兜底触发一次幂等 `bootstrap()` 再重解析，让所有下游自动
# 看到 .env.development 定义的 SIQQIS_DATA_PATH / SIQQIS_STORAGE_ROOT（NAS SSOT）。
try:
    from utils.storage_roots import get_data_root as _get_data_root
except Exception:
    _get_data_root = None  # type: ignore

_lazy_bootstrap_attempted = False


class _LazyDataRoot:
    """行为等价于 Path：同时支持 / op、str()、.exists()、.glob() 等。"""

    __slots__ = ()

    def _resolve(self) -> Path:
        global _lazy_bootstrap_attempted
        if _get_data_root is None:
            return PROJECT_ROOT / "data"
        try:
            root = _get_data_root()
        except Exception:
            return PROJECT_ROOT / "data"
        if not _lazy_bootstrap_attempted:
            _lazy_bootstrap_attempted = True
            sentinel = root / "governance" / "latest_check.json"
            if not sentinel.exists():
                try:
                    from utils.env_bootstrap import bootstrap

                    bootstrap(verbose=False)
                    root = _get_data_root()
                except Exception:
                    pass
        return root

    def __truediv__(self, other):
        return self._resolve() / other

    def __rtruediv__(self, other):
        return other / self._resolve()

    def __fspath__(self) -> str:
        return str(self._resolve())

    def __str__(self) -> str:
        return str(self._resolve())

    def __repr__(self) -> str:
        return f"_LazyDataRoot({self._resolve()!r})"

    def __getattr__(self, name):
        return getattr(self._resolve(), name)


DATA_ROOT = _LazyDataRoot()

try:
    from utils.governance_metrics import read_main_bridge_index_projection
except ImportError:

    def read_main_bridge_index_projection(*_a, **_kw):
        return {}


# 九链智能链：`model_usage_unified` 尾部窗口；过小易被单次探针风暴占满
MODEL_USAGE_HEALTH_TAIL = 800
# 同源 (route,error) 失败在窗口内最多计入条数，避免守护/预热重复探测把链分打成个位数
INTEL_FAILURE_BURST_CAP = 12

# 能力总览六桥 camera 焦点：与 docs/platform/SIQQIS_SPATIAL_CONTROL_DESIGN.md §3.0 六条主跨链一致
CANONICAL_UI_BRIDGE_FOCUS: Dict[str, Tuple[str, str]] = {
    "trust_gate": ("runtime_gate", "gate_enforcement"),
    "audit_trail": ("inference_engine", "audit_log"),
    "governance_eval": ("eight_dim_eval", "evo_evaluate"),
    "evolution_drive": ("pipeline_engine", "evo_perceive"),
    "business_feedback": ("multimodal_qc", "review_board"),
    "cognitive_sync": ("intent_classifier", "funnel_memory"),
}


def cross_link_id(src: str, tgt: str) -> str:
    return f"cross_{src}_{tgt}"


def audit_sink_freshness_score() -> float:
    """审计落盘新鲜度 0..1，与治理巡检同源路径。"""
    candidate_paths = [
        PROJECT_ROOT / "logs" / "audit_agents.jsonl",
        PROJECT_ROOT / "logs" / "gateway_audit.jsonl",
        DATA_ROOT / "audit_log.jsonl",
    ]
    now = time.time()
    best = 0.0
    for path in candidate_paths:
        if not path.exists():
            continue
        age_hours = _freshness_age_hours(path, candidate_fields=("ts", "timestamp", "updated_at"))
        if age_hours is None:
            continue
        if age_hours <= 24:
            best = max(best, 1.0)
        elif age_hours <= 72:
            best = max(best, 0.75)
        elif age_hours <= 168:
            best = max(best, 0.5)
        else:
            best = max(best, 0.3)
    return best


def audit_trail_bridge_score(src_node: dict, tgt_node: dict) -> float:
    src_pulse = int(src_node.get("pulse", 0) or 0)
    source_active = 1.0 if src_pulse > 0 else 0.4
    sink_freshness = audit_sink_freshness_score()
    target_health = float(tgt_node.get("health", 0.0) or 0.0)
    sink_health = max(target_health, sink_freshness)
    return round((source_active * 0.35 + sink_health * 0.65) * 100, 1)


def bridge_health_score(link: dict, src_node: dict, tgt_node: dict) -> float:
    link_type = str(link.get("type", "") or "")
    if link_type == "audit_trail":
        return audit_trail_bridge_score(src_node, tgt_node)
    h_src = float(src_node.get("health", 0.0) or 0.0)
    h_tgt = float(tgt_node.get("health", 0.0) or 0.0)
    return round((h_src + h_tgt) / 2 * 100, 1)


def evolution_history_metrics_from_genome(genome: dict) -> Dict[str, Any]:
    """与 api.settings_siqqis_blocks.siqqis_evolution_history 同一合并口径。

    2026-09-06 评分体检（ADR-0376）重写计分纪律：
      - 九链链分 = chain_* 节点健康均值（已由 compute_node_health 排除不在形/断供成员）；
        该节点无分→ score=None + na_reason，**不再回落到成熟度公式**。
        旧回落路径会在探针缺失时凭空造出一个看上去合理的分数。
      - mature/emerging/vision 只计「有实探针数据」的节点；不在形/断供节点
        单列 out_of_scope / blind_no_data 计数（旧版把声明期硬编的 status 当实况）。
    """
    nodes = genome.get("nodes", [])
    chain_maturity: Dict[str, Dict[str, Any]] = {}
    chain_health_scores: Dict[str, float] = {}
    chain_node_meta: Dict[str, Dict[str, Any]] = {}
    total_mature = 0
    total_emerging = 0
    total_vision = 0

    def _bucket(chain: str) -> Dict[str, Any]:
        if chain not in chain_maturity:
            chain_maturity[chain] = {
                "mature": 0,
                "emerging": 0,
                "vision": 0,
                "out_of_scope": 0,
                "blind_no_data": 0,
                "score": 0,
            }
        return chain_maturity[chain]

    for n in nodes:
        node_id = str(n.get("id", ""))
        chain = str(n.get("group", "unknown"))
        if node_id.startswith("chain_"):
            health = n.get("health")
            if isinstance(health, (int, float)):
                chain_health_scores[chain] = round(float(health) * 100, 1)
            chain_node_meta[chain] = n
            _bucket(chain)
            continue
        bucket = _bucket(chain)
        if n.get("out_of_scope"):
            bucket["out_of_scope"] += 1
            continue
        if not isinstance(n.get("health"), (int, float)):
            bucket["blind_no_data"] += 1
            continue
        m = n.get("status", "vision")
        if m == "mature":
            total_mature += 1
        elif m == "emerging":
            total_emerging += 1
        else:
            total_vision += 1
        if m in ("mature", "emerging", "vision"):
            bucket[m] = bucket.get(m, 0) + 1

    for chain, cm in chain_maturity.items():
        if chain in chain_health_scores:
            cm["score"] = chain_health_scores[chain]
        elif chain in chain_node_meta:
            cm["score"] = None
            _node = chain_node_meta[chain]
            cm["na_reason"] = str(_node.get("alert") or "链健度无实数据（不在形或全器官断供）")
        else:
            total_c = cm["mature"] + cm["emerging"] + cm["vision"]
            if total_c > 0:
                cm["score"] = round((cm["mature"] * 3 + cm["emerging"] * 2 + cm["vision"]) / (total_c * 3) * 100, 1)
            else:
                cm["score"] = None
                cm["na_reason"] = "无在册器官节点"
        _node = chain_node_meta.get(chain) or {}
        for _k in ("coverage", "n_scored", "n_in_scope", "n_members", "n_out_of_scope", "n_blind"):
            if _k in _node:
                cm[_k] = _node[_k]
        cm["blind"] = bool(_node.get("blind")) if _node else cm["score"] is None

    return {
        "chain_maturity": chain_maturity,
        "chain_health_scores": chain_health_scores,
        "total_mature": total_mature,
        "total_emerging": total_emerging,
        "total_vision": total_vision,
    }


def compute_chain_scores_ssot(genome: dict) -> Dict[str, Dict[str, Any]]:
    """九链行星节点 chain_* → 面板用 score(0–100) + blind + 覆盖度元数据。

    score=None 表示「不具代表性」（全器官不在形或断供），面板渲染为 —，
    而非旧版被 0.5 顶替后看上去像“中等健康”的假数字。
    """
    out: Dict[str, Dict[str, Any]] = {}
    for n in genome.get("nodes", []) or []:
        if not isinstance(n, dict):
            continue
        nid = str(n.get("id", ""))
        if not nid.startswith("chain_"):
            continue
        gid = str(n.get("group", "unknown"))
        h = n.get("health")
        score_pct = round(float(h) * 100, 1) if isinstance(h, (int, float)) else None
        row: Dict[str, Any] = {"score": score_pct, "blind": bool(n.get("blind"))}
        for _k in ("coverage", "n_scored", "n_in_scope", "n_members", "n_out_of_scope", "n_blind", "alert"):
            if _k in n:
                row[_k] = n[_k]
        out[gid] = row
    return out


def compute_ui_bridge_scores(genome: dict) -> Dict[str, Dict[str, Any]]:
    """六类产品跨链桥分数，与 bridge_health_score / audit_trail 特判一致。"""
    nodes = genome.get("nodes", [])
    links = genome.get("links", [])
    node_map = {str(n["id"]): n for n in nodes if isinstance(n, dict) and n.get("id")}
    link_by_id = {str(l.get("id")): l for l in links if isinstance(l, dict) and l.get("id")}
    out: Dict[str, Dict[str, Any]] = {}
    for btype, (src, tgt) in CANONICAL_UI_BRIDGE_FOCUS.items():
        lid = cross_link_id(src, tgt)
        link = link_by_id.get(lid)
        if not link:
            out[btype] = {"score": None, "focus_link_id": lid, "error": "missing_link"}
            continue
        sn = node_map.get(str(link.get("source", "")), {})
        tn = node_map.get(str(link.get("target", "")), {})
        h_src = sn.get("health")
        h_tgt = tn.get("health")
        if h_src is None or h_tgt is None or sn.get("out_of_scope") or tn.get("out_of_scope"):
            _why = "out_of_scope" if (sn.get("out_of_scope") or tn.get("out_of_scope")) else "pending_integration"
            out[btype] = {"score": None, "focus_link_id": lid, "skipped": True, "reason": _why}
            continue
        out[btype] = {
            "score": bridge_health_score(link, sn, tn),
            "focus_link_id": lid,
            "label": str(link.get("label", "") or ""),
        }
    return out


def _unified_usage_token_total(entry: dict) -> int:
    """与 `services.model_usage_context.usage_log_entry_token_total` 同口径；SIQQIS_CORE 侧禁止 import 业务 services/。"""
    pt = int(entry.get("prompt_tokens") or 0)
    ct = int(entry.get("completion_tokens") or 0)
    if pt or ct:
        return pt + ct
    return int(entry.get("tokens") or entry.get("total_tokens") or 0)


# ─────────────────────────────────────────────────────────────────────────
# 2026-09-06 九链/跨链桥/技能树评分体检（ADR-0376）新增基础设施：
#   1) 部署形态表驱动（未部署≠故障，同 R2 五 worker 纪律）
#   2) 推理延迟分层 SLO（旧 500ms 基线对本地副脑推理属度量口径错配）
#   3) 短记忆探针宿主感知（Cursor 旧径 docs/_cursor_session 已停写）
# ─────────────────────────────────────────────────────────────────────────

_POLICY_CACHE: Dict[str, Any] = {"at": 0.0, "data": {}}
_POLICY_TTL_SECONDS = 60.0


def _governance_policy() -> Dict[str, Any]:
    """读 config/governance_policy.json（60s 进程内缓存；失败返回空表不连坐）。"""
    now = time.time()
    if _POLICY_CACHE["data"] and now - _POLICY_CACHE["at"] < _POLICY_TTL_SECONDS:
        return _POLICY_CACHE["data"]
    data: Dict[str, Any] = {}
    try:
        parsed = json.loads((PROJECT_ROOT / "config" / "governance_policy.json").read_text(encoding="utf-8"))
        if isinstance(parsed, dict):
            data = parsed
    except Exception:
        data = {}
    _POLICY_CACHE["data"] = data
    _POLICY_CACHE["at"] = now
    return data


def _deployment_table():
    """部署形态表读取器（utils.deployed_services）；不可用时返回 None=保守全在形。"""
    try:
        from utils import deployed_services as _tbl

        return _tbl
    except Exception:
        return None


def capability_out_of_scope(node_id: str) -> bool:
    """能力节点是否在母仓不在形（器官属产品仓）。表缺失/读不到一律保守 False。"""
    tbl = _deployment_table()
    if tbl is None:
        return False
    try:
        return tbl.capability_node_scope(str(node_id)) != "mother"
    except Exception:
        return False


def capability_out_of_scope_evidence(node_id: str) -> str:
    tbl = _deployment_table()
    if tbl is None:
        return ""
    try:
        return tbl.capability_node_evidence(str(node_id))
    except Exception:
        return ""


def _latency_slo_for(kind_text: str) -> Tuple[float, float]:
    """按调用类别（task_type/model 文本）匹配分层延迟 SLO；无匹配用 default。"""
    rule = _governance_policy().get("rules", {}).get("inference_latency_slo", {}) or {}
    default = rule.get("default") or {}
    target = float(default.get("target_ms", 500) or 500)
    ceiling = float(default.get("ceiling_ms", 5000) or 5000)
    text = str(kind_text or "").lower()
    for cls in rule.get("classes") or []:
        if not isinstance(cls, dict):
            continue
        for kw in cls.get("match") or []:
            if str(kw).lower() in text:
                return float(cls.get("target_ms", target) or target), float(cls.get("ceiling_ms", ceiling) or ceiling)
    return target, ceiling


def inference_latency_health(rows: list) -> Tuple[float | None, Dict[str, Any]]:
    """推理引擎健康度 = 各调用类别 p50 延迟相对分层 SLO 的达成度（按样本量加权）。

    无延迟样本 → (None, ...)：断供不得记满分（旧实现无样本给 1.0 是假健康）。
    """
    by_class: Dict[str, list] = {}
    for u in rows or []:
        lat = u.get("latency_ms", 0)
        if not isinstance(lat, (int, float)) or lat <= 0:
            continue
        kind = str(u.get("task_type") or u.get("model") or "default")
        matched = "default"
        for kw in ("subbrain", "local_", "daemon_llm", "embedding", "multimodal", "image", "video", "tts", "asr"):
            if kw in kind.lower():
                matched = kw
                break
        by_class.setdefault(matched, []).append(float(lat))
    if not by_class:
        return None, {"samples": 0, "classes": {}}
    weighted = 0.0
    total_n = 0
    class_meta: Dict[str, Any] = {}
    for cls, lats in by_class.items():
        target, ceiling = _latency_slo_for(cls if cls != "default" else "")
        lats_sorted = sorted(lats)
        p50 = lats_sorted[len(lats_sorted) // 2]
        span = max(ceiling - target, 1.0)
        health = max(0.0, min(1.0, 1.0 - (p50 - target) / span))
        class_meta[cls] = {"n": len(lats), "p50_ms": round(p50), "target_ms": target, "ceiling_ms": ceiling, "health": round(health, 3)}
        weighted += health * len(lats)
        total_n += len(lats)
    if total_n == 0:
        return None, {"samples": 0, "classes": {}}
    return round(weighted / total_n, 3), {"samples": total_n, "classes": class_meta}


def _newest_existing(paths: list) -> Path | None:
    """在多个候选根（本地/热根）里取存在且 mtime 最新的一个。

    “天体仪数据全 0”事故族的四连病灶之一就是“热根缺层”：写方与读方不同根
    → 一边写成功、一边永远读不到。探针类读取一律先双根扇选，不赌单根。
    """
    best = None
    best_mtime = -1.0
    for p in paths:
        try:
            if p and p.exists() and p.is_file():
                mt = p.stat().st_mtime
                if mt > best_mtime:
                    best, best_mtime = p, mt
        except OSError:
            continue
    return best


def _age_days(p: Path) -> float:
    return (time.time() - p.stat().st_mtime) / 86400.0


def _ts_age_days(ts: Any) -> float | None:
    """ISO 时间戳 → 距今多少天；解析失败返回 None（不猜、不补）。"""
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return max(0.0, (datetime.now(timezone.utc) - dt).total_seconds() / 86400.0)
    except Exception:
        return None


# ── 守护进程存活（进程心跳，与复盘逾期解耦 · W3）───────────────────
# 血证：`king_daemon` 曾只由 `retrospective_state.last_retrospective` 求分，且无复盘
# 状态时默认 0.9 绿 → “复盘 45 天没做”被面板显示成“心跳/守护进程故障”。复盘新鲜度
# 归 `evo_retrospect`；本节点只回答“进程还在写心跳吗”。
DAEMON_HB_FRESH_S = 180.0  # 心跳写线程 30s/次；guardian daemon_guard 超时 120s，同口径
DAEMON_HB_STALE_S = 600.0  # 超 10 分钟无心跳 = 进程疑似死亡，不给分


def _daemon_heartbeat_candidates() -> List[Path]:
    """心跳候选路径：热根优先（唯一写方 daemon/tasks.py:write_heartbeat）。"""
    candidates: List[Path] = []
    try:
        # 读路径不调 ensure_hot_dir：reader 不得为读而 mkdir（W3 不写生产数据）。
        from utils.storage_roots import get_hot_data_root

        candidates.append(Path(get_hot_data_root()) / "data" / "king_evolution" / "heartbeat.json")
    except Exception:
        pass
    candidates.append(PROJECT_ROOT / "_hot_data" / "data" / "king_evolution" / "heartbeat.json")
    candidates.append(DATA_ROOT / "king_evolution" / "heartbeat.json")
    out: List[Path] = []
    seen: set[str] = set()
    for p in candidates:
        key = str(p)
        if key not in seen:
            seen.add(key)
            out.append(p)
    return out


def _read_daemon_heartbeat() -> Tuple[Dict[str, Any] | None, float | None]:
    """读真实守护心跳。bundle seed 占位文件（status=unknown/seed=true）不算证据。"""
    for path in _daemon_heartbeat_candidates():
        payload = _safe_read_json(path)
        if not isinstance(payload, dict) or not payload or payload.get("seed"):
            continue
        age = _ts_age_days(payload.get("timestamp"))
        if age is None:
            try:
                age = _age_days(path) * 86400.0
            except OSError:
                age = None
        if age is None:
            continue
        return payload, age
    return None, None


def daemon_liveness_signal(
    heartbeat: Dict[str, Any] | None,
    age_seconds: float | None,
) -> Dict[str, Any]:
    """守护进程存活分：只由心跳新鲜度/状态决定，**不接受复盘状态做输入**。"""
    if heartbeat is None or age_seconds is None:
        return {
            "health": None,
            "pulse": 0,
            "alert": "无守护进程心跳记录（生产者 daemon/tasks.py:write_heartbeat 未写出）→ 断供不计分",
            "data_class": "low_freq",
            "status": "UNKNOWN",
        }
    try:
        age = float(age_seconds)
    except (TypeError, ValueError):
        return {
            "health": None,
            "pulse": 0,
            "alert": "守护进程心跳时间戳不可解析（生产者 daemon/tasks.py:write_heartbeat）→ 断供不计分",
            "data_class": "low_freq",
            "status": "UNKNOWN",
        }
    cycle = heartbeat.get("cycle")
    try:
        pulse = min(100, max(int(cycle or 0), 1))
    except (TypeError, ValueError):
        pulse = 1
    evidence = f"pid={heartbeat.get('pid')} cycle={cycle if cycle is not None else '?'} hb_age={age:.0f}s"
    if str(heartbeat.get("status") or "") == "stopped":
        return {
            "health": 0.0,
            "pulse": 0,
            "alert": "守护进程心跳 status=stopped（进程已停止 → 非存活）",
            "data_class": "low_freq",
            "evidence": evidence,
        }
    if age <= DAEMON_HB_FRESH_S:
        return {
            "health": 0.95,
            "pulse": pulse,
            "alert": None,
            "data_class": "low_freq",
            "evidence": evidence,
        }
    if age <= DAEMON_HB_STALE_S:
        return {
            "health": 0.6,
            "pulse": 0,
            "alert": f"守护进程心跳 {age:.0f}s 未更新（阈值 {DAEMON_HB_FRESH_S:.0f}s，可能长任务/心跳线程卡）",
            "data_class": "low_freq",
            "evidence": evidence,
        }
    return {
        "health": None,
        "pulse": 0,
        "alert": f"守护进程心跳停更 {age:.0f}s（阈值 {DAEMON_HB_STALE_S:.0f}s）→ 进程疑似死亡（生产者 daemon/tasks.py:write_heartbeat）",
        "data_class": "low_freq",
        "status": "UNKNOWN",
        "evidence": evidence,
    }


def daemon_liveness_signal_live() -> Dict[str, Any]:
    """从真实心跳文件求存活分（磁盘读取与纯判定分离，便于测试隔离）。"""
    heartbeat, age = _read_daemon_heartbeat()
    return daemon_liveness_signal(heartbeat, age)


# ── 演化闭环真源读取（W3）────────────────────────────────────────────
_EVO_APPROVE_DECISION_KINDS = ("lineage_auto", "lineage_auto_reject", "rule_triage", "auto_queue_promote")
_EVO_APPLIED_RESULTS = ("accepted_applied", "approved_applied", "approved_applied_after_122b")
_EVO_FAILED_EXEC_RESULTS = ("accept_failed_apply", "error", "error_after_122b")


def _king_evolution_roots() -> List[Path]:
    """king_evolution 账本根：热根优先（ADR-0380 全链路写方落热根）。"""
    roots: List[Path] = []
    try:
        # 读路径不调 ensure_hot_dir：reader 不得为读而 mkdir（W3 不写生产数据）。
        from utils.storage_roots import get_hot_data_root

        roots.append(Path(get_hot_data_root()) / "data" / "king_evolution")
    except Exception:
        pass
    roots.append(PROJECT_ROOT / "_hot_data" / "data" / "king_evolution")
    roots.append(DATA_ROOT / "king_evolution")
    out: List[Path] = []
    seen: set[str] = set()
    for root in roots:
        key = str(root)
        if key not in seen:
            seen.add(key)
            out.append(root)
    return out


def _read_king_jsonl(name: str, tail: int = 0) -> list:
    """读 king_evolution 域账本：按根优先级取第一个**存在**的文件（热根为准，不回退脏镜像）。"""
    path = next((Path(root) / name for root in _king_evolution_roots() if (Path(root) / name).exists()), None)
    if path is None:
        return []
    return [r for r in _safe_read_jsonl(path, tail=tail) if isinstance(r, dict)]


def _read_newest_jsonl(paths: List[Path], tail: int = 0) -> list:
    path = _newest_existing(paths)
    if path is None:
        return []
    return [r for r in _safe_read_jsonl(path, tail=tail) if isinstance(r, dict)]


def _auto_queue_signal() -> Dict[str, Any]:
    """自动规则提案队列（写方 scripts/governance/session_evolve_step.py）。

    队列文件不存在 = 生产者尚无产出（阈值未达/未跑），标 UNKNOWN，不按“0 批准”扣分。
    """
    producer = "scripts/governance/session_evolve_step.py"
    path = _newest_existing([
        DATA_ROOT / "governance" / "auto_rule_proposal_queue.jsonl",
        PROJECT_ROOT / "data" / "governance" / "auto_rule_proposal_queue.jsonl",
    ])
    if path is None:
        return {"status": "UNKNOWN", "pending": None, "producer": producer}
    rows = _safe_read_jsonl(path)
    pending = sum(1 for r in rows if isinstance(r, dict) and r.get("status") == "pending")
    return {
        "status": "MEASURED",
        "pending": pending,
        "age_days": round(_age_days(path), 1),
        "producer": producer,
    }


def _knowledge_backlog_signal() -> Dict[str, Any]:
    """未沉淀积压：与账本新鲜度分开报。只有真实账本才给数，缺生产者显式 UNKNOWN。"""
    for root in (DATA_ROOT, PROJECT_ROOT / "data"):
        queue = Path(root) / "agent_memory" / "extract_queue"
        if queue.is_dir():
            files = sorted(p for p in queue.glob("*.md") if p.is_file())
            ages: List[float] = []
            for p in files:
                try:
                    ages.append(_age_days(p))
                except OSError:
                    continue
            age = round(max(ages), 1) if ages else None
            return {
                "status": "MEASURED",
                "raw_queue_files": len(files),
                "raw_queue_age_days": age,
                "note": "extract_queue 原料份数=待提取原料，不等于未写条目数",
            }
    return {
        "status": "UNKNOWN",
        "raw_queue_files": None,
        "raw_queue_age_days": None,
        "note": "无 extract_queue 账本（scripts/agent/experiential_self_extraction.py gather 未产出）",
    }


def evolution_stage_health(retro_state: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """演化链 8 阶段各自的实测健康（2026-09-06 评分体检 ADR-0376 L1/L3）。

    旧行为：8 个 evo_* 全挂在同一个 `retrospective_count` 上，而该字段**只有人工
    `retro-done` 会写**（自动复盘不写）→ 一个 1-bit 信号同时点亮/熄灭整条链；
    叠加触发方 `daemon/health.py` 的“文件不存在即早退”自锁，8 节点长期 None，
    evolution 链覆盖度只剩 self_organization 的 11%。

    现按阶段各读自己的证据源，**无独立观测源的阶段保持 None + 指名缺什么**，
    不再蹭别的阶段的光（本次预期让覆盖度上升而部分阶段分数低于旧公式，属诚实化）：
      - perceive / evaluate / suggest ← `king_evolution/triage_log.jsonl` 尾迹
      - approve ← lineage 审批账本（accepted_at） + triage 批准/晋升记录；
                  auto_queue 队列无产出只标 UNKNOWN，不当“0 批准”扣分
      - execute ← triage `lineage_auto/rule_triage` applied 结果 + lineage `applied_at`
      - verify  ← lineage `evaluated`（metrics_after）/`rollback_flagged` +
                  `system_auto_apply_observations.jsonl` 观察结果
      - retrospect ← 复盘状态（人工 count 或自动时间戳任一）新鲜度
      - accumulate ← pitfalls/experiences 账本新鲜度；未沉淀积压单独占 `backlog` 字段
    """
    out: Dict[str, Dict[str, Any]] = {}

    triage_path = _newest_existing([
        DATA_ROOT / "king_evolution" / "triage_log.jsonl",
        PROJECT_ROOT / "data" / "king_evolution" / "triage_log.jsonl",
    ])
    runs: list = []
    if triage_path is not None:
        try:
            # 尾 400 行：approve/execute 的决策记录夹在每轮 triage_run_summary 之间，
            # 只取尾 60 行会把批准/执行证据全部裁掉（读方自己造出“无记录”）。
            lines = triage_path.read_text(encoding="utf-8", errors="replace").splitlines()[-400:]
            for ln in lines:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    row = json.loads(ln)
                except ValueError:
                    continue
                if isinstance(row, dict):
                    runs.append(row)
        except OSError:
            runs = []

    run_ages = [_ts_age_days(r.get("ts")) for r in runs]
    run_ages = [a for a in run_ages if a is not None]
    newest_run = min(run_ages) if run_ages else None
    if triage_path is not None and newest_run is None:
        newest_run = _age_days(triage_path)

    evaluable = sum(
        1
        for r in runs
        if isinstance(r.get("rules"), dict) or isinstance(r.get("lineage"), dict)
    )
    proposals = 0
    for r in runs[-20:]:
        lin = r.get("lineage") or {}
        rules = r.get("rules") or {}
        proposals += len(lin.get("lineage_actions") or []) + len(rules.get("rules_results") or [])

    def _freshness_health(age_days: float | None) -> float | None:
        """闭环新鲜度分档：超过 7 天无运行记录 = 断供（None）而非低分。"""
        if age_days is None:
            return None
        if age_days <= 1.0:
            return 0.85
        if age_days <= 3.0:
            return 0.7
        if age_days <= 7.0:
            return 0.55
        return None

    _pv_health = _freshness_health(newest_run)
    _pulse = min(len(runs) * 8, 80)
    _closed = "演化闭环 7 天无运行记录（断供，不计分）" if _pv_health is None else None

    out["evo_perceive"] = {
        "health": _pv_health,
        "pulse": _pulse,
        "alert": _closed or (f"分拣闭环最新一条距今 {newest_run:.1f} 天" if newest_run and newest_run > 3 else None),
        "data_class": "evolution",
        "evidence": f"triage_log.jsonl runs={len(runs)}",
    }

    if _pv_health is None or not runs:
        out["evo_evaluate"] = {
            "health": None,
            "pulse": 0,
            "alert": "无分拣评估记录（断供，不计分）",
            "data_class": "evolution",
        }
    else:
        ratio = evaluable / max(len(runs), 1)
        out["evo_evaluate"] = {
            "health": round(min(0.95, 0.55 + 0.35 * ratio), 3),
            "pulse": _pulse,
            "alert": None if ratio >= 0.8 else f"仅 {ratio:.0%} 运行带完整评估字段",
            "data_class": "evolution",
            "evidence": f"evaluable={evaluable}/{len(runs)}",
        }

    def _output_stage(node: str, count: int, ok_flag: bool, zero_note: str, extra: str = "") -> None:
        if _pv_health is None:
            out[node] = {
                "health": None,
                "pulse": 0,
                "alert": "上游分拣闭环未运行，本阶段无观测（断供）",
                "data_class": "evolution",
            }
            return
        if count > 0:
            out[node] = {
                "health": 0.8,
                "pulse": _pulse,
                "alert": None,
                "data_class": "evolution",
                "evidence": f"近 20 轮产出 {count} 条{extra}",
            }
        else:
            # 闭环在跑但产出 0：不扣成“病”，也不给满分；说清两种可能
            out[node] = {
                "health": 0.5 if ok_flag else 0.45,
                "pulse": 0,
                "alert": zero_note,
                "data_class": "evolution",
                "evidence": f"近 20 轮产出 0 条{extra}",
            }

    _output_stage(
        "evo_suggest",
        proposals,
        True,
        "闭环运行但 0 提案（可能无事可提案，亦可能提案链断）",
        "提案",
    )

    # ── approve：真源 = lineage 审批账本 + triage 批准/晋升记录 ──────────
    # auto_queue 队列无产出只标 UNKNOWN（生产者未达阈值/未跑），不再按“0 自动批准”
    # 扣成 0.45 —— 那会把“输入队列没生成”误报成“审批链坏了”。
    _lineage_rows = _read_king_jsonl("lineage.jsonl", tail=1000)
    _decisions = [r for r in runs if str(r.get("kind") or "") in _EVO_APPROVE_DECISION_KINDS]
    _approval_ages: List[float] = [
        a
        for a in (_ts_age_days(e.get("accepted_at")) for e in _lineage_rows if e.get("accepted_at"))
        if a is not None
    ]
    for _r in _decisions:
        _res = str(_r.get("result") or "")
        if _res in _EVO_APPLIED_RESULTS or str(_r.get("kind") or "") == "auto_queue_promote":
            _a = _ts_age_days(_r.get("ts"))
            if _a is not None:
                _approval_ages.append(_a)
    _aq = _auto_queue_signal()
    _aq_note = f"auto_queue={_aq['status']}({Path(str(_aq['producer'])).name})"
    if _aq.get("pending") is not None:
        _aq_note += f"(pending={_aq['pending']})"
    if not _approval_ages:
        out["evo_approve"] = {
            "health": None,
            "pulse": min(len(_decisions) * 4, 80),
            "alert": (
                "无审批记录：lineage.jsonl 无 accepted_at、triage_log 无批准/晋升记录 → 待生产者"
                f"（evolution_lineage --accept / daemon/evolution_triage）；{_aq_note}"
            ),
            "data_class": "evolution",
            "status": "UNKNOWN",
            "evidence": f"lineage rows={len(_lineage_rows)}; triage decisions={len(_decisions)}; {_aq_note}",
        }
    else:
        _ap_age = min(_approval_ages)
        _ap_h = _freshness_health(_ap_age)
        out["evo_approve"] = {
            "health": _ap_h,
            "pulse": min(len(_decisions) * 4 + len(_approval_ages) * 4, 80),
            "alert": None if _ap_h else f"审批记录最近 {_ap_age:.1f} 天前（断供不计分）",
            "data_class": "evolution",
            "evidence": (
                f"lineage accepted_at age={_ap_age:.1f}d; triage decisions={len(_decisions)}; {_aq_note}"
            ),
        }

    # ── execute：真源 = triage applied 结果 + lineage applied_at ────────
    _applied_ages: List[float] = []
    _exec_failures = 0
    for _r in runs:
        _kind = str(_r.get("kind") or "")
        _res = str(_r.get("result") or "")
        if _kind == "lineage_auto" and _res == "accepted_applied":
            _a = _ts_age_days(_r.get("ts"))
            if _a is not None:
                _applied_ages.append(_a)
        elif _kind == "rule_triage" and _res in _EVO_APPLIED_RESULTS:
            _a = _ts_age_days(_r.get("ts"))
            if _a is not None:
                _applied_ages.append(_a)
        elif _kind in ("lineage_auto", "rule_triage") and _res in _EVO_FAILED_EXEC_RESULTS:
            _exec_failures += 1
    _applied_ages.extend(
        a
        for a in (_ts_age_days(e.get("applied_at")) for e in _lineage_rows if e.get("applied_at"))
        if a is not None
    )
    if not _applied_ages:
        out["evo_execute"] = {
            "health": None,
            "pulse": 0,
            "alert": (
                "无执行记录：triage_log 无 accepted_applied/approved_applied、lineage.jsonl 无 applied_at"
                " → 待生产者（daemon/evolution_triage → programmatic_apply / evolution_lineage --apply）"
            ),
            "data_class": "evolution",
            "status": "UNKNOWN",
            "evidence": f"triage applied=0; lineage applied_at=0; failures={_exec_failures}",
        }
    else:
        _ex_age = min(_applied_ages)
        _ex_h = _freshness_health(_ex_age)
        _ex_alert = None if _ex_h else f"执行记录最近 {_ex_age:.1f} 天前（断供不计分）"
        if _exec_failures:
            _ex_alert = (f"{_ex_alert}；" if _ex_alert else "") + f"近期 {_exec_failures} 条分拣执行失败"
        out["evo_execute"] = {
            "health": _ex_h,
            "pulse": min(len(_applied_ages) * 8, 80),
            "alert": _ex_alert,
            "data_class": "evolution",
            "evidence": f"applied records={len(_applied_ages)} newest={_ex_age:.1f}d; failures={_exec_failures}",
        }

    # ── verify：真源 = lineage evaluated/rollback_flagged + 观察期结果 ──
    _verified_ages: List[float] = []
    _rollback_flagged = False
    _observations = _read_newest_jsonl([
        DATA_ROOT / "governance" / "system_auto_apply_observations.jsonl",
        PROJECT_ROOT / "data" / "governance" / "system_auto_apply_observations.jsonl",
    ])
    for _o in _observations:
        _st = str(_o.get("status") or "")
        _a = _ts_age_days(_o.get("ts"))
        if _st in ("observation_passed", "rollback_needed") and _a is not None:
            _verified_ages.append(_a)
            if _st == "rollback_needed":
                _rollback_flagged = True
    for _e in _lineage_rows:
        _st = str(_e.get("status") or "")
        if _st == "evaluated" and isinstance(_e.get("metrics_after"), dict) and _e.get("evaluated_at"):
            _a = _ts_age_days(_e.get("evaluated_at"))
            if _a is not None:
                _verified_ages.append(_a)
        elif _st == "rollback_flagged":
            _rollback_flagged = True
            _a = _ts_age_days(_e.get("evaluated_at") or _e.get("applied_at"))
            if _a is not None:
                _verified_ages.append(_a)
    if not _verified_ages:
        _vf_missing = (
            "无验证记录：lineage.jsonl 无 evaluated/rollback_flagged、observations 无 observation_passed/"
            "rollback_needed → 待生产者（evolution_lineage --evaluate / "
            "scripts/governance/system_auto_apply_pilot.py check-observations）"
        )
        if _rollback_flagged:
            _vf_missing += "；但存在回滚标记（成效为负）"
        out["evo_verify"] = {
            "health": None,
            "pulse": 0,
            "alert": _vf_missing,
            "data_class": "evolution",
            "status": "UNKNOWN",
            "evidence": f"evaluated=0; rollback={int(_rollback_flagged)}; observations={len(_observations)}",
        }
    else:
        _vf_age = min(_verified_ages)
        _vf_h = _freshness_health(_vf_age)
        _vf_alert = None if _vf_h else f"验证记录最近 {_vf_age:.1f} 天前（断供不计分）"
        if _rollback_flagged:
            _vf_alert = (f"{_vf_alert}；" if _vf_alert else "") + "存在回滚标记（成效为负）"
        out["evo_verify"] = {
            "health": _vf_h,
            "pulse": min(len(_verified_ages) * 8, 80),
            "alert": _vf_alert,
            "data_class": "evolution",
            "evidence": (
                f"verification records={len(_verified_ages)} newest={_vf_age:.1f}d; "
                f"rollback={_rollback_flagged}"
            ),
        }

    # 复盘：人工 retro-done 或自动复盘任一均可作证；人工逾期如实标注在本阶段，
    # 不再被 king_daemon 借去当“进程故障”。
    _human_age = _ts_age_days(retro_state.get("last_retrospective"))
    _auto_age = _ts_age_days(retro_state.get("last_auto_retrospective_at"))
    _cands = [a for a in (_human_age, _auto_age) if a is not None]
    _retro_age = min(_cands) if _cands else None
    _retro_h = _freshness_health(_retro_age)
    if _retro_h is None:
        _retro_alert = "无复盘记录（人工 retro-done 与自动复盘均无）→ 断供不计分（ADR-0376 L1）"
    elif _human_age is not None and _human_age > 30:
        _retro_alert = (
            f"人工复盘 {_human_age:.0f} 天未做（自动复盘 {_auto_age:.1f} 天前 → 链仍有刷新）"
            if _auto_age is not None
            else f"人工复盘 {_human_age:.0f} 天未做"
        )
    else:
        _retro_alert = None
    out["evo_retrospect"] = {
        "health": _retro_h,
        "pulse": 20 if _retro_h else 0,
        "alert": _retro_alert,
        "data_class": "evolution",
        "evidence": (
            f"retro age={_retro_age:.1f}d (human={_human_age if _human_age is None else round(_human_age, 1)}, "
            f"auto={_auto_age if _auto_age is None else round(_auto_age, 1)})"
            if _retro_age is not None
            else "no retro state"
        ),
    }

    # ── accumulate：账本新鲜度与未沉淀积压分字段呈现 ───────────────────
    _pit = _newest_existing([
        DATA_ROOT / "agent_memory" / "pitfalls.json",
        PROJECT_ROOT / "data" / "agent_memory" / "pitfalls.json",
    ])
    _exp = _newest_existing([
        DATA_ROOT / "agent_memory" / "experiences.json",
        PROJECT_ROOT / "data" / "agent_memory" / "experiences.json",
    ])
    _ledgers = [p for p in (_pit, _exp) if p is not None]
    _backlog = _knowledge_backlog_signal()
    _ledger_ages: List[tuple[Path, float]] = []
    for _p in _ledgers:
        try:
            _ledger_ages.append((_p, _age_days(_p)))
        except OSError:
            continue
    if not _ledger_ages:
        out["evo_accumulate"] = {
            "health": None,
            "pulse": 0,
            "alert": (
                "坑谱/经验账本均不存在或不可读（pitfalls.json / experiences.json）→ 待生产者"
                "（experiential_self_extraction commit / memory_governance）"
            ),
            "data_class": "evolution",
            "status": "UNKNOWN",
            "backlog": _backlog,
        }
    else:
        _acc_age = min(age for _, age in _ledger_ages)
        if _acc_age <= 30:
            _acc_h, _acc_alert = 0.8, None
        elif _acc_age <= 90:
            _acc_h, _acc_alert = 0.5, f"知识账本已 {_acc_age:.0f} 天未写入（新鲜度不足）"
        else:
            _acc_h, _acc_alert = 0.3, f"知识账本已 {_acc_age:.0f} 天未写入（沉淀链疑似停摆）"
        _pit_age = next((age for p, age in _ledger_ages if p == _pit), None)
        _pit_note = f"pitfalls age={_pit_age:.1f}d" if _pit_age is not None else "pitfalls missing"
        out["evo_accumulate"] = {
            "health": _acc_h,
            "pulse": max(5, min(int(90 - _acc_age), 60)),
            "alert": _acc_alert,
            "data_class": "evolution",
            "evidence": f"ledgers={len(_ledger_ages)} {_pit_note} newest_age={_acc_age:.1f}d",
            "backlog": _backlog,
        }

    return out


# ── 远端模型脉搏（2026-09-06 评分体检 ADR-0376 L11）────────────────
_REMOTE_PROVIDER_HINTS = ("dashscope", "ark", "volces", "openai", "deepseek", "anthropic", "azure")
_LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "0.0.0.0", "::1")


def _is_remote_usage_entry(e: dict[str, Any]) -> bool:
    """这条用量是不是真走了网（看实际 endpoint/provider，不看 route 名字）。

    `local_sub_brain` / `local_vllm` 这类 route 前缀指的是「本地调度」，而它们的
    `runtime_endpoint` 实测指向公网 `*.maas.aliyuncs.com` → 按名字判会全部归错。
    """
    ep = str(e.get("runtime_endpoint") or e.get("endpoint") or "")
    if ep:
        host = ep.split("//")[-1].split("/")[0].lower()
        if not host:
            return False
        return not any(h in host for h in _LOOPBACK_HOSTS)
    provider = str(e.get("provider") or "").lower()
    return bool(provider) and any(h in provider for h in _REMOTE_PROVIDER_HINTS)


def remote_model_pulse(entries: list, today_utc_str: str = "") -> dict[str, Any]:
    """远端（非本机）模型调用的成功率与次数；当日窗口无样本就直说断供，不编分。

    ⚠️ 不复用 `services.model_call_monitor` 的分组：它的两个桶 `subbrain_122b` /
    `subbrain_qwennext_80b` 仍按**已退休**的 122B 与 9701 frob/qwen3-coder-next 名字判别，
    而双脑已归位 qwen3.8-max/flash → 实测当日 29 条全远端调用被归进 other_llm、两桶恒 0，
    探针跟着它读就变成永久假断供（ADR-0376 L11）；该 monitor 与控制台卡片口径的改正
    属他域变更，已挂 ADR-0376 L13。
    """
    day = today_utc_str or datetime.now(timezone.utc).date().isoformat()
    window = [e for e in (entries or []) if isinstance(e, dict)
              and str(e.get("ts") or e.get("timestamp") or "").startswith(day)]
    remote = [e for e in window if _is_remote_usage_entry(e)]
    if not remote:
        return {
            "health": None,
            "pulse": 0,
            "alert": f"远端模型当日 0 样本（当日共 {len(window)} 条调用·含非远端）",
            "data_class": "session",
            "evidence": "model_usage_unified.jsonl today window",
        }
    ok = sum(1 for e in remote
             if not (e.get("success") is False
                     or str(e.get("status") or "").lower() in ("fail", "failed", "error")))
    fail = len(remote) - ok
    return {
        "health": round(ok / len(remote), 3),
        "pulse": len(remote),
        "alert": f"远端模型当日 {fail}/{len(remote)} 次失败" if fail else None,
        "data_class": "session",
        "evidence": "model_usage_unified.jsonl today window",
    }


# ── 意图分类指标快照读取（2026-09-06 评分体检 ADR-0376 L10）────────
INTENT_SNAPSHOT_TTL_HOURS = 48.0


def intent_metrics_signal(now_ts: float | None = None) -> dict[str, Any]:
    """只读本地快照 `data/governance/intent_metrics.json`，**不**在 genome 热路径里查 PG。

    正源 = PG `chat.messages`（由 `scripts/governance/refresh_intent_metrics_cache.py`
    低频刷新）。快照缺失/超 TTL/后端非 PG → health=None 并在 alert 里指名卡在哪一环，
    绝不把“读不到”好成满分（旧版就是无样本给 1.0）。
    """
    import time as _time

    path = PROJECT_ROOT / "data" / "governance" / "intent_metrics.json"
    _now = now_ts if now_ts is not None else _time.time()
    if not path.exists():
        return {
            "health": None,
            "pulse": 0,
            "alert": (
                "意图指标快照缺失：刷新器未跑成功或正源不可达（母仓当前存储后端非 PG）"
                "·详见 scripts/governance/refresh_intent_metrics_cache.py 输出"
            ),
            "data_class": "low_freq",
        }
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("快照根节点不是 dict")
    except Exception as e:
        return {
            "health": None,
            "pulse": 0,
            "alert": f"意图指标快照不可解析：{type(e).__name__}: {str(e)[:60]}",
            "data_class": "low_freq",
        }
    age_h = (_now - path.stat().st_mtime) / 3600.0
    if age_h > INTENT_SNAPSHOT_TTL_HOURS:
        return {
            "health": None,
            "pulse": 0,
            "alert": f"意图指标快照陈旧 {age_h:.0f}h（TTL {INTENT_SNAPSHOT_TTL_HOURS:.0f}h）·刷新器未跑或正源不可达",
            "data_class": "low_freq",
        }
    share = payload.get("auto_share")
    total = int(payload.get("total_tagged_messages") or 0)
    if share is None or total <= 0:
        _why = payload.get("classifier_source_split", {}).get("note") or "快照内无显式分类来源声明"
        return {
            "health": None,
            "pulse": total,
            "alert": f"意图分类自动占比不可算（{_why}）·窗口 {total} 条标注·{payload.get('distinct_intents', 0)} 种意图",
            "data_class": "low_freq",
            "evidence": str(path),
        }
    _alert = None if share >= 0.8 else f"关键词降级占比 {1 - share:.0%}（自动分类仅 {share:.0%}）"
    return {
        "health": round(float(share), 3),
        "pulse": min(total, 100),
        "alert": _alert,
        "data_class": "low_freq",
        "evidence": f"intent_metrics.json age={age_h:.1f}h total={total}",
    }


def latest_session_memory_path() -> Path | None:
    """宿主感知地找今日短记忆：Cursor 旧径 + Qoder/DWS 宿主径 + 会话级 session_memory。

    旧实现只探 docs/_cursor_session/<today>.md，在 Qoder 宿主下永远 miss →
    session_memory 假断供（0.35）+ 拖垮 evo_accumulate→session_memory 桥。
    """
    today = date.today().isoformat()
    candidates = [
        PROJECT_ROOT / "docs" / "_cursor_session" / f"{today}.md",
        PROJECT_ROOT / "data" / "session_runtime" / "qoder_sessions" / f"{today}.md",
        PROJECT_ROOT / "data" / "session_runtime" / "dsh_sessions" / f"{today}.md",
    ]
    try:
        sm_root = PROJECT_ROOT / "data" / "session_memory"
        if sm_root.is_dir():
            candidates.extend(sorted(sm_root.glob(f"*/{today}.md"), key=lambda p: p.stat().st_mtime, reverse=True))
    except Exception:
        pass
    existing = [p for p in candidates if p.exists()]
    if not existing:
        return None
    return max(existing, key=lambda p: p.stat().st_mtime)


def _safe_read_json(path: Path) -> dict:
    try:
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        pass
    return {}


def _safe_read_jsonl(path: Path, tail: int = 0) -> list:
    try:
        if path.exists():
            lines = path.read_text(encoding="utf-8").splitlines()
            if tail > 0:
                lines = lines[-tail:]
            result = []
            for line in lines:
                if line.strip():
                    try:
                        result.append(json.loads(line))
                    except json.JSONDecodeError:
                        pass
            return result
    except Exception:
        pass
    return []


def compute_code_facts_snapshot() -> Dict[str, Any]:
    """CAD-FL 体征卡兼容入口；实现下沉到 kernel_orrery_code_facts。"""
    return _compute_code_facts_snapshot_impl(
        data_root=DATA_ROOT,
        project_root=PROJECT_ROOT,
        read_json=_safe_read_json,
        load_history=_load_code_facts_history,
        signal_fn=compute_code_facts_signal,
    )


def _count_jsonl_lines(path: Path) -> int:
    try:
        if path.exists():
            return sum(1 for line in path.read_text(encoding="utf-8").splitlines() if line.strip())
    except Exception:
        pass
    return 0


def _is_runtime_metrics_record(entry: dict[str, Any]) -> bool:
    kind = str(entry.get("kind") or "").strip().lower()
    if kind == "runtime":
        return True
    return any(
        key in entry
        for key in ("api_requests_total", "api_errors_total", "api_latency_p95", "llm_tokens_used", "queue_depth")
    )


def _is_governance_metrics_record(entry: dict[str, Any]) -> bool:
    kind = str(entry.get("kind") or "").strip().lower()
    if kind == "governance":
        return True
    return "score" in entry and ("passed" in entry or "failed" in entry) and "api_requests_total" not in entry


def _read_split_metrics_tail(kind: str, tail: int = 20) -> list[dict[str, Any]]:
    runtime_path = DATA_ROOT / "governance" / "runtime_metrics_history.jsonl"
    governance_path = DATA_ROOT / "governance" / "governance_metrics_history.jsonl"
    legacy_path = DATA_ROOT / "governance" / "metrics_history.jsonl"
    predicate = _is_runtime_metrics_record if kind == "runtime" else _is_governance_metrics_record
    primary_path = runtime_path if kind == "runtime" else governance_path
    items = [
        entry for entry in _safe_read_jsonl(primary_path, tail=tail) if isinstance(entry, dict) and predicate(entry)
    ]
    items.extend(
        entry for entry in _safe_read_jsonl(legacy_path, tail=tail) if isinstance(entry, dict) and predicate(entry)
    )
    items.sort(key=lambda item: str(item.get("ts", "")), reverse=True)
    return items[:tail]


ORRERY_INSPECTION_SPECS: Dict[str, Dict[str, str]] = {
    "retro": {
        "label": "每日复盘",
        "source": "docs/_cursor_session",
        "time_field": "file_mtime",
        "freshness_basis": "markdown_projection_mtime",
    },
    "governance": {
        "label": "治理巡检",
        "source": "data/governance/latest_check.json",
        "time_field": "timestamp",
        "freshness_basis": "json_timestamp",
    },
    "evolution": {
        "label": "演化评估",
        "source": "data/chain_logs",
        "time_field": "ts",
        "freshness_basis": "chain_log_latest_route_return_ts",
    },
}


def _parse_iso_datetime(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        text = str(value).strip()
        if not text:
            return None
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except Exception:
        return None


def _latest_entry_timestamp(
    path: Path, *, candidate_fields: tuple[str, ...] = ("ts", "timestamp", "updated_at")
) -> datetime | None:
    for entry in reversed(_safe_read_jsonl(path, tail=80)):
        if not isinstance(entry, dict):
            continue
        for field in candidate_fields:
            parsed = _parse_iso_datetime(entry.get(field))
            if parsed is not None:
                return parsed.astimezone(timezone.utc)
    return None


def _freshness_age_hours(
    path: Path, *, candidate_fields: tuple[str, ...] = ("ts", "timestamp", "updated_at")
) -> float | None:
    logical_dt: datetime | None = None
    if path.suffix == ".jsonl":
        logical_dt = _latest_entry_timestamp(path, candidate_fields=candidate_fields)
    elif path.suffix == ".json":
        data = _safe_read_json(path)
        if isinstance(data, dict):
            for field in candidate_fields:
                logical_dt = _parse_iso_datetime(data.get(field))
                if logical_dt is not None:
                    logical_dt = logical_dt.astimezone(timezone.utc)
                    break
        elif isinstance(data, list):
            for entry in reversed(data[-80:]):
                if not isinstance(entry, dict):
                    continue
                for field in candidate_fields:
                    logical_dt = _parse_iso_datetime(entry.get(field))
                    if logical_dt is not None:
                        logical_dt = logical_dt.astimezone(timezone.utc)
                        break
                if logical_dt is not None:
                    break
    if logical_dt is None:
        try:
            logical_dt = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
        except OSError:
            return None
    return (datetime.now(timezone.utc) - logical_dt).total_seconds() / 3600


def freshness_health_for_path(
    path: Path,
    *,
    fresh_hours: float = 24.0,
    base: float = 0.8,
    data_class: str = "daemon",
    candidate_fields: tuple[str, ...] = ("ts", "timestamp", "updated_at"),
) -> tuple[float, str | None]:
    """按数据类型分级的新鲜度：daemon/batch 严格；event/session 慢衰减；low_freq 更宽容。"""

    def _c(v: float) -> float:
        return max(0.0, min(1.0, v))

    if not path.exists():
        return 0.35, "数据缺失"
    age_hours = _freshness_age_hours(path, candidate_fields=candidate_fields)
    if age_hours is None:
        return 0.35, "数据缺失"
    if age_hours <= fresh_hours:
        return _c(base), None
    if data_class in ("event", "session"):
        decay = min(age_hours / max(fresh_hours * 3, 1), 1.0) * 0.25
        return _c(max(0.6, base - decay)), f"数据 {age_hours:.1f}h 未更新(事件驱动)"
    if data_class == "low_freq":
        if age_hours <= fresh_hours * 5:
            return _c(base * 0.9), None
        decay = min(age_hours / max(fresh_hours * 10, 1), 1.0) * 0.3
        return _c(max(0.5, base - decay)), f"数据 {age_hours:.1f}h 未更新(低频)"
    return _c(max(0.4, base - min(age_hours / max(fresh_hours, 1), 1.0) * 0.4)), f"数据 {age_hours:.1f}h 未更新"


def _phase_from_age_seconds(age_seconds: float | None) -> str | None:
    if age_seconds is None or age_seconds < 0:
        return None
    if age_seconds <= 120:
        return "incoming"
    if age_seconds <= 900:
        return "active"
    if age_seconds <= 3600:
        return "outgoing"
    return None


def _latest_path_mtime(paths: List[Path]) -> tuple[Path | None, float | None]:
    best_path: Path | None = None
    best_ts: float | None = None
    for path in paths:
        if not path.exists():
            continue
        try:
            mtime = path.stat().st_mtime
        except OSError:
            continue
        if best_ts is None or mtime > best_ts:
            best_path = path
            best_ts = mtime
    return best_path, best_ts


def _latest_retro_timestamp() -> tuple[str, str]:
    candidates: List[Path] = []
    for pattern in ("*/*.md", "*.md"):
        candidates.extend((PROJECT_ROOT / "docs" / "_cursor_session").glob(pattern))
        candidates.extend((DATA_ROOT / "session_memory").glob(pattern))
    candidates = [
        path
        for path in candidates
        if path.name.lower() != "readme.md" and not path.name.lower().endswith("_archive.md")
    ]
    best_path, best_ts = _latest_path_mtime(candidates)
    if not best_path or best_ts is None:
        return "", ""
    return datetime.fromtimestamp(best_ts, timezone.utc).isoformat(), _safe_relative_to(best_path, PROJECT_ROOT)


def _latest_governance_timestamp() -> tuple[str, str]:
    latest_path = DATA_ROOT / "governance" / "latest_check.json"
    latest = _safe_read_json(latest_path)
    parsed = _parse_iso_datetime(latest.get("timestamp") or latest.get("created_at"))
    if parsed is not None:
        return parsed.astimezone(timezone.utc).isoformat(), _safe_relative_to(latest_path, PROJECT_ROOT)
    if latest_path.exists():
        try:
            mtime = latest_path.stat().st_mtime
            return datetime.fromtimestamp(mtime, timezone.utc).isoformat(), _safe_relative_to(latest_path, PROJECT_ROOT)
        except OSError:
            pass
    return "", ""


def _latest_evolution_timestamp() -> tuple[str, str]:
    chain_dir = DATA_ROOT / "chain_logs"
    if not chain_dir.exists():
        return "", ""
    try:
        files = sorted(chain_dir.glob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)[:8]
    except OSError:
        return "", ""
    best_dt: datetime | None = None
    best_source = ""
    for path in files:
        for entry in reversed(_safe_read_jsonl(path, tail=40)):
            if not isinstance(entry, dict):
                continue
            parsed = _parse_iso_datetime(entry.get("ts"))
            if parsed is None:
                continue
            event_name = str(entry.get("event", "") or "")
            if event_name not in {"route", "return"}:
                continue
            if best_dt is None or parsed > best_dt:
                best_dt = parsed
                best_source = _safe_relative_to(path, PROJECT_ROOT)
                break
    if best_dt is not None:
        return best_dt.astimezone(timezone.utc).isoformat(), best_source
    best_path, best_ts = _latest_path_mtime(files)
    if best_path and best_ts is not None:
        return datetime.fromtimestamp(best_ts, timezone.utc).isoformat(), _safe_relative_to(best_path, PROJECT_ROOT)
    return "", ""


def _recent_execution_activity(window_seconds: int = 1800) -> Dict[str, Any]:
    chain_dir = DATA_ROOT / "chain_logs"
    if not chain_dir.exists():
        return {"count": 0, "latest_at": ""}
    try:
        files = sorted(chain_dir.glob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)[:8]
    except OSError:
        return {"count": 0, "latest_at": ""}
    now = datetime.now(timezone.utc)
    count = 0
    latest_dt: datetime | None = None
    for path in files:
        for entry in reversed(_safe_read_jsonl(path, tail=80)):
            if not isinstance(entry, dict):
                continue
            parsed = _parse_iso_datetime(entry.get("ts"))
            if parsed is None:
                continue
            delta = (now - parsed.astimezone(timezone.utc)).total_seconds()
            if delta > window_seconds:
                continue
            event_name = str(entry.get("event", "") or "")
            if event_name not in {"route", "return"}:
                continue
            count += 1
            if latest_dt is None or parsed > latest_dt:
                latest_dt = parsed
    return {
        "count": count,
        "latest_at": latest_dt.astimezone(timezone.utc).isoformat() if latest_dt else "",
    }


def _build_inspection_payload(inspection_id: str, timestamp: str, source: str) -> Dict[str, Any] | None:
    parsed = _parse_iso_datetime(timestamp)
    if parsed is None:
        return None
    age_seconds = (datetime.now(timezone.utc) - parsed.astimezone(timezone.utc)).total_seconds()
    phase = _phase_from_age_seconds(age_seconds)
    if phase is None:
        return None
    spec = ORRERY_INSPECTION_SPECS.get(inspection_id, {})
    timestamp_iso = parsed.astimezone(timezone.utc).isoformat()
    return {
        "id": inspection_id,
        "label": spec.get("label", inspection_id),
        "phase": phase,
        "source": source or spec.get("source", ""),
        "source_path": source or spec.get("source", ""),
        "time_field": spec.get("time_field", "timestamp"),
        "freshness_basis": spec.get("freshness_basis", "unknown"),
        "timestamp": timestamp_iso,
        "event_key": f"{inspection_id}:{timestamp_iso}",
    }


def _read_core_pulse() -> Dict[str, Any]:
    """从 governance/latest_check.json 抽取本体感觉脉搏，驱动天体仪中心球呼吸。

    路径：checks[chain_execution_stability].latest.embodied_posture.proprioceptive_pulse
    返回 6 维 + overall(均值) + body_feeling + ts 的扁平 dict。失败时返回空 dict。
    """
    path = DATA_ROOT / "governance" / "latest_check.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    checks = data.get("checks")
    pulse: Dict[str, Any] = {}
    if isinstance(checks, list):
        for c in checks:
            if not isinstance(c, dict):
                continue
            if c.get("check") != "chain_execution_stability":
                continue
            latest = c.get("latest") if isinstance(c.get("latest"), dict) else {}
            posture = latest.get("embodied_posture") if isinstance(latest.get("embodied_posture"), dict) else {}
            candidate = posture.get("proprioceptive_pulse") if isinstance(posture, dict) else None
            if isinstance(candidate, dict):
                pulse = candidate
                break
    if not pulse:
        return {}
    dims = []
    for key in ("v", "p", "l", "c", "t", "g"):
        v = pulse.get(key)
        if isinstance(v, (int, float)):
            dims.append(max(0.0, min(1.0, float(v))))
    overall = round(sum(dims) / len(dims), 3) if dims else 0.5
    return {
        "v": pulse.get("v"),
        "p": pulse.get("p"),
        "l": pulse.get("l"),
        "c": pulse.get("c"),
        "t": pulse.get("t"),
        "g": pulse.get("g"),
        "overall": overall,
        "body_feeling": pulse.get("body_feeling") or "",
        "ts": pulse.get("ts") or "",
        "source": "latest_check.chain_execution_stability",
    }


def _build_cmb_density(situation: dict) -> Dict[str, Any]:
    """认知底座丰度投影：驱动天体仪 CMB 粒子强弱，不进入侧栏常驻卡。"""
    knowledge = situation.get("knowledge") if isinstance(situation.get("knowledge"), dict) else {}
    docs = int(knowledge.get("docs", 0) or 0)
    code_entries = int(knowledge.get("code_entries", 0) or 0)
    kg_nodes = int(knowledge.get("kg_nodes", 0) or 0)
    kg_edges = int(knowledge.get("kg_edges", 0) or 0)

    # Saturating score: large repos should feel rich without blowing out the CMB.
    raw = (
        min(docs / 3000.0, 1.0) * 0.25
        + min(code_entries / 6000.0, 1.0) * 0.25
        + min(kg_nodes / 9000.0, 1.0) * 0.30
        + min(kg_edges / 24000.0, 1.0) * 0.20
    )
    density = round(max(0.12, min(1.0, raw)), 3)
    return {
        "density": density,
        "docs": docs,
        "codeEntries": code_entries,
        "kgNodes": kg_nodes,
        "kgEdges": kg_edges,
        "source": "cognitive_map.knowledge",
    }


def _diagnostic_color(severity: str) -> int:
    severity = (severity or "").lower()
    if severity in {"critical", "high", "error"}:
        return 0xFF5C7A
    if severity in {"warning", "warn"}:
        return 0xFBBF24
    return 0xA78BFA


KG_TELEMETRY_SCHEMA = "siqqis_orrery_kg_telemetry.v1"
ORRERY_REGISTRATION_SCHEMA = "siqqis_orrery_registration.v1"
LIVING_711_PROJECTION_SCHEMA = "siqqis_living_711_projection.v1"
CHAIN_TIDES_SCHEMA = "siqqis_orrery_chain_tides.v1"
_KG_FAMILY_COLOR = {
    "structural": "#93c5fd",
    "semantic": "#a78bfa",
    "dependency": "#38bdf8",
    "evidence": "#22d3ee",
    "temporal": "#60a5fa",
    "causal": "#f59e0b",
    "governance": "#f43f5e",
    "validation": "#ef4444",
    "identity": "#818cf8",
    "activation": "#22c55e",
    "training": "#06b6d4",
    "interop": "#c084fc",
    "other": "#94a3b8",
}

_MODULE_TO_ORRERY_CAPABILITY = {
    "creative_center": "creative_center",
    "dispatch_center": "dispatch_tower",
    "review_editing": "review_board",
    "video_center": "video_center",
    "workflow_canvas_engine": "workflow_studio",
    "pipeline_monitoring": "pipeline_engine",
    "autonomous_system": "evo_perceive",
    "governance_kernel": "gate_enforcement",
    "message_bus": "system_state",
    "platform_config": "database_infra",
    "error_handling": "plumber_workshop",
}


def _empty_kg_telemetry() -> Dict[str, Any]:
    return {
        "schema": KG_TELEMETRY_SCHEMA,
        "source": {
            "engine": "eng-kg-refresh",
            "builtAt": "",
            "freshness": "unknown",
            "sourceTier": "empty",
        },
        "graph": {
            "nodes": 0,
            "edges": 0,
            "nodeTypes": {},
            "relationFamilies": {},
            "orphanNodes": 0,
            "missingOwner": 0,
        },
        "trust": {
            "shapeConforms": True,
            "edgeMissingCount": 0,
            "threeIronGaps": {
                "traceable": 0,
                "verifiable": 0,
                "accountable": 0,
            },
            "preflightVerdict": "unknown",
        },
        "celestial": {
            "starSamples": [],
            "linkSamples": [],
            "weatherEvents": [],
        },
        "drilldown": {
            "kgPage": "/settings/kg",
            "fourGatesModes": ["status", "impact", "governance", "approval"],
        },
    }


def _relation_family(relation: str) -> str:
    rel = (relation or "").lower()
    if rel in {"belongs_to", "contains", "part_of", "module_contains", "parent_of"}:
        return "structural"
    if rel in {"defines", "implements", "describes", "equivalent_to", "aliases"}:
        return "semantic"
    if rel in {"depends_on", "calls", "imports", "uses", "blocks"}:
        return "dependency"
    if rel in {"evidences", "evidence_for", "derived_from", "references", "cites"}:
        return "evidence"
    if rel in {"supersedes", "version_of", "replaced_by", "evolves_to"}:
        return "temporal"
    if rel in {"causes", "impacts", "influences", "mitigates", "blast_radius"}:
        return "causal"
    if rel in {"owned_by", "governs", "accountable_to", "requires_review"}:
        return "governance"
    if rel in {"violates", "conflicts_with", "fails_check", "preflight_fail"}:
        return "validation"
    if rel in {"same_as", "candidate_same_as", "identity_match"}:
        return "identity"
    if rel in {"activates", "triggered_by", "wakes"}:
        return "activation"
    if rel in {"trained_by", "evaluated_by", "benchmarked_by"}:
        return "training"
    if rel in {"maps_to", "bridges_to", "mirrors", "syncs_with"}:
        return "interop"
    return "other"
