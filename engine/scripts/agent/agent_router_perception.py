"""感知采集子模块：_collect_perception + _check_model_connectivity。

从 agent_router.py 拆出（KI-01 大文件治理）。
仅做纯文件读取，不调 LLM。

修改前置条件:
- 先确认 `config/governance_policy.json` 中相关感知开关/规则名
- 变更 `warnings` 字段时同步检查 `scripts/agent/agent_router_commands.py` 的 route_warnings 映射

修改约束:
- 仅添加非阻塞感知，不在此处引入阻断 gate 的逻辑
- 感知采集保持轻量，外部命令必须可失败回退
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))
from scripts.agent.import_path_guard import sanitize_project_imports

sanitize_project_imports(_PROJECT_ROOT)

from scripts.agent.agent_router_state import BASE_DIR, read_state

try:
    from siqqis_core.data_service import siqqis_core_data
except Exception:
    siqqis_core_data = None  # DB 未就绪时回退


def _load_system_state_for_perception() -> tuple[dict, Path]:
    """Read the newest system_state across local data and configured data root."""
    fallback = BASE_DIR / "data" / "agent_inbox" / "system_state.json"
    try:
        from scripts.agent.agent_inbox_utils import (
            read_system_state_newest,
            resolve_newest_system_state_path,
        )

        return read_system_state_newest(), resolve_newest_system_state_path()
    except Exception:
        try:
            return json.loads(fallback.read_text(encoding="utf-8")), fallback
        except (OSError, json.JSONDecodeError):
            return {}, fallback


def _freshest_data_path(*rel_parts: str) -> Path:
    """Pick the freshest data artifact from configured data root and local data."""
    local_data = BASE_DIR / "data"
    try:
        from utils.storage_roots import get_data_root
        from utils.siqqis_data_sources import choose_freshest_path

        return choose_freshest_path(Path(get_data_root()), local_data, *rel_parts)
    except Exception:
        return local_data.joinpath(*rel_parts)


def _efficiency_snapshot_ts_seconds(raw: object) -> float | None:
    if not raw or not isinstance(raw, str):
        return None
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError, OSError):
        return None


def _merge_efficiency_scorecard_disk(sql_eff: dict) -> dict:
    """SQL 效率快照可能滞后于本机 efficiency_tracker 写入的 JSON；按 timestamp 择优合并，收束 gate auto_brief 误导。"""
    out = dict(sql_eff or {})
    path = BASE_DIR / "data" / "governance" / "efficiency_scorecard.json"
    if not path.exists():
        return out
    try:
        disk = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, TypeError):
        return out
    if not isinstance(disk, dict):
        return out
    sql_ts = _efficiency_snapshot_ts_seconds(out.get("timestamp"))
    disk_ts = _efficiency_snapshot_ts_seconds(disk.get("timestamp"))
    keys = (
        "overall",
        "trend",
        "trend_diff",
        "cost_index",
        "speed_index",
        "quality_index",
        "bottleneck",
        "top_suggestion",
        "scoring_notes",
        "moe_fallback_breakdown",
    )
    if disk_ts is not None and (sql_ts is None or disk_ts >= sql_ts):
        for k in keys:
            if k in disk:
                out[k] = disk[k]
    else:
        for k in keys:
            if k in disk and (k not in out or out.get(k) in (None, "", [], {})):
                out[k] = disk[k]
    return out


_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


# ── 能力耦合：漏斗截断工具（A9） ─────────────────────
_ESSENTIAL_KEYS = frozenset({"governance_score", "gate", "ok", "action", "agent", "error"})


def _truncate_to_budget(data: dict, max_tokens: int) -> dict:
    """硬截断：序列化后超过 max_tokens 就逐步砍非核心字段。
    token 估算采用 len(json)/3 保守值。"""
    serialized = json.dumps(data, ensure_ascii=False)
    if len(serialized) // 3 <= max_tokens:
        return data
    for key in list(data.keys()):
        if key not in _ESSENTIAL_KEYS:
            del data[key]
            serialized = json.dumps(data, ensure_ascii=False)
            if len(serialized) // 3 <= max_tokens:
                break
    return data


def _get_current_git_branch() -> str | None:
    """读取当前 git 分支；失败时静默降级。"""
    try:
        result = subprocess.run(
            ["git", "branch", "--show-current"],
            capture_output=True,
            text=True,
            cwd=str(BASE_DIR),
            timeout=5,
            creationflags=_NO_WINDOW, encoding="utf-8", errors="replace",
        )
    except (OSError, subprocess.SubprocessError):
        return None

    branch = (result.stdout or "").strip()
    return branch or None


def _get_current_worktree_root() -> str | None:
    """读取当前 git worktree 根目录；失败时静默降级。"""
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            cwd=str(BASE_DIR),
            timeout=5,
            creationflags=_NO_WINDOW, encoding="utf-8", errors="replace",
        )
    except (OSError, subprocess.SubprocessError):
        return None

    root = (result.stdout or "").strip()
    return root or None


def _collect_gate_perception_fast() -> dict:
    """Gate 首包 fast path：仅采集门禁决策真正需要的最小感知。"""
    perception: dict = {}
    warnings: list[str] = []

    try:
        sys_state, sys_state_path = _load_system_state_for_perception()
        if sys_state.get("log_alerts"):
            for la in sys_state["log_alerts"][:2]:
                warnings.append(f"log_stale: {la.get('file','?')} ({la.get('hours_stale',0):.0f}h)")
        over_limit = sys_state.get("files_over_limit", [])
        block_files = [f for f in over_limit if f.get("level") == "block"]
        if block_files:
            warnings.append(f"oversized_block: {len(block_files)} files")
        perception["governance_score"] = sys_state.get("governance_score")
        perception["system_state_source"] = str(sys_state_path)
    except (OSError, json.JSONDecodeError, TypeError):
        pass

    try:
        policy_path = BASE_DIR / "config" / "governance_policy.json"
        branch_rule = {
            "expected_branch": "develop",
            "warn_on_mismatch": True,
        }
        if policy_path.exists():
            policy = json.loads(policy_path.read_text(encoding="utf-8"))
            branch_rule.update(policy.get("rules", {}).get("gate_branch_status_warning", {}))

        current_branch = _get_current_git_branch()
        if current_branch:
            perception["git_branch"] = current_branch
            expected_branch = branch_rule.get("expected_branch", "develop")
            if branch_rule.get("warn_on_mismatch", True) and current_branch != expected_branch:
                warnings.append(f"branch_mismatch: 当前分支 {current_branch}，期望 {expected_branch}（非阻塞）")
    except (OSError, json.JSONDecodeError):
        pass

    pending_dir = BASE_DIR / "data" / "agent_inbox" / "pending"
    inbox_dir = BASE_DIR / "data" / "agent_inbox"
    pending_effective = 0
    trigger_pending_total = 0
    try:
        from scripts.agent.agent_inbox_utils import count_trigger_pending, read_pending

        pending_effective = len(read_pending())
        trigger_pending_total = count_trigger_pending()
    except Exception:
        try:
            if pending_dir.exists():
                pending_effective = len(list(pending_dir.glob("*.json")))
            trigger_pending_total = len(
                [
                    f
                    for f in inbox_dir.glob("*_trigger.json")
                    if json.loads(f.read_text(encoding="utf-8")).get("status") == "pending"
                ]
            )
        except Exception:
            trigger_pending_total = 0
    inbox_total = pending_effective + trigger_pending_total
    if inbox_total > 0:
        perception["inbox_pending"] = inbox_total
    perception["king_inbox_unread"] = _king_inbox_unread()
    _triage_counts = _inbox_triage_counts()
    if _triage_counts is not None:
        perception["inbox_triage"] = _triage_counts

    try:
        stab = _load_execution_stability_perception()
        if stab:
            perception["execution_stability"] = stab
            perception["execution_stability_status"] = stab.get("status", "unknown")
            if stab.get("status") in ("warn", "fail"):
                latest = stab.get("latest") or {}
                latest_locks = latest.get("locks") or {}
                active_locks = [name for name in ("confirm", "drift", "sovereignty") if latest_locks.get(name)]
                lock_text = ",".join(active_locks) if active_locks else "none"
                warnings.append(
                    "execution_stability: "
                    f"{stab.get('status')} "
                    f"permission={latest.get('exec_permission', 'unknown')} "
                    f"locks={lock_text}"
                )
    except Exception:
        pass

    _cursor_model = os.environ.get("CURSOR_MODEL_IDENTITY", "").strip()
    if _cursor_model:
        perception["cursor_model_identity"] = _cursor_model

    if warnings:
        perception["warnings"] = warnings[:5]

    try:
        from utils.settings_limb_badges import build_settings_badges_dict

        perception["settings_badges"] = build_settings_badges_dict(BASE_DIR)
    except Exception:
        pass

    try:
        from scripts.agent.governance_packet import (
            build_individual_layer_compressed_for_gate,
            build_organization_layer_compressed_for_gate,
        )

        perception["individual_layer_compressed"] = build_individual_layer_compressed_for_gate(perception)
        perception["organization_layer_compressed"] = build_organization_layer_compressed_for_gate(perception)
    except Exception:
        pass

    # ── L0: KG骨架注入 (kg_skeleton.json → gate context) ──
    try:
        skel_path = BASE_DIR / "data" / "kg_skeleton.json"
        if skel_path.exists():
            with open(skel_path, "r", encoding="utf-8") as f:
                skel = json.load(f)
            # 仅返回模块级摘要：模块名 + 711状态 + 节点数
            module_index = skel.get("module_index", [])
            nodes = skel.get("nodes", [])
            modules_summary = {}
            if isinstance(module_index, list):
                for entry in module_index[:10]:
                    if isinstance(entry, dict):
                        mod_id = entry.get("id", "").replace("mod_", "", 1)
                        modules_summary[mod_id] = {
                            "count": entry.get("node_count", 0),
                            "label": entry.get("label", ""),
                            "symbol_nodes": entry.get("symbol_nodes", 0),
                        }
            else:
                for mod, info in list(module_index.items())[:10]:
                    modules_summary[mod] = {
                        "count": info.get("count", 0) if isinstance(info, dict) else 0,
                        "owner": info.get("owner", "") if isinstance(info, dict) else "",
                    }
            perception["kg_skeleton"] = {
                "schema": skel.get("schema", "unknown"),
                "module_count": len(module_index),
                "node_count": len(nodes),
                "modules": modules_summary,
            }
            perception["kg_skeleton_loaded"] = True  # §3 P0 L0 显式标记

            # ── L5: KG 查询提示（预计算，agent 可直接使用）──
            perception["kg_query_hints"] = {
                "protocol": "KG优先 → 禁 Grep/Glob 前先走 KG",
                "tier": "auto",
                "escalation": "skeleton(0.01s/72节点) → lite(0.2s/669节点) → full(30s/44K节点)；kg_query=lite-first 不自动升阶，knowledge_graph_query=auto→lite→full",
                "commands": {
                    "preflight": 'kg_preflight.py "<任务描述>" --strategy',
                    "node": "kg_query.py --node <文件名/关键词>",
                    "impact": "kg_query.py --impact <文件名>",
                    "blast": "kg_query.py --blast <文件名> [--blast-up] [--depth N]",
                    "hotspots": "kg_query.py --hotspots",
                    "coupling": "kg_query.py --coupling",
                },
                "fallback_chain": [
                    "① KG (skeleton → lite → full)",
                    "② Grep (仅 KG 无结果时)",
                    "③ Glob → ④ Read",
                ],
            }
    except Exception:
        pass

    # ── L1: 问谱命中率注入 (wenpu_stats.json → perception) ──
    try:
        from scripts.search.kg_wenpu.feedback import get_stats as _wenpu_get_stats
        _ws = _wenpu_get_stats()
        _mr = _ws.get('miss_rate', 0.0)
        _total = _ws.get('total_queries', 0)
        if _total > 0:
            # 提取各方法命中率，仅保留调用量>=3的方法
            _method_hits = {}
            for _mname, _mdata in _ws.get('methods', {}).items():
                _calls = _mdata.get('calls', 0)
                if _calls >= 3:
                    _hits = _mdata.get('hits', 0)
                    _method_hits[_mname] = {
                        'calls': _calls,
                        'hit_rate': round(_hits / max(_calls, 1), 2),
                    }
            perception['wenpu_stats'] = {
                'total_queries': _total,
                'hit_rate': round(1.0 - _mr, 2),
                'miss_rate': round(_mr, 2),
                'methods': _method_hits,
                'updated': _ws.get('updated', ''),
            }
            if _mr > 0.5:
                warnings.append(f'wenpu_miss_rate: {round(_mr*100)}% 未命中率偏高，建议补全图谱')
    except Exception:
        pass

    return perception


def _collect_perception() -> dict:
    """L0/L1/L2感知采集（超轻量）：system_state + inbox + 异常模式 + 风险信号 + token预算。
    不调LLM，纯文件读取。断链#1/#3/#5 的连通实现。"""
    perception = {}
    warnings = []

    # L1: system_state 关键警告
    try:
        sys_state, sys_state_path = _load_system_state_for_perception()
        if sys_state.get("pending_actions"):
            for pa in sys_state["pending_actions"]:
                warnings.append(f"{pa.get('type','?')}: {pa.get('agent','?')} ({pa.get('suggested','')})")
        if sys_state.get("log_alerts"):
            for la in sys_state["log_alerts"]:
                warnings.append(f"log_stale: {la.get('file','?')} ({la.get('hours_stale',0):.0f}h)")
        over_limit = sys_state.get("files_over_limit", [])
        block_files = [f for f in over_limit if f.get("level") == "block"]
        if block_files:
            warnings.append(f"oversized_block: {len(block_files)} files")
        perception["governance_score"] = sys_state.get("governance_score")
        perception["system_state_source"] = str(sys_state_path)
    except (OSError, json.JSONDecodeError, TypeError):
        pass

    # L1: 当前分支状态（非阻塞，仅告警）
    try:
        policy_path = BASE_DIR / "config" / "governance_policy.json"
        branch_rule = {
            "expected_branch": "develop",
            "warn_on_mismatch": True,
        }
        if policy_path.exists():
            policy = json.loads(policy_path.read_text(encoding="utf-8"))
            branch_rule.update(policy.get("rules", {}).get("gate_branch_status_warning", {}))

        current_branch = _get_current_git_branch()
        current_worktree = _get_current_worktree_root()
        if current_branch:
            perception["git_branch"] = current_branch
            expected_branch = branch_rule.get("expected_branch", "develop")
            if branch_rule.get("warn_on_mismatch", True) and current_branch != expected_branch:
                warnings.append(f"branch_mismatch: 当前分支 {current_branch}，期望 {expected_branch}（非阻塞）")
        if current_worktree:
            perception["git_worktree_root"] = current_worktree
    except (OSError, json.JSONDecodeError):
        pass

    # L1: inbox pending消息（daemon→opus意识桥）
    # pending 有效条数优先用 read_pending()（含过期清理），与 inbox_pending_report / 专工 ack 口径一致
    pending_dir = BASE_DIR / "data" / "agent_inbox" / "pending"
    inbox_dir = BASE_DIR / "data" / "agent_inbox"
    inbox_preview: list[dict] = []
    pending_effective = 0
    trigger_pending_total = 0  # 旧式 *_trigger.json pending 条数
    top: dict = {}
    try:
        from scripts.agent.agent_inbox_utils import count_trigger_pending, read_pending

        rp = read_pending()
        pending_effective = len(rp)
        for msg in rp[:5]:
            item = {
                "title": msg.get("title", msg.get("type", "?")),
                "body": (msg.get("body") or "")[:150],
                "priority": msg.get("priority", "normal"),
                "action": msg.get("action_required", ""),
            }
            inbox_preview.append(item)
        if rp:
            m0 = rp[0]
            top = {
                "title": m0.get("title", m0.get("type", "?")),
                "body": (m0.get("body") or "")[:150],
                "priority": m0.get("priority", "normal"),
                "action": m0.get("action_required", ""),
            }
    except Exception:
        try:
            if pending_dir.exists():
                pending_paths = sorted(pending_dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
                pending_effective = len(pending_paths)
                for f in pending_paths[:5]:
                    try:
                        msg = json.loads(f.read_text(encoding="utf-8"))
                        item = {
                            "title": msg.get("title", msg.get("type", "?")),
                            "body": msg.get("body", "")[:150],
                            "priority": msg.get("priority", "normal"),
                            "action": msg.get("action_required", ""),
                        }
                        inbox_preview.append(item)
                        if not top:
                            top = item
                    except (OSError, json.JSONDecodeError):
                        continue
        except OSError:
            pass

    # 兼容旧格式 *_trigger.json（计数 SSOT：agent_inbox_utils.count_trigger_pending）
    try:
        trigger_pending_total = count_trigger_pending()
        if not top and trigger_pending_total:
            for f in inbox_dir.glob("*_trigger.json"):
                try:
                    msg = json.loads(f.read_text(encoding="utf-8"))
                    if msg.get("status") != "pending":
                        continue
                    top = {
                        "title": msg.get("body", msg.get("type", "?")),
                        "priority": "normal",
                        "action": "",
                        "body": "",
                    }
                    break
                except (OSError, json.JSONDecodeError):
                    continue
    except Exception:
        trigger_pending_total = 0

    inbox_total = pending_effective + trigger_pending_total
    if inbox_total > 0:
        perception["inbox_pending"] = inbox_total
        perception["inbox_top"] = (top.get("title", "") or "")[:60] if top else ""
        if top.get("body"):
            perception["inbox_top_detail"] = top["body"][:150]
    perception["king_inbox_unread"] = _king_inbox_unread()
    _triage_counts = _inbox_triage_counts()
    if _triage_counts is not None:
        perception["inbox_triage"] = _triage_counts

    # ── 断链#3连通：异常模式感知 → 已知陷阱预警 ──
    exception_patterns_path = BASE_DIR / "config" / "exception_patterns.json"
    try:
        if exception_patterns_path.exists():
            ep_data = json.loads(exception_patterns_path.read_text(encoding="utf-8"))
            patterns = ep_data.get("patterns", [])
            high_sev = [p for p in patterns if p.get("severity") in ("high", "critical")]
            perception["known_pitfalls"] = len(patterns)
            if high_sev:
                perception["high_severity_pitfalls"] = [p["id"] for p in high_sev[:3]]
    except (OSError, json.JSONDecodeError):
        pass

    # D7: 大王锚定（最近 5 条）
    try:
        _anchor_file = BASE_DIR / "data" / "king_anchors.jsonl"
        if _anchor_file.exists():
            _lines = _anchor_file.read_text(encoding="utf-8").strip().split("\n")
            _recent = _lines[-5:] if len(_lines) > 5 else _lines
            perception["king_anchors"] = [json.loads(l) for l in _recent if l.strip()]
            perception["king_anchors_count"] = len(_lines)
    except Exception:
        pass

    # 宿主控制平面摘要：给 gate/status/web 提供统一宿主视角
    try:
        state = read_state()
        control_plane = state.get("control_plane") or {}
        if control_plane:
            perception["current_host"] = control_plane.get("current_host") or "cursor"
            if control_plane.get("previous_host"):
                perception["previous_host"] = control_plane.get("previous_host")
            perception["control_mode"] = control_plane.get("control_mode", "exclusive")
            perception["fallback_level"] = control_plane.get("fallback_level", "none")
            if control_plane.get("last_transition"):
                perception["last_host_transition"] = control_plane.get("last_transition")
    except Exception:
        pass

    # 54.5: 异常模式频率→感知层
    try:
        if siqqis_core_data:
            _fb_stats = siqqis_core_data.get_feedback_stats(days=7)
            if _fb_stats and _fb_stats.get("total", 0) > 0:
                perception["exception_frequency"] = {
                    "total_7d": _fb_stats["total"],
                    "by_type": dict(list((_fb_stats.get("by_type") or {}).items())[:5]),
                    "by_severity": _fb_stats.get("by_severity", {}),
                }
        else:
            _fb_file = BASE_DIR / "data" / "governance" / "feedback_events.jsonl"
            if _fb_file.exists():
                _cutoff_iso = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
                _fb_lines = _fb_file.read_text(encoding="utf-8").strip().split("\n")
                _recent_count = 0
                for _line in reversed(_fb_lines):
                    if not _line.strip():
                        continue
                    try:
                        _evt = json.loads(_line)
                        _ts = _evt.get("timestamp", _evt.get("created_at", ""))
                        if _ts and _ts < _cutoff_iso:
                            break
                        _recent_count += 1
                    except Exception:
                        continue
                if _recent_count > 0:
                    perception["exception_frequency"] = {"total_7d": _recent_count}
    except Exception:
        pass

    # ── 断链#5连通：风险信号 → 门禁预警 ──
    risk_rules_path = BASE_DIR / "config" / "risk_rules.json"
    try:
        if risk_rules_path.exists():
            risk_data = json.loads(risk_rules_path.read_text(encoding="utf-8"))
            l3_patterns = risk_data.get("file_pattern_overrides", {}).get("L3", [])
            if l3_patterns:
                perception["l3_protected_patterns"] = len(l3_patterns)
    except (OSError, json.JSONDecodeError):
        pass

    # ── 断链#7连通：token_budget 预算快照（超轻量，只读缓存文件大小+预算报告） ──
    try:
        _data_dir = BASE_DIR / "data"
        _large_files = []
        for _check in [
            _data_dir / "knowledge_graph.json",
            _data_dir / "doc_index.json",
            _data_dir / "code_index.json",
            _data_dir / "moe_execution_log.jsonl",
        ]:
            if _check.exists():
                _sz = _check.stat().st_size
                if _sz > 500_000:
                    _large_files.append(f"{_check.name}:{_sz // 1024}KB")
        if _large_files:
            perception["large_data_files"] = _large_files[:3]
        _budget_cache = _data_dir / "governance" / "context_budget.json"
        if _budget_cache.exists():
            _budget = json.loads(_budget_cache.read_text(encoding="utf-8"))
            perception["token_budget"] = {
                "total_files": _budget.get("total_files", 0),
                "total_tokens": _budget.get("total_tokens", 0),
                "top_consumer": _budget.get("top_consumer", ""),
            }
    except Exception:
        pass

    # ── EFF-03: 效率记分卡注入 ──
    try:
        _sc = (siqqis_core_data.get_latest_efficiency() if siqqis_core_data else None) or {}
        _sc = _merge_efficiency_scorecard_disk(_sc)
        if _sc:
            perception["efficiency"] = {
                "overall": _sc.get("overall"),
                "trend": _sc.get("trend"),
                "bottleneck": (_sc.get("bottleneck") or "")[:60],
                "cost_index": _sc.get("cost_index"),
                "speed_index": _sc.get("speed_index"),
                "quality_index": _sc.get("quality_index"),
            }
    except Exception:
        pass

    # ── EFF-06: 成长解锁（711 成熟度 → 能力门槛） ──
    try:
        _mat = (siqqis_core_data.get_latest_711() if siqqis_core_data else None) or {}
        if _mat:
            _avg = _mat.get("average_percentage") or _mat.get("summary", {}).get("average_percentage", 0)
            if _avg >= 95:
                _unlock = "L5_self_program"
            elif _avg >= 85:
                _unlock = "L4_self_heal_rollback"
            elif _avg >= 75:
                _unlock = "L3_evolution_suggest"
            elif _avg >= 60:
                _unlock = "L2_self_diagnose"
            else:
                _unlock = "L1_basic_only"
            perception["maturity_unlock"] = {"level": _unlock, "avg_711": round(_avg, 1)}
    except Exception:
        pass

    # ── iter-010: growth_hunger 信号注入 ──
    try:
        _hunger_path = BASE_DIR / "data" / "agent_inbox" / "growth_hunger.json"
        if _hunger_path.exists():
            _hunger = json.loads(_hunger_path.read_text(encoding="utf-8"))
            if _hunger.get("hunger"):
                perception["growth_hunger"] = {
                    "hunger": True,
                    "g_value": _hunger.get("g_value"),
                    "days_since_last_iter": _hunger.get("days_since_last_iter"),
                    "reason": (_hunger.get("hunger_reason") or "")[:120],
                }
    except Exception:
        pass

    # ── W1.3 circadian phase 信号（iter-012 啄木鸟注入）──
    try:
        from scripts.agent.circadian_phase import get_circadian_phase

        _c = get_circadian_phase()
        perception["circadian_phase"] = {
            "phase": _c["phase"],
            "phase_label": _c["phase_label"],
            "hour_shanghai": _c["hour_local_shanghai"],
            "progression": _c["progression"],
        }
    except Exception:
        pass

    # ── W1.2: pipeline_monitor 告警 → 门禁感知 ──
    try:
        _log_alerts_path = BASE_DIR / "data" / "governance" / "log_alerts.jsonl"
        if _log_alerts_path.exists():
            lines = _log_alerts_path.read_text(encoding="utf-8", errors="replace").strip().splitlines()
            recent = lines[-100:]
            pipeline_alerts = []
            count = 0
            for line in reversed(recent):
                try:
                    r = json.loads(line)
                    if r.get("source") != "pipeline_monitor":
                        continue
                    count += 1
                    if len(pipeline_alerts) < 5:
                        pipeline_alerts.append(
                            {
                                "chain": r.get("chain", "?"),
                                "severity": r.get("severity", "warning"),
                                "message": (r.get("message", "") or "")[:80],
                            }
                        )
                except (json.JSONDecodeError, TypeError):
                    continue
            if count > 0:
                perception["pipeline_alerts"] = {
                    "count": count,
                    "latest": pipeline_alerts[0] if pipeline_alerts else None,
                }
    except Exception:
        pass

    # ── W1: cognitive_map → 态势感知（硬帽 100 tokens） ──
    import time as _time

    _BRIEF_CACHE = BASE_DIR / "data" / "context_cache" / "cognitive_brief.json"
    _BRIEF_TTL = 300
    try:
        cached_brief = None
        if _BRIEF_CACHE.exists():
            cache_age = _time.time() - _BRIEF_CACHE.stat().st_mtime
            if cache_age < _BRIEF_TTL:
                cached_brief = json.loads(_BRIEF_CACHE.read_text(encoding="utf-8"))
        if not cached_brief:
            from scripts.agent.cognitive_map import build_global_brief

            cached_brief = build_global_brief()
            _BRIEF_CACHE.parent.mkdir(parents=True, exist_ok=True)
            _BRIEF_CACHE.write_text(json.dumps(cached_brief, ensure_ascii=False), encoding="utf-8")
        situation = {
            "gov_score": cached_brief.get("governance", {}).get("score"),
            "711_avg": cached_brief.get("711_maturity", {}).get("avg_pct"),
            "weak_modules": cached_brief.get("711_maturity", {}).get("weak_modules", [])[:3],
            "alerts": cached_brief.get("health", {}).get("active_alerts", 0),
        }
        perception["situation"] = _truncate_to_budget(situation, 100)
    except Exception:
        pass

    # ── state_health: 基于 state_topology_index 检查 filesystem 节点 freshness ──
    try:
        _state_topology_path = Path(__file__).resolve().parent.parent.parent / "data" / "state_topology_index.json"
        if _state_topology_path.exists():
            _st_data = json.loads(_state_topology_path.read_text(encoding="utf-8"))
            _nodes = _st_data.get("nodes", [])
            _fs_nodes = [n for n in _nodes if n.get("storage") == "filesystem"]
            _total = len(_fs_nodes)
            _stale_files = []
            _missing_files = []
            _now = time.time()
            _heartbeat_max_age = 90
            _other_max_age = 300
            for _n in _fs_nodes:
                _nid = _n.get("id", "")
                _key = _n.get("key", "")
                if not _key:
                    continue
                _fp = BASE_DIR / _key
                if not _fp.exists():
                    _missing_files.append(_nid)
                    continue
                _age = None
                if "heartbeat" in _key.lower():
                    try:
                        _j = json.loads(_fp.read_text(encoding="utf-8"))
                        _ts = _j.get("timestamp") or _j.get("written_at") or _j.get("updated_at")
                        if _ts is not None:
                            if isinstance(_ts, (int, float)):
                                _age = _now - _ts
                            else:
                                _dt = datetime.fromisoformat(str(_ts).replace("Z", "+00:00"))
                                _age = _now - _dt.timestamp()
                    except Exception:
                        pass
                if _age is None:
                    _age = _now - _fp.stat().st_mtime
                _max_age = _heartbeat_max_age if "heartbeat" in _key.lower() else _other_max_age
                if _age > _max_age:
                    _stale_files.append({"id": _nid, "key": _key, "age_seconds": round(_age)})
            perception["state_health"] = {
                "stale_files": _stale_files,
                "missing_files": _missing_files,
                "total_state_nodes": _total,
            }
    except Exception:
        pass

    # ── 执行稳定性摘要：统一消费 governance_health_check 输出 ──
    try:
        stab = _load_execution_stability_perception()
        if stab:
            perception["execution_stability"] = stab
            perception["execution_stability_status"] = stab.get("status", "unknown")
            perception["execution_stability_blocked_count"] = stab.get("blocked_count", 0)
            perception["execution_stability_drift_count"] = stab.get("drift_count", 0)
            if stab.get("status") in ("warn", "fail"):
                latest = stab.get("latest") or {}
                latest_locks = latest.get("locks") or {}
                active_locks = [name for name in ("confirm", "drift", "sovereignty") if latest_locks.get(name)]
                lock_text = ",".join(active_locks) if active_locks else "none"
                warnings.append(
                    "execution_stability: "
                    f"{stab.get('status')} "
                    f"permission={latest.get('exec_permission', 'unknown')} "
                    f"locks={lock_text}"
                )
    except Exception:
        pass

    if warnings:
        perception["warnings"] = warnings[:5]

    # --- feedback risk 注入 ---
    try:
        import json as _json

        _gov_policy_path = Path(__file__).resolve().parent.parent.parent / "config" / "governance_policy.json"
        _fb_enabled = True
        try:
            with open(_gov_policy_path, "r", encoding="utf-8") as _f:
                _fb_enabled = _json.load(_f).get("feedback_risk_in_perception", True)
        except Exception:
            pass

        if _fb_enabled:
            _fb_path = Path(__file__).resolve().parent.parent.parent / "data" / "siqqis_core" / "feedback_aggregation.json"
            if _fb_path.exists():
                with open(_fb_path, "r", encoding="utf-8") as _f:
                    _fb = _json.load(_f)
                perception["feedback_risk"] = {
                    "high_priority_count": _fb.get("high_priority_count", 0),
                    "top_issues": [
                        {
                            "type": i.get("suggestion_type", ""),
                            "file_path": i.get("file_path", ""),
                            "summary": str(i.get("reason", i.get("file_path", "")))[:50],
                        }
                        for i in _fb.get("high_priority", [])[:3]
                    ],
                }
    except Exception:
        pass

    # 模型身份：优先 SIQQIS_MODEL_IDENTITY（通用），fallback 到 CURSOR_MODEL_IDENTITY（Cursor 专用）
    _model_identity = os.environ.get("SIQQIS_MODEL_IDENTITY") or os.environ.get("CURSOR_MODEL_IDENTITY", "").strip()
    if _model_identity:
        perception["model_identity"] = _model_identity

    try:
        from utils.settings_limb_badges import build_settings_badges_dict

        perception["settings_badges"] = build_settings_badges_dict(BASE_DIR)
    except Exception:
        pass

    try:
        from scripts.agent.governance_packet import (
            build_individual_layer_compressed_for_gate,
            build_organization_layer_compressed_for_gate,
        )

        perception["individual_layer_compressed"] = build_individual_layer_compressed_for_gate(perception)
        perception["organization_layer_compressed"] = build_organization_layer_compressed_for_gate(perception)
    except Exception:
        pass

    # ST-NNN 状态指南针：系统状态自描述输出 (2026-06-09)
    try:
        from scripts.hooks.compass_6d import emit_state

        _gov = perception.get("governance_score")
        if _gov is not None and _gov < 70:
            emit_state(
                governance_score=float(_gov),
                maturity=0.0,
                phase="development",
                extras={"inbox": perception.get("pending_effective", 0)},
            )
    except Exception:
        pass  # 指南针不能成为感知的 SPOF

    # ADR-0200 Phase 8b: Router 生命周期 ST 指南针（6D D5 态维度自描述）
    try:
        from services.execution_engine.state_compass import build_state_compass
        _posture = perception.get("actor_identity", {}).get("posture", "")
        _router_state = "agent_active" if _posture == "agent_active" else "idle"
        _sc = build_state_compass(_router_state, {"source": "router_perception"})
        emit_state(
            phase=_router_state,
            extras={"state_compass": _sc.to_dict()},
            navigation=f"Router 状态={_router_state}",
        )
    except Exception:
        pass  # 指南针不能成为感知的 SPOF

    # ── L1: 问谱命中率注入 (wenpu_stats.json → perception) ──
    try:
        from scripts.search.kg_wenpu.feedback import get_stats as _wenpu_get_stats
        _ws = _wenpu_get_stats()
        _mr = _ws.get('miss_rate', 0.0)
        _total = _ws.get('total_queries', 0)
        if _total > 0:
            _method_hits = {}
            for _mname, _mdata in _ws.get('methods', {}).items():
                _calls = _mdata.get('calls', 0)
                if _calls >= 3:
                    _hits = _mdata.get('hits', 0)
                    _method_hits[_mname] = {
                        'calls': _calls,
                        'hit_rate': round(_hits / max(_calls, 1), 2),
                    }
            perception['wenpu_stats'] = {
                'total_queries': _total,
                'hit_rate': round(1.0 - _mr, 2),
                'miss_rate': round(_mr, 2),
                'methods': _method_hits,
                'updated': _ws.get('updated', ''),
            }
            if _mr > 0.5:
                warnings.append(f'wenpu_miss_rate: {round(_mr*100)}% 未命中率偏高，建议补全图谱')
    except Exception:
        pass

    return perception


def _inbox_triage_counts():
    """大王 outbox 三项计数；根不可用/锁忙返回 None，不伪装成 0。"""
    try:
        from siqqis_core.services.siqqis.outbox_body import outbox_view

        data = outbox_view("inbox")
        if not data.get("ok"):
            return None
        counts = data.get("counts")
        return counts if isinstance(counts, dict) else None
    except Exception:
        return None


def _king_inbox_unread():
    """大王收件箱未读条数（专工信箱之外的另一个面）；读不到返回 None，不猜 0。"""
    try:
        from scripts.agent.agent_inbox_utils import count_king_inbox_unread

        return count_king_inbox_unread()
    except Exception:
        return None


def _load_execution_stability_perception() -> dict:
    latest_check_path = _freshest_data_path("governance", "latest_check.json")
    if not latest_check_path.exists():
        return {}
    try:
        report = json.loads(latest_check_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}

    checks = report.get("checks") or []
    check = next((c for c in checks if c.get("check") == "chain_execution_stability"), None)
    if not isinstance(check, dict):
        return {}
    latest = check.get("latest") or {}
    top_risk_labels = list(latest.get("top_risk_labels") or [])[:3]
    top_action_labels = list(latest.get("top_action_labels") or [])[:3]
    capability_pressure_label = str(latest.get("capability_pressure_label", "") or "")
    if not top_risk_labels or not top_action_labels or not capability_pressure_label:
        try:
            from scripts.agent.governance_packet import (
                _humanize_capability_pressure,
                _humanize_stability_action,
                _humanize_stability_risk,
            )
        except Exception:
            _humanize_stability_risk = lambda value: str(value or "").strip()
            _humanize_stability_action = lambda value: str(value or "").strip()
            _humanize_capability_pressure = lambda value: str(value or "").strip()
        if not top_risk_labels:
            top_risk_labels = [
                label
                for label in (_humanize_stability_risk(item) for item in list(latest.get("top_risks") or [])[:3])
                if label
            ][:3]
        if not top_action_labels:
            top_action_labels = [
                label
                for label in (_humanize_stability_action(item) for item in list(latest.get("top_actions") or [])[:3])
                if label
            ][:3]
        if not capability_pressure_label:
            capability_pressure_label = _humanize_capability_pressure(latest.get("capability_pressure", ""))
    return {
        "status": check.get("status", "unknown"),
        "source": check.get("source", "unknown"),
        "sample_size": int(check.get("sample_size", 0) or 0),
        "missing_core": int(check.get("missing_core", 0) or 0),
        "blocked_count": int(check.get("blocked_count", 0) or 0),
        "drift_count": int(check.get("drift_count", 0) or 0),
        "message": check.get("message", ""),
        "latest": {
            "exec_permission": latest.get("exec_permission", ""),
            "locks": dict(latest.get("locks") or {}),
            "selected_mirror": latest.get("selected_mirror", ""),
            "selected_mirror_source": latest.get("selected_mirror_source", ""),
            "human_brief": latest.get("human_brief", ""),
            "top_risks": list(latest.get("top_risks") or [])[:3],
            "top_risk_labels": top_risk_labels,
            "top_actions": list(latest.get("top_actions") or [])[:3],
            "top_action_labels": top_action_labels,
            "capability_pressure": latest.get("capability_pressure", ""),
            "capability_pressure_label": capability_pressure_label,
            "embodied_posture": dict(latest.get("embodied_posture") or {}),
        },
    }


_MODEL_HEALTH_CACHE: dict | None = None


def _check_model_connectivity(timeout: int = 5) -> dict:
    """检查小模型(豆包/副脑/32b)联通性，结果缓存到进程生命周期。断路器模式：缓存结果，不重复检查。"""
    global _MODEL_HEALTH_CACHE
    if _MODEL_HEALTH_CACHE is not None:
        return _MODEL_HEALTH_CACHE
    # 在感知侧主动引导环境，减少因未加载 .env 导致的误判。
    try:
        from utils.env_bootstrap import bootstrap

        bootstrap()
    except Exception:
        pass
    import concurrent.futures

    health = {}

    def _ping_gateway():
        try:
            from api_gateway.config import get_config_manager

            cm = get_config_manager()
            configs = cm.list_configs()
            return len(configs) > 0
        except Exception:
            return False

    def _ping_local_reader():
        try:
            import asyncio
            from services.local_llm_client import call_sub_brain_once, PRIMARY_MODEL, SECONDARY_MODEL

            models = [m for m in [PRIMARY_MODEL, SECONDARY_MODEL] if m]
            last_err = ""
            for model_name in models[:2]:
                result = asyncio.run(
                    asyncio.wait_for(
                        call_sub_brain_once(
                            "ping",
                            model=model_name,
                            max_tokens=8,
                            temperature=0.0,
                            timeout=min(timeout, 10),
                        ),
                        timeout=timeout,
                    )
                )
                if result.ok:
                    return "ok", f"model={model_name}"
                last_err = (result.error or "").strip()
            err = last_err
            if "timed out" in err.lower() or "timeout" in err.lower():
                return "timeout", err[:120]
            return "down", err[:120] if err else "local_reader_request_failed"
        except TimeoutError:
            return "timeout", "local_reader_ping_timeout"
        except Exception as exc:
            return "error", str(exc)[:120]

    if os.environ.get("SIQQIS_MODEL_HEALTH_PING_LOCAL_READER") != "1":
        try:
            health["gateway"] = "ok" if _ping_gateway() else "down"
        except Exception:
            health["gateway"] = "timeout"
        health["local_reader"] = "skipped"
        health["local_reader_detail"] = "set SIQQIS_MODEL_HEALTH_PING_LOCAL_READER=1 for explicit provider ping"
        if health.get("gateway") != "ok":
            health["warning"] = "降级模式：gateway 不可用，summarizer/MoE 将走 fallback"
        _MODEL_HEALTH_CACHE = health
        return health
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
        f_gw = executor.submit(_ping_gateway)
        f_lr = executor.submit(_ping_local_reader)
        try:
            health["gateway"] = "ok" if f_gw.result(timeout=timeout) else "down"
        except (concurrent.futures.TimeoutError, Exception):
            health["gateway"] = "timeout"
        try:
            lr_status, lr_detail = f_lr.result(timeout=timeout)
            health["local_reader"] = lr_status
            if lr_detail:
                health["local_reader_detail"] = lr_detail
        except (concurrent.futures.TimeoutError, Exception):
            health["local_reader"] = "timeout"
    degraded = [k for k in ("gateway", "local_reader") if health.get(k) != "ok"]
    if degraded:
        health["warning"] = f"降级模式：{','.join(degraded)} 不可用，summarizer/MoE 将走 fallback"
    _MODEL_HEALTH_CACHE = health
    return health


def _growth_guidance(pulse: dict) -> tuple[str, str]:
    """Describe the measured period without deriving a lifetime trend from a low score."""
    value = pulse.get("g")
    quality = (pulse.get("measurement_quality") or {}).get("g") or {}
    if value is None or quality.get("status") in {"missing", "unavailable"}:
        return "", ""
    if not isinstance(value, (int, float)) or value >= 0.3:
        return "", ""
    summary = str(pulse.get("growth_summary") or "").strip()
    if summary:
        return summary[:60], "围绕本轮沉淀与复用回填验证证据"
    return "成长证据偏少（时间窗待核验）", "先核验成长证据时间窗与回写链"


def build_auto_brief(perception: dict) -> str:
    """纯 Python 规则生成 ≤40 字中文门禁摘要（零 LLM）。

    Opus 读此一行即可判断系统状态，无需解析完整 perception JSON。
    """
    parts = []
    gov = perception.get("governance_score")
    if gov is not None:
        parts.append(f"治理{gov}分")

    execution_stability = perception.get("execution_stability") or {}
    latest = execution_stability.get("latest") or {}
    body_feeling = ""
    _emb = latest.get("embodied_posture") if isinstance(latest, dict) else {}
    _pp = {}  # 防御：pre-existing 路径下 _emb 可能为 None（latest.get 返回 None）
    if isinstance(_emb, dict):
        _pp = _emb.get("proprioceptive_pulse") or {}
        if isinstance(_pp, dict):
            body_feeling = str(_pp.get("body_feeling", "") or "").strip()
    if body_feeling:
        parts.append(body_feeling)

    # 低分只描述证据窗；不能把今日暂无新增或缺测解释为长期停滞。
    if isinstance(_pp, dict):
        growth_brief, _ = _growth_guidance(_pp)
        if growth_brief:
            parts.append(growth_brief)

    # circadian phase（iter-012 啄木鸟注入）：将 circadian 标签附加到 auto_brief
    try:
        from scripts.agent.circadian_phase import get_circadian_phase

        _cp = get_circadian_phase()
        _cp_label = _cp.get("phase_label", "")
        if _cp_label and _cp_label != "未知":
            parts.append(_cp_label)
    except Exception:
        pass

    if latest.get("exec_permission") == "blocked":
        parts.append("执行阻断")
    elif execution_stability.get("status") in ("warn", "fail"):
        parts.append("稳定性告警")

    eff = perception.get("efficiency", {})
    bottleneck = eff.get("bottleneck", "")
    if bottleneck:
        short = bottleneck.split(",")[0].strip()[:20]
        parts.append(short)

    inbox = perception.get("inbox_pending", 0)
    if inbox and inbox > 0:
        parts.append(f"专工信箱{inbox}条")

    # 【两个面分开开口（ADR-0379）】旧写法只报 agent_inbox/pending 就说「收件箱 N 条」，
    # 大王真正看的那个收件箱积到 1665 条未读时，gate 上看着像没事。
    king_unread = perception.get("king_inbox_unread")
    if king_unread:
        parts.append(f"大王收件箱{king_unread}条未读")
    triage = perception.get("inbox_triage")
    if isinstance(triage, dict):
        visible = triage.get("visible_unread")
        archived = triage.get("archived_unread")
        if visible is not None and archived is not None:
            parts.append(f"待查看{visible}/已归档{archived}")

    warnings = perception.get("warnings", [])
    if warnings and not body_feeling:
        parts.append(f"{len(warnings)}项警告")

    branch = perception.get("git_branch", "")
    if branch and branch != "develop":
        parts.append(f"分支:{branch}")

    model_id = perception.get("cursor_model_identity", "")
    if model_id:
        tag = model_id.replace("claude-", "").replace("4.6-", "")
        parts.append(tag)

    # SG-NNN 策略指南针：基于系统状态生成策略建议 (2026-06-09)
    try:
        from scripts.hooks.compass_6d import emit_strategy

        _sg_parts = []
        if gov is not None and gov < 60:
            _sg_parts.append(("治理分偏低，优先修复健康检查项", "high"))
        if inbox and inbox > 5:
            _sg_parts.append(("收件箱积压，建议批量确认", "medium"))
        if isinstance(_pp, dict):
            _, growth_advice = _growth_guidance(_pp)
            if growth_advice:
                _sg_parts.append((growth_advice, "medium"))
        if execution_stability.get("status") in ("warn", "fail"):
            _sg_parts.append(("稳定性异常，排查最近链路", "high"))
        for _rec, _pri in _sg_parts:
            emit_strategy(recommendation=_rec, priority=_pri)
    except Exception:
        pass  # 指南针不能成为感知的 SPOF

    if not parts:
        return "系统正常，无特殊状态"
    return " | ".join(parts)
