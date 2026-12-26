"""治理与收件箱 API 处理方法 (GovernanceMixin)。"""
from __future__ import annotations

import json
import os
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

import urllib.request
import urllib.error

from siqqis_core.data_service import siqqis_core_data
from utils.governance_metrics import read_main_bridge_index_projection
from king_console.server_shared import (
    _json_response, _json_response_data, _read_json, _write_json,
    BASE_DIR, DATA_DIR, INBOX_DIR, PENDING_INBOX_DIR, OUTBOX_DIR,
    SYSTEM_STATE_FILE, HEARTBEAT_FILE, CONFIG_FILE,
    logger,
)

PIPELINE_MONITOR_DIR = DATA_DIR / "pipeline_monitor"
LOG_ALERTS_PATH = DATA_DIR / "governance" / "log_alerts.jsonl"
POLICY_FILE = BASE_DIR / "config" / "governance_policy.json"
PRODUCTION_HEALTH_TCP_TIMEOUT_SEC = float(os.environ.get("KING_PRODUCTION_HEALTH_TCP_TIMEOUT_SEC", "0.5"))

M_CHAIN_NAMES = {
    "M1": "端口映射一致性",
    "M2": "Gather 通道完整性",
    "M3": "API 凭证预检",
    "M4": "数据流可达性",
    "M5": "TaskSplit 契约",
    "M6": "数据流快照",
    "M7": "711 契约链",
    "M8": "画布-引擎对齐",
}


class GovernanceMixin:
    """Mixin: 治理状态、收件箱/发件箱、治理执行与简报。"""

    @staticmethod
    def _heartbeat_alive(hb: dict, max_age_s: int = 60) -> bool:
        """True only if heartbeat status is 'running' AND timestamp is recent."""
        if str(hb.get("status", "")).strip().lower() != "running":
            return False
        ts = hb.get("timestamp")
        if not ts:
            return False
        try:
            from datetime import datetime, timezone
            dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
            age = (datetime.now(timezone.utc) - dt).total_seconds()
            return age < max_age_s
        except Exception:
            return False

    @staticmethod
    def _main_service_declaration() -> dict:
        """主服务在母仓的部署形态（源=config/deployed_services.json，SSOT）。

        旧实现读 main_service_heartbeat.json，而该文件全仓 0 写者 —— 面板于是长期显示
        「未检测到」，与「部署了但掉了」在界面上完全同形（ADR-0376 三态的反例）。
        这里改读声明表：不部署就说"未部署"，并把出处带出来，让人能追。

        读法与同文件 _check_production_health 读 POLICY_FILE 保持同一形态（本模块局部读，
        不跨层 import daemon）。deployed_services 表的解析目前在 daemon/health.py、
        scripts/agent/kernel_judge.py 与本处各有一份，属 W4 的收编对象，本波不混做。
        """
        from pathlib import Path as _P

        f = _P(__file__).resolve().parents[1] / "config" / "deployed_services.json"
        try:
            services = (json.loads(f.read_text(encoding="utf-8")).get("services") or {})
        except (OSError, json.JSONDecodeError):
            return {"deployed": None, "note": "deployed_services.json 不可读，不猜部署态"}
        svc = services.get("main_service_8001")
        if svc is None:
            return {"deployed": None, "note": "声明表里没有 main_service_8001 条目，不猜部署态"}
        return {"deployed": bool(svc.get("deployed")), "note": str(svc.get("note") or "")}

    def _api_status(self):
        king_hb = _read_json(HEARTBEAT_FILE) or {}

        uptime = king_hb.get("uptime_seconds", 0)
        if isinstance(uptime, (int, float)):
            mins, secs = divmod(int(uptime), 60)
            hours, mins = divmod(mins, 60)
            uptime_str = f"{hours}时{mins}分{secs}秒"
        else:
            uptime_str = str(uptime)

        daemon_live = self._heartbeat_alive(king_hb, max_age_s=90)
        _msd = self._main_service_declaration()
        main_live = False   # 无心跳写者 → 恒 False；活性真相见 production_service 的 HTTP ping

        state = _read_json(SYSTEM_STATE_FILE) or {}
        maturity_711_avg = (
            state.get("maturity_711_avg")
            or state.get("maturity_avg")
            or state.get("maturity_711_average_percentage")
            or 0
        )

        return _json_response_data({
            "daemon": {
                "status": king_hb.get("status", "未运行") if daemon_live else "未运行",
                "pid": king_hb.get("pid", "-"),
                "uptime": uptime_str if daemon_live else "-",
                "last_heartbeat": king_hb.get("timestamp", "-"),
                "evolution_count": king_hb.get("evolution_count", 0),
            },
            # 状态词沿用界面已有词表（STATUS_LABELS 里"未检测到"有映射），不为了
            # 删一个文件就改前端契约；真相放进 reason，前端忽略也无害。
            "main_service": {
                "status": "未检测到" if _msd["deployed"] is not False else "母仓未部署",
                "port": "-",
                "last_heartbeat": "-",
                "reason": _msd["note"] or "deployed=true 但心跳无写者",
                "declared_by": "config/deployed_services.json#main_service_8001",
            },
            "governance_score": state.get("governance_score", 0),
            "uncommitted_changes": state.get("uncommitted_changes", 0),
            "git_commit_due": state.get("git_commit_due", False),
            "db_healthy": state.get("db_healthy", False),
            "db_backend": state.get("db_backend", "-"),
            "test_server_healthy": state.get("test_server_healthy", False),
            "files_scanned": state.get("files_scanned", 0),
            "files_over_limit_count": len(state.get("files_over_limit", [])),
            "maturity_711_avg": maturity_711_avg,
            "last_governance_check": state.get("last_governance_check", "-"),
            "log_alerts_count": state.get("log_alerts_count", 0),
            "pending_count": state.get("pending_count", 0),
            "production_service": self._check_production_health(),
        })

    def _check_production_health(self) -> dict:
        try:
            policy = json.loads(POLICY_FILE.read_text(encoding="utf-8")) if POLICY_FILE.exists() else {}
        except Exception:
            policy = {}
        cfg = policy.get("rules", {}).get("production_health_ping", {})
        if not cfg.get("enabled", False):
            return {"enabled": False, "status": "disabled"}
        url = cfg.get("target_url", "http://localhost:8001/health/ready")
        healthy = False
        try:
            from urllib.parse import urlparse
            import socket
            parsed = urlparse(url)
            host = parsed.hostname or "localhost"
            port = parsed.port or 8001
            with socket.create_connection((host, port), timeout=max(0.1, PRODUCTION_HEALTH_TCP_TIMEOUT_SEC)):
                healthy = True
        except Exception:
            pass
        return {
            "enabled": True,
            "status": "running" if healthy else "offline",
            "url": url,
            "healthy": healthy,
            "source": "tcp_probe",
        }

    def _api_governance(self):
        state = _read_json(SYSTEM_STATE_FILE) or {}
        latest = _read_json(DATA_DIR / "governance" / "latest_check.json") or {}
        try:
            maturity_711 = siqqis_core_data.get_latest_711() or {}
            thinking_q = (siqqis_core_data.get_latest("thinking_quality") or {}).get("data", {})
            skill_tree = (siqqis_core_data.get_latest("skill_tree") or {}).get("data", {})
        except Exception:
            maturity_711 = {}
            thinking_q = {}
            skill_tree = {}
        from utils.governance_metrics import read_governance_metrics_tail

        metrics = read_governance_metrics_tail(max_lines=30)
        main_bridge_index = read_main_bridge_index_projection()

        score = latest.get("governance_score") or state.get("governance_score", 0)
        max_score = latest.get("total_checks", 100)
        if max_score and max_score < 100:
            max_score = 100

        checks_list = latest.get("checks", [])
        checks_map = {}
        for ck in checks_list:
            if isinstance(ck, dict):
                name = ck.get("check", "unknown")
                checks_map[name] = {
                    "name": name,
                    "passed": ck.get("status") == "pass",
                    "severity": "block" if ck.get("status") == "fail" else "warn",
                    "message": ck.get("message", ""),
                }

        resp = {
            "score": score,
            "max_score": max_score,
            "checks": checks_map,
            "last_check_time": latest.get("timestamp") or state.get("last_governance_check", "-"),
            "mode": latest.get("mode") or state.get("check_mode", "-"),
            "passed": latest.get("passed", 0),
            "failed": latest.get("failed", 0),
            "metrics_history": metrics,
            "uncommitted_changes": state.get("uncommitted_changes", 0),
            "files_over_limit": state.get("files_over_limit", []),
            "db_healthy": state.get("db_healthy", False),
            "test_server_healthy": state.get("test_server_healthy", False),
            "maturity_711": {
                "modules": {m["module_id"]: {"score_pct": m.get("percentage", 0),
                                             "rating": m.get("rating", "-")}
                            for m in maturity_711.get("modules", [])
                            if isinstance(m, dict) and "module_id" in m},
                "avg_pct": maturity_711.get("average_percentage", 0),
            } if maturity_711 else None,
            "thinking_quality": {
                "total_audits": thinking_q.get("total_audits", 0),
                "dimension_avgs": thinking_q.get("dimension_avgs", {}),
                "recent_scores": thinking_q.get("recent_scores", [])[-5:],
            } if thinking_q else None,
            "skill_tree": {
                "health_pct": skill_tree.get("health_pct", 0),
                "total_score": skill_tree.get("total_score", 0),
                "max_score": skill_tree.get("max_score", 0),
                "dimensions": {d["dimension"]: {"score": d.get("score", 0),
                                                "stars": d.get("stars", "")}
                               for d in skill_tree.get("dimensions", [])
                               if isinstance(d, dict) and "dimension" in d},
            } if skill_tree.get("dimensions") else None,
            "main_bridge_index": {
                "status": main_bridge_index.get("status", "unknown"),
                "live_missing_indices": main_bridge_index.get("live_missing_indices", []),
                "snapshot": main_bridge_index.get("snapshot", {}),
                "source_path": main_bridge_index.get("source_path", ""),
                "source_kind": main_bridge_index.get("source_kind", "missing"),
            },
        }
        try:
            _manifest_path = BASE_DIR / "config" / "capability_manifest.json"
            if _manifest_path.exists():
                _manifest = json.loads(_manifest_path.read_text(encoding="utf-8"))
                _conn_summary = {}
                for _dim_id, _dim_data in _manifest.get("dimensions", {}).items():
                    _caps = _dim_data.get("capabilities", [])
                    _conn_summary[_dim_data.get("name", _dim_id)] = {
                        "count": len(_caps),
                        "ids": [c["id"] for c in _caps if isinstance(c, dict) and "id" in c],
                    }
                resp["connectivity"] = {
                    "dimensions": len(_manifest.get("dimensions", {})),
                    "total_capabilities": sum(
                        len(d.get("capabilities", []))
                        for d in _manifest.get("dimensions", {}).values()
                    ),
                    "edges": len(_manifest.get("connectivity_graph", {}).get("edges", [])),
                    "by_dimension": _conn_summary,
                    "graph": _manifest.get("connectivity_graph", {}),
                }
        except Exception:
            pass
        return _json_response_data(resp)

    def _api_inbox(self):
        if not INBOX_DIR.exists():
            return _json_response_data({"messages": []})
        messages = []
        for f in sorted(INBOX_DIR.glob("*.json"), reverse=True)[:20]:
            msg = _read_json(f)
            if msg:
                msg["_filename"] = f.name
                messages.append(msg)
        return _json_response_data({"messages": messages})

    def _api_inbox_pending(self):
        """返回 agent_inbox/pending/ 下的待处理消息列表和数量。"""
        if not PENDING_INBOX_DIR.exists():
            return _json_response_data({"count": 0, "messages": []})
        messages = []
        now = datetime.now(timezone.utc)
        for f in sorted(PENDING_INBOX_DIR.glob("*.json")):
            msg = _read_json(f)
            if msg:
                expires = msg.get("expires_at", "")
                if expires:
                    try:
                        exp_dt = datetime.fromisoformat(expires.replace("Z", "+00:00"))
                        if exp_dt < now:
                            continue
                    except (ValueError, TypeError):
                        pass
                msg["_filename"] = f.name
                messages.append(msg)
        return _json_response_data({"count": len(messages), "messages": messages})

    def _api_inbox_ack(self, body: dict):
        """确认处理收件箱消息（统一移到 acked/）。"""
        import sys
        sys.path.insert(0, str(BASE_DIR / "scripts"))
        from agent_inbox_utils import read_pending, ack_message

        msg_id = body.get("id", "")
        if not msg_id:
            return _json_response_data({"ok": False, "error": "缺少 id"}, 400)
        target_file = None
        for m in read_pending():
            if m.get("id") == msg_id:
                target_file = m.get("_file")
                break
        if not target_file:
            return _json_response_data({"ok": False, "error": "消息不存在"}, 404)
        reason = body.get("reason", "ack_from_console")
        ok = ack_message(target_file, reason=reason)
        return _json_response_data({"ok": ok, "message": "已确认" if ok else "ACK 失败"})

    def _api_inbox_ack_batch(self, body: dict):
        """批量确认收件箱消息（统一移到 acked/）。"""
        import sys
        sys.path.insert(0, str(BASE_DIR / "scripts"))
        from agent_inbox_utils import read_pending, ack_message

        ids = body.get("ids", [])
        if not ids:
            return _json_response_data({"ok": False, "error": "缺少 ids"}, 400)
        reason = body.get("reason", "batch_ack_from_console")
        acked = 0
        for m in read_pending():
            if m.get("id") in ids:
                fname = m.get("_file")
                if fname and ack_message(fname, reason=reason):
                    acked += 1
        return _json_response_data({"ok": True, "acked": acked})

    def _api_inbox_test(self, body: dict):
        """往 agent_inbox/pending/ 写一条测试消息，用于验证通信链路。"""
        PENDING_INBOX_DIR.mkdir(parents=True, exist_ok=True)
        now = datetime.now(timezone.utc)
        msg = {
            "id": str(uuid.uuid4())[:8],
            "source": "console_test",
            "priority": body.get("priority", "normal"),
            "title": body.get("title", "链路测试消息"),
            "body": body.get("body", "这是从大王控制台发送的测试消息，用于验证 Daemon → 硅炁 通信链路是否通畅。"),
            "action_required": "请在 Cursor 中让硅炁读取收件箱，确认能看到此消息后 ack。",
            "created_at": now.isoformat().replace("+00:00", "Z"),
            "expires_at": (now + timedelta(hours=24)).isoformat().replace("+00:00", "Z"),
            "dedup_key": "console_test_latest",
        }
        for f in PENDING_INBOX_DIR.glob("*.json"):
            try:
                with open(f, "r", encoding="utf-8") as fh:
                    old = json.load(fh)
                if old.get("dedup_key") == "console_test_latest":
                    f.unlink()
            except (json.JSONDecodeError, OSError):
                pass
        fname = f"{now.strftime('%Y%m%d_%H%M%S')}_console_test_{msg['id']}.json"
        _write_json(PENDING_INBOX_DIR / fname, msg)
        return _json_response_data({"ok": True, "message": "测试消息已写入 agent_inbox/pending/", "filename": fname})

    def _api_outbox(self):
        if not OUTBOX_DIR.exists():
            return _json_response_data({"messages": []})
        messages = []
        for f in sorted(OUTBOX_DIR.glob("*.json"), reverse=True)[:20]:
            msg = _read_json(f)
            if msg:
                msg["_filename"] = f.name
                messages.append(msg)
        return _json_response_data({"messages": messages})

    def _api_chain_overview(self):
        """GET /api/chain/overview — 链路总览：聚合 health-summary + M1-M8 告警统计。"""
        health = {"overall": "healthy", "checks": {}}
        m_chains: List[Dict[str, Any]] = []
        cross_chain: List[Dict[str, Any]] = []
        latest_execution = ""

        # 1. 调用 FastAPI /api/chain/health-summary
        try:
            _backend_host = os.environ.get("SIQQIS_BACKEND_HOST", "http://127.0.0.1:8001")
            req = urllib.request.Request(f"{_backend_host}/api/chain/health-summary")
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                health["overall"] = data.get("overall_health", "healthy")
                health["checks"] = {c.get("check_name", ""): c.get("status", "") for c in data.get("latest_checks", [])}
        except Exception as e:
            logger.debug("chain health-summary fetch: %s", e)

        # 2. 统计 M1-M8 告警数（从 pipeline_monitor/*.jsonl）
        chain_stats: Dict[str, Dict[str, Any]] = {c: {"alert_count": 0, "last_alert": "", "severity_max": "info"} for c in M_CHAIN_NAMES}
        if PIPELINE_MONITOR_DIR.exists():
            files = sorted(
                PIPELINE_MONITOR_DIR.glob("*.jsonl"),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )[:10]
            for path in files:
                try:
                    for line in path.read_text(encoding="utf-8", errors="replace").strip().splitlines():
                        if not line.strip():
                            continue
                        try:
                            entry = json.loads(line)
                            if entry.get("__batch_hash"):
                                continue
                            c = entry.get("chain", "")
                            if c not in chain_stats:
                                continue
                            sev = entry.get("severity", "info")
                            if sev in ("warning", "error"):
                                chain_stats[c]["alert_count"] += 1
                                ts = entry.get("timestamp", "")
                                if ts and (not chain_stats[c]["last_alert"] or ts > chain_stats[c]["last_alert"]):
                                    chain_stats[c]["last_alert"] = ts
                                if sev == "error" or (sev == "warning" and chain_stats[c]["severity_max"] == "info"):
                                    chain_stats[c]["severity_max"] = sev
                        except (json.JSONDecodeError, TypeError):
                            continue
                except OSError:
                    continue

        for chain, name in M_CHAIN_NAMES.items():
            s = chain_stats.get(chain, {})
            m_chains.append({
                "chain": chain,
                "name": name,
                "alert_count": s.get("alert_count", 0),
                "last_alert": s.get("last_alert") or None,
                "severity_max": s.get("severity_max", "info"),
            })

        # 2.5 告警趋势（按日聚合 warning+error）
        alert_trend: Dict[str, int] = {}
        if PIPELINE_MONITOR_DIR.exists():
            files = sorted(
                PIPELINE_MONITOR_DIR.glob("*.jsonl"),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )[:10]
            for path in files:
                try:
                    for line in path.read_text(encoding="utf-8", errors="replace").strip().splitlines():
                        if not line.strip():
                            continue
                        try:
                            entry = json.loads(line)
                            if entry.get("__batch_hash"):
                                continue
                            sev = entry.get("severity", "info")
                            if sev not in ("warning", "error"):
                                continue
                            ts = entry.get("timestamp", "")
                            if not ts:
                                continue
                            date_str = ts[:10] if len(ts) >= 10 else ts.split("T")[0] if "T" in ts else ""
                            if date_str:
                                alert_trend[date_str] = alert_trend.get(date_str, 0) + 1
                        except (json.JSONDecodeError, TypeError):
                            continue
                except OSError:
                    continue
        alert_trend_list = sorted(
            [{"date": d, "count": c} for d, c in alert_trend.items()],
            key=lambda x: x["date"],
        )[-7:]

        # 3. 跨链关联（从最新 JSONL 读取 cross_chain 记录）
        cross_chain = []
        if PIPELINE_MONITOR_DIR.exists():
            _cc_files = sorted(
                PIPELINE_MONITOR_DIR.glob("*.jsonl"),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )[:3]
            for _ccf in _cc_files:
                try:
                    for _ccline in _ccf.read_text(encoding="utf-8", errors="replace").strip().splitlines():
                        _ccline = _ccline.strip()
                        if not _ccline:
                            continue
                        try:
                            _cce = json.loads(_ccline)
                            if _cce.get("chain") == "cross_chain" or _cce.get("type") == "cross_chain":
                                cross_chain.append({
                                    "type": _cce.get("data", {}).get("type", _cce.get("type", "")),
                                    "chains": _cce.get("data", {}).get("chains", []),
                                    "hypothesis": _cce.get("data", {}).get("hypothesis", ""),
                                })
                        except (json.JSONDecodeError, TypeError):
                            continue
                except OSError:
                    continue

        # 4. 最新执行 ID
        if PIPELINE_MONITOR_DIR.exists():
            files = sorted(
                PIPELINE_MONITOR_DIR.glob("*.jsonl"),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
            if files:
                latest_execution = files[0].stem

        return _json_response_data({
            "health": health,
            "m_chains": m_chains,
            "alert_trend": alert_trend_list,
            "cross_chain": cross_chain,
            "latest_execution": latest_execution,
        })

    async def _api_chain_alerts_stream_gen(self, since: str | None = None):
        """GET /api/chain/alerts-stream — SSE 增量推送链路告警。支持 since 参数，避免全量重播。"""
        import asyncio

        def _parse_ts(line: str) -> datetime | None:
            """从 JSONL 行解析 timestamp，用于 since 过滤。"""
            try:
                entry = json.loads(line)
                ts = entry.get("timestamp") or entry.get("ts", "")
                if not ts:
                    return None
                dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                return dt
            except (json.JSONDecodeError, ValueError, TypeError):
                return None

        def _format_payload(line: str) -> str | None:
            """解析行并格式化为 SSE payload，仅 pipeline_monitor 源。"""
            try:
                entry = json.loads(line)
                if entry.get("source") != "pipeline_monitor":
                    return None
                msg = entry.get("message", "")
                return json.dumps({
                    "chain": entry.get("chain", "?"),
                    "severity": entry.get("severity", "warning"),
                    "message": msg,
                    "detail": msg[:200] if msg else "",
                    "ts": entry.get("timestamp") or entry.get("ts", ""),
                }, ensure_ascii=False)
            except (json.JSONDecodeError, TypeError):
                return None

        since_dt: datetime | None = None
        if since:
            try:
                since_dt = datetime.fromisoformat(since.replace("Z", "+00:00"))
                if since_dt.tzinfo is None:
                    since_dt = since_dt.replace(tzinfo=timezone.utc)
            except (ValueError, TypeError):
                pass

        # 1. 初始化：发送最近 N 条或 since 之后的增量（非全量）
        if LOG_ALERTS_PATH.exists():
            lines = LOG_ALERTS_PATH.read_text(encoding="utf-8", errors="replace").strip().splitlines()
            if since_dt:
                recent = [l for l in lines if _parse_ts(l) and _parse_ts(l) > since_dt]
            else:
                recent = lines[-50:] if len(lines) > 50 else lines
            for line in recent:
                line = line.strip()
                if not line:
                    continue
                payload = _format_payload(line)
                if payload:
                    yield f"data: {payload}\n\n"

        # 2. 进入 tail-follow 模式
        last_size = LOG_ALERTS_PATH.stat().st_size if LOG_ALERTS_PATH.exists() else 0
        last_lines: List[str] = []
        try:
            for _ in range(600):
                await asyncio.sleep(2)
                if LOG_ALERTS_PATH.exists():
                    new_size = LOG_ALERTS_PATH.stat().st_size
                    if new_size > last_size:
                        with open(LOG_ALERTS_PATH, "r", encoding="utf-8", errors="replace") as f:
                            f.seek(last_size)
                            new_content = f.read()
                        last_size = new_size
                        for line in new_content.strip().split("\n"):
                            line = line.strip()
                            if not line or line in last_lines:
                                continue
                            payload = _format_payload(line)
                            if payload:
                                yield f"data: {payload}\n\n"
                            last_lines.append(line)
                            if len(last_lines) > 100:
                                last_lines.pop(0)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _handle_governance_action(self, question: str, body: dict):
        """治理执行意图 — 同步执行治理工具并返回进度和结果。"""
        import subprocess, sys
        ql = question.lower()
        tool_kw_map = {
            "governance_health_check": ["治理检查", "治理健康", "run governance"],
            "calc_711_maturity": ["711", "成熟度", "刷新711", "刷新成熟度"],
            "efficiency_tracker": ["效率", "效率追踪", "efficiency"],
            "skill_tree_scan": ["技能树", "skill tree"],
            "run_governance_pipeline": ["治理流水线", "治理pipeline"],
            "collect_governance_metrics": ["治理度量", "governance metrics"],
        }
        tool = "governance_health_check"
        for tid, kws in tool_kw_map.items():
            if any(kw in ql for kw in kws):
                tool = tid
                break
        tool_map = {
            "governance_health_check": "scripts/governance/governance_health_check.py",
            "calc_711_maturity": "scripts/governance/calc_711_maturity.py",
            "efficiency_tracker": "scripts/governance/efficiency_tracker.py",
            "skill_tree_scan": "scripts/agent/skill_tree_scan.py",
            "run_governance_pipeline": "scripts/governance/run_governance_pipeline.py",
            "collect_governance_metrics": "scripts/governance/collect_governance_metrics.py",
        }
        script = tool_map.get(tool, tool_map["governance_health_check"])
        try:
            cmd = [sys.executable, script]
            json_output_tools = {"calc_711_maturity", "efficiency_tracker", "skill_tree_scan"}
            if tool in json_output_tools:
                cmd.append("--json")
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=120,
                cwd=str(BASE_DIR),
                encoding="utf-8",
                errors="replace",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            out = proc.stdout[-3000:] if proc.stdout else ""
            err = proc.stderr[-500:] if proc.stderr else ""
            ok = proc.returncode in (0, 1)
            if ok:
                has_failures = proc.returncode == 1 or ("失败" in out and "通过" in out)
                status_text = "✅ 执行完成（有检查项未通过）" if has_failures else "✅ 执行完成"
            else:
                status_text = f"❌ 脚本异常 (exit {proc.returncode})"
            result_msg = f"**{tool}** {status_text}\n\n```\n{out}\n```"
            if err and not ok:
                result_msg += f"\n\n⚠️ stderr:\n```\n{err}\n```"
            exec_detail = {
                "tool": tool,
                "script": script,
                "status": "success" if ok else "failed",
                "exit_code": proc.returncode,
            }
            if tool == "governance_health_check":
                try:
                    lc = _read_json(DATA_DIR / "governance" / "latest_check.json")
                    if lc:
                        exec_detail["score"] = lc.get("governance_score")
                        exec_detail["passed"] = lc.get("passed")
                        exec_detail["total"] = lc.get("total_checks")
                        raw_checks = lc.get("checks", [])
                        exec_detail["checks"] = [
                            {"name": c.get("check", "?"),
                             "passed": c.get("status") in ("pass", "warn"),
                             "message": c.get("message", c.get("status", ""))[:60]}
                            for c in raw_checks
                        ] if isinstance(raw_checks, list) else []
                except Exception:
                    pass
            elif tool == "calc_711_maturity":
                try:
                    mf = siqqis_core_data.get_latest_711()
                    if mf:
                        summary = mf.get("summary", {})
                        exec_detail["score"] = summary.get("average_score_pct") or mf.get("avg_pct")
                        modules = mf.get("modules", [])
                        exec_detail["checks"] = [
                            {"name": m.get("module_id", "?"), "passed": m.get("rating", "?") in ("A", "B"),
                             "message": f"{m.get('score_pct', 0):.0f}% ({m.get('rating', '?')})"}
                            for m in (modules if isinstance(modules, list) else [])
                        ]
                        exec_detail["total"] = len(modules) if isinstance(modules, list) else 0
                        exec_detail["passed"] = sum(1 for m in (modules if isinstance(modules, list) else []) if m.get("rating") in ("A", "B"))
                except Exception:
                    pass
            answer = result_msg
            if ok and exec_detail.get("checks"):
                answer = self._governance_llm_briefing(
                    exec_detail, question, body, fallback=result_msg,
                )
            return _json_response_data({
                "ok": True,
                "answer": answer,
                "intent": "governance_action",
                "execution": exec_detail,
            })
        except subprocess.TimeoutExpired:
            return _json_response_data({
                "ok": True,
                "answer": f"⏰ **{tool}** 执行超时（120s）",
                "intent": "governance_action",
                "execution": {"tool": tool, "status": "timeout"},
            })
        except Exception as e:
            return _json_response_data({
                "ok": True,
                "answer": f"❌ **{tool}** 执行异常: {str(e)[:200]}",
                "intent": "governance_action",
                "execution": {"tool": tool, "status": "error", "error": str(e)[:200]},
            })

    def _governance_llm_briefing(self, exec_detail: dict, question: str,
                                    body: dict, fallback: str = "") -> str:
        """将治理执行的真实结果注入 LLM，生成简报与优化建议。

        卡片（exec_detail）始终展示原始事实，此函数只影响 answer 文本。
        LLM 调用失败时静默回退到 fallback（原始脚本输出）。
        """
        from king_console.server import _load_prompts_config, _detect_designated_agent
        from king_console.tools.agent_skill import AGENT_REGISTRY

        checks = exec_detail.get("checks", [])
        score = exec_detail.get("score", "?")
        passed = exec_detail.get("passed", 0)
        total = exec_detail.get("total", 0)
        tool = exec_detail.get("tool", "governance_health_check")

        failed_items = [c for c in checks if not c.get("passed")]
        passed_items = [c for c in checks if c.get("passed")]
        failed_summary = "\n".join(
            f"  ❌ {c['name']}: {c.get('message', '')}" for c in failed_items
        ) or "  无"
        passed_summary = "\n".join(
            f"  ✅ {c['name']}" for c in passed_items
        ) or "  无"

        analysis_prompt = (
            f"[技能:治理执行简报]\n\n"
            f"⚠️ 以下是系统刚刚执行 {tool} 的真实结果，禁止编造数据。\n\n"
            f"执行工具: {tool}\n"
            f"治理评分: {score}/100\n"
            f"通过率: {passed}/{total}\n\n"
            f"未通过项:\n{failed_summary}\n\n"
            f"通过项:\n{passed_summary}\n\n"
            f"请按口述+三段论格式输出：\n"
            f"> 口述摘要（人设口吻，一句话点评执行结果）\n"
            f"## 执行结果\n"
            f"一句话总结。\n"
            f"## 优化建议\n"
            f"针对未通过项，给出每项的具体修复建议（最多5条）。"
            f"全部通过则说无需操作。\n"
            f"## 请大王定夺\n"
            f"1. 建议的下一步操作（可点击执行）\n"
            f"2. 暂不处理"
        )

        try:
            cfg = _read_json(CONFIG_FILE) or {}
            prompts = _load_prompts_config()
            base_sys = prompts.get(
                "system_prompt",
                "你是硅炁街道委员会的智能体分析引擎。用中文简洁回答。",
            )
            agent_id = _detect_designated_agent(question) or "nv-yao"
            # W4：治理问答通道以前完全绕开主链（手工拼 base_sys + console_persona），
            # 拿不到哨兵、拿不到领域知识、不受预算约束。现归位到唯一入口；
            # 基线提示词仅作为主链不可用时的 fallback_base，不再开第二条隐式链。
            from king_console.prompt_builder import build_sys_prompt_or_degraded

            sys_prompt = build_sys_prompt_or_degraded(
                agent_id,
                model_id="sub_brain",
                phase="recon",
                task_hint=question,
                channel="governance_briefing",
                fallback_base=base_sys,
            )

            from king_agent_daemon import _resolve_api_gateway_config, TASK_MODEL_ROUTING
            route_id = TASK_MODEL_ROUTING.get("governance_analysis") or cfg.get("api_config_id", "")
            gw = _resolve_api_gateway_config(cfg, override_config_id=route_id)
            if not gw:
                return fallback
            endpoint = gw["endpoint"]
            api_key = gw["api_key"]
            model = gw.get("model", "")

            llm_body = {
                "model": model,
                "messages": [
                    {"role": "system", "content": sys_prompt},
                    {"role": "user", "content": analysis_prompt},
                ],
                "temperature": 0.5,
                "max_tokens": 1024,
                "top_p": 0.9,
            }
            result = self._call_llm_with_fallback(endpoint, api_key, llm_body)
            if result.get("ok") and result.get("content"):
                logger.info("[GOV-BRIEF] LLM 简报生成成功 (%d chars)", len(result["content"]))
                return result["content"]
            logger.warning("[GOV-BRIEF] LLM 简报失败: %s", result.get("error", "无内容"))
            return fallback
        except Exception as e:
            logger.warning("[GOV-BRIEF] LLM 简报异常，回退原始输出: %s", e)
            return fallback

    # ── P1: 8099 治理链路赋能 — 低风险治理端点 ─────────────────────

    @staticmethod
    def _run_script(script_path: str, args: list[str] | None = None, timeout: int = 120) -> dict:
        """运行治理脚本并返回结构化结果。"""
        import subprocess as _sp
        import sys as _sys
        cmd = [_sys.executable, script_path]
        if args:
            cmd.extend(args)
        try:
            proc = _sp.run(cmd, capture_output=True, text=True, timeout=timeout,
                          cwd=str(BASE_DIR), creationflags=_sp.CREATE_NO_WINDOW if _sys.platform == "win32" else 0)
            out = (proc.stdout or "").strip()
            err = (proc.stderr or "").strip()
            ok = proc.returncode == 0
            return {"ok": ok, "exit_code": proc.returncode, "stdout": out, "stderr": err, "script": script_path}
        except _sp.TimeoutExpired:
            return {"ok": False, "error": f"脚本超时({timeout}s)", "script": script_path}
        except Exception as e:
            return {"ok": False, "error": str(e)[:300], "script": script_path}

    def _api_kg_freshness(self):
        """GET /api/governance/kg/freshness — KG 主图新鲜度检测。"""
        result = self._run_script(str(BASE_DIR / "scripts" / "governance" / "check_kg_freshness.py"))
        data = {"status": "error", "message": "", "hours_since_update": -1, "healthy": False}
        if result["ok"]:
            out = result.get("stdout", "")
            if "WARN: KG stale" in out:
                data["status"] = "stale"
                data["healthy"] = False
            elif "KG fresh" in out or "OK:" in out:
                data["status"] = "fresh"
                data["healthy"] = True
            data["message"] = out[:500]
            try:
                import re as _re
                m = _re.search(r'stale by ([\d.]+)h', out)
                if m:
                    data["hours_since_update"] = round(float(m.group(1)), 1)
            except Exception:
                pass
        else:
            data["message"] = result.get("stderr", result.get("error", "unknown"))
        return _json_response_data(data)

    def _api_kg_staleness(self):
        """GET /api/governance/kg/staleness — SSOT 失效链接检测。"""
        result = self._run_script(str(BASE_DIR / "scripts" / "governance" / "kg_staleness_detector.py"),
                                 ["--json"])
        data = {"total_issues": 0, "issues": [], "healthy": True}
        if result["ok"] and result.get("stdout"):
            try:
                import json as _json
                parsed = _json.loads(result["stdout"])
                issues = parsed.get("issues", []) if isinstance(parsed, dict) else []
                data["issues"] = issues
                data["total_issues"] = len(issues)
                data["healthy"] = len(issues) == 0
            except Exception:
                data["message"] = result["stdout"][:300]
        else:
            data["error"] = result.get("stderr", result.get("error", "unknown"))
        return _json_response_data(data)

    def _api_kg_duplicates(self):
        """GET /api/governance/kg/duplicates — 重复组件检测。"""
        result = self._run_script(str(BASE_DIR / "scripts" / "governance" / "kg_duplicate_detector.py"),
                                 ["--json"])
        data = {"total_conflicts": 0, "conflicts": [], "healthy": True}
        if result["ok"] and result.get("stdout"):
            try:
                import json as _json
                parsed = _json.loads(result["stdout"])
                conflicts = parsed.get("conflicts", []) if isinstance(parsed, dict) else []
                data["conflicts"] = conflicts
                data["total_conflicts"] = len(conflicts)
                data["healthy"] = len(conflicts) == 0
            except Exception:
                data["message"] = result["stdout"][:300]
        else:
            data["error"] = result.get("stderr", result.get("error", "unknown"))
        return _json_response_data(data)

    def _api_kg_contract(self):
        """GET /api/governance/kg/contract — 契约合规检查。"""
        result = self._run_script(str(BASE_DIR / "scripts" / "governance" / "kg_contract_checker.py"),
                                 ["--json"])
        data = {"ok": True, "errors": [], "healthy": True}
        if result["ok"] and result.get("stdout"):
            try:
                import json as _json
                parsed = _json.loads(result["stdout"])
                if isinstance(parsed, dict):
                    errors = parsed.get("violations", parsed.get("errors", []))
                    if isinstance(errors, list):
                        data["errors"] = errors
                        data["healthy"] = len(errors) == 0
                    data["ok"] = data["healthy"]
            except Exception:
                pass
        else:
            data["ok"] = False
            data["error"] = result.get("stderr", result.get("error", "unknown"))
        return _json_response_data(data)

    def _api_kg_build(self, body: dict | None = None):
        """POST /api/governance/kg/build — 触发 KG 重建。"""
        result = self._run_script(str(BASE_DIR / "scripts" / "kg" / "build_pipeline_engine_living_kg.py"),
                                 ["--dry-run"] if (body or {}).get("dry_run") else None,
                                 timeout=300)
        data = {"built": result["ok"], "message": ""}
        if result["ok"]:
            data["message"] = (result.get("stdout") or "")[:500]
        else:
            data["message"] = result.get("stderr", result.get("error", "unknown"))
        return _json_response_data(data)

    def _api_log_rotate(self, body: dict | None = None):
        """POST /api/governance/log-rotate — 触发日志轮转。"""
        args = ["--dry-run"] if (body or {}).get("dry_run") else []
        result = self._run_script(str(BASE_DIR / "scripts" / "governance" / "rotate_logs.py"), args)
        data = {"rotated": result["ok"], "message": ""}
        if result["ok"]:
            data["message"] = (result.get("stdout") or "")[:500]
        else:
            data["message"] = result.get("stderr", result.get("error", "unknown"))
        return _json_response_data(data)

    def _api_cleanup_longrun(self, body: dict | None = None):
        """POST /api/governance/cleanup-longrun — 清理长跑残留。"""
        args = ["--dry-run"] if (body or {}).get("dry_run") else ["--execute"]
        result = self._run_script(str(BASE_DIR / "scripts" / "governance" / "longrun_chain_cleanup.py"),
                                 args, timeout=300)
        data = {"cleaned": result["ok"], "message": ""}
        if result["ok"]:
            data["message"] = (result.get("stdout") or "")[:500]
        else:
            data["message"] = result.get("stderr", result.get("error", "unknown"))
        return _json_response_data(data)

    def _api_vitals_alerts(self):
        """GET /api/governance/vitals-alerts — 体征告警聚合。"""
        import json as _json
        data = {"total_alerts": 0, "alerts": [], "ecg": {}, "eeg": {}, "hotspots": []}
        if LOG_ALERTS_PATH.exists():
            try:
                raw = LOG_ALERTS_PATH.read_text(encoding="utf-8", errors="replace")
                lines = [l.strip() for l in raw.splitlines() if l.strip()]
                vitals_lines = [l for l in lines if '"source": "vitals_alert_checker"' in l]
                data["alerts"] = []
                for line in vitals_lines[-50:]:
                    try:
                        entry = _json.loads(line)
                        kind = entry.get("kind", entry.get("module", ""))
                        data["alerts"].append({
                            "kind": kind,
                            "severity": entry.get("severity", "info"),
                            "title": entry.get("title", ""),
                            "body": entry.get("body", ""),
                            "ts": entry.get("timestamp", ""),
                        })
                    except Exception:
                        continue
                data["total_alerts"] = len(data["alerts"])
            except Exception as e:
                data["error"] = str(e)[:200]

        # 尝试读 daemon vitals（通过 mind-vitals 端点，或 fallback 本地文件）
        try:
            _vitals_path = BASE_DIR / "data" / "governance" / "vitals_snapshot.json"
            if _vitals_path.exists():
                import json as _json2
                v = _json2.loads(_vitals_path.read_text(encoding="utf-8"))
                data["ecg"] = v.get("ecg", {})
                data["eeg"] = v.get("eeg", {})
                data["hotspots"] = v.get("hotspots", v.get("ultrasound", {}).get("hotspots", []))
        except Exception:
            pass
        return _json_response_data(data)

    def _api_restart_violations(self):
        """GET /api/governance/restart-violations — Restart Intent Protocol 违规记录。"""
        violations_path = BASE_DIR / "data" / "service_events" / "restart_violations.jsonl"
        data = {"violations": [], "total": 0, "last_24h": 0}
        if not violations_path.exists():
            return _json_response_data(data)
        import json as _json
        from datetime import datetime, timedelta, timezone
        now = datetime.now(timezone.utc)
        cutoff_24h = now - timedelta(hours=24)
        try:
            raw = violations_path.read_text(encoding="utf-8", errors="replace")
            lines = [l.strip() for l in raw.splitlines() if l.strip()]
            all_violations = []
            last_24h_count = 0
            for line in lines[-100:]:
                try:
                    entry = _json.loads(line)
                    all_violations.append(entry)
                    ts = entry.get("ts", "")
                    if ts:
                        try:
                            dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
                            if dt >= cutoff_24h:
                                last_24h_count += 1
                        except (ValueError, TypeError):
                            pass
                except Exception:
                    continue
            data["violations"] = all_violations[-50:]  # 最多返回最近 50 条
            data["total"] = len(all_violations)
            data["last_24h"] = last_24h_count
        except OSError:
            pass
        return _json_response_data(data)

    # ── P2: 漂移探针 (Drift Probe) ─────────────────────────────────

    def _api_drift_pseudo(self):
        """GET /api/governance/drift/pseudo-stability — 伪稳定性报告。"""
        report_path = DATA_DIR / "governance" / "pseudo_stability_report.json"
        if not report_path.exists():
            return _json_response_data({"ok": False, "error": "report not found; run session_closure first"})
        try:
            import json as _json
            report = _json.loads(report_path.read_text(encoding="utf-8"))
            data = {
                "total_drifts": report.get("summary", {}).get("total", 0),
                "by_category": report.get("summary", {}).get("by_category", {}),
                "by_severity": report.get("summary", {}).get("by_severity", {}),
                "high_severity_count": report.get("summary", {}).get("by_severity", {}).get("high", 0),
                "generated_at": report.get("generated_at", ""),
                "samples": report.get("drift_items", [])[-20:],
            }
            return _json_response_data(data)
        except Exception as e:
            return _json_response_data({"ok": False, "error": str(e)[:300]})

    def _api_drift_shadow(self):
        """GET /api/governance/drift/shadow — C3/C9 shadow 进程漂移。"""
        report_path = DATA_DIR / "governance" / "pseudo_stability_report.json"
        if not report_path.exists():
            return _json_response_data({"ok": False, "error": "report not found"})
        try:
            import json as _json
            report = _json.loads(report_path.read_text(encoding="utf-8"))
            items = report.get("drift_items", [])
            shadow = [i for i in items if i.get("category") in ("C3_process_dedup", "C9_concurrent_writer")]
            return _json_response_data({
                "total": len(shadow),
                "shadow_items": shadow[-20:],
                "generated_at": report.get("generated_at", ""),
            })
        except Exception as e:
            return _json_response_data({"ok": False, "error": str(e)[:300]})

    def _api_drift_pattern(self):
        """GET /api/governance/drift/pattern — 聚合漂移趋势。"""
        report_path = DATA_DIR / "governance" / "pseudo_stability_report.json"
        if not report_path.exists():
            return _json_response_data({"ok": False, "error": "report not found"})
        try:
            import json as _json
            report = _json.loads(report_path.read_text(encoding="utf-8"))
            return _json_response_data({
                "by_category": report.get("summary", {}).get("by_category", {}),
                "by_severity": report.get("summary", {}).get("by_severity", {}),
                "generated_at": report.get("generated_at", ""),
                "hints": report.get("flags", {}).get("patterns", {}),
            })
        except Exception as e:
            return _json_response_data({"ok": False, "error": str(e)[:300]})

    def _api_drift_reset(self, body: dict | None = None):
        """POST /api/governance/drift/reset — 写入重置标记。"""
        flag_path = DATA_DIR / "governance" / "drift_reset_flag.json"
        ts = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        reason = (body or {}).get("reason", "manual")
        _write_json(flag_path, {"reset_at": ts, "reason": reason})
        return _json_response_data({"ok": True, "reset_at": ts})

    # ── P3: LLM 治理简报 ──────────────────────────────────────────

    def _api_gov_brief(self, body: dict | None = None):
        """POST /api/governance/brief — 聚合治理数据生成统计简报（LLM 异步尝试，失败降级）。"""
        import json as _json
        import threading

        gov_resp = self._api_governance()
        if isinstance(gov_resp, tuple):
            _status, gov_data = gov_resp
        else:
            gov_data = gov_resp
        checks_list = gov_data.get("checks", {})
        passed = sum(1 for c in checks_list.values() if c.get("passed")) if isinstance(checks_list, dict) else 0
        total = len(checks_list) if isinstance(checks_list, dict) else 0
        exec_detail = {
            "tool": "governance_health_check",
            "status": "success",
            "score": gov_data.get("score", 0),
            "passed": passed,
            "total": total,
            "checks": [
                {"name": c.get("name", "?"), "passed": c.get("passed", False),
                 "message": c.get("message", "")[:60]}
                for c in checks_list.values()
            ] if isinstance(checks_list, dict) else [],
        }
        question = (body or {}).get("question", "生成当前治理状态简报")
        fallback = f"治理评分: {gov_data.get('score', '?')}/100, 通过: {passed}/{total}"
        brief_text = fallback

        # 后台线程异步尝试 LLM（不阻塞响应）
        _llm_result: list[str] = []

        def _try_llm():
            try:
                t0 = time.monotonic()
                val = self._governance_llm_briefing(exec_detail, question, body or {}, fallback)
                if time.monotonic() - t0 < 7:
                    _llm_result.append(val)
            except Exception:
                pass

        t = threading.Thread(target=_try_llm, daemon=True)
        t.start()

        brief_entry = {
            "id": str(uuid.uuid4())[:8],
            "ts": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "score": gov_data.get("score", 0),
            "passed": passed,
            "total": total,
            "summary": brief_text[:300],
        }
        brief_history_path = DATA_DIR / "governance" / "brief_history.jsonl"
        brief_history_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with open(brief_history_path, "a", encoding="utf-8") as f:
                f.write(_json.dumps(brief_entry, ensure_ascii=False) + "\n")
        except OSError:
            pass
        return _json_response_data({"ok": True, "brief": brief_text, "meta": brief_entry})

    def _api_gov_brief_history(self, brief_id: str = ""):
        """GET /api/governance/brief/{id} — 查看历史简报。"""
        import json as _json
        brief_history_path = DATA_DIR / "governance" / "brief_history.jsonl"
        if not brief_history_path.exists():
            return _json_response_data({"ok": False, "error": "no brief history"})
        entries = []
        try:
            for line in brief_history_path.read_text(encoding="utf-8", errors="replace").strip().splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = _json.loads(line)
                    if brief_id and entry.get("id") != brief_id:
                        continue
                    entries.append(entry)
                except Exception:
                    continue
        except OSError:
            pass
        if brief_id and entries:
            return _json_response_data({"entry": entries[0]})
        return _json_response_data({"history": entries[-30:]})

    def _api_gov_trend(self, body: dict | None = None):
        """POST /api/governance/trend — 最近 N 次评分趋势。"""
        import json as _json
        brief_history_path = DATA_DIR / "governance" / "brief_history.jsonl"
        scores = []
        if brief_history_path.exists():
            try:
                for line in brief_history_path.read_text(encoding="utf-8", errors="replace").strip().splitlines():
                    line = line.strip()
                    if not line:
                        continue
                    entry = _json.loads(line)
                    scores.append({
                        "ts": entry.get("ts", ""),
                        "score": entry.get("score", 0),
                        "passed": entry.get("passed", 0),
                        "total": entry.get("total", 0),
                    })
            except Exception:
                pass
        scores = scores[-20:]
        return _json_response_data({"trend": scores, "count": len(scores)})

    # ── P4: 防火墙观测 ────────────────────────────────────────────

    def _api_firewall_verdict(self):
        """GET /api/governance/firewall/latest-verdict — 最新裁决。"""
        verdict_path = DATA_DIR / "firewall" / "latest_verdict.json"
        if not verdict_path.exists():
            return _json_response_data({"ok": False, "error": "not found"})
        try:
            import json as _json
            data = _json.loads(verdict_path.read_text(encoding="utf-8"))
            return _json_response_data(data)
        except Exception as e:
            return _json_response_data({"ok": False, "error": str(e)[:200]})

    def _api_firewall_ml(self):
        """GET /api/governance/firewall/ml-status — ML 训练状态。"""
        ml_path = DATA_DIR / "firewall" / "ml_training" / "baseline.json"
        if not ml_path.exists():
            return _json_response_data({"ok": False, "error": "not found"})
        try:
            import json as _json
            data = _json.loads(ml_path.read_text(encoding="utf-8"))
            return _json_response_data(data)
        except Exception as e:
            return _json_response_data({"ok": False, "error": str(e)[:200]})

    def _api_firewall_coverage(self):
        """GET /api/governance/firewall/stage-coverage — 阶段覆盖。"""
        cov_path = DATA_DIR / "firewall" / "stage_coverage_history.jsonl"
        if not cov_path.exists():
            return _json_response_data({"ok": False, "error": "not found"})
        try:
            import json as _json
            lines = cov_path.read_text(encoding="utf-8", errors="replace").strip().splitlines()
            entries = []
            for line in lines[-30:]:
                line = line.strip()
                if not line:
                    continue
                try:
                    entries.append(_json.loads(line))
                except Exception:
                    continue
            return _json_response_data({"coverage": entries, "count": len(entries)})
        except Exception as e:
            return _json_response_data({"ok": False, "error": str(e)[:200]})

    def _api_firewall_correlation(self):
        """GET /api/governance/firewall/correlation — 检测关联。"""
        corr_path = DATA_DIR / "firewall" / "detection_correlation" / "history.jsonl"
        if not corr_path.exists():
            return _json_response_data({"ok": False, "error": "not found"})
        try:
            import json as _json
            lines = corr_path.read_text(encoding="utf-8", errors="replace").strip().splitlines()
            entries = []
            for line in lines[-30:]:
                line = line.strip()
                if not line:
                    continue
                try:
                    entries.append(_json.loads(line))
                except Exception:
                    continue
            return _json_response_data({"correlations": entries, "count": len(entries)})
        except Exception as e:
            return _json_response_data({"ok": False, "error": str(e)[:200]})

    # ── P5: 历史记录 ──────────────────────────────────────────────

    def _api_gov_history(self):
        """GET /api/governance/history — 治理历史（log_alerts + brief）。"""
        import json as _json
        combined = []
        if LOG_ALERTS_PATH.exists():
            try:
                lines = LOG_ALERTS_PATH.read_text(encoding="utf-8", errors="replace").strip().splitlines()
                for line in lines[-50:]:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        entry = _json.loads(line)
                        combined.append({
                            "id": entry.get("id", str(uuid.uuid4())[:8]),
                            "ts": entry.get("ts", entry.get("timestamp", "")),
                            "type": "alert",
                            "summary": entry.get("title", entry.get("message", ""))[:200],
                        })
                    except Exception:
                        continue
            except OSError:
                pass
        brief_path = DATA_DIR / "governance" / "brief_history.jsonl"
        if brief_path.exists():
            try:
                for line in brief_path.read_text(encoding="utf-8", errors="replace").strip().splitlines():
                    line = line.strip()
                    if not line:
                        continue
                    entry = _json.loads(line)
                    combined.append({
                        "id": entry.get("id", ""),
                        "ts": entry.get("ts", ""),
                        "type": "brief",
                        "summary": (entry.get("summary", "") or "Brief")[:200],
                    })
            except Exception:
                pass
        combined.sort(key=lambda x: x.get("ts", ""), reverse=True)
        return _json_response_data({"history": combined[:100], "count": len(combined)})

    def _api_gov_history_detail(self, entry_id: str):
        """GET /api/governance/history/{id} — 单条详情。"""
        import json as _json
        if LOG_ALERTS_PATH.exists():
            try:
                for line in LOG_ALERTS_PATH.read_text(encoding="utf-8", errors="replace").strip().splitlines():
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        entry = _json.loads(line)
                        eid = entry.get("id", entry.get("_id", ""))
                        if eid == entry_id:
                            return _json_response_data({"entry": entry})
                    except Exception:
                        continue
            except OSError:
                pass
        brief_path = DATA_DIR / "governance" / "brief_history.jsonl"
        if brief_path.exists():
            try:
                for line in brief_path.read_text(encoding="utf-8", errors="replace").strip().splitlines():
                    line = line.strip()
                    if not line:
                        continue
                    entry = _json.loads(line)
                    if entry.get("id") == entry_id:
                        return _json_response_data({"entry": entry})
            except Exception:
                pass
        return _json_response_data({"ok": False, "error": "not found"}, 404)

    def _api_batch_check(self, body: dict | None = None):
        """POST /api/governance/batch-check — 一次性跑所有只读端点。"""
        results = {}
        results["kg_freshness"] = _unwrap_result(self._api_kg_freshness())
        results["kg_staleness"] = _unwrap_result(self._api_kg_staleness())
        results["kg_duplicates"] = _unwrap_result(self._api_kg_duplicates())
        results["kg_contract"] = _unwrap_result(self._api_kg_contract())
        results["vitals_alerts"] = _unwrap_result(self._api_vitals_alerts())
        results["drift_pseudo"] = _unwrap_result(self._api_drift_pseudo())
        results["drift_shadow"] = _unwrap_result(self._api_drift_shadow())
        results["drift_pattern"] = _unwrap_result(self._api_drift_pattern())
        results["firewall_verdict"] = _unwrap_result(self._api_firewall_verdict())
        results["firewall_ml"] = _unwrap_result(self._api_firewall_ml())
        results["firewall_coverage"] = _unwrap_result(self._api_firewall_coverage())
        results["firewall_correlation"] = _unwrap_result(self._api_firewall_correlation())
        results["history"] = _unwrap_result(self._api_gov_history())
        return _json_response_data({"ok": True, "results": results})

    # ── P7: 通知集成 ──────────────────────────────────────────────

    def _api_notify_inbox(self, body: dict | None = None):
        """POST /api/governance/notify-inbox — 写告警到 agent_inbox/pending/。"""
        PENDING_INBOX_DIR.mkdir(parents=True, exist_ok=True)
        now = datetime.now(timezone.utc)
        msg = {
            "id": str(uuid.uuid4())[:8],
            "source": "8099_governance",
            "priority": (body or {}).get("priority", "normal"),
            "title": (body or {}).get("title", "8099 治理告警"),
            "body": (body or {}).get("body", "from /api/governance/notify-inbox"),
            "action_required": (body or {}).get("action_required", "请在 Cursor 中检查"),
            "created_at": now.isoformat().replace("+00:00", "Z"),
            "expires_at": (now + timedelta(hours=24)).isoformat().replace("+00:00", "Z"),
        }
        fname = f"8099_gov_{now.strftime('%Y%m%d_%H%M%S')}_{msg['id']}.json"
        _write_json(PENDING_INBOX_DIR / fname, msg)
        return _json_response_data({"ok": True, "message": "告警已写入 inbox", "id": msg["id"], "filename": fname})


def _unwrap_result(result):
    """将 _json_response_data 返回的 (status, data) 转为纯 data。"""
    if isinstance(result, tuple):
        return result[1]
    return result
