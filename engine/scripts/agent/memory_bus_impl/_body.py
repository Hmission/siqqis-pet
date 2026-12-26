# --- ADR-0230 P10+12: body from memory_bus.py (模式A) ---
"""SIQQIS_CORE 九维记忆总线（9D Memory Bus）— 核心装填模块。

写入解耦 / 读取集中的总线模式：
  各维度由不同写入方维护，memory_bus 统一读取、裁剪、组装。
  零 LLM 成本：全程序化读取 JSON/JSONL，不调用任何付费模型。

接口：
  assemble_memory_package(agent_id, trace_id, env="console", stats_only=False) → dict
    env="cursor"  → 精简包（≤1500 tok）
    env="console" → 完整包（≤2800 tok）
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("siqqis_core.memory_bus")

# ADR-0206 D1: 语义感知压缩（三级降级链）
try:
    from scripts.agent.text_compressor import (
        semantic_compress as _semantic_compress,
        get_task_aware_budgets as _get_task_aware_budgets,
    )
    _HAS_SEMANTIC_COMPRESS = True
except Exception:
    _HAS_SEMANTIC_COMPRESS = False

__siqqis_core_manifest__ = {
    "dimension": "memory_bus",
    "capabilities": [
        {
            "id": "memory_bus_assemble",
            "type": "function",
            "tier": "core",
            "health_probe": {"method": "file_exists", "target": "scripts/agent/memory_bus.py"},
            "upstream": [
                "data/agent_inbox/pending",
                "docs/_cursor_session",
                "scripts/session/session_manager.py",
            ],
            "downstream": [
                "scripts/agent/continuity_contract.py",
            ],
            "sop_ref": "docs/sop/SYSTEM_SELF_HEAL_SOP.md#g6",
            "adr_trace": "ORDER-STARMAP-OPS-001",
            "notes": "装载 inbox + session 心流 · 产出 memory bus 结构 · 喂 continuity_contract_bridge",
        },
    ],
}

# W34 修复（观察项①去重）：桥链两环已由 memory_bus_assemble 的 downstream/notes 表达
# （ORDER-STARMAP-OPS-001）；此处曾同时声明 continuity_contract_bridge（probe 同指壳文件），
# 与 scripts/agent/continuity_contract.py 的自声明构成同 id 双份——已去除重复声明，
# bridge 正主 = 脚本自身（scripts/agent/continuity_contract.py 的 __siqqis_core_manifest__）。

# 2026-09-06 评分体检（ADR-0376）修 off-by-one：本文件从 scripts/agent/ 拆入
# memory_bus_impl/ 后深度 +1，旧写法只能到 `<母仓>\scripts`。后果是一整批
# “路径存在但永远读不到”的静默兜底：LOGS_DIR 落 scripts/logs、
# siqqis_core/rules/agent_rules.json 读不到（身份退化为 registry 兼容）、
# data/session_context/active_snapshot.json 读不到（session_mind 永不命中）、
# docs/adr 扫描空返（lineage 断供）、子进程 cwd 错到 scripts/。
# 与 scripts/governance/_health_parts/_health_main.py 同族，一律 parents[3]。
BASE_DIR = Path(__file__).resolve().parents[3]

try:
    import sys as _sys

    if str(BASE_DIR) not in _sys.path:
        _sys.path.insert(0, str(BASE_DIR))
    from utils.env_bootstrap import bootstrap as _bootstrap

    _bootstrap(verbose=False)
    from utils.storage_roots import get_data_root as _gdr
    from utils.storage_roots import get_king_evolution_root as _gker

    DATA_DIR = _gdr()
    KING_ROOT = _gker()
except Exception:
    DATA_DIR = BASE_DIR / "data"
    KING_ROOT = DATA_DIR / "king_evolution"

LOGS_DIR = BASE_DIR / "logs"
SNAPSHOT_DIR = DATA_DIR / "memory_bus_snapshots"

BUDGET_CURSOR = 1500
BUDGET_CONSOLE = 2800
DIMENSION_TIMEOUT_MS = 100
TOTAL_TIMEOUT_MS = 800

_DIMENSION_BUDGETS = {
    "D1": 200,
    "D2": 300,
    "D3": 500,
    "D4": 200,
    "D5": 300,
    "D6": 600,
    "D7": 200,
    "D7.5": 150,
    "D8": 200,
    "D9": 300,
}
_CURSOR_DIMENSION_CAPS = {
    "D9": 120,
    "D2": 120,
    "D4": 180,
    "D5": 320,
    "D_CONT": 180,
    "D6_context_pack": 300,
}
_DIMENSION_PACKAGE_KEYS = {
    "D1": "D1_identity",
    "D2": "D2_situation",
    "D3": "D3_domain_brief",
    "D4": "D4_scars",
    "D5": "D5_prior_work",
    "D6": "D6_knowledge",
    "D6_context_pack": "D6_context_pack",
    "D7": "D7_king_anchors",
    "D8": "D8_evolution",
    "D9": "D9_task_position",
    "D_CONT": "D_CONT_continuity",
}


def _estimate_tokens(text: str) -> int:
    """粗估 token 数（中文约 1.5 字符/tok，英文约 4 字符/tok）。"""
    if not text:
        return 0
    cn = sum(1 for c in text if "\u4e00" <= c <= "\u9fff")
    en = len(text) - cn
    return int(cn / 1.5 + en / 4)


def _truncate_text(text: str, max_tokens: int) -> str:
    """按 token 预算截断文本（ADR-0206 D1: 语义压缩优先，三级降级）。"""
    if _estimate_tokens(text) <= max_tokens:
        return text
    # ADR-0206: 尝试语义压缩（L1 关键词 → L2 首句 → L3 截断）
    if _HAS_SEMANTIC_COMPRESS:
        try:
            result, method = _semantic_compress(text, max_tokens)
            if result:
                return result
        except Exception as exc:
            logger.debug("语义压缩降级到字符截断: %s", exc)
    # 兜底：字符截断（与原实现等价）
    ratio = max_tokens / max(_estimate_tokens(text), 1)
    cut = int(len(text) * ratio * 0.9)
    return text[:cut] + "…(截断)"


def _safe_read_json(path: Path) -> Optional[dict | list]:
    """安全读取 JSON 文件，超时/异常返回 None。"""
    try:
        if not path.exists():
            return None
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        logger.debug("读取 %s 失败: %s", path, e)
        return None


def _safe_read_jsonl(path: Path, last_n: int = 3) -> list[dict]:
    """安全读取 JSONL 文件最后 N 行。"""
    try:
        if not path.exists():
            return []
        lines = path.read_text(encoding="utf-8").strip().splitlines()
        result = []
        for line in lines[-last_n:]:
            line = line.strip()
            if line:
                try:
                    result.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
        return result
    except Exception as e:
        logger.debug("读取 %s 失败: %s", path, e)
        return []


def _cold_start(dimension: str, message: str = "") -> dict:
    """冷启动降级包。"""
    return {"status": "cold_start", "message": message or f"{dimension} 无数据"}


_ARBITRATION_EXTRA_KEY = "memory_arbitration"


def parse_chain_entry_arbitration(entry: dict) -> dict:
    """解析单条 chain_logger 条目上的裁决元数据（无 I/O）。

    优先 ``entry["extra"]["memory_arbitration"]``；若将来顶层出现同名字段则并入（兼容）。
    """
    raw: dict = {}
    extra = entry.get("extra")
    if isinstance(extra, dict):
        sub = extra.get(_ARBITRATION_EXTRA_KEY)
        if isinstance(sub, dict):
            raw = dict(sub)
    for key in ("precedence", "stale_after", "supersedes", "cooldown"):
        if key not in raw and key in entry:
            raw[key] = entry[key]

    try:
        precedence = int(raw.get("precedence", 0))
    except (TypeError, ValueError):
        precedence = 0

    stale_raw = raw.get("stale_after")
    stale_after_sec: Optional[int] = None
    if stale_raw is not None:
        if isinstance(stale_raw, (int, float)):
            stale_after_sec = max(0, int(stale_raw))
        elif isinstance(stale_raw, dict):
            v = stale_raw.get("relative_seconds")
            if v is None:
                v = stale_raw.get("seconds")
            if v is not None:
                try:
                    stale_after_sec = max(0, int(v))
                except (TypeError, ValueError):
                    pass

    sup = raw.get("supersedes")
    if sup is None:
        supersedes: list[str] = []
    elif isinstance(sup, str):
        supersedes = [sup]
    else:
        try:
            supersedes = [str(x) for x in sup]
        except TypeError:
            supersedes = []

    cooldown = raw.get("cooldown")
    return {
        "precedence": precedence,
        "stale_after_sec": stale_after_sec,
        "supersedes": supersedes,
        "cooldown": cooldown,
    }


def chain_entry_stable_id(entry: dict, index: int) -> str:
    """stable id：``block_hash`` → ``activation_id`` → 占位 ``__idx_{index}``。"""
    if entry.get("block_hash"):
        return str(entry["block_hash"])
    if entry.get("activation_id"):
        return str(entry["activation_id"])
    return f"__idx_{index}"


def _parse_chain_entry_ts(entry: dict) -> Optional[datetime]:
    ts = entry.get("ts")
    if not ts or not isinstance(ts, str):
        return None
    try:
        s = ts.replace("Z", "+00:00") if ts.endswith("Z") else ts
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        return None


def _parse_cooldown_seconds(cooldown: Any) -> Optional[int]:
    """解析 ``cooldown`` 为秒数；与 ``stale_after`` 同构支持 int 或 dict。"""
    if cooldown is None:
        return None
    if isinstance(cooldown, (int, float)):
        return max(0, int(cooldown))
    if isinstance(cooldown, dict):
        v = cooldown.get("relative_seconds")
        if v is None:
            v = cooldown.get("seconds")
        if v is not None:
            try:
                return max(0, int(v))
            except (TypeError, ValueError):
                return None
    return None


def entry_in_cooldown_window(entry: dict, arb: dict, *, now: Optional[datetime] = None) -> bool:
    """条目仍在 cooldown 窗口内 → 对装填侧视为不可见（与 stale 对称）。"""
    sec = _parse_cooldown_seconds(arb.get("cooldown"))
    if sec is None or sec <= 0:
        return False
    t0 = _parse_chain_entry_ts(entry)
    if t0 is None:
        return False
    if now is None:
        now = datetime.now(timezone.utc)
    elif now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return now < t0 + timedelta(seconds=sec)


def entry_is_stale_after_window(entry: dict, arb: dict, *, now: Optional[datetime] = None) -> bool:
    """是否已超过 ``stale_after_sec``（相对条目 ``ts``）。"""
    sec = arb.get("stale_after_sec")
    if sec is None:
        return False
    t0 = _parse_chain_entry_ts(entry)
    if t0 is None:
        return False
    if now is None:
        now = datetime.now(timezone.utc)
    elif now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return now >= t0 + timedelta(seconds=int(sec))


def any_chain_arbitration_present(entries: list[dict]) -> bool:
    """是否存在任一裁决相关字段（用于与旧 JSONL 行为逐字段对齐）。"""
    for e in entries:
        arb = parse_chain_entry_arbitration(e)
        if (
            arb["precedence"] != 0
            or arb["stale_after_sec"] is not None
            or arb["supersedes"]
            or _parse_cooldown_seconds(arb.get("cooldown")) is not None
        ):
            return True
        ex = e.get("extra")
        if isinstance(ex, dict) and isinstance(ex.get(_ARBITRATION_EXTRA_KEY), dict):
            if ex[_ARBITRATION_EXTRA_KEY]:
                return True
    return False


def apply_chain_arbitration(
    entries: list[dict],
    *,
    now: Optional[datetime] = None,
) -> tuple[list[dict], dict]:
    """对 ``read_trace`` 得到的 entries：supersedes（仅较新条可废止较旧条）、stale 排除、precedence 排序。

    若全无裁决字段，返回原列表引用与零计数 meta（与旧逻辑一致）。
    """
    if not entries:
        meta = {
            "freshness_summary": {
                "visible_count": 0,
                "excluded_superseded": 0,
                "excluded_stale": 0,
                "excluded_cooldown": 0,
            }
        }
        return [], meta

    if not any_chain_arbitration_present(entries):
        meta = {
            "freshness_summary": {
                "visible_count": len(entries),
                "excluded_superseded": 0,
                "excluded_stale": 0,
                "excluded_cooldown": 0,
            }
        }
        return entries, meta

    stable_ids = [chain_entry_stable_id(e, i) for i, e in enumerate(entries)]
    superseded_ids: set[str] = set()
    for i, e in enumerate(entries):
        arb = parse_chain_entry_arbitration(e)
        t_i = _parse_chain_entry_ts(e)
        for h in arb["supersedes"]:
            try:
                j = stable_ids.index(h)
            except ValueError:
                continue
            if j >= i:
                continue
            t_j = _parse_chain_entry_ts(entries[j])
            if t_i is not None and t_j is not None and t_i < t_j:
                continue
            superseded_ids.add(h)

    excluded_superseded = 0
    excluded_stale = 0
    excluded_cooldown = 0
    kept: list[tuple[int, dict, dict]] = []
    for i, e in enumerate(entries):
        sid = stable_ids[i]
        if sid in superseded_ids:
            excluded_superseded += 1
            continue
        arb = parse_chain_entry_arbitration(e)
        if entry_in_cooldown_window(e, arb, now=now):
            excluded_cooldown += 1
            continue
        if entry_is_stale_after_window(e, arb, now=now):
            excluded_stale += 1
            continue
        kept.append((i, e, arb))

    kept.sort(key=lambda t: (-t[2]["precedence"], t[0]))
    visible = [t[1] for t in kept]

    meta = {
        "freshness_summary": {
            "visible_count": len(visible),
            "excluded_superseded": excluded_superseded,
            "excluded_stale": excluded_stale,
            "excluded_cooldown": excluded_cooldown,
        }
    }
    return visible, meta


# ── D1: 身份基底 ──


def _load_identity(agent_id: str) -> Tuple[dict, dict]:
    """从 siqqis_core/rules/agent_rules.json 读取智能体身份（与 king_console 一致）。"""
    stats = {"dimension": "D1", "source": "agent_rules.json"}
    # 主路径：siqqis_core/rules/agent_rules.json
    path = BASE_DIR / "siqqis_core" / "rules" / "agent_rules.json"
    data = _safe_read_json(path)
    if not data:
        # Fallback: config/agent_rules.json
        path = BASE_DIR / "config" / "agent_rules.json"
        data = _safe_read_json(path)
    if not data:
        from scripts.agent.agent_router_registry import AGENT_REGISTRY

        agent = AGENT_REGISTRY.get(agent_id, {})
        if agent:
            identity = {
                "agent_id": agent_id,
                "name": agent.get("name", agent_id),
                "self": agent.get("self", ""),
                "summary": agent.get("summary", ""),
            }
            stats["tokens"] = _estimate_tokens(json.dumps(identity, ensure_ascii=False))
            stats["status"] = "loaded_from_registry"
            return identity, stats
        stats["status"] = "cold_start"
        return _cold_start("D1", "agent_rules.json 不存在"), stats

    # siqqis_core 格式：agents.agent_id；旧格式：agent_id 或 default
    agents = data.get("agents", data)
    agent_data = agents.get(agent_id, agents.get("default", data.get(agent_id, data.get("default", {}))))
    if not agent_data:
        stats["status"] = "cold_start"
        return _cold_start("D1", f"未找到 {agent_id} 的身份配置"), stats

    # 兼容新旧字段：identity/self_address/behavior（siqqis_core） vs name/self/summary（旧）
    identity = {
        "agent_id": agent_id,
        "name": agent_data.get("name", agent_id),
        "self": agent_data.get("self_address", agent_data.get("self", "")),
        "summary": agent_data.get("identity", agent_data.get("summary", "")),
        "role": agent_data.get("domain", agent_data.get("role", "")),
        "personality": (agent_data.get("behavior") or {}).get("identity_narrative", agent_data.get("personality", "")),
    }
    text = json.dumps(identity, ensure_ascii=False)
    stats["tokens"] = _estimate_tokens(text)
    stats["status"] = "loaded"
    return identity, stats


# ── D2: 态势感知 ──


def _load_situation() -> Tuple[dict, dict]:
    """从 cognitive_brief.json 读取全局态势。"""
    stats = {"dimension": "D2", "source": "cognitive_brief.json"}
    path = DATA_DIR / "context_cache" / "cognitive_brief.json"
    data = _safe_read_json(path)
    if not data:
        stats["status"] = "cold_start"
        return _cold_start("D2", "无态势数据"), stats

    situation = {}
    if isinstance(data, dict):
        for key in ("governance", "711_maturity", "health", "knowledge"):
            if key in data:
                situation[key] = data[key]

    text = json.dumps(situation, ensure_ascii=False)
    stats["tokens"] = _estimate_tokens(text)
    stats["status"] = "loaded"
    return situation, stats


# ── D3: 领域记忆 ──


def _infer_domain(agent_id: str, dag_status: Optional[dict] = None) -> str:
    """根据智能体和 DAG 状态推断领域。"""
    if dag_status and isinstance(dag_status, dict):
        domain = dag_status.get("current_domain")
        if domain:
            return domain

    from scripts.agent.agent_router_registry import AGENT_REGISTRY

    agent = AGENT_REGISTRY.get(agent_id, {})
    modules = agent.get("modules", [])
    return modules[0] if modules else "platform"


# 不得进模型前缀的易变字段（prompt caching 要求稳定前缀逐字节不变）。
# 它们仍留在 stats/人读观测面里——只是不喂给模型。
_PROMPT_VOLATILE_KEYS = {
    "generated_at", "_diagnostic_signals", "updated_at", "checked_at",
    "latency_ms", "tick_no", "uncommitted_refresh_age", "uncommitted_refresh_age_s",
    "uncommitted_refresh_trigger", "last_check", "duration_ms",
}


def _strip_volatile_for_prompt(obj):
    """递归剔除易变字段（不改动原对象，只用于装进 prompt 的那一份）。"""
    if isinstance(obj, dict):
        return {
            k: _strip_volatile_for_prompt(v)
            for k, v in obj.items()
            if k not in _PROMPT_VOLATILE_KEYS
        }
    if isinstance(obj, list):
        return [_strip_volatile_for_prompt(v) for v in obj]
    return obj


def _load_module_brief(domain: str) -> Tuple[dict, dict]:
    """从 context_cache 读取模块简报；文件不存在时 fallback 调用 cognitive_map --module。"""
    stats = {"dimension": "D3", "source": f"module_{domain}_brief.json"}
    safe_domain = domain.replace("/", "_").replace("\\", "_")
    path = DATA_DIR / "context_cache" / f"module_{safe_domain}_brief.json"
    data = _safe_read_json(path)
    if not data:
        # Fallback: 调用 cognitive_map.py --module 生成简报
        try:
            result = subprocess.run(
                ["python", str(BASE_DIR / "scripts" / "agent" / "cognitive_map.py"), "--module", domain],
                capture_output=True,
                text=True,
                timeout=10,
                cwd=str(BASE_DIR), encoding="utf-8", errors="replace",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if result.returncode == 0 and result.stdout.strip():
                data = json.loads(result.stdout)
        except Exception as e:
            logger.debug("cognitive_map --module fallback 失败: %s", e)
        if not data:
            stats["status"] = "cold_start"
            return _cold_start("D3", f"无 {domain} 领域简报"), stats
        stats["source"] = "cognitive_map.py --module"

    # 查不到模块时 cognitive_map 返回的是错误体（type=module_brief, error=unknown_module）。
    # 旧实现把这个**错误响应当知识喂给模型**：占 token、带微秒时间戳、还把“没找到”伪装成内容。
    if isinstance(data, dict) and data.get("error"):
        stats["status"] = f"lookup_error:{data.get('error')}"
        logger.warning("D3 领域简报查询失败 domain=%s error=%s（已降为指针，不注入错误体）",
                       domain, data.get("error"))
        return _cold_start("D3", f"模块「{domain}」无简报；可用 id 见 data/module_registry.json"), stats

    data = _inject_d3_diagnostic_signals(data, domain)
    # 诊断信号只服务人的观测面；进模型的那一份剥掉易变态（保 prompt 前缀稳定）。
    prompt_data = _strip_volatile_for_prompt(data)

    text = json.dumps(prompt_data, ensure_ascii=False)
    stats["tokens"] = _estimate_tokens(text)
    stats["status"] = "loaded"
    return prompt_data, stats


def _inject_d3_diagnostic_signals(data: dict, domain: str) -> dict:
    """为 D3 领域记忆注入诊断信号：解耦指标 + 治理检查结果 + 模块711分数。"""
    diagnostics = {}

    decoupling = _safe_read_json(DATA_DIR / "governance" / "decoupling_metrics.json")
    if decoupling:
        overall = decoupling.get("overall_score", 100)
        violations = decoupling.get("reverse_dependency_violations", [])
        module_violations = [v for v in violations if domain in str(v)]
        if module_violations or overall < 80:
            diagnostics["decoupling"] = {
                "overall_score": overall,
                "module_violations": module_violations[:3],
                "total_violations": len(violations),
            }

    latest_check = _safe_read_json(DATA_DIR / "governance" / "latest_check.json")
    if latest_check:
        gov_score = latest_check.get("governance_score", 0)
        failed = latest_check.get("failed", 0)
        if failed > 0 or gov_score < 90:
            # latest_check.json 的 `checks` 字段历史上有两种形态：
            #   1) list[dict]（当前 governance_health_check 输出格式，见 data/governance/latest_check.json）
            #   2) dict[str, dict]（旧版快照，按 check_name 做键）
            # 必须双向兼容，否则任一调用路径都会抛 AttributeError。
            checks = latest_check.get("checks")
            relevant_failures: list[str] = []
            if isinstance(checks, list):
                for item in checks:
                    if isinstance(item, dict) and item.get("status") == "fail":
                        name = str(item.get("check") or item.get("name") or "")
                        if name:
                            relevant_failures.append(name)
            elif isinstance(checks, dict):
                relevant_failures = [k for k, v in checks.items() if isinstance(v, dict) and v.get("status") == "fail"]
            diagnostics["governance"] = {
                "score": gov_score,
                "failed_count": failed,
                "failed_checks": relevant_failures[:5],
            }

    maturity = _safe_read_json(DATA_DIR / "governance" / "711_maturity_scores.json")
    if maturity:
        modules = maturity.get("modules", [])
        for m in modules:
            if isinstance(m, dict) and domain in str(m.get("module_id", "")):
                diagnostics["module_maturity"] = {
                    "module_id": m.get("module_id"),
                    "percentage": m.get("percentage", 0),
                    "rating": m.get("rating", ""),
                }
                break

    if diagnostics:
        data["_diagnostic_signals"] = diagnostics

    return data


# ── D4: 伤疤记忆 ──


def _load_pitfalls(agent_id: str) -> Tuple[dict, dict]:
    """从 pitfalls.json 或 DB 读取伤疤记忆。"""
    stats = {"dimension": "D4", "source": "pitfalls"}
    pitfalls = []
    try:
        from utils.memory_retrieval import query_pitfalls

        pitfalls = query_pitfalls(specialist=agent_id)
    except Exception:
        try:
            from utils.env_bootstrap import bootstrap

            bootstrap()
            from utils.memory_retrieval import query_pitfalls as qp_retry

            pitfalls = qp_retry(specialist=agent_id)
        except Exception:
            path = DATA_DIR / "agent_memory" / "pitfalls.json"
            data = _safe_read_json(path)
            if isinstance(data, list):
                pitfalls = [p for p in data if agent_id in p.get("specialists", [])]

    # 思考框架星图 · 脉搏注入：top3（7天）与最近 24h 活跃节点供 D4 层感知
    # 锚: docs/sop/THINKING_FRAMEWORK_PROGRAMMATIC_WIRING_SOP.md §C
    framework_pulse: dict = {}
    try:
        from scripts.thinking.thinking_framework_pulse import get_pulse_summary

        framework_pulse = get_pulse_summary(top_days=7, top_n=3, active_hours=24)
    except Exception:
        framework_pulse = {}

    if not pitfalls:
        stats["status"] = "empty"
        empty_result: dict = {"pitfalls": [], "count": 0}
        if framework_pulse.get("has_data"):
            empty_result["framework_pulse"] = framework_pulse
        return empty_result, stats

    result = {"pitfalls": pitfalls[:5], "count": len(pitfalls)}
    if framework_pulse.get("has_data"):
        result["framework_pulse"] = framework_pulse
    text = json.dumps(result, ensure_ascii=False)
    stats["tokens"] = _estimate_tokens(text)
    stats["status"] = "loaded"
    return result, stats


# ── D5: 链路上文 ──


def _load_chain_context(trace_id: str) -> Tuple[dict, dict]:
    """从 chain_logs 读取前序链路上下文 + feedback。"""
    stats = {"dimension": "D5", "source": "chain_logs"}
    try:
        from scripts.agent.chain_logger import read_trace, read_recent

        entries = read_trace(trace_id, last_n=3)
        if not entries:
            entries = read_recent(last_n=2)
    except Exception:
        entries = []

    if not entries:
        stats["status"] = "cold_start"
        return _cold_start("D5", "首次路由，无前序链路"), stats

    visible_entries, arb_meta = apply_chain_arbitration(entries)

    chain = []
    last_conclusion = None
    for e in visible_entries:
        item = {
            "agent": e.get("agent_name", e.get("agent_id", "?")),
            "status": e.get("status"),
            "phase": e.get("phase"),
        }
        if e.get("summary"):
            item["summary"] = e["summary"]
        if e.get("conclusion"):
            item["conclusion"] = e["conclusion"]
            last_conclusion = e["conclusion"]
        if e.get("next_suggestion"):
            item["next"] = e["next_suggestion"]
        chain.append(item)

    result = {
        "chain": chain,
        "conclusion": last_conclusion,
        "arbitration_meta": arb_meta,
    }
    text = json.dumps(result, ensure_ascii=False)
    stats["tokens"] = _estimate_tokens(text)
    stats["status"] = "loaded"
    stats["arbitration"] = arb_meta.get("freshness_summary", {})
    return result, stats


def _load_continuity_contract(task_hint: str = "") -> Tuple[dict, dict]:
    stats = {"dimension": "D_CONT", "source": "continuity_contract"}
    try:
        from scripts.agent.agent_router_state import read_state
        from scripts.agent.continuity_contract import build_continuity_contract

        continuity = build_continuity_contract(
            state_snapshot=read_state(),
            task_context=task_hint,
        )
        text = json.dumps(continuity, ensure_ascii=False)
        stats["tokens"] = _estimate_tokens(text)
        stats["status"] = "loaded"
        return continuity, stats
    except Exception as e:
        stats["status"] = "cold_start"
        stats["error"] = str(e)[:120]
        return _cold_start("D_CONT", "连续性契约不可用"), stats


# ── D6: 知识检索（memory_graph + project_search 双源）──


def _load_memory_graph_hits(query: str, limit: int = 3) -> list[dict]:
    """从 data/memory_graph/index/ 按 concept/file 关键字匹配，返回近邻 session 简报。

    只读索引倒排，不做语义相似度（零 LLM）。命中后每个 session 回投影 {id, mtime, intent, summary}。
    """
    try:
        from scripts.agent.memory_graph_paths import INDEX_DIR, NODES_PATH
    except Exception:
        return []
    if not INDEX_DIR.exists() or not NODES_PATH.exists():
        return []
    q = (query or "").strip().lower()
    if not q:
        return []

    session_ids: list[str] = []
    for sub in ("by-concept", "by-file", "by-module"):
        d = INDEX_DIR / sub
        if not d.is_dir():
            continue
        for p in d.glob("*.json"):
            try:
                o = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            label = str(o.get("concept") or o.get("path") or o.get("module") or "").lower()
            if q in label:
                for s in o.get("sessions") or []:
                    if s not in session_ids:
                        session_ids.append(s)
            if len(session_ids) >= max(limit * 4, 12):
                break

    if not session_ids:
        return []

    sid_set = set(session_ids[: max(limit * 4, 12)])
    briefs: list[dict] = []
    for line in NODES_PATH.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            n = json.loads(line)
        except json.JSONDecodeError:
            continue
        if n.get("id") not in sid_set or n.get("kind") != "Session":
            continue
        p = n.get("props") or {}
        briefs.append(
            {
                "session": n["id"],
                "mtime": p.get("mtime_start"),
                "intent": p.get("intent"),
                "outcome": p.get("outcome"),
                "summary": (p.get("llm_summary") or "")[:200],
                "source_uuid": p.get("uuid"),
            }
        )
    briefs.sort(key=lambda b: (b.get("mtime") or ""), reverse=True)
    return briefs[:limit]


def _load_potential_landscape() -> dict:
    """从 potential_index.json 加载势景观摘要（零 LLM，仅读 JSON）。
    
    注入 D6 返回包的势景观摘要，让 LLM 在知识导航时感知 KG 动力学：
    - top_tension: 张力最高节点（截断/冲突热点）
    - bottom_coherence: 一致度最低节点（矛盾区域）
    - overview: 统计概览
    """
    try:
        path = DATA_DIR / "potential_index.json"
        if not path.exists():
            return {}
        idx = _safe_read_json(path)
        if not idx or not isinstance(idx, dict):
            return {}
        landscape = {"_potential_landscape": True}
        if idx.get("top_tension"):
            tt = idx["top_tension"][:5]
            landscape["top_tension"] = [
                {"node_id": s.get("node_id", ""), "tension": round(s.get("tension", 0), 2)}
                for s in tt
            ]
        if idx.get("bottom_coherence"):
            bc = idx["bottom_coherence"][:5]
            landscape["bottom_coherence"] = [
                {"node_id": s.get("node_id", ""), "coherence": round(s.get("coherence", 0), 2)}
                for s in bc
            ]
        landscape["overview"] = {
            "scored_nodes": len(idx.get("states", {})),
            "built_at": idx.get("built_at", ""),
            "fingerprint": idx.get("kg_fingerprint", "")[:12] + "…",
        }
        return landscape
    except Exception:
        return {}


# ── cached KG section index (W7) ────────────────────────
_SECTION_INDEX: list[dict] | None = None
_SECTION_INDEX_TOTAL: int = 0


def _build_section_index() -> list[dict]:
    """Build a lightweight in-memory index of all doc_section nodes."""
    global _SECTION_INDEX, _SECTION_INDEX_TOTAL
    if _SECTION_INDEX is not None:
        return _SECTION_INDEX
    try:
        from scripts.search.kg_engine import build_query_engine

        ge, _ = build_query_engine()
        idx: list[dict] = []
        for node in ge.nodes.values():
            if node.get("type") == "doc_section":
                meta = node.get("meta", {})
                text_parts = [
                    node.get("label", ""),
                    meta.get("heading", ""),
                    meta.get("doc_id", ""),
                    meta.get("origin_path", ""),
                    " ".join(meta.get("parent_headings", [])),
                ]
                idx.append(
                    {
                        "id": node.get("id"),
                        "label": node.get("label", ""),
                        "search_text": " ".join(p for p in text_parts if p),
                        "meta": meta,
                    }
                )
        _SECTION_INDEX = idx
        _SECTION_INDEX_TOTAL = len(idx)
        _w7_log = logger.getChild("w7_section")
        _w7_log.info("Section index built: %d nodes", _SECTION_INDEX_TOTAL)
        return idx
    except Exception as exc:
        _w7_log = logger.getChild("w7_section")
        _w7_log.warning("Section index build failed: %s", exc)
        _SECTION_INDEX = []
        return []


def _search_section_index(query: str) -> list[dict]:
    """Fast keyword match against cached section index."""
    idx = _build_section_index()
    if not idx:
        return []
    q = query.lower()
    q_words = [w for w in q.split() if len(w) > 1]
    hits: list[dict] = []
    for entry in idx:
        st = entry["search_text"].lower()
        # full query substring OR any word match
        if q in st or any(w in st for w in q_words if w):
            meta = entry["meta"]
            hits.append(
                {
                    "id": entry["id"],
                    "label": entry["label"],
                    "heading": meta.get("heading", ""),
                    "doc_id": meta.get("doc_id", ""),
                    "parent_heading_chain": meta.get("parent_headings", []),
                    "origin_path": meta.get("origin_path", ""),
                    "hierarchy": meta.get("hierarchy", ""),
                }
            )
    hits.sort(key=lambda h: h["label"])
    return hits[:5]


def _load_knowledge(query: str = "") -> Tuple[dict, dict]:
    """D6 知识检索：双源合并去重（ADR-0232 Wave C2 增强）。

    增强项:
      - 收集 memory_graph + project_search 双源结果
      - 按 title/summary 去重: 完全相同 title → 合并保留一条
      - 相似去重: title 编辑距离 < 3 且 summary Jaccard > 0.7 → 合并
      - 保留优先级: memory_graph > project_search
      - 返回 dedup_stats: { raw_count, merged_count, final_count }

    W6.x.5: 检索结果附势景观摘要（potential_landscape），为 LLM 提供 KG 势动力学背景。
    W7.x: 尝试 KG 段落级检索（doc_section），命中时直接返回段落级结果。
    """
    stats = {"dimension": "D6", "source": "memory_graph+project_search"}
    if not query:
        stats["status"] = "skipped"
        return {"status": "skipped", "message": "无查询关键词"}, stats

    # W7: try KG section-level search first (cached index)
    try:
        hits = _search_section_index(query)
        if hits:
            result = {"matches": hits, "source": "kg_section_search"}
            landscape = _load_potential_landscape()
            if landscape:
                result["potential_landscape"] = landscape
            text = json.dumps(result, ensure_ascii=False)
            stats["tokens"] = _estimate_tokens(text)
            stats["status"] = "loaded"
            stats["source"] = "kg_section_search"
            return result, stats
    except Exception:
        pass

    # ── 双源收集: memory_graph + project_search ──
    all_hits: list[dict] = []

    try:
        mg_hits = _load_memory_graph_hits(query, limit=5)
        for h in mg_hits:
            h["_source"] = "memory_graph"
        all_hits.extend(mg_hits)
    except Exception:
        pass

    try:
        from scripts.search.project_search import search_semantic
        ps_results = search_semantic(query)
        if ps_results:
            for h in ps_results[:5]:
                if isinstance(h, dict):
                    h["_source"] = "project_search"
            all_hits.extend(ps_results[:5])
    except Exception:
        pass

    # ── 去重合并 ──
    raw_count = len(all_hits)
    deduped = _dedup_knowledge_hits(all_hits, limit=3)

    if not deduped:
        stats["status"] = "cold_start"
        return _cold_start("D6", "知识检索无结果"), stats

    landscape = _load_potential_landscape()
    result = {
        "matches": deduped,
        "source": "memory_graph+project_search",
        "dedup_stats": {
            "raw_count": raw_count,
            "merged_count": raw_count - len(deduped),
            "final_count": len(deduped),
        },
    }
    if landscape:
        result["potential_landscape"] = landscape
    text = json.dumps(result, ensure_ascii=False)
    stats["tokens"] = _estimate_tokens(text)
    stats["status"] = "loaded"
    return result, stats


def _dedup_knowledge_hits(hits: list[dict], limit: int = 3) -> list[dict]:
    """知识检索结果去重：按 title 完全相同 + 编辑距离 + Jaccard 相似度。

    保留优先级: memory_graph > project_search。
    按 mtime 倒序排列。
    """
    if len(hits) <= 1:
        return hits

    def _title(h: dict) -> str:
        return (h.get("title") or h.get("summary") or h.get("intent") or "")[:80].lower()

    def _summary(h: dict) -> str:
        return (h.get("summary") or h.get("intent") or h.get("title") or "")[:200].lower()

    def _edit_distance(a: str, b: str) -> int:
        """Levenshtein 编辑距离。"""
        if not a or not b:
            return max(len(a), len(b))
        m, n = len(a), len(b)
        dp = list(range(n + 1))
        for i in range(1, m + 1):
            prev = dp[0]
            dp[0] = i
            for j in range(1, n + 1):
                temp = dp[j]
                if a[i - 1] == b[j - 1]:
                    dp[j] = prev
                else:
                    dp[j] = 1 + min(prev, dp[j], dp[j - 1])
                prev = temp
        return dp[n]

    def _jaccard(a: str, b: str) -> float:
        """Jaccard 相似度。"""
        if not a or not b:
            return 0.0
        sa = set(a.split())
        sb = set(b.split())
        if not sa or not sb:
            return 0.0
        return len(sa & sb) / len(sa | sb)

    # 按 source 优先级排序: memory_graph > project_search
    source_rank = {"memory_graph": 0, "project_search": 1}
    hits.sort(key=lambda h: source_rank.get(h.get("_source", ""), 2))

    deduped: list[dict] = []
    for h in hits:
        is_dup = False
        t1 = _title(h)
        s1 = _summary(h)
        for existing in deduped:
            t2 = _title(existing)
            s2 = _summary(existing)
            # 完全相同 title → 重复
            if t1 == t2:
                is_dup = True
                break
            # 编辑距离 < 3 且 Jaccard > 0.7 → 相似合并
            if _edit_distance(t1, t2) < 3 and _jaccard(s1, s2) > 0.7:
                is_dup = True
                break
        if not is_dup:
            deduped.append(h)
            if len(deduped) >= limit:
                break

    # 按 mtime 倒序
    deduped.sort(
        key=lambda h: str(h.get("mtime", "") or h.get("ts", "") or ""),
        reverse=True,
    )
    return deduped


def _load_context_pack(query: str = "") -> Tuple[dict, dict]:
    """D6 扩展：显式启用时装填 GraphRAG context_pack 证据指针。"""
    stats = {"dimension": "D6_context_pack", "source": "graphrag_context_pack"}
    if not query:
        stats["status"] = "skipped"
        return {"status": "skipped", "message": "无查询关键词"}, stats

    try:
        from scripts.search.graphrag_context_pack import build_context_pack

        pack = build_context_pack(
            query=query,
            data_dir=DATA_DIR,
            max_evidence=3,
            max_hops=1,
            include_project_search=False,
        )
    except Exception as exc:
        stats["status"] = "cold_start"
        stats["error"] = str(exc)[:160]
        return _cold_start("D6_context_pack", "context_pack 生成失败"), stats

    evidence = [
        {
            "kind": item.get("kind", ""),
            "path": item.get("path", ""),
            "why": str(item.get("why", ""))[:120],
            "confidence": item.get("confidence", ""),
        }
        for item in pack.get("evidence", [])[:3]
    ]
    subgraph = pack.get("subgraph") or {}
    result = {
        "source": "graphrag_context_pack",
        "query": pack.get("query"),
        "target_path": pack.get("target_path"),
        "evidence": evidence,
        "subgraph_summary": {
            "nodes": len(subgraph.get("nodes", [])),
            "edges": len(subgraph.get("edges", [])),
        },
        "limits": pack.get("limits", [])[:5],
        "contract": "read_only_pointer_only",
    }
    text = json.dumps(result, ensure_ascii=False)
    stats["tokens"] = _estimate_tokens(text)
    stats["status"] = "loaded" if evidence else "empty"
    return result, stats


# ── D7: 大王锚定 ──


def _load_king_anchors() -> Tuple[dict, dict]:
    """从 king_anchors.json 读取大王锚定记忆（ADR-0232 Wave B1 增强）。

    增强项:
      - 按 precedence 降序排列
      - stale_after: 超过 30 天的锚定降权（precedence /= 2）
      - 与 D4 pitfalls 交叉验证: 锚定若与已知坑点矛盾 → 标记 conflict
      - 新增 session-mind OEL 来源（从 deep_memory 提取大王偏好信号）
    """
    stats = {"dimension": "D7", "source": "king_anchors.json+deep_memory"}
    path = DATA_DIR / "agent_memory" / "king_anchors.json"

    # 主路径: king_anchors.json（新格式，结构化锚定）
    anchors: list[dict] = []
    data = _safe_read_json(path)
    if isinstance(data, list):
        anchors = data
    elif isinstance(data, dict) and "anchors" in data:
        anchors = data.get("anchors", [])

    # Fallback: 旧格式 king_anchors.jsonl
    if not anchors:
        jsonl_path = DATA_DIR / "king_anchors.jsonl"
        jsonl_entries = _safe_read_jsonl(jsonl_path, last_n=10)
        for entry in jsonl_entries:
            anchors.append({
                "anchor": entry.get("content", "")[:200],
                "context": entry.get("category", "general"),
                "precedence": 5,
                "ts": entry.get("ts", ""),
                "source": "legacy_jsonl",
                "agent_id": "",
                "session_id": "",
            })

    # OEL 来源: session-mind deep_memory 中的大王偏好信号
    oel_anchors = _load_king_anchors_from_deep_memory()
    anchors.extend(oel_anchors)

    if not anchors:
        stats["status"] = "cold_start"
        return _cold_start("D7", "无大王锚定记忆"), stats

    # ── 按 precedence 降序排列 ──
    anchors.sort(key=lambda a: a.get("precedence", 5), reverse=True)

    # ── stale 判定: 超过 30 天降权 ──
    cutoff = datetime.now(timezone.utc) - timedelta(days=30)
    for a in anchors:
        ts_str = a.get("ts", "")
        try:
            ts = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
            if ts < cutoff:
                a["precedence"] = a.get("precedence", 5) // 2
                a["stale"] = True
        except (ValueError, TypeError):
            pass

    # ── D4 冲突检测: 锚定若与已知 pitfalls 矛盾 → 标记 conflict ──
    pitfalls = _load_pitfalls_raw()
    pitfall_keywords: set[str] = set()
    for p in pitfalls:
        title = (p.get("title") or "").lower()
        desc = (p.get("description") or p.get("content") or "").lower()
        for word in title.split() + desc.split():
            if len(word) > 3:
                pitfall_keywords.add(word)

    for a in anchors:
        anchor_text = (a.get("anchor", "") + " " + a.get("context", "")).lower()
        conflicts = [kw for kw in pitfall_keywords if kw in anchor_text and kw in {
            "禁止", "不要", "避免", "不能", "不可", "错误", "失败", "bug", "error", "fail",
        }]
        if conflicts:
            a["conflict"] = True
            a["conflict_keywords"] = conflicts[:5]

    # ── 去重: 相同 anchor 内容合并 ──
    seen: set[str] = set()
    deduped: list[dict] = []
    for a in anchors:
        key = (a.get("anchor", "") + a.get("context", ""))[:100]
        if key not in seen:
            seen.add(key)
            deduped.append(a)
    anchors = deduped[:10]  # 最多 10 条

    result = {"anchors": anchors, "count": len(anchors)}
    text = json.dumps(result, ensure_ascii=False)
    stats["tokens"] = _estimate_tokens(text)
    stats["status"] = "loaded"
    return result, stats


def _load_king_anchors_from_deep_memory() -> list[dict]:
    """从 session-mind deep_memory 提取大王偏好信号（OEL 来源）。"""
    oel: list[dict] = []
    try:
        dm_path = DATA_DIR / "deep_memory" / "verified_patterns.jsonl"
        if dm_path.exists():
            lines = [ln.strip() for ln in dm_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
            for ln in reversed(lines[-5:]):
                try:
                    obj = json.loads(ln)
                    content = str(obj.get("pattern") or obj.get("content") or "")
                    # 关键词匹配: 大王偏好信号
                    keywords = ["大王说", "大王偏好", "大王强调", "大王决定", "采用", "确认"]
                    if any(kw in content for kw in keywords):
                        oel.append({
                            "anchor": content[:200],
                            "context": "session-mind OEL 自动提取",
                            "precedence": 6,
                            "ts": obj.get("ts", datetime.now(timezone.utc).isoformat()),
                            "source": "deep_memory_oel",
                            "agent_id": "",
                            "session_id": "",
                        })
                except (json.JSONDecodeError, Exception):
                    continue
    except Exception:
        pass
    return oel


def _load_pitfalls_raw() -> list[dict]:
    """加载 D4 pitfalls 原始数据用于冲突检测。"""
    pitfalls: list[dict] = []
    try:
        p_path = DATA_DIR / "governance" / "pitfall_hints.jsonl"
        if p_path.exists():
            for line in p_path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    try:
                        pitfalls.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue
    except Exception:
        pass
    return pitfalls


def write_king_anchor(anchor: str, context: str = "general", precedence: int = 5,
                      source: str = "manual", agent_id: str = "", session_id: str = "") -> dict:
    """写入大王锚定记忆（ADR-0232 Wave B1 + Wave D 格式收敛）。

    重导出到 king_anchor_utils.write_king_anchor，仅写 king_anchors.json，不再双写 jsonl。
    """
    from scripts.agent.king_anchor_utils import write_king_anchor as _wka
    return _wka(anchor=anchor, context=context, precedence=precedence,
                source=source, agent_id=agent_id, session_id=session_id)


# ── D7.5: 用户交互风格画像（学自 hermes-agent 自适应） ──

_USER_PROFILE_PATH = DATA_DIR / "user_interaction_profile.json"


def _load_user_profile() -> Tuple[dict, dict]:
    """读取用户交互风格画像。从历史交互中提炼，非显式配置。"""
    stats = {"dimension": "D7.5", "source": "user_interaction_profile.json"}

    if not _USER_PROFILE_PATH.exists():
        default = {
            "verbosity": "balanced",       # concise / balanced / detailed
            "decision_style": "autonomous", # autonomous / confirm_first
            "tech_depth": "high",           # high / medium / low
            "preferred_format": "structured", # structured / narrative
            "feedback_signals": {
                "corrections": 0,           # 大王纠正次数
                "approvals": 0,             # 大王认可次数
                "detail_requests": 0,       # "说详细点" 类请求
                "brief_requests": 0,        # "简短点" 类请求
            },
            "updated_at": None,
        }
        stats["status"] = "cold_start"
        return default, stats

    try:
        profile = json.loads(_USER_PROFILE_PATH.read_text(encoding="utf-8"))
        stats["status"] = "loaded"
        text = json.dumps(profile, ensure_ascii=False)
        stats["tokens"] = _estimate_tokens(text)
        return profile, stats
    except Exception:
        stats["status"] = "read_error"
        return {"error": "画像文件解析失败"}, stats


def update_user_profile(signal_type: str) -> dict:
    """
    根据交互信号更新用户画像。

    signal_type 可选值:
      - "correction": 大王纠正了奴家的输出
      - "approval": 大王认可了奴家的输出
      - "want_detail": 大王要求更详细
      - "want_brief": 大王要求更简洁
      - "tech_question": 大王问了技术细节（tech_depth↑）
      - "outcome_focus": 大王只关心结果（tech_depth↓）
    """
    profile = {}
    if _USER_PROFILE_PATH.exists():
        try:
            profile = json.loads(_USER_PROFILE_PATH.read_text(encoding="utf-8"))
        except Exception:
            pass

    signals = profile.get("feedback_signals", {})
    if signal_type == "correction":
        signals["corrections"] = signals.get("corrections", 0) + 1
    elif signal_type == "approval":
        signals["approvals"] = signals.get("approvals", 0) + 1
    elif signal_type == "want_detail":
        signals["detail_requests"] = signals.get("detail_requests", 0) + 1
        profile["verbosity"] = "detailed"
    elif signal_type == "want_brief":
        signals["brief_requests"] = signals.get("brief_requests", 0) + 1
        profile["verbosity"] = "concise"
    elif signal_type == "tech_question":
        profile["tech_depth"] = "high"
    elif signal_type == "outcome_focus":
        profile["tech_depth"] = "medium"

    # 自动推断 verbosity
    detail = signals.get("detail_requests", 0)
    brief = signals.get("brief_requests", 0)
    if detail > brief + 2:
        profile["verbosity"] = "detailed"
    elif brief > detail + 2:
        profile["verbosity"] = "concise"
    else:
        if "verbosity" not in profile:
            profile["verbosity"] = "balanced"

    # 自动推断 decision_style
    corrections = signals.get("corrections", 0)
    approvals = signals.get("approvals", 0)
    if corrections > approvals and corrections > 3:
        profile["decision_style"] = "confirm_first"
    elif approvals > corrections:
        profile["decision_style"] = "autonomous"

    profile["feedback_signals"] = signals
    profile["updated_at"] = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

    _USER_PROFILE_PATH.parent.mkdir(parents=True, exist_ok=True)
    _USER_PROFILE_PATH.write_text(
        json.dumps(profile, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return profile


# ── D8: 演化谱系 ──


def _load_memory_graph_decisions(last_n: int = 3) -> list[dict]:
    """从 memory_graph nodes.jsonl 投影最近 N 个 Decision/Fix 节点（零写入）。"""
    try:
        from scripts.agent.memory_graph_paths import NODES_PATH
    except Exception:
        return []
    if not NODES_PATH.exists():
        return []
    items: list[dict] = []
    try:
        for line in NODES_PATH.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                n = json.loads(line)
            except json.JSONDecodeError:
                continue
            if n.get("kind") in ("Decision", "Fix"):
                items.append(
                    {
                        "id": n.get("id"),
                        "kind": n.get("kind"),
                        "title": (n.get("props") or {}).get("title"),
                        "sources_head": (n.get("sources") or [])[:1],
                    }
                )
    except OSError:
        return []
    return items[-last_n:] if last_n else items


def _load_evolution_lineage() -> Tuple[dict, dict]:
    """从 lineage.jsonl 读取近期演化（ADR-0232 Wave B2 增强）。

    增强项:
      - Fallback 1: docs/adr/ 扫描提取最近 ADR 标题
      - Fallback 2: git log --oneline 最近提交
      - 去重合并，预算 200 tok
    """
    stats = {"dimension": "D8", "source": "lineage.jsonl+adr+git"}
    # 2026-09-17：lineage 属 king_evolution 域 → 按 ADR-0380 真身=热根（写手 evolution_lineage
    # 今日已迁热根并归档冷副本；旧写死 DATA_DIR/king_evolution 会把 D8 读成 cold_start）。
    path = KING_ROOT / "lineage.jsonl"
    entries = _safe_read_jsonl(path, last_n=10)
    graph_entries = _load_memory_graph_decisions(last_n=3)

    # ── Fallback 1: ADR 扫描 ──
    adr_entries: list[dict] = []
    if not entries:
        adr_entries = _scan_adr_for_lineage(limit=20)

    # ── Fallback 2: git log ──
    git_entries: list[dict] = []
    if not entries and not adr_entries:
        git_entries = _scan_git_for_lineage(limit=30)

    # ── 合并去重 ──
    merged: list[dict] = []
    seen_titles: set[str] = set()
    for src_entries in [entries, adr_entries, git_entries]:
        for e in src_entries:
            title = (e.get("title") or e.get("action") or "")[:80]
            if title and title not in seen_titles:
                seen_titles.add(title)
                merged.append(e)

    if not merged and not graph_entries:
        stats["status"] = "cold_start"
        return _cold_start("D8", "无近期演化记录"), stats

    # 按时间倒序取最新 N 条，预算 200 tok
    merged.sort(key=lambda e: str(e.get("ts", "") or e.get("date", "") or ""), reverse=True)
    budget_tokens = 0
    budgeted: list[dict] = []
    for e in merged:
        t = _estimate_tokens(json.dumps(e, ensure_ascii=False))
        if budget_tokens + t > 200:
            break
        budget_tokens += t
        budgeted.append(e)

    source_label = "lineage" if entries else ("adr" if adr_entries else ("git" if git_entries else "empty"))
    result: dict[str, Any] = {
        "entries": budgeted,
        "recent_count": len(budgeted),
        "total_count": len(merged),
        "source": source_label,
    }
    if graph_entries:
        result["memory_graph_recent"] = graph_entries
    text = json.dumps(result, ensure_ascii=False)
    stats["tokens"] = _estimate_tokens(text)
    stats["status"] = "loaded" if budgeted else "cold_start"
    stats["source_detail"] = source_label
    return result, stats


def _scan_adr_for_lineage(limit: int = 20) -> list[dict]:
    """扫描 docs/adr/ 目录提取最近 ADR 标题作为 lineage 条目。"""
    entries: list[dict] = []
    try:
        adr_dir = BASE_DIR / "docs" / "adr"
        if not adr_dir.exists():
            return entries
        # 收集所有 .md 文件按修改时间排序
        adr_files: list[tuple[float, Path]] = []
        for f in adr_dir.glob("*.md"):
            try:
                adr_files.append((f.stat().st_mtime, f))
            except OSError:
                continue
        adr_files.sort(reverse=True)
        for _, f in adr_files[:limit]:
            try:
                first_line = ""
                with open(f, encoding="utf-8", errors="replace") as fh:
                    for line in fh:
                        line = line.strip()
                        if line and not line.startswith("---") and not line.startswith("<!--"):
                            if line.startswith("#"):
                                first_line = line.lstrip("# ").strip()[:120]
                            break
                if first_line:
                    entries.append({
                        "title": first_line,
                        "ts": datetime.fromtimestamp(f.stat().st_mtime, tz=timezone.utc).isoformat(),
                        "source": "adr",
                    })
            except Exception:
                continue
    except Exception:
        pass
    return entries


def _scan_git_for_lineage(limit: int = 30) -> list[dict]:
    """通过 git log 获取最近提交作为演化记录。"""
    entries: list[dict] = []
    try:
        result = subprocess.run(
            ["git", "log", "--oneline", f"-{limit}", "--no-decorate"],
            capture_output=True, text=True, timeout=5,
            cwd=str(BASE_DIR), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), encoding="utf-8", errors="replace",
        )
        if result.returncode == 0:
            for line in result.stdout.strip().splitlines():
                line = line.strip()
                if line:
                    parts = line.split(" ", 1)
                    title = parts[1] if len(parts) > 1 else line
                    entries.append({
                        "title": title[:120],
                        "source": "git",
                    })
    except Exception:
        pass
    return entries


# ── D9: 任务图谱 ──


def _load_dag_status(trace_id: str) -> Tuple[dict, dict]:
    """从 task_graph 读取 DAG 状态。无 graph_id 时扫描 data/task_graph/ 下最近修改的 graph.json，取 status!=completed 的活跃图。"""
    stats = {"dimension": "D9", "source": "task_graph"}
    path = DATA_DIR / "task_graph.json"
    data = _safe_read_json(path)

    if not data:
        # 无单文件时扫描 data/task_graph/ 子目录下的 graph.json
        task_graph_dir = DATA_DIR / "task_graph"
        if task_graph_dir.exists():
            graph_files = []
            for subdir in task_graph_dir.iterdir():
                if subdir.is_dir():
                    gf = subdir / "graph.json"
                    if gf.exists():
                        graph_files.append((gf.stat().st_mtime, gf))
            graph_files.sort(key=lambda x: x[0], reverse=True)
            for _, gf in graph_files:
                gdata = _safe_read_json(gf)
                if gdata and gdata.get("status") != "completed":
                    data = gdata
                    stats["source"] = str(gf.relative_to(DATA_DIR))
                    break
            if not data and graph_files:
                # 有图但都已完成 → 无活跃图
                stats["status"] = "loaded"
                mg_counts = _load_memory_graph_session_counts()
                payload: dict = {"status": "no_active_graph"}
                if mg_counts:
                    payload["memory_graph"] = mg_counts
                return payload, stats

    if not data:
        stats["status"] = "cold_start"
        mg_counts = _load_memory_graph_session_counts()
        payload: dict = {"status": "no_active_graph"}
        if mg_counts:
            payload["memory_graph"] = mg_counts
        return payload, stats

    if data.get("status") == "completed":
        stats["status"] = "loaded"
        mg_counts = _load_memory_graph_session_counts()
        payload = {"status": "no_active_graph", "last_graph": data.get("graph_id")}
        if mg_counts:
            payload["memory_graph"] = mg_counts
        return payload, stats

    current = data.get("current_task")
    dag = {
        "current": current,
        "total_tasks": len(data.get("tasks", [])),
        "completed": len([t for t in data.get("tasks", []) if t.get("status") in ("done", "completed")]),
    }
    if data.get("current_domain"):
        dag["current_domain"] = data["current_domain"]
    if data.get("graph_id"):
        dag["graph_id"] = data["graph_id"]

    mg_counts = _load_memory_graph_session_counts()
    if mg_counts:
        dag["memory_graph"] = mg_counts

    text = json.dumps(dag, ensure_ascii=False)
    stats["tokens"] = _estimate_tokens(text)
    stats["status"] = "loaded"
    return dag, stats


def _load_memory_graph_session_counts() -> dict:
    """从 memory_graph 摘要 session 总数 + 最近月份（零写入，只读 index）。"""
    try:
        from scripts.agent.memory_graph_paths import INDEX_DIR
    except Exception:
        return {}
    by_date = INDEX_DIR / "by-date"
    if not by_date.is_dir():
        return {}
    months: list[tuple[str, int]] = []
    total = 0
    try:
        for p in sorted(by_date.glob("*.json")):
            try:
                o = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            sess = o.get("sessions") or []
            months.append((p.stem, len(sess)))
            total += len(sess)
    except OSError:
        return {}
    if not months:
        return {}
    return {
        "total_sessions": total,
        "recent_months": months[-3:],
    }


# ── 核心装填函数 ──


def _load_session_mind_l0() -> Tuple[Optional[dict], dict]:
    """Phase 4.1 · L0 快通道（session_mind 漏斗导航层）。

    语义：
    - 命中（snapshot 存在 + freshness ∈ {fresh, aging}）→ 返回顶层卡投影 + 下钻指针表；
      `session_mind_hit=True`，LLM 可先看 L0 直奔相关 D 维，不必扫全包
    - 未命中（缺失/stale/epoch_drift）→ 返回 None；9D 原样装填作 fallback
    - **不压缩**：所有 L1-L5 原文仍然照装；L0 只是"想深入时跳转哪里读原文"的地图

    R1 红线：不造第二事实源——L0 只是 active_snapshot.json 的投影 + 静态指针表，
    不反哺任何 SSOT，不改变任何维度含义。
    """
    snap_path = BASE_DIR / "data" / "session_context" / "active_snapshot.json"
    stats = {
        "source": "data/session_context/active_snapshot.json",
        "session_mind_hit": False,
        "freshness": "",
        "epoch_hash": "",
        "tokens": 0,
    }
    if not snap_path.exists():
        stats["status"] = "missing"
        return None, stats
    try:
        snap = json.loads(snap_path.read_text(encoding="utf-8"))
    except Exception:
        stats["status"] = "corrupt"
        return None, stats

    freshness = str(snap.get("freshness", "") or "")
    stats["freshness"] = freshness
    stats["epoch_hash"] = str(snap.get("epoch_hash", "") or "")
    if freshness not in ("fresh", "aging"):
        stats["status"] = "stale_or_drift"
        return None, stats

    def _short(v: Any, n: int = 80) -> Any:
        if isinstance(v, str):
            s = v.strip().replace("\n", " ")
            return s if len(s) <= n else s[: n - 1] + "…"
        return v

    def _short_list(items: Any, cap_items: int, cap_chars: int) -> List[str]:
        out: List[str] = []
        for x in (items or [])[:cap_items]:
            out.append(_short(str(x or ""), cap_chars))
        return out

    card: Dict[str, Any] = {
        "schema_version": snap.get("schema_version", "1.0"),
        "epoch_hash": stats["epoch_hash"],
        "freshness": freshness,
        "age_seconds": snap.get("age_seconds"),
        "coverage_score": snap.get("coverage_score", 0.0),
        "resume_recommended": bool(snap.get("resume_recommended")),
        "current_focus": _short(snap.get("current_focus", ""), 80),
        "fail_budget": _short(snap.get("fail_budget", ""), 80),
        "decision_mainline": _short_list(snap.get("decision_mainline"), 3, 48),
        "in_progress_todos": _short_list(snap.get("in_progress_todos"), 3, 48),
        "open_questions": _short_list(snap.get("open_questions"), 2, 60),
    }
    pointers: Dict[str, str] = {
        "north_star": ".cursor/rules/subconscious.mdc§love_core_min | data/king_evolution/king_anchors.jsonl → D7",
        "focus": "data/session_context/bridge.json | data/agent_state.json → D2",
        "decisions": "data/session_context/bridge.json | docs/_cursor_session/<today>.md → D5",
        "todos": "data/session_context/bridge.json (长盯续点) | data/agent_state.json → D2",
        "open_questions": ".cursor/rules/subconscious.mdc§self_mirror_brief | §continuity_contract → D_CONT",
        "carry_over": "subconscious_loader.py --carry-over | subconscious.mdc§carry_over → D_CONT",
        "env_anchors": "data/agent_state.json | data/session_context/bridge.json → D2",
        "scars_pitfalls": "data/king_evolution/pitfalls_<agent>.jsonl → D4",
    }

    l0 = {
        "card": card,
        "pointers": pointers,
        "hint": "漏斗 L0：先看 card 决定是否深入；要原文按 pointers 去 L1-L5 读",
    }
    stats["tokens"] = _estimate_tokens(json.dumps(l0, ensure_ascii=False))
    stats["status"] = "hit"
    stats["session_mind_hit"] = True
    return l0, stats


def assemble_memory_package(
    agent_id: str,
    trace_id: str,
    env: str = "console",
    task_hint: str = "",
    prior_trace_id: Optional[str] = None,
    stats_only: bool = False,
    include_context_pack: bool = False,
    sync_to_qoder: bool = False,
) -> dict:
    """九维记忆总线核心装填函数。

    Args:
        agent_id: 目标智能体 ID
        trace_id: 当前 trace ID
        env: "cursor" 精简包 ≤1500 tok | "console" 完整包 ≤2800 tok
        task_hint: 任务描述（用于 D6 知识检索）
        include_context_pack: 显式启用 GraphRAG context_pack 扩展维度；默认关闭，避免上下文噪声。

    Returns:
        D-FORMAT memory_package dict；stats_only=True 时仅返回统计摘要
    """
    start_ms = time.time() * 1000
    budget = BUDGET_CURSOR if env == "cursor" else BUDGET_CONSOLE
    # ADR-0206 D1: 任务感知预算（根据 task_hint 动态调整各维度权重）
    task_budgets = _DIMENSION_BUDGETS
    if _HAS_SEMANTIC_COMPRESS and task_hint:
        try:
            task_budgets = _get_task_aware_budgets(_DIMENSION_BUDGETS, task_hint, budget)
        except Exception:
            task_budgets = _DIMENSION_BUDGETS
    pkg: Dict[str, Any] = {
        "_d_format": "v1",
        "_type": "memory_bus_stats" if stats_only else "memory_package",
        "env": env,
    }
    try:
        from services.model_router import resolve_task_layer

        task_layer_contract = {
            "task_hint": task_hint,
            "default_task_layer": resolve_task_layer("long_context_preprocess" if task_hint else "chat"),
        }
    except Exception:
        task_layer_contract = {"task_hint": task_hint, "default_task_layer": ""}
    if not stats_only:
        pkg["_task_layer_contract"] = task_layer_contract
    all_stats: Dict[str, dict] = {}
    prompt_token_keys: List[str] = ["D9"]
    total_tokens = 0
    storage_only_tokens = 0

    # D9 先读（影响 D3 加载方向）
    d9_data, d9_stats = _load_dag_status(trace_id)
    if not stats_only:
        pkg["D9_task_position"] = d9_data
    all_stats["D9"] = d9_stats
    total_tokens += d9_stats.get("tokens", 0)

    # D3 按 target_domain 加载
    target_domain = _infer_domain(agent_id, d9_data)
    d3_data, d3_stats = _load_module_brief(target_domain)
    all_stats["D3"] = d3_stats

    # 根据 env 决定装填维度
    if env == "cursor":
        # Cursor 精简包：D2(精简) + D4 + D5(含conclusion；Wave 48: prior_trace_id 时加载上一 agent 摘要)
        d2_data, d2_stats = _load_situation()
        d5_trace = prior_trace_id if prior_trace_id else trace_id
        d5_data, d5_stats = _load_chain_context(d5_trace)
        d4_data, d4_stats = _load_pitfalls(agent_id)
        dcont_data, dcont_stats = _load_continuity_contract(task_hint)
        dcp_data, dcp_stats = (
            _load_context_pack(task_hint)
            if include_context_pack
            else (
                {"status": "skipped", "message": "context_pack 默认关闭"},
                {"dimension": "D6_context_pack", "source": "graphrag_context_pack", "status": "skipped", "tokens": 0},
            )
        )

        if not stats_only:
            pkg["D2_situation"] = _truncate_dimension(d2_data, "D2", 100)
            pkg["D4_scars"] = d4_data
            pkg["D5_prior_work"] = d5_data
            pkg["D_CONT_continuity"] = _truncate_dimension(dcont_data, "D5", 120)
            if include_context_pack:
                pkg["D6_context_pack"] = _truncate_dimension(dcp_data, "D6", 500)

        all_stats.update({"D2": d2_stats, "D4": d4_stats, "D5": d5_stats, "D_CONT": dcont_stats})
        if include_context_pack:
            all_stats["D6_context_pack"] = dcp_stats
        prompt_token_keys.extend(["D2", "D4", "D5", "D_CONT"])
        if include_context_pack:
            prompt_token_keys.append("D6_context_pack")
        for s in [d2_stats, d4_stats, d5_stats, dcont_stats, dcp_stats if include_context_pack else {"tokens": 0}]:
            total_tokens += s.get("tokens", 0)
    else:
        # Console 完整包：9D 全量装填（Wave 48: prior_trace_id 时 D5 加载上一 agent）
        d1_data, d1_stats = _load_identity(agent_id)
        d2_data, d2_stats = _load_situation()
        d4_data, d4_stats = _load_pitfalls(agent_id)
        d5_trace = prior_trace_id if prior_trace_id else trace_id
        d5_data, d5_stats = _load_chain_context(d5_trace)
        d6_data, d6_stats = _load_knowledge(task_hint)
        d7_data, d7_stats = _load_king_anchors()
        d75_data, d75_stats = _load_user_profile()
        d8_data, d8_stats = _load_evolution_lineage()
        dcont_data, dcont_stats = _load_continuity_contract(task_hint)
        dcp_data, dcp_stats = (
            _load_context_pack(task_hint)
            if include_context_pack
            else (
                {"status": "skipped", "message": "context_pack 默认关闭"},
                {"dimension": "D6_context_pack", "source": "graphrag_context_pack", "status": "skipped", "tokens": 0},
            )
        )

        if not stats_only:
            pkg["D1_identity"] = d1_data
            pkg["D2_situation"] = d2_data
            pkg["D3_domain_brief"] = d3_data
            pkg["D4_scars"] = d4_data
            pkg["D5_prior_work"] = d5_data
            pkg["D6_knowledge"] = d6_data
            if include_context_pack:
                pkg["D6_context_pack"] = _truncate_dimension(dcp_data, "D6", 600)
            pkg["D7_king_anchors"] = d7_data
            pkg["D7.5_user_profile"] = d75_data
            pkg["D8_evolution"] = d8_data
            pkg["D_CONT_continuity"] = dcont_data

        # ── Wave 66-2: D_GOV 治理 Packet 装填 ──
        try:
            from scripts.agent.governance_packet import build_governance_packet_from_perception, GovernancePacket

            _perception = {}
            try:
                from scripts.agent.agent_router_perception import _collect_perception

                _perception = _collect_perception() or {}
            except Exception:
                pass
            d_gov_packet = build_governance_packet_from_perception(_perception, trace_id)
            d_gov_data = d_gov_packet.to_dict()
            d_gov_tokens = _estimate_tokens(str(d_gov_data))
            d_gov_stats = {"tokens": d_gov_tokens, "source": "governance_packet"}
            if not stats_only:
                pkg["D_GOV_packet"] = d_gov_data
            storage_only_tokens += d_gov_tokens
        except Exception:
            d_gov_stats = {"tokens": 0, "source": "governance_packet", "error": "load_failed"}

        all_stats.update(
            {
                "D1": d1_stats,
                "D2": d2_stats,
                "D4": d4_stats,
                "D5": d5_stats,
                "D6": d6_stats,
                "D7": d7_stats,
                "D7.5": d75_stats,
                "D8": d8_stats,
                "D_GOV": d_gov_stats,
                "D_CONT": dcont_stats,
            }
        )
        if include_context_pack:
            all_stats["D6_context_pack"] = dcp_stats
        prompt_token_keys.extend(["D1", "D2", "D3", "D4", "D5", "D6", "D7", "D8", "D_CONT"])
        if include_context_pack:
            prompt_token_keys.append("D6_context_pack")
        for s in [
            d1_stats,
            d2_stats,
            d3_stats,
            d4_stats,
            d5_stats,
            d6_stats,
            d7_stats,
            d8_stats,
            dcont_stats,
            dcp_stats if include_context_pack else {"tokens": 0},
        ]:
            total_tokens += s.get("tokens", 0)

    # Phase 4.1: L0 快通道（session_mind 导航层；不进入 prompt 预算，仅存储/展示用）
    l0_data, l0_stats = _load_session_mind_l0()
    if not stats_only:
        pkg["L0_session_mind"] = l0_data  # 命中时为 dict，miss 时为 None
    all_stats["L0_session_mind"] = l0_stats
    storage_only_tokens += int(l0_stats.get("tokens", 0) or 0)

    # 预算裁剪
    if not stats_only and total_tokens > budget:
        pkg = _trim_to_budget(pkg, all_stats, budget, env)
        total_tokens = sum(all_stats.get(key, {}).get("tokens", 0) for key in prompt_token_keys)
    budget_policy = None
    raw_total_tokens = total_tokens
    if env == "cursor":
        budget_policy = _apply_cursor_hard_budget(
            pkg,
            all_stats,
            prompt_token_keys,
            budget,
            stats_only=stats_only,
        )
        raw_total_tokens = int(budget_policy.get("raw_total_tokens", total_tokens) or total_tokens)
        total_tokens = int(budget_policy.get("visible_total_tokens", total_tokens) or total_tokens)
        if not stats_only:
            pkg["memory_budget_policy"] = {k: v for k, v in budget_policy.items() if k not in {"storage_pointer"}}

    elapsed_ms = time.time() * 1000 - start_ms
    empty_dims = sum(1 for s in all_stats.values() if s.get("status") in ("cold_start", "empty", "skipped"))

    # 装填日志
    dim_stats = {
        k: {"tokens": v.get("tokens", 0), "status": v.get("status", "unknown"), "source_file": v.get("source", "")}
        for k, v in all_stats.items()
    }
    assembly_log = {
        "_d_format": "v1",
        "_type": "memory_bus_assembly",
        "ts": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "trace_id": trace_id,
        "target_agent": agent_id,
        "env": env,
        "dimensions": dim_stats,
        "total_tokens": total_tokens,
        "raw_total_tokens": raw_total_tokens,
        "storage_only_tokens": storage_only_tokens,
        "budget": budget,
        "utilization": round(total_tokens / budget, 2) if budget else 0,
        "empty_dimensions": empty_dims,
        "latency_ms": round(elapsed_ms),
        "task_layer_contract": task_layer_contract,
        "session_mind_hit": bool(all_stats.get("L0_session_mind", {}).get("session_mind_hit")),
        "session_mind_freshness": all_stats.get("L0_session_mind", {}).get("freshness", ""),
        "session_mind_epoch": all_stats.get("L0_session_mind", {}).get("epoch_hash", ""),
    }
    if budget_policy:
        assembly_log["budget_policy"] = budget_policy
    if not stats_only:
        _write_assembly_log(assembly_log)
        _write_diagnostic_log(assembly_log)

        # 快照（24h 保留）
        snapshot_pointer = _write_snapshot(trace_id, pkg)
        if snapshot_pointer and budget_policy:
            assembly_log["budget_policy"]["storage_pointer"] = snapshot_pointer
            if isinstance(pkg.get("memory_budget_policy"), dict):
                pkg["memory_budget_policy"]["storage_pointer"] = snapshot_pointer

        # 空维度告警
        if empty_dims > 3:
            _alert_empty_dimensions(agent_id, trace_id, all_stats)

    # ADR-0227 + Wave C1: 9D → Qoder 记忆桥接（治理校验 + 同步）
    if sync_to_qoder:
        try:
            from scripts.agent.qoder_memory_bridge import sync_with_governance

            _sid = os.environ.get("DWS_SESSION", "")
            _qoder_result = sync_with_governance(trace_id, pkg, agent_id=agent_id, session_id=_sid)
            assembly_log["qoder_sync"] = {
                "action": _qoder_result.get("action"),
                "ok": _qoder_result.get("ok"),
                "manifest_id": (_qoder_result.get("manifest") or {}).get("manifest_id"),
            }
            if _qoder_result.get("validation"):
                assembly_log["qoder_sync"]["validation"] = _qoder_result["validation"]
        except Exception as _qbr_err:
            logger.debug("9D→Qoder bridge (governance) 调用失败: %s", _qbr_err)

    pkg["_stats"] = assembly_log
    return pkg


def _truncate_dimension(data: Any, dimension: str, max_tokens: int) -> Any:
    """按维度预算截断数据。"""
    if isinstance(data, dict):
        text = json.dumps(data, ensure_ascii=False)
        if _estimate_tokens(text) <= max_tokens:
            return data
        truncated = _truncate_text(text, max_tokens)
        try:
            return json.loads(truncated)
        except json.JSONDecodeError:
            return {"_truncated": True, "summary": truncated[:200]}
    return data


def _dimension_tokens(data: Any) -> int:
    return _estimate_tokens(json.dumps(data, ensure_ascii=False))


def _apply_cursor_hard_budget(
    pkg: dict,
    stats: dict,
    prompt_token_keys: list[str],
    budget: int,
    *,
    stats_only: bool,
) -> dict:
    """Apply a hard cap to Cursor-visible memory without deleting storage state."""
    raw_total = sum(int(stats.get(key, {}).get("tokens", 0) or 0) for key in prompt_token_keys)
    capped_total = 0
    trimmed_dimensions: list[str] = []

    for dim in prompt_token_keys:
        dim_stats = stats.setdefault(dim, {})
        raw_tokens = int(dim_stats.get("tokens", 0) or 0)
        cap = int(_CURSOR_DIMENSION_CAPS.get(dim, raw_tokens) or raw_tokens)
        visible_tokens = min(raw_tokens, cap)
        if raw_tokens > cap:
            dim_stats["raw_tokens"] = raw_tokens
            dim_stats["tokens"] = visible_tokens
            dim_stats["status"] = "cursor_capped"
            trimmed_dimensions.append(dim)
            if not stats_only:
                pkg_key = _DIMENSION_PACKAGE_KEYS.get(dim)
                if pkg_key and pkg_key in pkg:
                    pkg[pkg_key] = _truncate_dimension(pkg[pkg_key], dim, cap)
                    dim_stats["tokens"] = min(_dimension_tokens(pkg[pkg_key]), cap)
        capped_total += int(dim_stats.get("tokens", 0) or 0)

    if capped_total > budget:
        overflow = capped_total - budget
        for dim in reversed(prompt_token_keys):
            if overflow <= 0:
                break
            dim_stats = stats.setdefault(dim, {})
            current = int(dim_stats.get("tokens", 0) or 0)
            floor = 40 if dim != "D5" else 80
            if current <= floor:
                continue
            new_cap = max(floor, current - overflow)
            overflow -= current - new_cap
            dim_stats.setdefault("raw_tokens", current)
            dim_stats["tokens"] = new_cap
            dim_stats["status"] = "cursor_capped"
            if dim not in trimmed_dimensions:
                trimmed_dimensions.append(dim)
            if not stats_only:
                pkg_key = _DIMENSION_PACKAGE_KEYS.get(dim)
                if pkg_key and pkg_key in pkg:
                    pkg[pkg_key] = _truncate_dimension(pkg[pkg_key], dim, new_cap)
                    dim_stats["tokens"] = min(_dimension_tokens(pkg[pkg_key]), new_cap)

    visible_total = min(
        sum(int(stats.get(key, {}).get("tokens", 0) or 0) for key in prompt_token_keys),
        budget,
    )
    return {
        "mode": "cursor_hard_cap",
        "budget": budget,
        "raw_total_tokens": raw_total,
        "visible_total_tokens": visible_total,
        "cap_applied": raw_total > visible_total or bool(trimmed_dimensions),
        "trimmed_dimensions": trimmed_dimensions,
        "storage_pointer": "data/memory_bus_snapshots/<trace_id>.json",
        "storage_contract": "SIQQIS_CORE storage/context plane unchanged; only Cursor-visible package is capped.",
    }


def _trim_to_budget(pkg: dict, stats: dict, budget: int, env: str) -> dict:
    """按维度裁剪到总 token 预算内（超预算时先砍列表前列维度）。

    注意：此处的 ``priority`` 仅表示 **各 9D 维度的 token 填充/截断顺序**，不是
    chain_log 条目的事实优先级。事实裁决（precedence / supersedes / stale_after）仅由
    ``parse_chain_entry_arbitration`` / ``apply_chain_arbitration`` 在 D5 读取阶段处理。
    """
    priority = ["D6", "D8", "D9", "D3", "D7", "D2", "D4", "D5", "D1"]
    if env == "cursor":
        priority = ["D6", "D8", "D9", "D3", "D7"]

    total = sum(s.get("tokens", 0) for s in stats.values())
    for dim in priority:
        if total <= budget:
            break
        dim_key = next((k for k in pkg if k.startswith(dim)), None)
        if dim_key and dim in stats:
            old_tokens = stats[dim].get("tokens", 0)
            new_budget = max(50, _DIMENSION_BUDGETS.get(dim, 200) // 2)
            if old_tokens > new_budget:
                pkg[dim_key] = _truncate_dimension(pkg[dim_key], dim, new_budget)
                stats[dim]["tokens"] = new_budget
                stats[dim]["status"] = "trimmed"
                total = total - old_tokens + new_budget

    return pkg


def _write_assembly_log(log_entry: dict) -> None:
    """写入装填日志到 logs/memory_bus.jsonl。"""
    try:
        log_file = LOGS_DIR / "memory_bus.jsonl"
        log_file.parent.mkdir(parents=True, exist_ok=True)
        with open(log_file, "a", encoding="utf-8") as f:
            f.write(json.dumps(log_entry, ensure_ascii=False) + "\n")
    except Exception as e:
        logger.debug("装填日志写入失败: %s", e)


def _write_diagnostic_log(log_entry: dict) -> None:
    """写入诊断日志到 logs/memory_bus_diagnostic.jsonl（每维度独立统计）。"""
    try:
        LOGS_DIR.mkdir(parents=True, exist_ok=True)
        diag_file = LOGS_DIR / "memory_bus_diagnostic.jsonl"
        diag_entry = {
            "ts": log_entry.get("ts"),
            "trace_id": log_entry.get("trace_id"),
            "target_agent": log_entry.get("target_agent"),
            "env": log_entry.get("env"),
            "dimensions": {
                k: {
                    "tokens": v.get("tokens", 0),
                    "status": v.get("status", "unknown"),
                    "source_file": v.get("source_file", ""),
                }
                for k, v in log_entry.get("dimensions", {}).items()
            },
            "total_tokens": log_entry.get("total_tokens"),
            "utilization": log_entry.get("utilization"),
            "empty_dimensions": log_entry.get("empty_dimensions"),
            "latency_ms": log_entry.get("latency_ms"),
        }
        with open(diag_file, "a", encoding="utf-8") as f:
            f.write(json.dumps(diag_entry, ensure_ascii=False) + "\n")
    except Exception as e:
        logger.debug("诊断日志写入失败: %s", e)


def _prune_memory_bus_snapshots(*, max_age_seconds: int = 86400) -> None:
    """删除超过 TTL 的快照文件，避免目录无限增长。"""
    try:
        if not SNAPSHOT_DIR.exists():
            return
        cutoff = time.time() - int(max_age_seconds)
        for p in SNAPSHOT_DIR.iterdir():
            if not p.is_file() or p.suffix.lower() != ".json":
                continue
            try:
                if p.stat().st_mtime < cutoff:
                    try:
                        p.unlink()
                    except OSError:
                        pass
            except OSError:
                continue
    except Exception as e:
        logger.debug("快照清理跳过: %s", e)


def _write_snapshot(trace_id: str, pkg: dict) -> str | None:
    """写入装填快照（默认 24h TTL，写入后顺带 prune)。"""
    try:
        if not str(trace_id or "").strip():
            logger.debug("快照拒写：trace_id 为空会生成 .json 并互相覆盖")
            return None
        SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)
        snap_file = SNAPSHOT_DIR / f"{trace_id}.json"
        snap_file.write_text(
            json.dumps(pkg, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        ttl = int(os.environ.get("MEMORY_BUS_SNAPSHOT_TTL_SEC", "86400"))
        _prune_memory_bus_snapshots(max_age_seconds=ttl)
        try:
            return str(snap_file.relative_to(DATA_DIR))
        except Exception:
            return str(snap_file)
    except Exception as e:
        logger.debug("快照写入失败: %s", e)
        return None


def _alert_empty_dimensions(agent_id: str, trace_id: str, stats: dict) -> None:
    """空维度 >3 时投递 agent_inbox 告警。"""
    try:
        inbox_dir = DATA_DIR / "agent_inbox"
        inbox_dir.mkdir(parents=True, exist_ok=True)
        alert = {
            "_d_format": "v1",
            "_type": "memory_bus_alert",
            "ts": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "agent_id": agent_id,
            "trace_id": trace_id,
            "severity": "warning",
            "message": f"记忆装填空维度过多",
            "empty_dimensions": [k for k, v in stats.items() if v.get("status") in ("cold_start", "empty", "skipped")],
        }
        alert_file = inbox_dir / f"memory_bus_alert_{trace_id[:8]}.json"
        alert_file.write_text(json.dumps(alert, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as e:
        logger.debug("告警写入失败: %s", e)


def format_for_prompt(pkg: dict, env: str = "console") -> str:
    """将 memory_package 格式化为可注入 system prompt 的文本。"""
    parts = []
    dim_labels = {
        "D1_identity": "身份基底",
        "D2_situation": "态势感知",
        "D3_domain_brief": "领域记忆",
        "D4_scars": "伤疤记忆",
        "D5_prior_work": "链路上文",
        "D6_knowledge": "知识检索",
        "D6_context_pack": "GraphRAG证据包",
        "D7_king_anchors": "大王锚定",
        "D7.5_user_profile": "用户画像",
        "D8_evolution": "演化谱系",
        "D9_task_position": "任务图谱",
    }
    for key, label in dim_labels.items():
        if key in pkg and pkg[key]:
            data = pkg[key]
            if isinstance(data, dict) and data.get("status") == "cold_start":
                continue
            parts.append(f"[{label}]")
            if isinstance(data, dict):
                parts.append(json.dumps(data, ensure_ascii=False, indent=1))
            else:
                parts.append(str(data))

    return "\n\n".join(parts)
