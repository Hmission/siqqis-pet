"""
#711 KingAgentDaemon — 大王智能体守护进程

## 位置指针 (WHERE)
  文件: king_agent_daemon.py
  层级: L3 守护进程层 / 大王控制台
  角色: 独立于主服务运行的进程，心跳+任务队列+进化建议+巡逻调度

## 文档指针 (DOCS)
  SSOT: docs/adr/ADR-0232-canvas-sse-bridge-realtime-execution-status.md
  ADR: ADR-0232 (P5 Daemon 巡逻调度注册)

## 心智指针 (COMPASS)
  六维坐标: TR=king_daemon_chain|CL=daemon|LY=L3守护进程层|CP=king_agent|ST=heartbeat|SG=patrol
  错误锚点: CP-DAEMON-001 巡逻函数导入失败 | CP-DAEMON-002 heartbeat 写入锁冲突

## 上下文锚点 (CONTEXT)
  入口: python king_agent_daemon.py
  出口: heartbeat.json + task_queue 处理 + patrol 调度
  新增: PATROL-29 SSE 连接压力巡检注册 (offset=3, 2026-06-26) | PATROL-30 子仓tracked完整性巡逻注册 (offset=30, 2026-08-25) → ADR-0377 W2 升格为 repo_pulse 母子仓脉动 (2026-09-06, 降频至 2h) | PATROL-31 尊卑表自检常态调度注册 (offset=300 @720 ≈ 6h, 2026-09-07) → ADR-0377 W8-E

---

KING-P1: 大王智能体守护进程。

独立于主服务运行的进程，负责：
- 心跳：每 30 秒写 heartbeat.json（含 pid、timestamp、status）
- 任务队列：扫描 task_queue/ 下的 JSON 文件，处理后移到 processed/
- 不 import 主服务的任何模块（进程隔离）

用法：
  python king_agent_daemon.py            # 正常启动
  python king_agent_daemon.py --status   # 打印状态
  python king_agent_daemon.py --pause    # 暂停进化
  python king_agent_daemon.py --rollback # 回滚上次修改
"""

from __future__ import annotations

import argparse
import atexit
import json
import os
import signal
import socket
import sys
import time


def _sanitize_no_proxy_env() -> None:
    """剔除 NO_PROXY 里 httpx 无法解析的条目（裸 IPv6/带端口形式）。

    2026-11-23 血证：宿主把 NO_PROXY 设成 `...,[::1],::1` 时，
    httpx 构造 Client 会为每个 no_proxy 条目建 URLPattern，
    `[::1]` 解析成 host='' + port=':1]' → InvalidURL，8099 全部 /api 代理 502。
    本地代理客户端应 trust_env=False；这里再兜底清环境，保护其余 httpx 调用点。
    """
    for key in ("NO_PROXY", "no_proxy"):
        raw = os.environ.get(key)
        if not raw:
            continue
        cleaned = ",".join(
            tok.strip() for tok in raw.split(",")
            if tok.strip() and "[" not in tok and "]" not in tok and ":" not in tok
        )
        if cleaned != raw:
            os.environ[key] = cleaned


_sanitize_no_proxy_env()

# 第九班 §14.1：给 daemon 进程根级设 SIQQIS_WRITER_ID 默认值 —— 所有同进程 import
# 调用 `scripts/governance_health_check.py` 的路径（如 `daemon/governance.py`）都会读到；
# 子进程显式设更精细 writer_id（如 `daemon_patrol_chain_health`）仍能覆盖本默认。
# 修复现象：第八班重启 daemon 后仍观察到 trace 里 `manual_unknown_entry` 条目。
os.environ.setdefault("SIQQIS_WRITER_ID", "king_agent_daemon_main")

# ADR-0057 + ADR-0069 §D5 → ADR-0086: daemon 进程必须使用统一的存储根。
# 判定标准（2026-05-17 更新）：
#   - UNC 路径（\\或//开头）→ 保留原值，env_bootstrap 会 net use 挂载
#   - Z: 等盘符 → 不再作为合法值（已全线切 UNC）
#   - 空值 / 路径根不存在 → 回落到本仓库本地路径（防御 fallback）
_REPO_ROOT = os.path.dirname(os.path.abspath(__file__))

def _root_accessible(p: str) -> bool:
    """检查路径根是否可访问（ADR-0086：UNC 路径无需盘符检查）。"""
    try:
        from pathlib import Path as _P
        # UNC 路径：不在此预判可达性，env_bootstrap 的 net use + cmdkey 处理
        if p.startswith("\\\\") or p.startswith("//"):
            return True
        _p = _P(p)
        _drive = _p.drive  # "D:", "Z:", ...
        if not _drive:
            return True  # 相对路径，允许
        return _P(_drive + "\\").exists()
    except Exception:
        return False

_stor = os.environ.get("SIQQIS_STORAGE_ROOT", "")
if not _stor or not _root_accessible(_stor):
    os.environ["SIQQIS_STORAGE_ROOT"] = _REPO_ROOT

# ── 从 daemon 子包导入所有模块 ──

from daemon import (
    BASE_DIR,
    HEARTBEAT_FILE,
    KING_DIR,
    OUTBOX_PENDING_DIR,
    PATCHES_DIR,
    PROCESSED_DIR,
    FAILED_DIR,
    ROLLBACK_DIR,
    SUGGESTIONS_DIR,
    TASK_QUEUE_DIR,
    _state,
    logger,
)

# config
from daemon.config import _check_process_isolation, load_king_config

# tasks
from daemon.tasks import (
    write_heartbeat,
    start_heartbeat_writer,
    stop_heartbeat_writer,
    consume_task_queue,
    _cleanup_stale_tasks,
    _rotate_decision_logs,
)

# llm（含外部消费符号）
from daemon.llm import (
    TASK_MODEL_ROUTING,
    _call_llm,
    _has_llm_available,
    _llm_chain_daily_summary,
    _llm_commit_suggestion,
    _llm_governance_report,
    _resolve_api_gateway_config,
)

# quiet hours (CCA-6, optional)
from daemon.quiet_hours import is_quiet_hours_active, load_quiet_hours_config

DAEMON_CONTROL_FILE = BASE_DIR / "data" / "runtime" / "daemon_control_request.json"

# patrol
from daemon.patrol import (
    _patrol_8099_alignment_health,
    _patrol_chain_health,
    _patrol_doc_sync,
    _patrol_event_health,
    _patrol_module_knowledge_sop,
    _patrol_feedback_health,
    _patrol_git_governance,
    _patrol_git_status,
    _patrol_git_trigger_aging,
    _patrol_model_usage_anomaly,
    _patrol_nine_chain_bridge,
    _patrol_pipeline_health,
    _patrol_predictive_governance,
    _patrol_refresh_indexes,
    _patrol_kg_eval,
    _patrol_memory_mirror,
    _patrol_memory_mirror_if_due,
    _patrol_offsite_backup,
    _patrol_skill_tree_scan,
    _patrol_cognitive_distill_trigger,
    _patrol_cip_lock_health,
    _patrol_execution_engine_health,
    _patrol_repo_registry_health,
    repo_pulse,
    _patrol_sse_connection_pressure,
    _patrol_starmap_bidirectional_alignment,
    _patrol_session_mind_metrics,
    _patrol_session_mind_refresh,
    _patrol_subconscious_prewarm,
    _periodic_arch_check,
    _periodic_cache_expiry_check,
    _periodic_model_health_check,
)

# governance
from daemon.governance import (
    _auto_ack_expired_inbox,
    _auto_clean_stale_logs,
    _auto_log_governance_full,
    _auto_refresh_system_state,
    _check_retrospective_due,
    _flush_outbox_digest_if_due,
    _load_governance_interval,
    _maybe_notify_pending_patches,
    _refresh_observability_writers,
    _run_governance_check,
)

# ci
from daemon.ci import (
    _ci_coverage_check,
    _ci_governance_pipeline,
)

# health
from daemon.health import (
    _audit_routing_log,
    _check_test_server_health,
    _eff_homeostatic_check,
    _eff_knowledge_metabolism,
    _eff_run_scorecard,
    _individual_life_healing_cycle,
    _patrol_nssm_service_ports,
    _write_organization_layer_snapshot,
)

# siqqis_core (D2: collector_pipeline 集成)
from daemon.siqqis_core_tasks import (
    _siqqis_core_collect,
    _siqqis_core_aggregate_hourly,
    _siqqis_core_aggregate_daily,
    _siqqis_core_cleanup,
    _feedback_bridge_aggregation,
)
# 2026-09-05 P2 废兜底：旧 try/except 静默降级是"功能无声截肢"标本（模块缺失时长盯链断数小时无人知）。
# 真身已随 P0 迁入；若再缺失 = 器官丢失事故，开机即炸优于装死。
from daemon.dispatch_review_longrun import _patrol_dispatch_review_longrun


# ============================================================
# CLI 命令
# ============================================================
def cmd_status():
    """--status: 打印当前状态。"""
    if HEARTBEAT_FILE.exists():
        try:
            with open(HEARTBEAT_FILE, "r", encoding="utf-8") as f:
                hb = json.load(f)
            print(f"大王智能体状态: {hb.get('status', '未知')}")
            print(f"  PID: {hb.get('pid', '?')}")
            print(f"  心跳: {hb.get('timestamp', '?')}")
            print(f"  运行时长: {hb.get('uptime_seconds', 0)} 秒")
        except Exception as e:
            print(f"读取心跳失败: {e}")
    else:
        print("大王智能体未运行（无心跳文件）")
    sys.exit(0)


def cmd_pause():
    """--pause: 暂停进化。"""
    if HEARTBEAT_FILE.exists():
        try:
            with open(HEARTBEAT_FILE, "r", encoding="utf-8") as f:
                hb = json.load(f)
            hb["status"] = "paused"
            with open(HEARTBEAT_FILE, "w", encoding="utf-8") as f:
                json.dump(hb, f, ensure_ascii=False, indent=2)
            print("已暂停进化。")
        except Exception as e:
            print(f"暂停失败: {e}")
    else:
        print("大王智能体未运行。")
    sys.exit(0)


def cmd_rollback():
    """--rollback: 回滚上次修改。"""
    ROLLBACK_DIR.mkdir(parents=True, exist_ok=True)
    snapshots = sorted(ROLLBACK_DIR.glob("*.json"), reverse=True)
    if not snapshots:
        print("无可回滚的快照。")
        sys.exit(0)
    latest = snapshots[0]
    print(f"回滚快照: {latest.name}")
    try:
        with open(latest, "r", encoding="utf-8") as f:
            snapshot = json.load(f)
        target = snapshot.get("target_path", "")
        content = snapshot.get("original_content", "")
        if target and content:
            with open(BASE_DIR / target, "w", encoding="utf-8") as f:
                f.write(content)
            print(f"已回滚: {target}")
        else:
            print("快照格式无效。")
    except Exception as e:
        print(f"回滚失败: {e}")
    sys.exit(0)


# ============================================================
# 主循环
# ============================================================
_running = True


def _signal_handler(signum, frame):
    global _running
    logger.info("收到信号 %s，准备退出...", signum)
    _running = False


def _consume_daemon_control_request() -> str | None:
    """Consume a PID-targeted self-stop request written by siqqis_core_boot."""
    if not DAEMON_CONTROL_FILE.exists():
        return None
    try:
        payload = json.loads(DAEMON_CONTROL_FILE.read_text(encoding="utf-8"))
        action = str(payload.get("action", "")).strip().lower()
        target_pid = int(payload.get("target_pid", -1))
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
        logger.warning("忽略损坏的 daemon control request: %s", exc)
        DAEMON_CONTROL_FILE.unlink(missing_ok=True)
        return None

    if target_pid != os.getpid():
        logger.info(
            "清理过期 daemon control request: target_pid=%s current_pid=%s",
            target_pid,
            os.getpid(),
        )
        DAEMON_CONTROL_FILE.unlink(missing_ok=True)
        return None
    if action not in {"stop", "restart"}:
        logger.warning("忽略未知 daemon control action: %s", action)
        DAEMON_CONTROL_FILE.unlink(missing_ok=True)
        return None

    DAEMON_CONTROL_FILE.unlink(missing_ok=True)
    return action


def main():
    global _running

    parser = argparse.ArgumentParser(description="大王智能体守护进程")
    parser.add_argument("--status", action="store_true", help="查看状态")
    parser.add_argument("--pause", action="store_true", help="暂停进化")
    parser.add_argument("--rollback", action="store_true", help="回滚上次修改")
    args = parser.parse_args()

    if args.status:
        cmd_status()
    if args.pause:
        cmd_pause()
    if args.rollback:
        cmd_rollback()

    # KING-ISO-2: 启动时检查进程隔离
    _check_process_isolation()

    # KING-SINGLETON: PID 锁文件 + 端口检测，防止多实例
    _pid_file = KING_DIR / "daemon.pid"
    KING_DIR.mkdir(parents=True, exist_ok=True)

    def _is_pid_alive(pid: int) -> bool:
        """检查 PID 对应进程是否存活"""
        try:
            os.kill(pid, 0)
            return True
        except (OSError, ProcessLookupError):
            return False

    def _is_port_listening(port: int) -> bool:
        """检测端口是否已在监听"""
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.settimeout(2)
                s.connect(("127.0.0.1", port))
                return True
        except (ConnectionRefusedError, OSError, TimeoutError):
            return False

    def _cleanup_pid_file():
        try:
            _pid_file.unlink(missing_ok=True)
        except Exception:
            pass

    # 检查是否已有活跃实例
    if _pid_file.exists():
        try:
            old_pid = int(_pid_file.read_text(encoding='utf-8').strip())
            if _is_pid_alive(old_pid) and old_pid != os.getpid():
                console_port_check = int(load_king_config().get("console_port", 8099))
                if _is_port_listening(console_port_check):
                    logger.warning(
                        "守护进程已在运行 (PID=%d, port %d 已监听)，本次启动取消",
                        old_pid, console_port_check,
                    )
                    sys.exit(0)
                else:
                    logger.info("旧 PID %d 进程存活但端口未监听，接管启动", old_pid)
        except (ValueError, Exception) as e:
            logger.debug("PID 文件解析异常: %s，忽略继续启动", e)

    # 写入当前 PID
    _pid_file.write_text(str(os.getpid()))
    atexit.register(_cleanup_pid_file)

    # 正常启动主循环
    _state["start_time"] = time.time()
    signal.signal(signal.SIGINT, _signal_handler)
    signal.signal(signal.SIGTERM, _signal_handler)

    # 确保目录存在
    for d in [KING_DIR, TASK_QUEUE_DIR, PROCESSED_DIR, FAILED_DIR, PATCHES_DIR, ROLLBACK_DIR, OUTBOX_PENDING_DIR, SUGGESTIONS_DIR]:
        d.mkdir(parents=True, exist_ok=True)

    config = load_king_config()
    console_port = int(config.get("console_port", 8099))

    logger.info("=" * 60)
    logger.info("大王智能体守护进程启动")
    logger.info("  PID: %d", os.getpid())
    logger.info("  数据目录: %s", KING_DIR)
    logger.info("  控制台端口: %d", console_port)
    llm_status = "已配置(云端)" if config.get("llm_api_key") else (
        "已配置(本地模型)" if _has_llm_available(config) else "未配置（降级模式）")
    logger.info("  LLM 配置: %s", llm_status)
    logger.info("=" * 60)

    # Restart Intent Protocol: 注册自身 PID 到中央注册表
    try:
        from scripts.service.pid_registry import register_pid
        register_pid(console_port, os.getpid())
        logger.info("king-daemon registered PID %s to pid_registry (port=%s)", os.getpid(), console_port)
    except Exception as e:
        logger.warning("king-daemon: pid_registry registration failed: %s", e)

    # KING-UI-1: 启动控制台 Web 界面
    try:
        from king_console.server import start_console
        console_thread = start_console(port=console_port)
        if console_thread is None:
            logger.error("端口 %d 已被其他守护进程占用，本实例退出", console_port)
            _cleanup_pid_file()
            sys.exit(0)
    except Exception as e:
        logger.warning("控制台启动失败: %s（守护进程继续运行）", e)

    write_heartbeat("running")
    # 心跳写盘移入独立线程（每 30s）；主循环只刷新 _state（见循环顶部注释）
    start_heartbeat_writer()

    # 治理轮询间隔（cycle 数）
    governance_interval = _load_governance_interval()
    # 健康互检间隔（每 2 个 cycle = 60s）
    health_ping_interval = 2
    _FIRST_GOVERNANCE_CYCLE = 4  # ~2 分钟后首次检查，此时所有服务应已就绪
    logger.info("  治理轮询间隔: %d cycles (%d 分钟), 首次在 cycle %d",
                governance_interval, governance_interval // 2, _FIRST_GOVERNANCE_CYCLE)

    cycle = 0
    _qh_cfg = load_quiet_hours_config()
    if is_quiet_hours_active(_qh_cfg):
        logger.info(
            "quiet hours 已启用：local_hours=%s（见 config/daemon_quiet_hours.json）",
            _qh_cfg.get("local_hours") if _qh_cfg else None,
        )
    while _running:
        try:
            control_action = _consume_daemon_control_request()
            if control_action:
                logger.info("收到定向控制请求 action=%s，准备优雅退出...", control_action)
                _running = False
                break

            # 心跳状态刷新（写盘由独立线程每 30s 执行 · 与主循环解耦）：
            # loop_age_s = 主循环自开轮秒数，长任务占轮时如实增长（不掩真）
            _state["cycle"] = cycle
            _state["loop_ts"] = time.time()
            _state["hb_extra"] = {
                **_state.get("patrol30_heartbeat_alert", {}),
                **_state.get("repo_pulse_summary", {}),
                **_state.get("repo_registry_check_summary", {}),
                **_state.get("memory_mirror_summary", {}),
            }

            # 检查是否被暂停
            if HEARTBEAT_FILE.exists():
                try:
                    with open(HEARTBEAT_FILE, "r", encoding="utf-8") as f:
                        hb = json.load(f)
                    if hb.get("status") == "paused":
                        logger.info("进化已暂停，跳过任务处理")
                        time.sleep(30)
                        cycle += 1
                        continue
                except Exception:
                    pass

            # 消费任务队列
            processed = consume_task_queue()
            if processed > 0:
                logger.info("本轮处理了 %d 个任务", processed)

            _in_qh = is_quiet_hours_active(_qh_cfg)

            # PATROL-4：session trigger 在 quiet hours 仍执行（与周期轮询降级区分）
            # 修复：先读取 payload、立即删除触发文件，再执行 git 治理。
            # 旧行为是成功后才删，失败则保留 → 每 30s 重试 → 多进程并发争 index.lock 雪崩。
            trigger_dir = BASE_DIR / "data" / "governance" / "triggers"
            trigger_files = sorted(trigger_dir.glob("*.json")) if trigger_dir.exists() else []
            legacy_trigger = BASE_DIR / "data" / "governance" / "trigger_git_governance.json"
            if legacy_trigger.exists():
                trigger_files.append(legacy_trigger)
            was_triggered = bool(trigger_files)
            if was_triggered:
                for trigger_file in trigger_files:
                    try:
                        payload = json.loads(trigger_file.read_text(encoding="utf-8"))
                    except Exception:
                        payload = {}
                    # 乐观删除：无论后续 git 治理是否成功，触发文件一律先消费掉，
                    # 防止 30s cycle 重试时触发文件仍在导致并发 git 进程堆积。
                    try:
                        trigger_file.unlink(missing_ok=True)
                    except OSError:
                        pass
                    _patrol_git_governance(payload, None)  # trigger_path=None，内部不再尝试 unlink

            # 有待确认 Patch 时通知收件箱（主服务 list 时会合并 outbox_pending）
            _maybe_notify_pending_patches()
            # 收件箱缓冲池定时汇总（每日 09:00 / 18:00）
            _flush_outbox_digest_if_due()

            # 健康互检：每 health_ping_interval 个 cycle ping 测试服务器
            if cycle > 0 and cycle % health_ping_interval == 0:
                _check_test_server_health()

            # L2路由审计：每 10 个 cycle（5分钟）检查路由状态
            if cycle > 0 and cycle % 10 == 0:
                _audit_routing_log()
                _patrol_session_mind_refresh()

            # A3：每 120 cycle（1h）聚合 session_mind 指标
            if cycle > 0 and cycle % 120 == 0:
                _patrol_session_mind_metrics()

            # 治理轮询：首次在 _FIRST_GOVERNANCE_CYCLE（服务就绪后），之后每 governance_interval
            if cycle == _FIRST_GOVERNANCE_CYCLE or (cycle > 0 and cycle % governance_interval == 0):
                logger.info("定时治理检查（cycle %d）...", cycle)
                _run_governance_check()

            # E4-A6: 挂起任务清理（每 20 cycles = 10分钟）
            if cycle > 0 and cycle % 20 == 0:
                _cleanup_stale_tasks()

            # E6-A3: 决策链日志轮转（每 60 cycles = 30分钟）
            if cycle > 0 and cycle % 60 == 0:
                _rotate_decision_logs()

            # E7-A4: 架构一致性定时检查（每 120 cycles = 60分钟）
            if cycle > 0 and cycle % 120 == 0:
                _periodic_arch_check()

            # RETRO-1: 自动化复盘检查（每 240 cycles = 2小时）
            if cycle > 0 and cycle % 240 == 0:
                _check_retrospective_due()
                try:
                    from daemon.health import daemon_refresh_stale_retrospective_state_if_needed

                    daemon_refresh_stale_retrospective_state_if_needed()
                except Exception as _retro_err:  # 静默 pass 曾使九链 evo_* 长期 blind 两周无人知
                    logger.warning("RETRO-1 自动复盘触发失败: %s", _retro_err)

            # EVO-TRIAGE: 演化建议自动分拣（每 240 cycles，相位 30 ≈ 与 RETRO 错开 15min）
            if cycle > 0 and cycle % 240 == 30:
                try:
                    from daemon.evolution_triage import daemon_triage_pending_evolution

                    daemon_triage_pending_evolution()
                except Exception as _tri_err:
                    logger.warning("EVO-TRIAGE 分拣失败: %s", _tri_err)

            # INTENT-METRICS: 意图指标快照低频刷新（每 240 cycles，相位 90 错开上面两项）
            # genome 探针的 intent_classifier 只读该快照，不在热路径查 PG（ADR-0376 L10）。
            if cycle > 0 and cycle % 240 == 90:
                try:
                    from daemon.health import daemon_refresh_intent_metrics_if_needed

                    daemon_refresh_intent_metrics_if_needed()
                except Exception as _ime:
                    logger.warning("INTENT-METRICS 刷新失败（intent_classifier 将继报断供）: %s", _ime)

            # B4a: 过期inbox自动ack（每 60 cycles = 30分钟）
            if cycle > 0 and cycle % 60 == 0:
                _auto_ack_expired_inbox()

            # B4b: 过期链路日志清理（每 480 cycles = 4小时）
            if cycle > 0 and cycle % 480 == 0:
                _auto_clean_stale_logs()
                _auto_log_governance_full()

            # E8: 模型健康检查（每 60 cycles = 30分钟）
            if cycle > 0 and cycle % 60 == 0:
                _periodic_model_health_check()

            # E9: 缓存过期检查（每 120 cycles = 60分钟）
            if cycle > 0 and cycle % 120 == 0:
                _periodic_cache_expiry_check()

            # OBS-WRITER: 观测面写方周期产数（每 240 cycles = 2小时，后台线程不阻主循环）
            if cycle > 0 and cycle % 240 == 0:
                _refresh_observability_writers()

            # B4c: 系统状态刷新（每 20 cycles = 10分钟）
            if cycle > 0 and cycle % 20 == 0:
                _auto_refresh_system_state()

            # 九链数据鲜活度：runtime 指标心跳（约 30min）+ 会话文件触碰（约 20min）
            if cycle > 0 and cycle % 60 == 15:
                try:
                    from daemon.health import daemon_append_runtime_metrics_snapshot

                    daemon_append_runtime_metrics_snapshot()
                except Exception:
                    pass
            if cycle > 0 and cycle % 40 == 10:
                try:
                    from daemon.health import daemon_touch_session_heartbeat

                    daemon_touch_session_heartbeat()
                except Exception:
                    pass

            # 长盯：调度-审校主链巡检（首次立即执行，之后每 4 cycles = 2分钟）
            if cycle == 0 or (cycle > 0 and cycle % 4 == 0):
                _patrol_dispatch_review_longrun()

            # quiet hours：跳过 LLM 定时报告、PATROL 批量、CI/EFF/SIQQIS_CORE 周期块（见 daemon/quiet_hours.py）
            # D24: NSSM 域服务端口主动探测（每 2 cycles = 60s，连续 3 次不通告警）
            # 放在 _in_qh 判断之外，确保安静时段也持续监控
            if cycle > 0 and cycle % 2 == 0:
                _patrol_nssm_service_ports()

            if not _in_qh:
                # B4d: 治理报告（每 120 cycles = 1小时）
                if cycle > 0 and cycle % 120 == 0:
                    _llm_governance_report()

                # B4e: Commit建议（每 240 cycles = 2小时）
                if cycle > 0 and cycle % 240 == 0:
                    _llm_commit_suggestion()

                # B4f: 执行链日报（每 480 cycles = 4小时）
                if cycle > 0 and cycle % 480 == 0:
                    _llm_chain_daily_summary()

                # PATROL-1: 索引/知识图谱/向量保鲜（每 40 cycles = 20分钟）
                if cycle > 0 and cycle % 40 == 0:
                    _patrol_refresh_indexes()

                # PATROL-2: 文档治理同步（每 60 cycles = 30分钟）
                if cycle > 0 and cycle % 60 == 0:
                    _patrol_doc_sync()

                # PATROL-3: Git 未提交文件自动暂存提醒（每 120 cycles = 60分钟）
                if cycle > 0 and cycle % 120 == 0:
                    _patrol_git_status()


                # PATROL-10: 预见性治理巡检（每 480 cycles = 4小时）
                if cycle > 0 and cycle % 480 == 0:
                    _patrol_predictive_governance()

                # PATROL-6: 链路健康巡检（每 240 cycles = 2小时）
                if cycle > 0 and cycle % 240 == 0:
                    _patrol_chain_health()

                # PATROL-9: Pipeline 健康巡检（每 240 cycles = 2小时）
                if cycle > 0 and cycle % 240 == 0:
                    _patrol_pipeline_health()

                # PATROL-7: 反馈系统健康巡检（每 40 cycles = 20分钟）
                if cycle > 0 and cycle % 40 == 0:
                    _patrol_feedback_health()

                # PATROL-8: 事件系统健康巡检（每 120 cycles = 60分钟）
                if cycle > 0 and cycle % 120 == 0:
                    _patrol_event_health()

                # PATROL-16: 8099 对齐口径健康巡检（每 120 cycles = 60分钟）
                if cycle > 0 and cycle % 120 == 0:
                    _patrol_8099_alignment_health()

                # PATROL-11: 技能树 v3.0 全量扫描（每 240 cycles = 2小时）
                if cycle > 0 and cycle % 240 == 0:
                    _patrol_skill_tree_scan()

                # PATROL-12: 九链 + 跨链桥健康分数巡检（每 120 cycles = 1小时）
                if cycle > 0 and cycle % 120 == 0:
                    _patrol_nine_chain_bridge()


                # PATROL-14: 模型用量异常检测（每 120 cycles = 1小时）
                if cycle > 0 and cycle % 120 == 0:
                    _patrol_model_usage_anomaly()

                # PATROL-15: git trigger 超龄检测（每 20 cycles = 10分钟）
                if cycle > 0 and cycle % 20 == 0:
                    _patrol_git_trigger_aging()

                # PATROL-34: 模块知识图谱 SOP 刷新（每 240 cycles = 2小时）
                if cycle > 0 and cycle % 240 == 0:
                    _patrol_module_knowledge_sop()





                # PATROL-23: CIP 锁健康度巡检（W3-1 配套，每 240 cycles ≈ 2h，偏移 180）
                # 原错开对象 PATROL-22 已随业务分域移交 onetake-mvp（ADR-0380 W2）
                if cycle > 0 and cycle % 240 == 180:
                    _patrol_cip_lock_health()




                # PATROL-27: 星图双向对齐巡检（每 480 cycles ≈ 4h，偏移 360 错开 PATROL-5/10）
                # 原错开的 PATROL-21/24 已移交 onetake-mvp；PATROL-26(CAD-FL) 系按需工具非周期巡逻
                if cycle > 0 and cycle % 480 == 360:
                    _patrol_starmap_bidirectional_alignment()

                # PATROL-28: 执行引擎健康巡检（每 120 cycles ≈ 1h，偏移 60 错开 PATROL-12/14）
                # 原错开的 PATROL-22 已随业务分域移交 onetake-mvp（ADR-0380 W2）
                if cycle > 0 and cycle % 120 == 60:
                    _patrol_execution_engine_health()

                # PATROL-29 / ADR-0232 P5: SSE 连接压力巡检（每 10 cycles ≈ 5分钟）
                if cycle > 0 and cycle % 10 == 3:
                    _patrol_sse_connection_pressure()

                # repo_pulse / ADR-0297 PATROL-30 升格 (ADR-0377 W2)：母子仓脉动
                # 每 240 cycles ≈ 2 小时（肢体不需高频，大王定调）；返值必须接住并开声，
                # v1 直接丢弃 summary → “健康”与“没巡到”在运行时同形。
                if cycle > 0 and cycle % 240 == 120:
                    _pulse = repo_pulse()
                    logger.info(
                        "[repo_pulse] expected=%s observed=%s gap=%s counts=%s %sms%s",
                        _pulse.get("repos_expected"), _pulse.get("repos_observed"),
                        _pulse.get("coverage_gap") or "-", _pulse.get("status_counts"),
                        _pulse.get("duration_ms"),
                        " OVER-BUDGET" if _pulse.get("budget_exceeded") else "",
                    )

                # PATROL-31 / ADR-0377 W8-E: 尊卑表自检接入常态调度（每 720 cycles ≈ 6h，
                # 偏移 300 与肢体脉动错开）。相位声明在 config/repo_registry.json 的
                # patrol.registry_check_phase —— 自检会反解本调用点比对，不一致则自检 fail。
                # 返值必须接住并开声：丢 summary = 「自检没跑」与「表很干净」再次同形。
                if cycle > 0 and cycle % 720 == 300:
                    _regchk = _patrol_repo_registry_health()
                    logger.info(
                        "[repo_registry_check] ok=%s issues=%s repos=%s wired=%s %sms",
                        _regchk.get("ok"),
                        ",".join(_regchk.get("issue_kinds") or []) or "-",
                        _regchk.get("repos_total"),
                        (_regchk.get("scheduler") or {}).get("wired"),
                        _regchk.get("duration_ms"),
                    )

                # PATROL-32 / P3 评测闸门: 知识检索 recall 抽查（每 720 cycles ≈ 6h，
                # 偏移 600 错开 PATROL-31[300]/repo_pulse[120]/PATROL-23[180]/PATROL-27[360]）。
                # 金标集 config/kg_eval_golden.json；回退超容差 → log_alerts+收件箱。
                if cycle > 0 and cycle % 720 == 600:
                    _patrol_kg_eval()

                # PATROL-33 / W12 记忆镜像保鲜＋观测（due 语义 · 每 cycle 检查，默认 6h）。
                # 幂等 re-ingest 保 9D 镜像新鲜＋源文件消失软删（代谢）＋审计截断（观测）。
                # 用持久化 last_attempt 计算到期，避免重启后 cycle 660 的 5.5h 静默偏置。
                if cycle > 0:
                    _patrol_memory_mirror_if_due()

                # PATROL-17: 启动核预热（首次立即执行，之后每 4 cycles = 2分钟）
                if cycle == 0 or (cycle > 0 and cycle % 4 == 0):
                    _patrol_subconscious_prewarm()

                # PATROL-4: 周期 git 治理（trigger 路径已在上文单独处理）
                if not was_triggered and cycle > 0 and cycle % 120 == 0:
                    _patrol_git_governance()

                # CI-2: 治理流水线 --quick（每 120 cycles = 60分钟）
                if cycle > 0 and cycle % 120 == 0:
                    _ci_governance_pipeline()

                # CI-3: 覆盖率检查（每 480 cycles = 4小时，低频即可）
                if cycle > 0 and cycle % 480 == 0:
                    _ci_coverage_check()

                # EFF-02: 效率记分卡（每 240 cycles = 2小时）
                if cycle > 0 and cycle % 240 == 0:
                    _eff_run_scorecard()

                # EFF-04: 稳态控制（每 60 cycles = 30分钟）
                if cycle > 0 and cycle % 60 == 0:
                    _eff_homeostatic_check()

                # EFF-05: 知识代谢（每 1440 cycles = 12小时）
                if cycle > 0 and cycle % 1440 == 0:
                    _eff_knowledge_metabolism()

                # ILP-1: IndividualLifeProtocol 自愈循环（每 60 cycles = 30分钟）
                if cycle > 0 and cycle % 60 == 0:
                    _individual_life_healing_cycle()
                    _write_organization_layer_snapshot()

                # PATROL-18: 认知蒸馏草案（每 1440 cycles = 12小时，与知识代谢同频）
                if cycle > 0 and cycle % 1440 == 0:
                    _patrol_cognitive_distill_trigger()

                # D2: SIQQIS_CORE 采集流水线集成
                if cycle > 0 and cycle % 120 == 0:
                    _siqqis_core_collect()
                if cycle > 0 and cycle % 60 == 0:
                    _siqqis_core_aggregate_hourly()
                if cycle > 0 and cycle % 480 == 0:
                    _siqqis_core_aggregate_daily()
                if cycle > 0 and cycle % 1440 == 0:
                    _siqqis_core_cleanup()
                # PATROL-BACKUP（风险审计 R1）：异盘冷备份 <灾备位>（2h 轮询 + manifest 20h 阈值→日备）
                if cycle > 0 and cycle % 240 == 180:
                    _patrol_offsite_backup()
                # Wave 44.6: 反馈聚合（每 240 cycles = 2小时）
                if cycle > 0 and cycle % 240 == 0:
                    _feedback_bridge_aggregation()

            cycle += 1
        except Exception as e:
            logger.error("主循环异常: %s", e)

        # 等待 30 秒
        for _ in range(30):
            if not _running:
                break
            time.sleep(1)

    # 优雅退出
    stop_heartbeat_writer()
    _cleanup_pid_file()
    write_heartbeat("stopped")
    logger.info("大王智能体守护进程已停止")


if __name__ == "__main__":
    main()
