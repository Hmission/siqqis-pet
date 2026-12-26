"""治理巡检收尾的本体感知闭环（EXP-PULSE-001）。

背景（见 data/agent_memory/pitfalls.json:EXP-PULSE-001）：
`logs/execution_stability_packets.jsonl` 原本只由 agent_router 的真实
return/route hook 写入。长时间没有路由事件（专注治理/开发）时，镜像
最新一条会停在几小时前，导致 /api/siqqis/execution-stability 暴露
的 proprioceptive_pulse.ts 停在凌晨，本体感知被误判为停滞。

本模块在每次治理巡检的 main() 收尾处被调用，追写一条当下的执行稳定性
包 + embodied_state feedback，同时把 latest_check.json 同步到 NAS 数据
根，让 API 读侧永远看到最新。

修改约束：
- 全部 soft-fail，任何一步失败都不影响 main patrol 的退出码
- 不直接引用 governance_health_check 模块（避免循环 import）
"""

from __future__ import annotations

import json
import logging
import shutil
import time
from pathlib import Path
from typing import Any, Dict

logger = logging.getLogger("king_daemon")

BASE_DIR = Path(__file__).resolve().parent.parent.parent


def fill_pulse_inputs(perception: Dict[str, Any], governance_score: Any = None) -> Dict[str, Any]:
    """给巡检收尾路径的 perception 补两个必需输入（就地改并返回同一个 dict）。

    巡检收尾不走 gate，`state.perception` 常缺 `governance_score` / `inbox_pending`：
    装配层只把它们记进 `defaults_used`，随后 `.get(..., 0)` 把「读不到」当 0 喂进算式
    ——余裕 l 于是被量成 0.5 这种"看起来有数"的值（违反引擎自述的"不可读必须标 partial，
    不能把读不到折成 0"）。这里按同源口径补真值；补不到就原样留着，让缺测继续是缺测。
    """
    if governance_score is not None and perception.get("governance_score") is None:
        try:
            perception["governance_score"] = float(governance_score)
        except (TypeError, ValueError):
            pass
    if perception.get("inbox_pending") is None:
        try:
            from scripts.agent.agent_inbox_utils import count_inbox_pending_total

            perception["inbox_pending"] = int(count_inbox_pending_total())
        except Exception as exc:
            logger.info("pulse refresh: inbox_pending 取不到（%s），维持缺测标记不猜数", type(exc).__name__)
    return perception


def refresh_execution_stability_pulse(governance_score: Any = None) -> Dict[str, Any]:
    """采一条当下的 execution_stability_packet + embodied_state feedback。

    - 读取 agent_router_state.read_state() 获取当下感知
    - build_execution_stability_packet 计算 embodied_posture & proprioceptive_pulse
    - 追加到 logs/execution_stability_packets.jsonl（本地 + NAS）
    - 通过 SiqqisCoreDataService.save_feedback 写一条 embodied_state 反馈（消除灰度缺口）

    `governance_score`：调用方（治理巡检 full/quick 的同一轮）刚算出的权威治理分。
    gate 的 state.perception 里可能根本没有这一项，v 于是长期 null，只能由读侧回补。
    这里把同源分数喂进 perception，让权威行自带 v；引擎仍按 derived 标注来源，不冒充实测。
    """
    result: Dict[str, Any] = {"ok": False, "pulse": None, "mirror_paths": [], "feedback_id": None}
    try:
        from scripts.agent.governance_packet import build_execution_stability_packet
        from scripts.agent.agent_router_state import read_state, get_session_id

        state = read_state() or {}
        session_id = get_session_id() or "patrol-refresh"
        trace_id = str(state.get("trace_id", "") or "") or f"pulse_patrol_{int(time.time())}"

        perception = fill_pulse_inputs(dict(state.get("perception") or {}), governance_score)

        packet = build_execution_stability_packet(
            trace_id=trace_id,
            session_id=session_id,
            activation_id="",
            phase="gate",
            state_snapshot=state,
            perception=perception,
            model_gate=dict(state.get("last_model_gate") or {}),
            selected_mirror=str(state.get("latest_selected_mirror", "") or ""),
            selected_mirror_source=str(state.get("latest_selected_mirror_source", "") or "gate"),
            fallback_reason=str(state.get("latest_stability_fallback_reason", "") or ""),
            subconscious_loaded=bool(state.get("subconscious_loaded")),
            session_context_loaded=True,
            kg_hits_loaded=False,
            validation_status="pending",
            has_return_hooks=False,
            chain_decision=dict(state.get("last_chain_decision") or {}),
            specialist_decision=dict(state.get("last_specialist_decision") or {}),
        )
        packet_dict = packet.to_dict()
        posture = dict(packet.embodied or {})
        pulse = (packet.to_summary_dict().get("embodied_posture") or {}).get("proprioceptive_pulse") or {}
        result["pulse"] = pulse

        record = {"trace_id": packet.trace_id, "agent_id": "governance_patrol", **packet_dict}
        record_json = json.dumps(record, ensure_ascii=False) + "\n"

        mirror_targets = [BASE_DIR / "logs" / "execution_stability_packets.jsonl"]
        try:
            from utils.storage_roots import get_data_root

            data_root = get_data_root()
            nas_root = data_root.parent if data_root.name == "data" else data_root
            nas_mirror = nas_root / "logs" / "execution_stability_packets.jsonl"
            if nas_mirror != mirror_targets[0]:
                mirror_targets.append(nas_mirror)
        except Exception:
            pass

        for mirror in mirror_targets:
            try:
                mirror.parent.mkdir(parents=True, exist_ok=True)
                with open(mirror, "a", encoding="utf-8") as f:
                    f.write(record_json)
                result["mirror_paths"].append(str(mirror))
            except Exception:
                continue

        if posture:
            try:
                from utils.env_bootstrap import bootstrap

                bootstrap()
                from siqqis_core.data_service import SiqqisCoreDataService

                severity = "warning" if (posture.get("old_wounds") or {}).get("open_count", 0) else "info"
                fid = SiqqisCoreDataService().save_feedback(
                    trace_id=trace_id,
                    agent_id="governance_patrol",
                    feedback_type="embodied_state",
                    severity=severity,
                    data={
                        "phase": "patrol",
                        "status": "ok",
                        "exec_permission": packet.summary.get("exec_permission", ""),
                        "embodied_posture": posture,
                        "pulse": pulse,
                    },
                )
                result["feedback_id"] = fid
            except Exception:
                pass

        result["ok"] = True
    except Exception:
        pass
    return result


def sync_latest_check_to_nas() -> bool:
    """Mirror latest_check.json without letting a stale local file clobber DATA_ROOT.

    The health checker now writes through the configured data root. Older local
    snapshots may still exist, so sync direction is chosen by mtime.
    """
    try:
        from utils.storage_roots import get_data_root

        local = BASE_DIR / "data" / "governance" / "latest_check.json"
        data_root = get_data_root()
        target = data_root / "governance" / "latest_check.json"
        candidates = [p for p in (local, target) if p.exists()]
        if not candidates:
            return False
        if data_root.resolve() == (BASE_DIR / "data").resolve():
            return True
        newest = max(candidates, key=lambda p: p.stat().st_mtime)
        mirror = target if newest == local else local
        mirror.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(newest, mirror)
        return True
    except Exception:
        return False
