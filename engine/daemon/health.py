"""效率 + 服务恢复 + 审计模块。"""
from __future__ import annotations

import json
import sys
import time
from datetime import date, datetime, timezone
from typing import Dict

from . import (
    BASE_DIR,
    DATA_DIR,
    GOVERNANCE_POLICY_FILE,
    KING_DIR,
    OUTBOX_PENDING_DIR,
    logger,
)

_health_ping_fail_count = 0
_main_service_revive_count = 0
_main_service_not_deployed_logged = False  # 母仓未部署 8001 业务主服务时的降噪旗标


def _service_deployed(name: str, default: bool = True) -> bool:
    """部署形态声明表读取（config/deployed_services.json 为 SSOT，P4）。
    表缺失/条目缺失时返回 default（健康主服务保守 True=宁吵勿默；D24 未部署名单场景传 False）。
    60s mtime 缓存：daemon 长驻进程免每轮磁盘读。"""
    import json as _json
    import time as _t
    cache = getattr(_service_deployed, "_cache", None)
    now = _t.time()
    if cache and now - cache[0] < 60:
        return cache[2].get(name, default)
    try:
        manifest = BASE_DIR / "config" / "deployed_services.json"
        data = _json.loads(manifest.read_text(encoding="utf-8"))
        services = data.get("services", {})
        result = {k: bool(v.get("deployed", True)) for k, v in services.items()}
    except Exception:
        result = {}
    _service_deployed._cache = (now, None, result)  # noqa: SLF001
    return result.get(name, default)

_HOMEOSTATIC_SETPOINTS = {
    "governance_score": {"floor": 60, "action": "governance_check"},
    "pending_inbox": {"ceiling": 15, "action": "inbox_alert"},
}


def _eff_run_scorecard() -> None:
    """EFF-02: 运行效率记分卡，结果写入 JSON + 低分告警。"""
    try:
        import subprocess
        result = subprocess.run(
            ["python", str(BASE_DIR / "scripts" / "governance" / "efficiency_tracker.py"), "--detail"],
            capture_output=True, text=True, cwd=str(BASE_DIR), timeout=60, encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if result.returncode == 0:
            try:
                card = json.loads(result.stdout)
                overall = card.get("overall", 0)
                logger.info("[EFF] 效率记分卡: overall=%.1f trend=%s", overall, card.get("trend", "?"))
                if overall < 60:
                    try:
                        from scripts.agent.agent_inbox_utils import write_message
                        write_message(
                            source="efficiency_tracker",
                            title=f"效率告警: 综合分 {overall}",
                            body=card.get("top_suggestion", "检查效率明细"),
                            priority="high",
                            action_required="review",
                            dedup_key="eff_scorecard_alert",
                        )
                    except Exception:
                        pass
            except json.JSONDecodeError:
                logger.debug("[EFF] 记分卡输出解析失败")
        else:
            logger.debug("[EFF] 记分卡脚本执行失败: %s", (result.stderr or "")[:200])
    except Exception as e:
        logger.debug("eff_run_scorecard: %s", e)


def _eff_homeostatic_check() -> None:
    """EFF-04: 稳态控制——偏离 setpoint 时自动触发修正。"""
    try:
        from scripts.agent.agent_inbox_utils import read_system_state

        state = read_system_state()
        if not state:
            return

        gov_score = state.get("governance_score", 100)
        if gov_score < _HOMEOSTATIC_SETPOINTS["governance_score"]["floor"]:
            logger.info("[EFF-HOMEO] gov_score=%d < floor=%d → 触发治理检查",
                        gov_score, _HOMEOSTATIC_SETPOINTS["governance_score"]["floor"])
            from .governance import _run_governance_check
            _run_governance_check()

        if str(BASE_DIR) not in sys.path:
            sys.path.insert(0, str(BASE_DIR))
        from scripts.agent.agent_inbox_utils import count_inbox_pending_total

        pending_count = count_inbox_pending_total()
        if pending_count > 0:
            ceiling = _HOMEOSTATIC_SETPOINTS["pending_inbox"]["ceiling"]
            if pending_count > ceiling:
                logger.info("[EFF-HOMEO] inbox=%d > ceiling=%d → 优先处理积压", pending_count, ceiling)
                try:
                    from scripts.agent.agent_inbox_utils import write_message
                    write_message(
                        source="homeostatic",
                        title=f"收件箱积压 {pending_count} 条",
                        body="建议优先处理收件箱消息",
                        priority="normal",
                        action_required="review",
                        dedup_key="homeo_inbox_alert",
                    )
                except Exception:
                    pass
    except Exception as e:
        logger.debug("eff_homeostatic_check: %s", e)


def _eff_knowledge_metabolism() -> None:
    """EFF-05: 定期知识代谢——清理过期数据保持轻量。"""
    try:
        import subprocess
        result = subprocess.run(
            [sys.executable, str(BASE_DIR / "scripts" / "governance" / "knowledge_metabolism.py"), "--execute"],
            capture_output=True, text=True, cwd=str(BASE_DIR), timeout=60, encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if result.returncode == 0:
            logger.info("[EFF-META] 知识代谢完成")
        else:
            logger.debug("[EFF-META] 知识代谢失败: %s", (result.stderr or "")[:200])
    except Exception as e:
        logger.debug("eff_knowledge_metabolism: %s", e)


def _revive_main_service() -> None:
    """互保机制：拉起主服务（已迁移到 8001 prod-api）。

    ADR-0069 §D1（2026-05-09）：
    - Windows + NSSM 已注册 onetake-prod-api → 委托 Start-Service，
      禁止私自 Popen，避免与 NSSM 崩溃自动重启产生双进程端口冲突。
    - 非 Windows 或 NSSM 未注册 → 保留原 Popen 兜底（开发模式）。
    - 2026-06-05: review-server@8000 已退役，主服务 = prod-api@8001。

    CP-036（2026-12-09）：**NSSM 已注册 ≠ 应该运行**。
    `config/deployed_services.json` 明确 main_service_8001 在母仓 deployed=false
    （OneTake 业务主服务属子仓产品形态），8001 在 port_service_registry 里也是 on_demand；
    但旧逻辑只要 `Get-Service` 能查到就直接 Start-Service，于是每轮无效拉起 + 一条假告警。
    现在委托路径先看部署声明：未部署 → 一次 info 后跳过（未部署≠故障）。
    """
    global _main_service_revive_count, _main_service_not_deployed_logged

    # ADR-0069 §D1: NSSM 委托路径（已迁移到 onetake-prod-api）
    if sys.platform == "win32":
        if not _service_deployed("main_service_8001"):
            if not _main_service_not_deployed_logged:
                logger.info(
                    "主服务按部署声明表(main_service_8001)为未部署：NSSM 已注册也不自动拉起（互保跳过，未部署≠故障）"
                )
                _main_service_not_deployed_logged = True
            return
        import subprocess as _sp
        check = _sp.run(
            ["powershell", "-NoProfile", "-Command",
             "if (Get-Service onetake-prod-api -EA SilentlyContinue) { exit 0 } else { exit 1 }"],
            capture_output=True,
            creationflags=getattr(_sp, "CREATE_NO_WINDOW", 0),
        )
        if check.returncode == 0:
            # NSSM 已注册，委托 Start-Service；NSSM 自带 5s 崩溃重启，不再 Popen
            logger.warning(
                "互保触发：委托 NSSM Start-Service onetake-prod-api "
                "(ADR-0069 §D1, 禁止私自 Popen，避免双进程端口冲突)"
            )
            try:
                _sp.run(
                    ["powershell", "-NoProfile", "-Command",
                     "Start-Service onetake-prod-api -ErrorAction SilentlyContinue"],
                    capture_output=True, timeout=15,
                    creationflags=getattr(_sp, "CREATE_NO_WINDOW", 0),
                )
                _main_service_revive_count += 1
                logger.info("NSSM Start-Service onetake-prod-api 已下发 (total_revives=%d)", _main_service_revive_count)
            except Exception as e:
                logger.error("NSSM Start-Service onetake-prod-api 失败: %s", e)
            return

    # 兜底：非 Windows 或 NSSM 未注册（本地开发模式）
    # 部署态读声明表 config/deployed_services.json（2026-09-05 P4 收编：替代旗标式补丁）
    server_script = BASE_DIR / "start_production_server.py"
    if not _service_deployed("main_service_8001") and not server_script.exists():
        # 未部署声明 + 脚本确实不在 = 互保静默跳过（未部署≠故障）；一次性 info 防刷屏
        # （global 已在函数顶部统一声明，此处不得重复声明，否则 SyntaxError）
        if not _main_service_not_deployed_logged:
            logger.info(
                "主服务按部署声明表(main_service_8001)为未部署且启动脚本不存在(%s)：互保跳过",
                server_script.name,
            )
            _main_service_not_deployed_logged = True
        return
    try:
        import subprocess as _sp
        kwargs: dict = {}
        if sys.platform == "win32":
            kwargs["creationflags"] = _sp.CREATE_NO_WINDOW | _sp.CREATE_NEW_PROCESS_GROUP
        _sp.Popen(
            [sys.executable, str(server_script)],
            cwd=str(BASE_DIR),
            stdout=_sp.DEVNULL,
            stderr=_sp.DEVNULL,
            **kwargs,
        )
        _main_service_revive_count += 1
        logger.info("主服务已拉起(dev-fallback, 8001 prod-api) (total_revives=%d)", _main_service_revive_count)
    except Exception as e:
        logger.error("拉起主服务失败: %s", e)


def _check_test_server_health() -> None:
    """Ping 主服务，连续失败超过阈值时自动拉起（互保机制）。"""
    global _health_ping_fail_count
    try:
        policy = {}
        if GOVERNANCE_POLICY_FILE.exists():
            with open(GOVERNANCE_POLICY_FILE, "r", encoding="utf-8") as f:
                policy = json.load(f)
        rule = policy.get("rules", {}).get("health_ping_interval_seconds", {})
        url = rule.get("target_url", "http://localhost:8001/__admin/readyz")
        threshold = rule.get("fail_threshold", 3)

        import urllib.request
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=5) as resp:
            if resp.status == 200:
                if _health_ping_fail_count >= threshold:
                    logger.info("主服务恢复 (经过 %d 次失败)", _health_ping_fail_count)
                    _write_king_outbox_message(
                        title="主服务已恢复",
                        body=f"经过 {_health_ping_fail_count} 次失败后自动恢复",
                        priority="normal",
                    )
                _health_ping_fail_count = 0
                return
    except Exception:
        pass

    _health_ping_fail_count += 1
    if _health_ping_fail_count == threshold:
        logger.warning("主服务连续 %d 次不可达，尝试拉起", _health_ping_fail_count)
        _write_king_outbox_message(
            title="主服务不可达，已自动拉起",
            body=f"health check 连续失败 {_health_ping_fail_count} 次，守护进程已执行互保拉起",
            priority="important",
        )
        _revive_main_service()


def _write_king_outbox_message(title: str, body: str, priority: str = "normal") -> None:
    """向大王收件箱写一条消息（通过 outbox_pending 目录）。"""
    try:
        OUTBOX_PENDING_DIR.mkdir(parents=True, exist_ok=True)
        payload = {
            "source": "king_daemon_governance",
            "title": title,
            "body": body,
            "priority": priority,
        }
        fname = f"{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}_gov.json"
        with open(OUTBOX_PENDING_DIR / fname, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
    except OSError as e:
        logger.error("write king outbox failed: %s", e)


def _audit_routing_log() -> None:
    """L2防护：审计路由状态，检测异常（如路由超时未回归）。"""
    try:
        routing_state_file = KING_DIR / "agent_routing_state.json"
        if not routing_state_file.exists():
            return
        with open(routing_state_file, "r", encoding="utf-8") as f:
            state = json.load(f)

        current_agent = state.get("current_agent")
        routed_at = state.get("routed_at")

        if current_agent and routed_at:
            try:
                start = datetime.fromisoformat(routed_at.replace("Z", "+00:00"))
                duration_min = (datetime.now(timezone.utc) - start).total_seconds() / 60
                if duration_min > 120:
                    _write_king_outbox_message(
                        title=f"路由超时: {current_agent} 已 {int(duration_min)} 分钟未回归",
                        body=(
                            f"智能体 {current_agent} 在 {routed_at} 被路由，"
                            f"至今未调用 agent_router.py return。"
                            f"可能原因：协议被跳过 / 会话中断 / 任务耗时过长。"
                        ),
                        priority="important",
                    )
                    logger.warning(
                        "L2路由审计: %s 已 %d 分钟未回归",
                        current_agent, int(duration_min),
                    )
                    try:
                        from scripts.agent.agent_inbox_utils import read_system_state

                        ss = read_system_state()
                        if ss:
                            pending = ss.get("pending_actions", [])
                            action = {
                                "type": "routing_timeout",
                                "agent": current_agent,
                                "duration_min": int(duration_min),
                                "suggested": "agent_router.py cancel",
                                "created_at": datetime.now(timezone.utc).isoformat(),
                            }
                            if not any(a.get("type") == "routing_timeout" and a.get("agent") == current_agent for a in pending):
                                pending.append(action)
                                ss["pending_actions"] = pending
                                from scripts.agent.agent_inbox_utils import write_system_state

                                write_system_state(ss)
                                logger.info("超时干预: 写入 pending_actions for %s", current_agent)
                    except Exception as pe:
                        logger.warning("pending_actions write: %s", pe)
            except Exception:
                pass
    except Exception as e:
        logger.debug("routing audit: %s", e)


def _load_individual_layer_compressed_from_latest_check() -> dict:
    """从 governance latest_check 的 chain_execution_stability.latest 提取具身，对齐 gate individual_layer_compressed。"""
    ilc: dict = {"life_layer": "individual"}
    path = DATA_DIR / "governance" / "latest_check.json"
    if not path.exists():
        return ilc
    try:
        lc = json.loads(path.read_text(encoding="utf-8"))
        for c in lc.get("checks", []) or []:
            if not isinstance(c, dict):
                continue
            if c.get("check") != "chain_execution_stability":
                continue
            latest = c.get("latest") or {}
            ep = latest.get("embodied_posture")
            if not isinstance(ep, dict) or not ep:
                break
            ilc.update(
                {
                    "love_core": ep.get("love_core", {}),
                    "emotion_posture": ep.get("emotion_posture", {}),
                    "self_mirror": ep.get("self_mirror", {}),
                    "recovery_status": ep.get("recovery_status", {}),
                    "old_wounds": ep.get("old_wounds", {}),
                    "cerebellum_loop": ep.get("cerebellum_loop", {}),
                    "specialist_projection": ep.get("specialist_projection", {}),
                }
            )
            break
    except Exception:
        pass
    return ilc


def _collaboration_chain_from_routing_events(recent: list) -> list[str]:
    """路由尾迹中按出现顺序去重 agent_id，最多保留 12 个。"""
    out: list[str] = []
    seen: set[str] = set()
    for e in recent:
        if not isinstance(e, dict):
            continue
        ag = str(e.get("agent") or "").strip()
        if not ag or ag in seen:
            continue
        seen.add(ag)
        out.append(ag)
    return out[-12:] if len(out) > 12 else out


def _write_organization_layer_snapshot() -> None:
    """组织层快照：路由尾迹 + spot_check + 会话文件计数 → organization_layer.json。"""
    try:
        routing = KING_DIR / "agent_routing_log.jsonl"
        last_agent = ""
        recent: list = []
        if routing.exists():
            lines = routing.read_text(encoding="utf-8").strip().splitlines()[-40:]
            for line in lines:
                line = line.strip()
                if not line:
                    continue
                try:
                    e = json.loads(line)
                    recent.append(e)
                    if e.get("agent"):
                        last_agent = str(e.get("agent"))
                except json.JSONDecodeError:
                    continue
        spot = "unknown"
        sp_path = KING_DIR / "governance" / "spot_check_traces.jsonl"
        if sp_path.exists():
            ls = sp_path.read_text(encoding="utf-8").strip().splitlines()
            if ls:
                try:
                    spot = str(json.loads(ls[-1]).get("overall") or "unknown")
                except (json.JSONDecodeError, IndexError):
                    pass
        sess_root = BASE_DIR / "docs" / "_cursor_session"
        n_sess = 0
        if sess_root.exists():
            n_sess = len(list(sess_root.glob("*.md")))
        collab = _collaboration_chain_from_routing_events(recent)
        payload = {
            "life_layer": "organization",
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "specialist_states": {"last_agent_in_routing_tail": last_agent, "tail_event_count": len(recent)},
            "handoff_log": recent[-5:] if recent else [],
            "route_decision": "active_trace" if recent else "idle",
            "collaboration_chain": collab,
            "chain_logs_summary": {"routing_tail_lines": len(recent)},
            "session_memory_coverage": {"session_markdown_files": n_sess},
            "retro_state": "see_retrospective_config",
            "spot_check_verdict": spot,
            "training_writeback": "lineage_jsonl",
        }
        out = KING_DIR / "organization_layer.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as e:
        logger.debug("organization layer snapshot: %s", e)


def _individual_life_healing_cycle() -> None:
    """IndividualLifeProtocol 自愈循环：检查当前个体生命信号，需要时自动触发愈合动作。

    每 60 cycles（30分钟）由 daemon 调用一次。
    """
    try:
        sys_path_root = str(BASE_DIR)
        if sys_path_root not in sys.path:
            sys.path.insert(0, sys_path_root)

        from siqqis_core.src.siqqis_core.schemas.individual_life_protocol import (
            IndividualLifeProtocol,
            build_healing_actions,
        )

        heartbeat_path = KING_DIR / "heartbeat.json"

        perception = {}
        if heartbeat_path.exists():
            try:
                hb = json.loads(heartbeat_path.read_text(encoding="utf-8"))
                perception["daemon_status"] = hb.get("status", "unknown")
                perception["uptime_seconds"] = hb.get("uptime_seconds", 0)
            except Exception:
                pass

        try:
            from scripts.agent.agent_inbox_utils import read_system_state

            ss = read_system_state()
        except Exception:
            ss = {}
        if ss:
            try:
                perception["governance_score"] = ss.get("governance_score", 0)
                perception["pending_inbox"] = ss.get("pending_count", 0)
                perception["log_warnings"] = ss.get("log_warnings", [])
                perception["stale_data_files"] = ss.get("stale_data_files", [])
            except Exception:
                pass

        perception["individual_layer_compressed"] = _load_individual_layer_compressed_from_latest_check()

        protocol = IndividualLifeProtocol.from_gate_perception(perception, agent_id="daemon")

        if protocol.needs_healing():
            actions = build_healing_actions(protocol)
            if actions:
                OUTBOX_PENDING_DIR.mkdir(parents=True, exist_ok=True)
                ts = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
                outbox_entry = {
                    "type": "individual_life_healing",
                    "source": "daemon",
                    "priority": protocol.healing_priority(),
                    "created_at": datetime.now(timezone.utc).isoformat(),
                    "protocol_snapshot": protocol.to_compressed(),
                    "healing_actions": actions,
                }
                outbox_path = OUTBOX_PENDING_DIR / f"{ts}_healing.json"
                outbox_path.write_text(
                    json.dumps(outbox_entry, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
                logger.info(
                    "IndividualLifeProtocol: needs_healing=%s, priority=%s, %d actions → outbox",
                    True, protocol.healing_priority(), len(actions),
                )
            else:
                logger.debug("IndividualLifeProtocol: needs_healing but no actions generated")
        else:
            logger.debug("IndividualLifeProtocol: healthy, no healing needed")

        runtime_path = KING_DIR / "subconscious_runtime.json"
        try:
            runtime = {}
            if runtime_path.exists():
                runtime = json.loads(runtime_path.read_text(encoding="utf-8"))
            runtime["individual_life_last_check"] = datetime.now(timezone.utc).isoformat()
            runtime["individual_life_needs_healing"] = protocol.needs_healing()
            runtime["individual_life_posture"] = protocol.posture
            runtime_path.write_text(
                json.dumps(runtime, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception:
            pass

    except ImportError as e:
        logger.debug("IndividualLifeProtocol 未就绪: %s", e)
    except Exception as e:
        logger.warning("IndividualLifeProtocol healing cycle 异常: %s", e)


def daemon_append_runtime_metrics_snapshot() -> None:
    """守护进程追加轻量 runtime 指标，避免主服务未启动时 stats_aggregate 断链。"""
    try:
        import psutil

        if str(BASE_DIR) not in sys.path:
            sys.path.insert(0, str(BASE_DIR))
        from utils.governance_metrics import append_runtime_metrics_record

        cpu = float(psutil.cpu_percent(interval=0.05))
        disk_path = "C:\\" if sys.platform == "win32" else "/"
        disk = float(psutil.disk_usage(disk_path).percent)
        append_runtime_metrics_record(
            {
                "daemon_heartbeat": True,
                "source_component": "king_agent_daemon",
                "cpu_percent": cpu,
                "disk_percent": disk,
            }
        )
    except Exception as e:
        logger.debug("daemon_append_runtime_metrics_snapshot: %s", e)


def daemon_touch_session_heartbeat() -> None:
    """当日会话文件已存在且超过 1h 未触碰时追加守护心跳行（不创建空文件）。"""
    try:
        today = date.today().isoformat()
        path = BASE_DIR / "docs" / "_cursor_session" / f"{today}.md"
        if not path.exists():
            return
        age_sec = time.time() - path.stat().st_mtime
        if age_sec < 3600:
            return
        line = (
            f"| {datetime.now(timezone.utc).strftime('%H:%M')} | daemon_heartbeat | "
            "守护进程存活确认 |\n"
        )
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(line)
        logger.debug("daemon_touch_session_heartbeat: appended to %s", path.name)
    except Exception as e:
        logger.debug("daemon_touch_session_heartbeat: %s", e)


def daemon_refresh_stale_retrospective_state_if_needed() -> None:
    """人工复盘逾期时触发自动数据复盘（auto_retrospective）；超过 7 天仅元数据刷新。

    2026-09-06 评分体检（ADR-0376 L1 根治）：旧实现埋了两道自锁，叠加后使九链
    evolution chain 的 8 个 evo_* 节点永久 blind（覆盖度 11%）：
      ① 路径自拼：拿本模块 DATA_ROOT 直接拼 retrospective_state.json——而这里的
         DATA_ROOT 已是 king_evolution 根且指热根，与写方 `daemon/auto_retrospective.py`
         （该误导性的 DATA_ROOT 已于 ADR-0380 W1 退役为 KING_DIR / DATA_DIR）
         的本地根不同根 → 写方跑完这里也看不见；
      ② 「文件不存在就 return」——把「从未复盘」当成「无需复盘」，而该文件
         只有自动复盘跑过才会诞生 → 鸡生蛋死锁。
    现：路径走写方提供的单一来源，缺文件视为“需要首次自动复盘”；失败从 debug
    提为 warning（静默失败等于本链路从未存在）。
    """
    try:
        from daemon.auto_retrospective import (
            daemon_auto_retrospective,
            retro_state_path,
            should_run_auto_retrospective,
        )
    except Exception as _ie:
        logger.warning("retrospective_state: 自动复盘模块导入失败（evo_* 将继续保持盲区）: %s", _ie)
        return

    path = retro_state_path()

    try:
        if should_run_auto_retrospective():
            daemon_auto_retrospective()
    except Exception as _ae:
        logger.warning("daemon_auto_retrospective failed: %s", _ae)

    if not path.exists():
        # 首次自动复盘未成功（或 LLM/聚合异常）：本轮到此为止，下轮重试（内有 24h 节流）
        return

    try:
        age_sec = time.time() - path.stat().st_mtime
        if age_sec < 7 * 86400:
            return
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            data = {}
        data["auto_refresh"] = True
        data["last_refreshed_by"] = "daemon"
        data["daemon_refresh_ts"] = datetime.now(timezone.utc).isoformat()
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        logger.info("retrospective_state: daemon metadata refresh (file was >7d old)")
        try:
            from scripts.agent.agent_inbox_utils import write_message

            write_message(
                source="daemon",
                title="复盘状态文件长期未人工更新",
                body="已写入 daemon_refresh 元数据；请安排正式复盘更新 retrospective_state。",
                priority="low",
                action_required="none",
                dedup_key="retro_state_daemon_refresh",
            )
        except Exception:
            pass
    except Exception as e:
        logger.debug("daemon_refresh_stale_retrospective_state_if_needed: %s", e)


def daemon_refresh_intent_metrics_if_needed(max_age_hours: float = 6.0) -> None:
    """低频刷新意图指标快照（genome 探针的 `intent_classifier` 正源代理）。

    2026-09-06 评分体检（ADR-0376 L10）：器官正源在 PG `chat.messages`，但 PG 查询不能
    进 genome 热路径（天体仪高频重建）；而母仓当前 `storage_bridge._is_db()` 为假（存储后端
    非 PG）→ 不接刷新器时该节点永远只能报“无样本”。现由本守护周期跑一次子进程：
    成功→写快照；不可达→刷新器自己不回零成本覆盖上一份好快照，探针因超 TTL 报真断供。
    失败只记 warning（静默等于这条链从未存在）。
    """
    import subprocess
    import time as _time
    from pathlib import Path as _Path

    from utils.storage_roots import get_local_data_root

    # 本模块没有 BASE_DIR（上一行写法会靠 NameError 被 except 吞掉→“刷新器永不在跑”而无人知晓）；
    # 仓根由文件位置派生，快照路径走本地数据根（与写方 refresh_intent_metrics_cache.py 同根）。
    _root = _Path(__file__).resolve().parents[1]
    snapshot = get_local_data_root() / "governance" / "intent_metrics.json"
    try:
        if snapshot.exists():
            age_hours = (_time.time() - snapshot.stat().st_mtime) / 3600.0
            if age_hours < max_age_hours:
                return
        script = _root / "scripts" / "governance" / "refresh_intent_metrics_cache.py"
        if not script.exists():
            logger.warning("intent_metrics 刷新器缺失：%s → intent_classifier 将继续报断供", script)
            return
        r = subprocess.run(
            [sys.executable, str(script)],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=45, cwd=str(_root),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        out = (r.stdout or "").strip()
        if r.returncode == 0:
            logger.info("intent_metrics 快照已刷新: %s", out[:160])
        else:
            # 正源不可达不是故障噪声，而是真状态：提 level 到 warning 并原样递出原因
            logger.warning("intent_metrics 快照未刷新（rc=%s）：%s", r.returncode, (out or (r.stderr or ""))[:200])
    except Exception as e:
        logger.warning("daemon_refresh_intent_metrics_if_needed: %s", e)


def _api_degraded_response(reason: str) -> Dict:
    """KING-CFG-3: API 降级策略——LLM 不可用时返回降级响应。"""
    logger.warning("API 降级: %s", reason)
    return {
        "status": "degraded",
        "reason": reason,
        "fallback": "仅执行不依赖 LLM 的功能（状态读取、心跳、任务队列处理）",
    }


# ── D24: NSSM 域服务端口主动探测告警 ──────────────────────────────────────
import http.client
from typing import List, Tuple

_NSSM_PORT_PROBE_FAILURES: dict[str, int] = {}
"""key=service_name, value=consecutive_failure_count."""

_NSSM_TARGETS: List[dict] = [
    # 8000 retired — review-server migrated to 8001 (prod-api)
    {"name": "prod-api",          "host": "127.0.0.1", "port": 8001, "path": "/__admin/health"},
    {"name": "archive",           "host": "127.0.0.1", "port": 8010, "path": "/health"},
    {"name": "pipeline",          "host": "127.0.0.1", "port": 8020, "path": "/health/live"},
    {"name": "kg",                "host": "127.0.0.1", "port": 8030, "path": "/health/live"},
    {"name": "creative",          "host": "127.0.0.1", "port": 8040, "path": "/health/live"},
    {"name": "edu",               "host": "127.0.0.1", "port": 8050, "path": "/health/live"},
    {"name": "editing",           "host": "127.0.0.1", "port": 8051, "path": "/__admin/health"},
    {"name": "course",            "host": "127.0.0.1", "port": 8052, "path": "/health/live"},
    {"name": "meiyu",             "host": "127.0.0.1", "port": 8053, "path": "/health/live"},
    {"name": "review-board",      "host": "127.0.0.1", "port": 8054, "path": "/health/live"},
    {"name": "lab",               "host": "127.0.0.1", "port": 8055, "path": "/health/live"},
    {"name": "billing",           "host": "127.0.0.1", "port": 8060, "path": "/health/live"},
    {"name": "dashboard",         "host": "127.0.0.1", "port": 8070, "path": "/__admin/health"},
    {"name": "settings",          "host": "127.0.0.1", "port": 8080, "path": "/__admin/health"},
    {"name": "gov-gw",            "host": "127.0.0.1", "port": 8091, "path": "/__admin/health"},
    {"name": "king-daemon",       "host": "127.0.0.1", "port": 8099, "path": "/api/healthz"},
]


def _probe_nssm_http(target: dict) -> bool:
    """探单个 HTTP 端点，返回 True=可达, False=不可达。"""
    try:
        conn = http.client.HTTPConnection(target["host"], target["port"], timeout=10)
        conn.request("GET", target["path"])
        resp = conn.getresponse()
        conn.close()
        return 200 <= resp.status < 400
    except Exception:
        return False


_NSSM_UNDEPLOYED_IN_MOTHER_REPO = {
    # 2026-09-05 P4 收编：OneTake 产品域服务母仓不部署，探测=必然失败告警风暴。
    # 名单由 config/deployed_services.json 主档；此处保留端口→服务名映射兼容旧结构。
    "prod-api", "archive", "pipeline", "kg", "creative", "edu", "editing",
    "course", "meiyu", "review-board", "lab", "billing", "dashboard", "settings", "gov-gw",
}


def _patrol_nssm_service_ports() -> None:
    """PATROL-38（D24）: 每 2 cycle (60s) 探 NSSM 域服务的 HTTP 端点。
    连续 3 次不通时调用 _write_king_outbox_message() 写告警。
    恢复时也写一条恢复通知。
    母仓形态：未部署服务（声明表）跳过探测——未部署≠故障，不为静默而静音。
    """
    global _NSSM_PORT_PROBE_FAILURES
    alerts_dir = OUTBOX_PENDING_DIR  # 复用收件箱目录
    threshold = 3

    for target in _NSSM_TARGETS:
        name = target["name"]
        if name in _NSSM_UNDEPLOYED_IN_MOTHER_REPO and not _service_deployed(f"nssm_{name}", default=False):
            # 母仓未部署且声明表无显式 nssm_xxx deployed=true 覆盖 → 跳过探测
            _NSSM_PORT_PROBE_FAILURES.pop(name, None)
            continue
        ok = _probe_nssm_http(target)

        if ok:
            if name in _NSSM_PORT_PROBE_FAILURES and _NSSM_PORT_PROBE_FAILURES[name] >= threshold:
                # 之前告警过，现在恢复
                logger.info("NSSM 端口恢复: %s (:%d%s)", name, target["port"], target["path"])
                _write_king_outbox_message(
                    title=f"NSSM 服务恢复: {name}",
                    body=f"端口 {target['port']} 经过 {_NSSM_PORT_PROBE_FAILURES[name]} 次失败后已恢复可达",
                    priority="normal",
                )
            _NSSM_PORT_PROBE_FAILURES.pop(name, None)
        else:
            _NSSM_PORT_PROBE_FAILURES.setdefault(name, 0)
            _NSSM_PORT_PROBE_FAILURES[name] += 1
            if _NSSM_PORT_PROBE_FAILURES[name] == threshold:
                logger.warning("NSSM 端口不可达 (x%d): %s (:%d%s)", threshold, name, target["port"], target["path"])
                _write_king_outbox_message(
                    title=f"NSSM 服务不可达: {name}",
                    body=f"端口 {target['port']} 连续 {threshold} 次探测不可达",
                    priority="important",
                )
            elif _NSSM_PORT_PROBE_FAILURES[name] > threshold:
                logger.debug("NSSM 端口持续不可达: %s (失败%d次)", name, _NSSM_PORT_PROBE_FAILURES[name])
