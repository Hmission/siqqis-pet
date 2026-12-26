"""
#711 PatrolChecks — Daemon 巡逻检查函数集

## 位置指针 (WHERE)
  文件: daemon/patrol_impl/_checks.py
  层级: L3 守护进程层 / 巡逻检查
  角色: 37+ 项巡逻检查函数集，覆盖模型健康、索引刷新、SSE连接压力等

## 文档指针 (DOCS)
  SSOT: docs/adr/ADR-0232-canvas-sse-bridge-realtime-execution-status.md
  ADR: ADR-0232 (P5 PATROL-29 SSE连接压力巡检) | ADR-0297 (PATROL-30 子仓tracked完整性巡逻) | ADR-0377 (W2 升格为 repo_pulse 母子仓脉动; W8-E 新增 PATROL-31 尊卑表自检常态调度)

## 心智指针 (COMPASS)
  六维坐标: TR=patrol_checks_chain|CL=daemon|LY=L3守护进程层|CP=patrol|ST=polling|SG=alert
  错误锚点: CP-PATROL-029 SSE runtime-snapshot 端点不可达 | CP-PATROL-030 单执行订阅数超过软限制 | CP-PATROL-031 子仓不可达 | CP-PATROL-032 git 命令不可用 | CP-PATROL-033 子仓无声删除检出

## 上下文锚点 (CONTEXT)
  入口: 由 king_agent_daemon.py 按 offset 调度调用
  出口: 异常写入 inbox 告警
  新增: _patrol_sse_connection_pressure() — PATROL-29 (2026-06-26) | patrol_30_subrepo_worktree_integrity() — PATROL-30 (2026-08-25) | repo_pulse() — ADR-0377 W2 升格 (2026-09-06) | _patrol_repo_registry_health() — PATROL-31 ADR-0377 W8-E (2026-09-07)

---

PATROL 巡逻检查函数集。

从 `daemon/patrol.py` 拆分（ADR-0230 Phase 1，模式A）。
所有函数保持原始接口和语义不变。
"""

from __future__ import annotations

# C11 修复（2026-09-19）：模块级 bootstrap（幂等 · 尽力而为）——独立 import 场景
# （测试/工具）下保证 env 已注入，get_data_root 不静默回退本地路径；
# daemon 主进程已 bootstrap，此处零副作用。
try:
    from utils.env_bootstrap import bootstrap as _env_bootstrap

    _env_bootstrap(verbose=False)
except Exception:  # noqa: BLE001 — bootstrap 尽力而为，失败不阻断巡逻加载
    pass

from ..presence import domain_gate, missing_is_normal

__all__ = [
    '_periodic_model_health_check',
    '_patrol_refresh_indexes',
    '_patrol_offsite_backup',
    '_patrol_module_knowledge_sop',
    '_patrol_doc_sync',
    '_patrol_git_status',
    '_patrol_subconscious_prewarm',
    '_patrol_git_governance',
    '_patrol_git_governance_inner',
    '_periodic_cache_expiry_check',
    '_patrol_chain_health',
    '_format_execution_stability_alert',
    '_patrol_8099_alignment_health',
    '_write_patrol_8099_alignment_alert',
    '_patrol_feedback_health',
    '_patrol_event_health',
    '_patrol_pipeline_health',
    '_patrol_predictive_governance',
    '_periodic_arch_check',
    '_patrol_skill_tree_scan',
    '_patrol_nine_chain_bridge',
    '_patrol_model_usage_anomaly',
    '_patrol_cognitive_distill_trigger',
    '_patrol_git_trigger_aging',
    '_patrol_cip_lock_health',
    '_patrol_session_mind_refresh',
    '_patrol_session_mind_metrics',
    '_patrol_starmap_bidirectional_alignment',
    '_patrol_execution_engine_health',
    '_patrol_sse_connection_pressure',
    'repo_pulse',
    'pulse_one_repo',
    '_patrol_repo_registry_health',
    '_patrol_kg_eval',
    '_patrol_memory_mirror',
    '_patrol_memory_mirror_if_due',
]

import json
import os
import sys
import threading
import time
from datetime import datetime, timedelta, timezone

from daemon import BASE_DIR, DATA_DIR, KING_DIR, _state, logger

_GIT_GOV_LOCK = threading.Lock()

from services.model_usage_context import usage_log_entry_token_total

# ────────────────────────────────────────────────────────────────


def _periodic_model_health_check() -> None:
    """E8: 定时模型健康检查，不可用时写入收件箱告警。"""
    try:
        import subprocess
        result = subprocess.run(
            ["python", str(BASE_DIR / "scripts" / "model_discovery.py"), "--list", "--json"],
            capture_output=True, text=True, cwd=str(BASE_DIR), timeout=30, encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if result.returncode == 0 and result.stdout.strip():
            data = json.loads(result.stdout)
            models = data if isinstance(data, list) else data.get("models", [])
            unhealthy = [m for m in models if m.get("status") not in ("ok", "available", None)]
            if unhealthy:
                logger.warning("模型健康检查：%d 个模型异常", len(unhealthy))
    except Exception as e:
        logger.debug("model health check: %s", e)
    try:
        from services.model_router import probe_circuits_half_open

        probe_circuits_half_open()
    except Exception as e:
        logger.debug("circuit probe: %s", e)


def _patrol_refresh_indexes() -> None:
    """PATROL-1: 索引分级保鲜（2026-11-17 P2 锋利化手术）。

    轻层（doc/code/block/chain/node_registry）：TTL 1200s，仅重建过期目标；
    重层（knowledge_graph）：TTL 7200s，--only graph（单写者管线，派生层同源重建）；
    失败：log_alerts + 大王收件箱（废双层吞错，失败必须可感知）。
    """

    def _stale(fname: str, ttl: int) -> bool:
        f = DATA_DIR / fname
        return (not f.exists()) or (time.time() - f.stat().st_mtime > ttl)

    try:
        light_stale = [t for t, f in _PATROL_LIGHT_TARGETS.items() if _stale(f, _PATROL_LIGHT_TTL)]
        if light_stale:
            failed = []
            for target in light_stale:
                ok, err = _run_build_only(target)
                if ok:
                    logger.info("[PATROL] 轻层索引重建完成: --only %s", target)
                else:
                    failed.append((target, err))
            if failed:
                _emit_refresh_alert("light", "; ".join(f"{t}: {e[:160]}" for t, e in failed))

        heavy_stale = [t for t, f in _PATROL_HEAVY_TARGETS.items() if _stale(f, _PATROL_HEAVY_TTL)]
        if heavy_stale:
            ok, err = _run_build_only("graph")
            if ok:
                logger.info("[PATROL] 重层知识图谱重建完成: --only graph")
            else:
                _emit_refresh_alert("heavy", err)
    except Exception as e:
        _emit_refresh_alert("exception", f"{type(e).__name__}: {e}")
        logger.error("PATROL-1 索引刷新异常: %s", e, exc_info=True)


def _run_build_only(target: str) -> tuple[bool, str]:
    """执行单目标重建（--only <target>），返回 (ok, error_tail)。"""
    import subprocess

    try:
        result = subprocess.run(
            [sys.executable, str(BASE_DIR / "scripts" / "search" / "build_all_indexes.py"), "--only", target],
            capture_output=True, text=True, cwd=str(BASE_DIR), timeout=_PATROL_BUILD_TIMEOUT,
            env={**os.environ, "PYTHONIOENCODING": "utf-8"}, encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired:
        return False, f"--only {target} 超时({_PATROL_BUILD_TIMEOUT}s)"
    if result.returncode != 0:
        return False, (result.stderr or result.stdout or "unknown")[-500:]
    return True, ""


def _emit_patrol_alert(*, kind: str, title: str, body: str, dedup_key: str, action_required: str = "") -> None:
    """巡逻失败告警统一出口：大王收件箱 + log_alerts.jsonl（事件驱动写者）。"""
    try:
        from scripts.agent.agent_inbox_utils import write_message

        write_message(
            source="patrol",
            title=title,
            body=body,
            priority="important",
            action_required=action_required,
            dedup_key=dedup_key,
        )
    except Exception as e:
        logger.error("巡逻告警入箱失败(%s): %s", kind, e)
    try:
        rec = {
            "kind": kind,
            "severity": "error",
            "module": "patrol",
            "title": title,
            "body": body[:800],
            "source": "patrol",
            "writer_kind": "event_driven",
            "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        alerts_path = DATA_DIR / "governance" / "log_alerts.jsonl"
        alerts_path.parent.mkdir(parents=True, exist_ok=True)
        with open(alerts_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except OSError as e:
        logger.error("巡逻告警写 log_alerts 失败(%s): %s", kind, e)


def _emit_refresh_alert(tier: str, detail: str) -> None:
    """PATROL-1 失败告警（包装 → _emit_patrol_alert，语义与 P2 契约一致）。"""
    _emit_patrol_alert(
        kind="PATROL_REFRESH_FAILED",
        title=f"索引刷新失败（{tier} 层）",
        body=f"PATROL-1 分级重建 {tier} 层失败：{detail[:400]}",
        dedup_key=f"patrol_refresh_{tier}",
        action_required="检查 build_all_indexes 主流程与磁盘空间；修复后手动运行对应 --only 目标",
    )


def _patrol_kg_eval() -> None:
    """PATROL-32 / P3 评测闸门: 知识检索 recall 抽查（每 720 cycles ≈ 6h）。

    跑 config/kg_eval_golden.json 全量评测，相对基线回退超容差
    → log_alerts + 大王收件箱（唯一加法：评测闸门）。
    """
    import subprocess

    try:
        result = subprocess.run(
            [sys.executable, str(BASE_DIR / "scripts" / "search" / "kg_eval.py"), "--gate", "--tolerance", "0.05"],
            capture_output=True, text=True, cwd=str(BASE_DIR), timeout=300,
            env={**os.environ, "PYTHONIOENCODING": "utf-8"}, encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if result.returncode == 0:
            logger.info("[PATROL] kg_eval 抽查通过：recall 无回退")
            return
        tail = (result.stdout or result.stderr or "unknown")[-600:]
        _emit_patrol_alert(
            kind="PATROL_KG_EVAL_REGRESSION",
            title="知识检索评测回退（P3 闸门）",
            body=f"kg_eval --gate 退出码 {result.returncode}：{tail[:400]}",
            dedup_key="patrol_kg_eval",
            action_required="运行 python scripts/search/kg_eval.py 查看逐条明细；确认检索链变更是否引入回退；确认为预期变更时再 --update-baseline",
        )
    except Exception as e:
        _emit_patrol_alert(
            kind="PATROL_KG_EVAL_ERROR",
            title="知识检索评测执行异常（P3 闸门）",
            body=f"{type(e).__name__}: {e}",
            dedup_key="patrol_kg_eval_error",
            action_required="检查 kg_eval.py 与金标集可用性",
        )
        logger.error("PATROL-32 kg_eval 异常: %s", e, exc_info=True)


def _classify_memory_audit(result) -> tuple[str, str]:
    """判定记忆索引 audit 证据：ok / truncation / skip / failure + 状态名。

    缺证据（rc=1 + UNKNOWN 或不可解析 JSON）必须是 skip，不能当原生截断成功。
    """
    rc = int(getattr(result, "returncode", -1))
    if rc not in (0, 1):
        return "failure", f"rc={rc}"
    try:
        payload = json.loads((getattr(result, "stdout", "") or "").strip())
    except (ValueError, TypeError):
        return "skip", "UNPARSEABLE"
    if not isinstance(payload, dict):
        return "skip", "UNPARSEABLE"
    status = str(payload.get("status") or "UNKNOWN")
    counts = payload.get("counts") if isinstance(payload.get("counts"), dict) else {}
    truncated = counts.get("truncated_entries") or 0
    if status == "UNKNOWN":
        return "skip", "UNKNOWN"
    if rc == 0:
        return "ok", status
    if status == "OVER_BUDGET" and isinstance(truncated, int) and truncated > 0:
        return "truncation", status
    return "skip", f"{status}:UNEXPECTED_RC1"


def _patrol_memory_mirror_if_due(*, now: float | None = None, force: bool = False) -> dict:
    """PATROL-33 due runner：跨重启持久化 last_attempt，首轮即到期。

    缺状态文件 = 从未跑过 → 当轮执行；未到 6h → skip；失败也写 last_attempt，
    但 heartbeat 摘要保留 failure，提醒下一波人工/巡检处置。
    """
    import tempfile

    path = DATA_DIR / "runtime" / "patrol_memory_mirror_state.json"
    now_ts = time.time() if now is None else now
    last_attempt = None
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
        last_attempt = float(state.get("last_attempt_epoch"))
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        last_attempt = None

    if not force and last_attempt is not None and now_ts - last_attempt < 6 * 3600:
        return {"ran": False, "reason": "not_due", "last_attempt_epoch": last_attempt}

    result = "unknown"
    try:
        _patrol_memory_mirror()
        result = str((_state.get("memory_mirror_summary") or {}).get("result") or "unknown")
    finally:
        payload = {
            "last_attempt_epoch": now_ts,
            "last_attempt_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "last_result": result,
        }
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(prefix=".patrol_memory_mirror.", suffix=".tmp", dir=str(path.parent))
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    json.dump(payload, fh, ensure_ascii=False, indent=2)
                    fh.flush()
                    os.fsync(fh.fileno())
                os.replace(tmp, path)
            finally:
                if os.path.exists(tmp):
                    os.unlink(tmp)
        except OSError as exc:
            logger.error("PATROL-33 状态写入失败: %s", exc)
    return {"ran": True, "result": result, "last_attempt_epoch": now_ts}


def _patrol_memory_mirror() -> None:
    """PATROL-33 / W12 记忆镜像保鲜＋观测（每 720 cycles ≈ 6h）。

    幂等 re-ingest 宿主记忆→9D（保鲜）＋源文件消失的镜像条目软删（代谢）
    ＋ memory_index_budget audit（观测截断）。失败→log_alerts+收件箱。
    共存活架构：原生 owns 索引，9D 只读镜像漏斗捞长尾，本巡逻保镜像新鲜。
    摘要经 _state["memory_mirror_summary"] 交给根 daemon 汇入心跳；未取得计数为 None。
    """
    import subprocess

    summary: dict = {
        "last_run_at": None,
        "result": "failure",
        "ingest_rc": None,
        "audit_rc": None,
        "audit_status": None,
        "host_file_count": None,
        "host_mirror_count": None,
        "source_root_covered": None,
        "source_root_missing": None,
        "source_root_wrong": None,
        "source_file_missing": None,
        "deleted_count": 0,
    }

    def _publish() -> None:
        summary["last_run_at"] = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        _state["memory_mirror_summary"] = dict(summary)

    try:
        ing = subprocess.run(
            [sys.executable, str(BASE_DIR / "scripts" / "agent" / "qoder_memory_importer.py"), "ingest-files"],
            capture_output=True, text=True, cwd=str(BASE_DIR), timeout=300,
            env={**os.environ, "PYTHONIOENCODING": "utf-8"}, encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        summary["ingest_rc"] = ing.returncode
        if ing.returncode != 0:
            _emit_patrol_alert(
                kind="PATROL_MEMORY_MIRROR_INGEST_FAIL",
                title="记忆镜像 re-ingest 失败（W12 保鲜）",
                body=(ing.stdout or ing.stderr or "unknown")[-400:],
                dedup_key="patrol_memory_mirror_ingest",
                action_required="运行 python scripts/agent/qoder_memory_importer.py ingest-files 查因",
            )
        aud = subprocess.run(
            [sys.executable, str(BASE_DIR / "scripts" / "governance" / "memory_index_budget.py"), "audit", "--scope", "project", "--json"],
            capture_output=True, text=True, cwd=str(BASE_DIR), timeout=120,
            env={**os.environ, "PYTHONIOENCODING": "utf-8"}, encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        summary["audit_rc"] = aud.returncode
        audit_outcome, audit_status = _classify_memory_audit(aud)
        summary["audit_status"] = audit_status
        # audit rc=1=截断（原生固有，承认共存不轰炸）；UNKNOWN/不可解析=skip，不是成功
        if audit_outcome == "failure":
            summary["result"] = "failure"
            _emit_patrol_alert(
                kind="PATROL_MEMORY_AUDIT_ERROR",
                title="记忆索引审计执行异常（W12 观测）",
                body=(aud.stdout or aud.stderr or "unknown")[-400:],
                dedup_key="patrol_memory_audit_error",
                action_required="运行 python scripts/governance/memory_index_budget.py audit 查因",
            )
        elif audit_outcome == "skip":
            if ing.returncode == 0:
                summary["result"] = "skip"
            logger.warning("PATROL-33 audit 证据不可用（%s），本轮跳过代谢", audit_status)
        if ing.returncode == 0 and audit_outcome in ("ok", "truncation"):
            # 代谢：宿主源文件消失的镜像条目软删（镜像须如实反映宿主 corpus）
            try:
                from pathlib import Path
                from scripts.agent import nine_d_memory_store as _store
                from scripts.governance.memory_index_budget import resolve_root
                host = resolve_root(scope="project")
                if not host.is_dir():
                    summary["result"] = "skip"
                    _emit_patrol_alert(
                        kind="PATROL_MEMORY_MIRROR_METABOLISM_SKIP",
                        title="记忆镜像代谢跳过（宿主根不是目录）",
                        body=f"宿主记忆根不是目录，跳过源文件代谢: {host}",
                        dedup_key="patrol_memory_mirror_metabolism_skip",
                        action_required="检查 memory_index_budget.resolve_root 与宿主记忆目录",
                    )
                else:
                    try:
                        from scripts.agent.qoder_memory_importer import list_host_memory_files
                        present = {p.name for p in list_host_memory_files(host)}
                    except Exception as me:
                        summary["result"] = "skip"
                        _emit_patrol_alert(
                            kind="PATROL_MEMORY_MIRROR_METABOLISM_SKIP",
                            title="记忆镜像代谢跳过（宿主目录枚举失败）",
                            body=f"宿主记忆目录枚举失败，跳过源文件代谢: {type(me).__name__}: {me}",
                            dedup_key="patrol_memory_mirror_metabolism_skip",
                            action_required="检查宿主记忆目录权限与 I/O 后重试",
                        )
                    else:
                        summary["host_file_count"] = len(present)
                        host_root = host.resolve()
                        to_delete = []
                        host_mirror_count = 0
                        covered = 0
                        missing_root = 0
                        wrong_root = 0
                        source_file_missing = 0
                        offset = 0
                        page_size = 500
                        while True:
                            batch = _store.list_all(limit=page_size, offset=offset)
                            if not batch:
                                break
                            for m in batch:
                                sid = str(m.get("stable_id", ""))
                                if not sid.startswith("host:"):
                                    continue
                                host_mirror_count += 1
                                metadata = m.get("metadata") or {}
                                src = metadata.get("source_file", "")
                                source_root = metadata.get("source_root", "")
                                if not source_root:
                                    missing_root += 1
                                    continue
                                try:
                                    if Path(source_root).resolve() != host_root:
                                        wrong_root += 1
                                        continue
                                except OSError:
                                    wrong_root += 1
                                    continue
                                covered += 1
                                if not src:
                                    source_file_missing += 1
                                    continue
                                if src not in present and not m.get("deleted_at"):
                                    to_delete.append(m["id"])
                            offset += page_size
                        summary["host_mirror_count"] = host_mirror_count
                        summary["source_root_covered"] = covered
                        summary["source_root_missing"] = missing_root
                        summary["source_root_wrong"] = wrong_root
                        summary["source_file_missing"] = source_file_missing
                        summary["deleted_count"] = 0
                        delete_failed = ""
                        for mem_id in to_delete:
                            if not _store.delete(mem_id, soft=True):
                                delete_failed = str(mem_id)
                                break
                            summary["deleted_count"] += 1
                        if delete_failed:
                            summary["result"] = "failure"
                            _emit_patrol_alert(
                                kind="PATROL_MEMORY_MIRROR_METABOLISM_ERROR",
                                title="记忆镜像软删失败（W12 代谢）",
                                body=f"delete returned False for {delete_failed}",
                                dedup_key="patrol_memory_mirror_metabolism_error",
                                action_required="检查 9D 权威存储状态与镜像代谢权限；修复前不得把尝试当已删证据",
                            )
                        else:
                            summary["result"] = "success"
            except Exception as me:
                summary["result"] = "failure"
                _emit_patrol_alert(
                    kind="PATROL_MEMORY_MIRROR_METABOLISM_ERROR",
                    title="记忆镜像代谢异常（W12）",
                    body=f"{type(me).__name__}: {me}",
                    dedup_key="patrol_memory_mirror_metabolism_error",
                    action_required="检查 9D 权威存储状态与镜像代谢权限；修复前不得把异常视为空审计成功",
                )
                logger.error("PATROL-33 镜像代谢异常: %s", me, exc_info=True)
        logger.info("[PATROL] 记忆镜像保鲜＋审计完成（ingest rc=%d audit rc=%d）", ing.returncode, aud.returncode)
    except Exception as e:
        summary["result"] = "failure"
        _emit_patrol_alert(
            kind="PATROL_MEMORY_MIRROR_ERROR",
            title="记忆镜像巡逻执行异常（W12）",
            body=f"{type(e).__name__}: {e}",
            dedup_key="patrol_memory_mirror_error",
            action_required="检查 importer/store/audit 可用性",
        )
        logger.error("PATROL-33 记忆镜像异常: %s", e, exc_info=True)
    finally:
        _publish()


_PATROL_LIGHT_TARGETS = {
    "doc": "doc_index.json",
    "code": "code_index.json",
    "block": "block_index.json",
    "chain": "chain_map.json",
    "node": "node_registry.json",
}
_PATROL_HEAVY_TARGETS = {"graph": "knowledge_graph.json"}
_PATROL_LIGHT_TTL = 1200
_PATROL_HEAVY_TTL = 7200
_PATROL_BUILD_TIMEOUT = 600


def _patrol_module_knowledge_sop() -> None:
    """PATROL-34: 模块知识图谱定时刷新。
    检查 `data/module_knowledge_report.json` 新鲜度：
      - 超过 2 小时 或 registry/chain_map/code_dependency_graph 比报告新 → 重跑 SOP。
    触发条件满足时后台调用 `scripts/platform/module_knowledge_sop.py`。
    """
    try:
        import subprocess
        import time as _t
        report = DATA_DIR / "module_knowledge_report.json"
        upstreams = [
            DATA_DIR / "module_registry.json",
            DATA_DIR / "chain_map.json",
            DATA_DIR / "code_dependency_graph.json",
            DATA_DIR / "module_dependency_graph.json",
        ]
        stale_threshold = 7200
        now = _t.time()
        need_run = False
        if not report.exists():
            need_run = True
        else:
            rmt = report.stat().st_mtime
            if now - rmt > stale_threshold:
                need_run = True
            else:
                for u in upstreams:
                    if u.exists() and u.stat().st_mtime > rmt + 5:
                        need_run = True
                        break
        if not need_run:
            return
        logger.info("[PATROL] module_knowledge SOP 刷新中...")
        result = subprocess.run(
            ["python", str(BASE_DIR / "scripts" / "platform" / "module_knowledge_sop.py")],
            capture_output=True, text=True, cwd=str(BASE_DIR), timeout=120,
            encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if result.returncode in (0, 1):
            logger.info("[PATROL] module_knowledge SOP 完成 (exit=%s)", result.returncode)
        else:
            logger.warning("[PATROL] module_knowledge SOP 异常退出: %s", result.returncode)
    except Exception as e:
        logger.debug("patrol_module_knowledge_sop: %s", e)


def _patrol_doc_sync() -> None:
    """PATROL-2: 文档治理自动同步（relates/README）。
    每 30 分钟检查 docs/ 是否有未同步的变更。
    """
    try:
        import subprocess
        result = subprocess.run(
            ["python", str(BASE_DIR / "scripts" / "governance" / "doc_governance_sync.py")],
            capture_output=True, text=True, cwd=str(BASE_DIR), timeout=30, encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if result.returncode == 0:
            logger.debug("[PATROL] doc_sync 完成")
    except Exception as e:
        logger.debug("patrol_doc_sync: %s", e)


def _patrol_git_status() -> None:
    """PATROL-3: Git 未提交文件监控 + 自动提醒。
    每 60 分钟检查未提交文件数，超阈值写收件箱提醒。
    """
    try:
        import subprocess
        result = subprocess.run(
            ["git", "status", "--porcelain"],
            capture_output=True, text=True, cwd=str(BASE_DIR), timeout=10, encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if result.returncode != 0:
            return
        lines = [l for l in result.stdout.strip().split("\n") if l.strip()]
        count = len(lines)
        if count > 30:
            logger.info("[PATROL] %d 个未提交文件，建议执行 git 治理", count)
            try:
                from scripts.agent.agent_inbox_utils import write_message
                write_message(
                    source="patrol_git",
                    title=f"{count} 个未提交文件待治理",
                    body=f"建议运行 git 治理提交。未提交文件数: {count}",
                    priority="normal",
                    action_required="git_governance",
                    dedup_key="patrol_git_uncommitted",
                )
            except Exception:
                pass
    except Exception as e:
        logger.debug("patrol_git_status: %s", e)


def _patrol_subconscious_prewarm() -> None:
    """PATROL-17: 潜意识启动核预热。

    通过独立子进程周期性刷新 `subconscious.mdc` 与运行态快照，
    让 Cursor 前台在被再次唤醒时读取到最近一次心跳下的身体态。
    """
    try:
        import subprocess

        script = BASE_DIR / "scripts" / "agent" / "subconscious_prewarm.py"
        if not script.exists():
            _state["subconscious_prewarm"] = {
                "status": "missing",
                "updated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            }
            return
        result = subprocess.run(
            [sys.executable, str(script), "--reason", "daemon_heartbeat"],
            capture_output=True,
            text=True,
            # GBK 环境防读线程炸掉导致 stdout=None（2026-08-25 修复 subconscious_prewarm NoneType）
            errors="replace",
            cwd=str(BASE_DIR),
            timeout=120, encoding="utf-8",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        payload = {}
        if (result.stdout or "").strip():
            try:
                payload = json.loads(result.stdout)
            except json.JSONDecodeError:
                payload = {}
        ok = result.returncode == 0 and bool(payload.get("ok", result.returncode == 0))
        summary = {
            "status": "ok" if ok else "degraded",
            "updated_at": str(payload.get("updated_at", "") or datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")),
            "mode": str(payload.get("mode", "") or "unknown"),
            "session_id": str(payload.get("session_id", "") or ""),
            "agent_id": str(payload.get("agent_id", "") or ""),
            "cache_hit": bool(payload.get("cache_hit")),
            "selected_mirror": str(payload.get("selected_mirror", "") or ""),
            "error": str(payload.get("error", "") or ""),
        }
        night_watch = dict(payload.get("night_watch") or {})
        if night_watch:
            summary["night_watch"] = {
                "status": str(night_watch.get("status", "") or ""),
                "sleep_mode": str(night_watch.get("sleep_mode", "") or ""),
                "needs_next_do": bool(night_watch.get("needs_next_do")),
                "next_wake_at": str(night_watch.get("next_wake_at", "") or ""),
            }
        warning_text = str((result.stderr or "").strip()[:160])
        if warning_text:
            summary["warning"] = warning_text
        _state["subconscious_prewarm"] = summary
        if ok:
            logger.debug(
                "[PATROL-17] 启动核预热完成: mode=%s session=%s mirror=%s",
                summary["mode"],
                summary["session_id"] or "-",
                summary["selected_mirror"] or "-",
            )
        else:
            logger.warning(
                "[PATROL-17] 启动核预热异常: %s",
                summary["error"] or summary.get("warning") or "unknown",
            )
    except subprocess.TimeoutExpired:
        _state["subconscious_prewarm"] = {
            "status": "timeout",
            "updated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "error": "timeout_120s",
        }
        logger.warning("[PATROL-17] 启动核预热超时 120s")
    except Exception as e:
        _state["subconscious_prewarm"] = {
            "status": "error",
            "updated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "error": str(e)[:160],
        }
        logger.debug("patrol_subconscious_prewarm: %s", e)


def _patrol_git_governance(trigger_payload: dict | None = None, trigger_path=None) -> bool:
    """PATROL-4: 完整git治理（索引→文档→add→commit→push）。返回是否成功。

    并发保护：同进程内同时只允许一个实例运行（非阻塞，被占用时跳过本次）。
    触发文件应由调用方在调用前删除（king_agent_daemon.py 乐观删除），
    此处 trigger_path 参数保留仅作日志用途，不再执行 unlink。
    """
    if not _GIT_GOV_LOCK.acquire(blocking=False):
        logger.warning("[PATROL-4] git治理已在运行中，跳过本次触发（防并发保护）")
        return False
    try:
        return _patrol_git_governance_inner(trigger_payload, trigger_path)
    finally:
        _GIT_GOV_LOCK.release()


def _patrol_git_governance_inner(trigger_payload: dict | None = None, trigger_path=None) -> bool:
    """PATROL-4 内部实现，由 _patrol_git_governance 持锁后调用。"""
    logger.info("[PATROL-4] 开始git治理")
    try:
        import subprocess
        command = [
            sys.executable,
            str(BASE_DIR / "scripts" / "governance" / "git_governance_async.py"),
            "--auto-message",
        ]
        env = None
        working_directory = str(BASE_DIR)
        if isinstance(trigger_payload, dict) and trigger_payload:
            mode = str(trigger_payload.get("mode") or "worker")
            session_id = str(trigger_payload.get("session_id") or "").strip()
            files = [str(path) for path in (trigger_payload.get("files") or []) if str(path).strip()]
            command.extend(["--mode", mode])
            if session_id:
                command.extend(["--session-id", session_id])
            if files:
                command.append("--files")
                command.extend(files)
            trigger_worktree = str(trigger_payload.get("git_worktree_root") or "").strip()
            if trigger_worktree:
                working_directory = trigger_worktree
            env = {
                **os.environ,
                "SIQQIS_GIT_GOV_MODE": mode,
            }
            if session_id:
                env["DWS_SESSION"] = session_id
        result = subprocess.run(
            command,
            capture_output=True, text=True, timeout=180, cwd=working_directory, env=env, encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if result.returncode == 0:
            logger.info("[PATROL-4] git治理完成")
            # 注意：trigger_path 已由 king_agent_daemon.py 调用方在执行前乐观删除，
            # 此处保留参数仅为兼容旧调用签名，不再重复 unlink。
            return True
        else:
            logger.warning("[PATROL-4] git治理失败: %s", result.stderr[:200])
            return False
    except subprocess.TimeoutExpired:
        logger.error("[PATROL-4] git治理超时180s")
        return False
    except Exception as e:
        logger.error("[PATROL-4] git治理异常: %s", e)
        return False


def _periodic_cache_expiry_check() -> None:
    """E9: 缓存过期检查与自动清理。"""
    try:
        import subprocess
        result = subprocess.run(
            ["python", str(BASE_DIR / "scripts" / "cache_expiry.py"), "--clean", "--ttl", "24"],
            capture_output=True, text=True, cwd=str(BASE_DIR), timeout=15, encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if result.returncode == 0 and result.stdout.strip():
            data = json.loads(result.stdout)
            cleaned = data.get("count", 0)
            if cleaned > 0:
                logger.info("缓存清理：%d 个过期文件", cleaned)
    except Exception as e:
        logger.debug("cache expiry check: %s", e)


def _patrol_chain_health() -> None:
    """PATROL-6: 链路健康巡检 — 调用 governance_health_check --quick，异常时写 inbox。"""
    try:
        import os as _os
        import subprocess
        # C9 trace 归属：daemon 入口显式标记 writer_id，防 trace log 全部聚成 manual
        # 见 SESSION_TECH_DEBT_LEDGER_WIN_0AED8CDE §11（第六班 · writer_id 溯源）
        _env = {**_os.environ, "SIQQIS_WRITER_ID": "daemon_patrol_chain_health"}
        result = subprocess.run(
            [sys.executable, str(BASE_DIR / "scripts" / "governance" / "governance_health_check.py"), "--quick", "--json"],
            capture_output=True, text=True, cwd=str(BASE_DIR), timeout=30, env=_env, encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if result.returncode != 0:
            logger.warning("[PATROL-6] 链路健康检查脚本异常: %s", result.stderr[:200] if result.stderr else "unknown")
            return
        if not result.stdout.strip():
            return
        data = json.loads(result.stdout)
        checks = data.get("checks", [])
        chain_checks = [
            c for c in checks
            if (c.get("check", "").startswith("chain_") or c.get("check") == "pipeline_monitor_health")
            and c.get("status") not in ("pass", "ok")
        ]
        if not chain_checks:
            return
        details = "; ".join(f"{c.get('check', '?')}: {c.get('status', '?')}" for c in chain_checks[:5])
        body = f"以下链路检查未通过: {details}"
        execution_stability = next((c for c in chain_checks if c.get("check") == "chain_execution_stability"), None)
        if execution_stability:
            body = f"{body}\n{_format_execution_stability_alert(execution_stability)}"
        try:
            from scripts.agent.agent_inbox_utils import write_message
            write_message(
                source="patrol_chain_health",
                title="链路健康巡检异常",
                body=body,
                priority="important",
                action_required="governance_health_check",
                dedup_key="patrol_chain_health_alert",
            )
            logger.info("[PATROL-6] 链路异常已写入收件箱: %s", details)
        except Exception:
            pass
    except subprocess.TimeoutExpired:
        logger.debug("[PATROL-6] 链路健康检查超时 30s")
    except Exception as e:
        logger.debug("patrol_chain_health: %s", e)


def _format_execution_stability_alert(check: dict) -> str:
    latest = check.get("latest") or {}
    locks = latest.get("locks") or {}
    active_locks = [name for name in ("confirm", "drift", "sovereignty") if locks.get(name)]
    top_risks = ", ".join(
        str(r) for r in (latest.get("top_risk_labels") or latest.get("top_risks") or [])[:3]
    ) or "无"
    brief = str(latest.get("human_brief", "") or "").strip() or "无"
    selected_mirror = str(latest.get("selected_mirror", "") or "unknown")
    mirror_source = str(latest.get("selected_mirror_source", "") or check.get("source", "unknown"))
    exec_permission = str(latest.get("exec_permission", "") or "unknown")
    lock_text = ",".join(active_locks) if active_locks else "none"
    return (
        "执行稳定性摘要: "
        f"permission={exec_permission}; "
        f"locks={lock_text}; "
        f"mirror={selected_mirror}@{mirror_source}; "
        f"drift_count={check.get('drift_count', 0)}; "
        f"risks={top_risks}; "
        f"brief={brief}"
    )


def _patrol_8099_alignment_health() -> None:
    """PATROL-16: 8099 对齐口径健康巡检。

    检查主文档是否保持“共享内核 + 宿主适配层 + Cursor 保底”口径，
    并验证对齐规范与链路/巡检登记是否齐全。
    """
    try:
        execution_plan = BASE_DIR / "docs" / "platform" / "SIQQIS_DECURSOR_EXECUTION_PLAN.md"
        alignment_spec = BASE_DIR / "docs" / "platform" / "SIQQIS_8099_ALIGNMENT_UPGRADE_SPEC.md"
        chain_map = BASE_DIR / "docs" / "platform" / "SYSTEM_CHAIN_MAP.md"
        patrol_ref = BASE_DIR / "docs" / "platform" / "PATROL_TASKS_REF.md"

        missing = [str(p.relative_to(BASE_DIR)).replace("\\", "/") for p in (execution_plan, alignment_spec, chain_map, patrol_ref) if not p.exists()]
        if missing:
            _write_patrol_8099_alignment_alert(f"关键文档缺失: {', '.join(missing)}")
            return

        plan_text = execution_plan.read_text(encoding="utf-8", errors="ignore")
        chain_text = chain_map.read_text(encoding="utf-8", errors="ignore")
        patrol_text = patrol_ref.read_text(encoding="utf-8", errors="ignore")

        drift_signals = []
        if "共享 `SIQQIS_CORE Runtime Core`" not in plan_text:
            drift_signals.append("主文档缺少共享内核锚点")
        if "Host Adapter" not in plan_text:
            drift_signals.append("主文档缺少宿主适配层锚点")
        if "Cursor 永久保留" not in plan_text and "Cursor 永久保底" not in plan_text:
            drift_signals.append("主文档缺少 Cursor 保底锚点")
        if "GOV-05" not in chain_text:
            drift_signals.append("SYSTEM_CHAIN_MAP 未登记 GOV-05")
        if "PATROL-16" not in patrol_text:
            drift_signals.append("PATROL_TASKS_REF 未登记 PATROL-16")

        if drift_signals:
            _write_patrol_8099_alignment_alert("；".join(drift_signals))
    except Exception as e:
        logger.debug("patrol_8099_alignment_health: %s", e)


def _write_patrol_8099_alignment_alert(detail: str) -> None:
    try:
        from scripts.agent.agent_inbox_utils import write_message
        write_message(
            source="patrol_8099_alignment",
            title="8099 对齐口径巡检异常",
            body=detail[:300],
            priority="important",
            action_required="align_8099_docs",
            dedup_key="patrol_8099_alignment_alert",
        )
        logger.info("[PATROL-16] 已写入收件箱: %s", detail[:120])
    except Exception:
        pass


def _patrol_feedback_health() -> None:
    """PATROL-7: 反馈系统健康巡检。
    每 20 分钟检查：健康分 < 60 或 24h 内有 critical 反馈 → 写入 AI 收件箱告警。
    同时写入系统健康脉冲反馈，确保 feedback_events 有持续数据。
    """
    try:
        import subprocess
        script = BASE_DIR / "siqqis_core" / "src" / "siqqis_core" / "scripts" / "feedback_analyzer.py"
        if not domain_gate(script, label='PATROL-7'):
            return

        # ── 写入系统脉冲反馈（确保 feedback_events 有数据） ──
        try:
            sys.path.insert(0, str(BASE_DIR))
            from siqqis_core.src.siqqis_core.scripts.feedback_analyzer import write_feedback
            write_feedback(
                feedback_type="spot_check",
                severity="info",
                agent_id="patrol",
                summary="系统巡逻脉冲",
                details=f"PATROL-7 健康巡检 at {datetime.now(timezone.utc).isoformat()}",
                source_url="daemon/patrol_impl/_checks.py",
            )
        except Exception:
            pass

        result = subprocess.run(
            [sys.executable, str(script), "health", "--days", "1"],
            capture_output=True,
            text=True,
            cwd=str(BASE_DIR),
            timeout=30, encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if result.returncode != 0 or not result.stdout.strip():
            return
        data = json.loads(result.stdout)
        score = data.get("score", 50.0)
        critical_count = data.get("critical_count", 0)
        recommendation = data.get("recommendation", "")
        should_alert = score < 60 or critical_count > 0
        if should_alert:
            parts = []
            if score < 60:
                parts.append(f"健康分 {score} < 60")
            if critical_count > 0:
                parts.append(f"24h 内 {critical_count} 条 critical 反馈")
            body = "; ".join(parts)
            if recommendation:
                body = f"{body}。建议: {recommendation}"
            try:
                from scripts.agent.agent_inbox_utils import write_message
                write_message(
                    source="patrol_feedback_health",
                    title="反馈系统健康巡检告警",
                    body=body[:200],
                    priority="important",
                    action_required="feedback_review",
                    dedup_key="patrol_feedback_health_alert",
                )
                logger.info("[PATROL-7] 反馈健康告警已写入收件箱: %s", body[:80])
            except Exception:
                pass

        # 记忆健康检查：empty_dimensions > 5 时写入收件箱
        try:
            from scripts.agent.memory_bus import assemble_memory_package
            pkg = assemble_memory_package("patrol", "patrol", env="cursor")
            stats = pkg.get("_stats") or {}
            empty_dims = stats.get("empty_dimensions", 0)
            if empty_dims > 5:
                from scripts.agent.agent_inbox_utils import write_message
                write_message(
                    source="patrol_memory_health",
                    title="九维记忆健康告警",
                    body=f"空维度数 {empty_dims} > 5，建议检查 memory_bus 各维度数据源",
                    priority="normal",
                    dedup_key="patrol_memory_unhealthy",
                )
                logger.info("[PATROL-7] 记忆健康告警已写入收件箱: empty_dimensions=%d", empty_dims)
        except Exception as e:
            logger.debug("patrol_memory_health: %s", e)
    except Exception as e:
        logger.debug("patrol_feedback_health: %s", e)


def _patrol_event_health() -> None:
    """PATROL-8: 事件系统健康巡检。
    每 120 cycles 检查：事件日志文件大小（>100MB 告警）、最近 1h 事件数、错误率。
    异常时写 agent_inbox（source=patrol_event_health）。
    """
    try:
        import subprocess
        script = BASE_DIR / "scripts" / "governance" / "event_health_check.py"
        if not domain_gate(script, label='PATROL-8'):
            return
        result = subprocess.run(
            [sys.executable, str(script)],
            capture_output=True,
            text=True,
            cwd=str(BASE_DIR),
            timeout=30, encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if result.returncode == 1:
            logger.info("[PATROL-8] 事件系统健康巡检发现异常，已写入收件箱")
        elif result.returncode == 2:
            logger.warning("[PATROL-8] 事件健康检查脚本异常: %s", result.stderr[:200] if result.stderr else "unknown")
    except subprocess.TimeoutExpired:
        logger.debug("[PATROL-8] 事件健康检查超时 30s")
    except Exception as e:
        logger.debug("patrol_event_health: %s", e)


def _patrol_pipeline_health() -> None:
    """PATROL-9: Pipeline 健康巡检。
    扫描 data/task_graph/*/graph.json，检查：
    (1) in_progress 任务超过 2h 未更新 → 告警
    (2) failed 任务数 >3 → 告警
    写 agent_inbox（source=patrol_pipeline_health）
    """
    try:
        from pathlib import Path
        task_graph_dir = DATA_DIR / "task_graph"
        if not missing_is_normal(task_graph_dir, label='PATROL-9',
                                          why='任务图目录未创建 = 当前没有进行中/待办任务链（有任务时由 task_graph 写入方建目录），非故障'):
            return
        alerts = []
        for subdir in task_graph_dir.iterdir():
            if not subdir.is_dir():
                continue
            gf = subdir / "graph.json"
            if not gf.exists():
                continue
            try:
                g = json.loads(gf.read_text(encoding="utf-8"))
                if g.get("status") != "active":
                    continue
                tasks = g.get("tasks", [])
                updated_at = g.get("updated_at", "")
                failed_count = sum(1 for t in tasks if t.get("status") == "failed")
                in_progress = [t for t in tasks if t.get("status") == "in_progress"]
                # (2) failed > 3
                if failed_count > 3:
                    alerts.append(f"图谱 {g.get('graph_id', subdir.name)}: {failed_count} 个任务失败")
                # (1) in_progress 超过 2h 未更新
                if in_progress and updated_at:
                    try:
                        from datetime import datetime, timezone, timedelta
                        dt = datetime.fromisoformat(updated_at.replace("Z", "+00:00"))
                        if (datetime.now(timezone.utc) - dt) > timedelta(hours=2):
                            alerts.append(f"图谱 {g.get('graph_id', subdir.name)}: in_progress 任务超过 2h 未更新")
                    except (ValueError, TypeError):
                        pass
            except (json.JSONDecodeError, OSError):
                continue
        if alerts:
            try:
                from scripts.agent.agent_inbox_utils import write_message
                write_message(
                    source="patrol_pipeline_health",
                    title="Pipeline 健康巡检告警",
                    body="; ".join(alerts[:5]),
                    priority="important",
                    dedup_key="patrol_pipeline_health_alert",
                )
                logger.info("[PATROL-9] Pipeline 健康告警已写入收件箱: %s", "; ".join(alerts[:2]))
            except Exception:
                pass
    except Exception as e:
        logger.debug("patrol_pipeline_health: %s", e)


def _patrol_predictive_governance() -> None:
    """PATROL-10: 预见性治理巡检。
    每 480 cycles（约 4 小时）调用 predictive_governance.analyze_trends()，
    对 declining 模块写入 agent_inbox 预警。
    """
    try:
        import subprocess
        script = BASE_DIR / "siqqis_core" / "src" / "siqqis_core" / "scripts" / "predictive_governance.py"
        if not domain_gate(script, label='PATROL-10'):
            return
        result = subprocess.run(
            [sys.executable, str(script), "--days", "7"],
            capture_output=True,
            text=True,
            cwd=str(BASE_DIR),
            timeout=60, encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if result.returncode == 0 and result.stdout.strip():
            data = json.loads(result.stdout)
            declining = data.get("declining_modules", [])
            if declining:
                logger.info("[PATROL-10] 预见性治理: %d 个 declining 模块已写入收件箱", len(declining))
    except subprocess.TimeoutExpired:
        logger.debug("[PATROL-10] 预见性治理超时 60s")
    except Exception as e:
        logger.debug("patrol_predictive_governance: %s", e)


def _periodic_arch_check() -> None:
    """E7-A4: 定时架构一致性检查，违规写入收件箱。"""
    try:
        import subprocess
        result = subprocess.run(
            ["python", str(BASE_DIR / "scripts" / "check_architecture_consistency.py")],
            capture_output=True, text=True, cwd=str(BASE_DIR), timeout=30, encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if result.returncode != 0:
            data = json.loads(result.stdout) if result.stdout.strip() else {}
            violations = data.get("total_violations", 0)
            if violations > 0:
                # ADR-0380 W1：旧写法自拼 pending 目录并写私有 schema（type/status，
                # 无 action_required）→ read_pending 见 action_required 为空即判「纯通知」，
                # 首读就 auto_archived_notification 蒸发。改用唯一入箱出口。
                from scripts.agent.agent_inbox_utils import write_message

                write_message(
                    source="architecture_violation",
                    title=f"架构一致性检查发现 {violations} 个违规",
                    body="\n".join(str(v)[:200] for v in data.get("violations", [])[:5]),
                    priority="important",
                    action_required="修复架构违规或登记豁免",
                    payload={"total_violations": violations},
                )
                logger.warning("架构检查发现 %d 个违规", violations)
    except Exception as e:
        logger.debug("periodic arch check: %s", e)


def _patrol_skill_tree_scan() -> None:
    """PATROL-11: 能力账本全量重扫 + 技能树 v3.0 评分刷新。每 240 cycles（约2小时）执行。

    2026-09-06 评分体检（ADR-0376）补上 N1 环节：旧巡检只跑 skill_tree_scan（N4 评分），
    而 N4 本身不重扫——它只读现成 capability_manifest.json 并回写分数。
    后果：manifest 靠 return hook 的 `changed .py` 事件才重扫，无事件即永远陈旧
    （实测 last_scan=2026-06-08、309 条中 228 条指向母仓不存在的文件，
    技能树 9/12 维度被「产品仓幽灵条目」打成 0-1 分）。重扫实测仅 4.2s。
    """
    try:
        import subprocess
        import sys as _sys
        import os as _os
        _env = {**_os.environ, "PYTHONIOENCODING": "utf-8"}
        scan = subprocess.run(
            [_sys.executable, str(BASE_DIR / "scripts" / "agent" / "capability_scanner.py"), "--full"],
            capture_output=True, text=True, cwd=str(BASE_DIR), timeout=180,
            env=_env, encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if scan.returncode != 0:
            logger.warning(
                "[PATROL] 能力账本重扫失败（技能树将继续用旧 manifest，不静默假装刷新）: %s",
                (scan.stderr or scan.stdout or "")[-300:],
            )
        result = subprocess.run(
            [_sys.executable, str(BASE_DIR / "scripts" / "agent" / "skill_tree_scan.py"), "--daemon"],
            capture_output=True, text=True, cwd=str(BASE_DIR), timeout=120,
            env=_env, encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if result.returncode == 0:
            logger.info("[PATROL] 能力账本重扫 + 技能树 v3.0 评分完成")
        else:
            logger.warning("[PATROL] 技能树扫描失败: %s", result.stderr[-400:] if result.stderr else "unknown")
    except Exception as e:
        # 2026-10-20 W2 血证：本巡逻曾因 _checks.py 模块级没 import subprocess 而抛 NameError，
        # 被这行 debug 吞掉（daemon 日志 INFO 级看不见）→ 技能账本静默停摆 44 天无人报警。
        # 巡逻失败必须至少到 warning：静默失败等于没跑。
        logger.warning("[PATROL-11] 能力账本/技能树刷新异常: %s: %s", type(e).__name__, e)


def _append_score_history(chain_result: dict, bridge_result: dict) -> None:
    """PATROL-12 附表：九链/跨链桥分数时序（2026-09-06 评分体检 ADR-0376）。

    背景：本域此前只有"当前值"无历史序列，任何"趋势表/分数为何变了"都只能靠
    仍存活的 inbox 告警文本倒推。现每小时一条 append-only 快照。
    N/A/覆盖不足的链也落盘（score=null + coverage/n_*），不留空白。
    """
    try:
        from datetime import datetime as _dt

        # 本模块的 KING_DIR 是 king_evolution 根（= _hot_data/data/king_evolution），
        # 不是治理产物根（ADR-0380 W1 前这个名字叫 DATA_ROOT，正是它诱发了 32 处错根拼接）。
        # 九链/桥分数的读侧（collector_pipeline / dashboard_snapshot /
        # build_all_indexes）全部指向**本地** data/governance，写侧必须对齐同一根，
        # 否则又造一个“声明有路、实体永不在”的幻影产物（与“天体仪数据全 0
        # 热根缺层”同族）。失败从 debug 提升为 warning：静默失败等于无时序。
        from utils.storage_roots import get_local_data_root

        hist_path = get_local_data_root() / "governance" / "score_history.jsonl"
        hist_path.parent.mkdir(parents=True, exist_ok=True)
        ts = _dt.now(timezone.utc).isoformat().replace("+00:00", "Z")
        chains = {}
        for key in ("weak_chains", "na_chains", "low_coverage_chains"):
            for c in chain_result.get(key) or []:
                if isinstance(c, dict) and c.get("chain"):
                    chains[c["chain"]] = {
                        "score": c.get("score"),
                        "coverage": c.get("coverage"),
                        "n_scored": c.get("n_scored"),
                        "n_members": c.get("n_members"),
                        "state": key.replace("_chains", ""),
                    }
        bridges = {}
        for b in bridge_result.get("weak_bridges") or []:
            if isinstance(b, dict) and b.get("bridge"):
                bridges[b["bridge"]] = {"score": b.get("health"), "state": "weak"}
        for b in bridge_result.get("skipped_bridges") or []:
            if isinstance(b, dict) and b.get("bridge"):
                bridges[b["bridge"]] = {"score": None, "state": str(b.get("reason") or "skipped")}
        row = {
            "ts": ts,
            "kind": "nine_chain_bridge",
            "chain_status": chain_result.get("status"),
            "bridge_status": bridge_result.get("status"),
            "chains": chains,
            "bridges": bridges,
        }
        with hist_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    except Exception as _he:
        logger.warning("PATROL-12 score_history 写入失败（分数时序会断流）: %s", _he)


def _patrol_nine_chain_bridge() -> None:
    """PATROL-12: 九链 + 跨链桥健康分数巡检。每 120 cycles（约1小时）执行。"""
    try:
        from scripts.governance.governance_health_check import (
            check_nine_chain_scores,
            check_cross_chain_bridge_health,
        )
        policy = json.loads(
            (BASE_DIR / "config" / "governance_policy.json").read_text(encoding="utf-8")
        )

        chain_result = check_nine_chain_scores(policy)
        bridge_result = check_cross_chain_bridge_health(policy)
        _append_score_history(chain_result, bridge_result)

        alerts = []
        # 2026-09-06 评分体检（ADR-0376）：告警文案按三态分别开口——
        # 真低分/断供不在形/覆盖不足不代表，不能全塞进"分数预警"一个口径。
        if chain_result.get("status") in ("fail", "warn"):
            weak = chain_result.get("weak_chains", [])
            na = chain_result.get("na_chains", [])
            low_cov = chain_result.get("low_coverage_chains", [])
            if weak:
                alerts.append(
                    f"九链真低分: {', '.join(c.get('chain', '?') + '=' + str(c.get('score', 0)) for c in weak[:5])}"
                )
            if na:
                _na_txt = ", ".join(
                    "{}({}/{})".format(c.get("chain", "?"), c.get("n_scored"), c.get("n_members")) for c in na[:5]
                )
                alerts.append(f"九链断供/不在形: {_na_txt}")
            if low_cov:
                _cov_txt = ", ".join(
                    "{}={}(cov {:.0%})".format(c.get("chain", "?"), c.get("score"), c.get("coverage"))
                    if isinstance(c.get("coverage"), (int, float))
                    else "{}={}".format(c.get("chain", "?"), c.get("score"))
                    for c in low_cov[:5]
                )
                alerts.append(f"九链覆盖不足不代表: {_cov_txt}")
        if bridge_result.get("status") == "fail":
            weak = bridge_result.get("weak_bridges", [])
            alerts.append(
                f"跨链桥真弱: {', '.join(b.get('bridge', '?') + '=' + str(b.get('health', 0)) for b in weak[:5])}"
            )
        _skipped = bridge_result.get("skipped_bridges") or []
        _oos_bridges = [s for s in _skipped if isinstance(s, dict) and s.get("reason") == "out_of_scope"]
        _blind_bridges = [s for s in _skipped if isinstance(s, dict) and s.get("reason") == "pending_integration"]
        if _oos_bridges:
            alerts.append(f"跨链桥不计分(器官不在母仓): {', '.join(str(b.get('bridge')) for b in _oos_bridges[:5])}")
        if _blind_bridges:
            alerts.append(f"跨链桥断供(端点无探针数据): {', '.join(str(b.get('bridge')) for b in _blind_bridges[:5])}")

        if alerts:
            from scripts.agent.agent_inbox_utils import write_message
            write_message(
                source="patrol_nine_chain_bridge",
                title="九链/跨链桥分数预警",
                body="; ".join(alerts),
                priority="important",
                action_required="检查九链/跨链桥分数，定位低分链路",
                dedup_key="patrol_nine_chain_bridge_alert",
            )
            logger.warning("PATROL-12 九链/跨链桥预警: %s", "; ".join(alerts))
        else:
            logger.info("PATROL-12 九链/跨链桥分数正常")
            try:
                from scripts.agent.agent_inbox_utils import resolve_by_dedup_key
                resolved = resolve_by_dedup_key("patrol_nine_chain_bridge_alert")
                if resolved:
                    logger.info("PATROL-12 已自动解除 %d 条失效告警", resolved)
            except Exception as _e:
                logger.debug("PATROL-12 自动解除告警失败: %s", _e)
    except Exception as e:
        logger.error("PATROL-12 异常: %s", e, exc_info=True)


def _patrol_model_usage_anomaly() -> None:
    """PATROL-14: 模型用量异常检测。每 120 cycles（约1小时）检查。"""
    try:
        usage_path = DATA_DIR / "model_usage_unified.jsonl"
        if not domain_gate(usage_path, label='PATROL-14'):
            return

        cutoff = datetime.now(timezone.utc) - timedelta(hours=1)

        total_tokens = 0
        total_cost = 0.0
        error_count = 0
        call_count = 0

        lines = usage_path.read_text(encoding="utf-8").strip().split("\n")
        for line in lines[-200:]:  # 只看最近 200 条
            if not line.strip():
                continue
            try:
                entry = json.loads(line)
                # 与九链智能链口径对齐：探针/潜意识等可显式排除在健康统计之外。
                if entry.get("chain_health_eligible") is False:
                    continue
                # 兼容历史日志的 ts/tokens 字段，避免迁移窗口内误报。
                ts_str = entry.get("timestamp") or entry.get("ts") or ""
                if ts_str:
                    try:
                        ts = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
                        if ts < cutoff:
                            continue
                    except (ValueError, AttributeError):
                        pass
                call_count += 1
                total_tokens += usage_log_entry_token_total(entry)
                total_cost += entry.get("cost", 0.0)
                if (
                    entry.get("success") is False
                    or entry.get("status") == "error"
                    or bool(entry.get("error"))
                ):
                    # 2026-09-19 口径修复：配置类失败（key 未配置 / API 配置中心实体缺失）
                    # 属"预期性配置欠账"而非模型服务健康故障——不计模型错误率
                    # （否则未配置的 provider 一旦被探测，错误率必虚高；09-18 79% 误报血证）。
                    _err_text = str(entry.get("error") or "")
                    if "API key not configured" in _err_text or "配置中心实体缺失" in _err_text:
                        continue
                    error_count += 1
            except json.JSONDecodeError:
                continue

        alerts = []
        if call_count > 0:
            error_rate = error_count / call_count * 100
            if error_rate > 20:
                alerts.append(f"模型错误率 {error_rate:.0f}% ({error_count}/{call_count})")
            if total_cost > 5.0:
                alerts.append(f"1h 成本 ${total_cost:.2f}")
            if total_tokens > 500000:
                alerts.append(f"1h tokens {total_tokens:,}")

        if alerts:
            from scripts.agent.agent_inbox_utils import write_message
            write_message(
                source="patrol_model_usage",
                title="模型用量异常",
                body="; ".join(alerts),
                priority="important",
                action_required="检查模型调用日志，排查异常",
                dedup_key="patrol_model_usage_anomaly",
            )
            logger.warning("PATROL-14 模型用量异常: %s", "; ".join(alerts))
        else:
            logger.debug("PATROL-14 模型用量正常 (calls=%d, cost=$%.2f)", call_count, total_cost)
    except Exception as e:
        logger.error("PATROL-14 异常: %s", e, exc_info=True)


def _patrol_cognitive_distill_trigger() -> None:
    """PATROL-18: 认知蒸馏草案生成（仅 drafts/，quiet_hours 外低频）。"""
    try:
        import subprocess

        script = BASE_DIR / "scripts" / "hooks" / "distill_trigger_safe.py"
        if not domain_gate(script, label='PATROL-18·distill_trigger'):
            return
        result = subprocess.run(
            [sys.executable, str(script)],
            capture_output=True,
            text=True,
            cwd=str(BASE_DIR),
            timeout=360, encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if result.returncode != 0:
            logger.debug(
                "[PATROL-18] distill 触发非零退出: %s",
                (result.stderr or result.stdout or "")[:200],
            )
        else:
            logger.info("[PATROL-18] cognitive_distill 安全触发完成")
    except subprocess.TimeoutExpired:
        logger.warning("[PATROL-18] distill 触发超时 360s")
    except Exception as e:
        logger.debug("patrol_cognitive_distill_trigger: %s", e)


def _patrol_git_trigger_aging() -> None:
    """PATROL-15: 检测 git 治理 trigger 文件是否超龄未消费。每 20 cycles（约10分钟）检查。

    注意：DATA_DIR 走 utils.storage_roots.get_data_root()，可能指向 NAS。
    测试若以 tmp_path 隔离，必须同时 monkeypatch BASE_DIR 与 DATA_DIR（以及 KING_DIR，
    它是热根 _hot_data/data/king_evolution，同样不受 BASE_DIR 影响），
    否则只改 BASE_DIR 而数据根仍指向真实盘，将造成"半模拟"缺口。
    参考 pitfall EXP-GOV-006（其判据别名表须与 daemon/__init__.py 的根绑定同步）。
    """
    try:
        # ADR-0380 W2：这里原本拼的是 KING_DIR（热根 king_evolution），而写者
        # （scripts/agent/agent_router_governance_helpers.py:119,131）与消费者
        # （king_agent_daemon.py:442-444）都用 BASE_DIR/data/governance/triggers ——
        # 三处两样，于是这条「trigger 超龄」巡检 15 天里没见过一个 trigger。
        # 收口方向：跟着现役两方走，不另立第四个出口，也不把控制面握手文件搬去 NAS。
        triggers_dir = BASE_DIR / "data" / "governance" / "triggers"
        trigger_paths = list(triggers_dir.glob("*.json")) if triggers_dir.is_dir() else []
        legacy_trigger = BASE_DIR / "data" / "governance" / "trigger_git_governance.json"
        if legacy_trigger.exists():
            trigger_paths.append(legacy_trigger)
        for trigger_path in trigger_paths:
            trigger_data = json.loads(trigger_path.read_text(encoding="utf-8"))
            triggered_at = trigger_data.get("triggered_at", "")
            if not triggered_at:
                continue

            from datetime import datetime, timezone
            try:
                trigger_dt = datetime.fromisoformat(triggered_at.replace("Z", "+00:00"))
            except (ValueError, AttributeError):
                continue

            age_seconds = (datetime.now(timezone.utc) - trigger_dt).total_seconds()
            if age_seconds > 600:  # 10 分钟未消费
                from scripts.agent.agent_inbox_utils import write_message
                session_id = trigger_data.get("session_id", "legacy")
                write_message(
                    source="patrol_git_trigger_aging",
                    title=f"git 治理 trigger 超龄 ({int(age_seconds)}s)",
                    body=f"{trigger_path.name} 写入于 {triggered_at}，session: {session_id}，来源: {trigger_data.get('source', '?')}，已超过 10 分钟未被 daemon 消费",
                    priority="important",
                    action_required="检查 daemon 是否在运行，或手动执行 git_governance_async.py",
                    dedup_key=f"patrol_git_trigger_aging_{session_id}",
                )
                logger.warning("PATROL-15 git trigger 超龄 %ds (%s)", int(age_seconds), trigger_path.name)
    except Exception as e:
        logger.error("PATROL-15 异常: %s", e, exc_info=True)


def _patrol_cip_lock_health() -> None:
    """PATROL-23：CIP 锁健康度巡检。

    W3-1 把 ``chain_logger._cip_write_lock`` 升级为 OS advisory lock
    （Windows msvcrt / POSIX fcntl），消除 ``cip_lock_degraded`` 回退路径。
    本巡检扫 ``data/chain_logs/*.jsonl``，统计 24h / 7d / all 三窗内带
    ``extra.cip_lock_degraded=True`` 条目的计数/占比，写
    ``data/governance/cip_lock_health.json``；24h 超阈值由脚本自写告警。

    排班：每 240 cycles（约 2h），偏移 ``cycle % 240 == 180``。原错开对象 PATROL-22
    已随业务分域移交 onetake-mvp（ADR-0380 W2）；本巡检是母仓自己域内的活链，
    落点缺失会经 ``daemon.presence.domain_gate`` 出声，不再静默。
    """
    try:
        import subprocess
        import sys as _sys
        script_path = BASE_DIR / "scripts" / "governance" / "cip_lock_health_monitor.py"
        if not domain_gate(script_path, label="PATROL-23"):
            return
        proc = subprocess.run(
            [_sys.executable, str(script_path)],
            capture_output=True,
            text=True,
            timeout=30,
            cwd=str(BASE_DIR), encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode != 0:
            logger.warning("PATROL-23 CIP 锁健康度巡检异常: %s", (proc.stderr or proc.stdout)[:200])
            return
        report_path = DATA_DIR / "governance" / "cip_lock_health.json"
        if not domain_gate(report_path, label='PATROL-23'):
            return
        report = json.loads(report_path.read_text(encoding="utf-8"))
        w24 = (report.get("windows") or {}).get("24h") or {}
        logger.info(
            "PATROL-23 CIP 锁健康度：24h degraded=%d/%d ratio=%s status=%s",
            int(w24.get("degraded") or 0),
            int(w24.get("total") or 0),
            w24.get("ratio"),
            report.get("status"),
        )
    except Exception as e:  # noqa: BLE001
        logger.error("PATROL-23 异常: %s", e, exc_info=True)


def _patrol_session_mind_refresh() -> None:
    """PATROL-35: 节流刷新 active_snapshot（约 5min cycle，内置 4.5min 本地节流）。

    自愈通道（补丁 A1）：检测到 snapshot freshness ∈ {stale, epoch_drift} 时
    **立即重写**，绕过 4.5min 节流——不等你。

    规则：
    - quiet hours 跳过
    - agent_state 近 5min 无触碰视为非活跃，跳过
    - 读当前 snapshot；若 stale/epoch_drift/missing → 立即写（trigger=patrol_heal）
    - 否则走 4.5min 节流路径（trigger=patrol）
    """
    try:
        from daemon.quiet_hours import is_quiet_hours_active, load_quiet_hours_config

        qh_cfg = load_quiet_hours_config()
        if is_quiet_hours_active(qh_cfg):
            return
    except Exception:
        pass

    # 与 scripts/agent/session_mind_snapshot 的 ROOT/data 对齐（此处刻意用 BASE_DIR/data
    # 而非 DATA_DIR：后者可能是 NAS 根，与 session_mind_snapshot 的仓库根不一致）
    agent_state = BASE_DIR / "data" / "agent_state.json"
    if not domain_gate(agent_state, label='session_mind_refresh'):
        return
    try:
        now = time.time()
        mtime = agent_state.stat().st_mtime
        if now - mtime > 300:
            return
    except OSError:
        return

    last_path = BASE_DIR / "data" / "session_context" / ".last_refresh_ts"
    snap_path = BASE_DIR / "data" / "session_context" / "active_snapshot.json"

    # 自愈判定：snapshot 不健康就别等节流
    heal_needed = False
    try:
        if not snap_path.exists():
            heal_needed = True
        else:
            snap = json.loads(snap_path.read_text(encoding="utf-8"))
            fresh = str(snap.get("freshness", "") or "")
            if fresh in ("stale", "epoch_drift") or not fresh:
                heal_needed = True
    except (OSError, json.JSONDecodeError):
        heal_needed = True

    # 健康分支：走 4.5min 节流
    if not heal_needed:
        try:
            now = time.time()
            if last_path.exists():
                last = float(last_path.read_text(encoding="utf-8").strip() or "0")
                if now - last < 270:
                    return
        except (OSError, ValueError):
            pass

    try:
        from scripts.agent.session_mind_snapshot import write_snapshot

        trig = "patrol_heal" if heal_needed else "patrol"
        write_snapshot(refresh_bridge=True, trigger=trig)
        try:
            last_path.parent.mkdir(parents=True, exist_ok=True)
            last_path.write_text(str(time.time()), encoding="utf-8")
        except OSError:
            pass
        if heal_needed:
            logger.info("[PATROL] session_mind 自愈触发（stale/drift/missing）")
        else:
            logger.debug("[PATROL] session_mind active_snapshot 已节流刷新")
    except Exception as e:  # noqa: BLE001
        logger.debug("patrol_session_mind_refresh: %s", e)


def _patrol_session_mind_metrics() -> None:
    """PATROL-36: 每小时聚合 session_mind_events.jsonl → data/governance/session_mind_metrics.json。

    提供下钻命中率、续杯触发率、epoch 翻页数、patrol 自愈率等观测面板。
    """
    try:
        from daemon.quiet_hours import is_quiet_hours_active, load_quiet_hours_config

        qh_cfg = load_quiet_hours_config()
        if is_quiet_hours_active(qh_cfg):
            return
    except Exception:
        pass
    try:
        from scripts.agent.session_mind_metrics import write_report

        report = write_report(window_hours=24)
        logger.debug(
            "[PATROL] session_mind 指标 rollup: events=%s drill_hit=%s heal=%s",
            report.get("events_in_window"),
            report.get("drill_down_hit_rate"),
            report.get("patrol_heal_rate"),
        )
    except Exception as e:  # noqa: BLE001
        logger.debug("patrol_session_mind_metrics: %s", e)


def _patrol_starmap_bidirectional_alignment() -> None:
    """PATROL-27: 星图双向对齐（能力↔观测↔文档/信号）。

    每 480 cycles（约 4h）、偏移 ``cycle % 480 == 360``。运行
    ``siqqis_core/src/siqqis_core/scripts/governance/check_starmap_bidirectional_alignment.py``，
    读 ``data/governance/starmap_alignment_report.json``；``total_drifts>0`` 时写收件箱并
    尝试 ``evolution_lineage.ingest_starmap_alignment_report``。
    """
    try:
        import subprocess
        import sys as _sys

        script = (
            BASE_DIR / "siqqis_core" / "src" / "siqqis_core" / "scripts" / "governance" / "check_starmap_bidirectional_alignment.py"
        )
        if not domain_gate(script, label='PATROL-27'):
            return
        # ADR-0402 U1：对账前必须先真重建图。旧路径日频只写 manifest 从不调 builder，
        # 对账器读冻结 nodes.jsonl 自比 → 漂移恒 0（假绿）。builder 幂等零 LLM，可每轮跑。
        builder = BASE_DIR / "scripts" / "governance" / "build_starmap_projection.py"
        try:
            b = subprocess.run([_sys.executable, str(builder)], capture_output=True, text=True,
                               cwd=str(BASE_DIR), timeout=180, encoding="utf-8", errors="replace",
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if b.returncode != 0:
                logger.error("[PATROL-27] builder rc=%s: %s", b.returncode, (b.stderr or "")[-200:])
        except Exception as e:  # noqa: BLE001
            logger.error("[PATROL-27] builder 异常: %s", e)
        # 新鲜度闸：图数据 mtime 落后 manifest 超 24h → 红（过程新鲜≠数据新鲜）
        try:
            nodes_p = BASE_DIR / "data" / "starmap" / "nodes.jsonl"
            man_p = BASE_DIR / "config" / "capability_manifest.json"
            if nodes_p.exists() and man_p.exists():
                lag_h = (man_p.stat().st_mtime - nodes_p.stat().st_mtime) / 3600
                if lag_h > 24:
                    from scripts.agent.agent_inbox_utils import write_message
                    write_message(source="patrol_starmap_alignment",
                                  title="星图数据陈旧（builder 未真重建）",
                                  body=f"nodes.jsonl 落后 manifest {lag_h:.0f}h",
                                  priority="important", action_required="rebuild_starmap",
                                  dedup_key="patrol_starmap_stale_alert")
        except Exception:  # noqa: BLE001
            pass
        env = {**os.environ, "SIQQIS_WRITER_ID": "daemon_patrol_starmap_alignment"}
        proc = subprocess.run(
            [_sys.executable, str(script)],
            capture_output=True,
            text=True,
            cwd=str(BASE_DIR),
            timeout=120,
            env=env, encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode != 0:
            logger.warning(
                "[PATROL-27] starmap check rc=%s err=%s",
                proc.returncode,
                (proc.stderr or proc.stdout or "")[:200],
            )
        report_path = DATA_DIR / "governance" / "starmap_alignment_report.json"
        if not domain_gate(report_path, label='PATROL-27'):
            return
        data = json.loads(report_path.read_text(encoding="utf-8"))
        total = int(data.get("total_drifts") or 0)
        try:
            from scripts.agent import evolution_lineage as _el

            _el.ingest_starmap_alignment_report(data)
        except Exception:
            logger.debug("ingest_starmap_alignment_report skipped", exc_info=False)
        if total <= 0:
            return
        body = json.dumps(data.get("counts") or {}, ensure_ascii=False)
        try:
            from scripts.agent.agent_inbox_utils import write_message

            write_message(
                source="patrol_starmap_alignment",
                title="星图双向对齐巡检：存在漂移",
                body=f"total_drifts={total} counts={body}",
                priority="normal",
                action_required="review_starmap_alignment_report",
                dedup_key="patrol_starmap_alignment_drift",
            )
            logger.info("[PATROL-27] 星图漂移已通知: total_drifts=%s", total)
        except Exception:
            pass
    except Exception as e:  # noqa: BLE001
        logger.debug("patrol_starmap_bidirectional_alignment: %s", e)


def _probe_frpc_nssm_state() -> dict:
    """frpc 服务态探活（NSSM 为唯一真源，W4）。

    NSSM 缺失（`scripts/ops/nssm_path.get_nssm` 抛 FileNotFoundError）时返回
    `state=unknown / reason=nssm_missing`：**不回落** PID 文件或 tasklist —— 那会把
    "探测能力缺失"叙述成 stopped（假故障）或 running（假活），两者都不是真值。
    其它异常同样记 unknown + reason，不吞成 stopped。
    """
    name = "frpc-reverse-proxy"
    try:
        from scripts.ops.nssm_path import run_nssm

        proc = run_nssm(["status", "onetake-frpc"], timeout=10)
    except FileNotFoundError:
        return {"name": name, "state": "unknown", "reason": "nssm_missing"}
    except Exception as exc:  # noqa: BLE001 — 探针异常必须显名，不许静默降级
        return {"name": name, "state": "unknown", "reason": f"nssm_probe_error:{type(exc).__name__}"}
    state = "running" if "SERVICE_RUNNING" in (proc.stdout or "") else "stopped"
    return {"name": name, "state": state}


def _patrol_execution_engine_health() -> None:
    """PATROL-28: 执行引擎健康巡检。

    每 120 cycles（约 1h）探 6 个 worker/服务的 PID + heartbeat：
      - execution-worker（NSSM 托管）
      - video-task-worker
      - background-scheduler
      - health-monitor-worker
      - startup-recovery-worker
      - frpc-reverse-proxy（NSSM 托管）

    探测方式：
      - NSSM 托管（execution-worker / frpc）：直接读 runtime_health 下的 PID + heartbeat
      - 非 NSSM（video-task / scheduler / health-monitor / startup-recovery）：
        通过各 manager 的 get_xxx_status() 函数
      - 任一 running=False 或 fresh=False → 写 agent_inbox daily dedup 告警。
    """
    try:
        import importlib
        from typing import Any as _Any, Dict as _Dict

        targets: list[_Dict[str, _Any]] = []

        # 1) execution-worker — NSSM 托管，沿用 execution_worker_manager 的 list_workers
        try:
            from services.execution_worker_manager import get_execution_worker_status
            ew_status = get_execution_worker_status()
            for w in ew_status.get("workers", []):
                targets.append({
                    "name": f"execution-worker/{w.get('worker_id','?')}",
                    "pid": w.get("pid"),
                    "pid_alive": w.get("pid_alive"),
                    "heartbeat_fresh": w.get("heartbeat_fresh"),
                    "heartbeat_age_seconds": w.get("heartbeat_age_seconds"),
                    "state": "running" if (w.get("pid_alive") and w.get("heartbeat_fresh")) else "stopped",
                })
        except Exception:
            targets.append({"name": "execution-worker", "state": "unknown", "error": "import_failed"})

        # 2) video-task-worker
        try:
            from services.video_task_worker_manager import get_video_task_worker_status
            s = get_video_task_worker_status()
            targets.append({
                "name": "video-task-worker",
                "pid": s.get("pid"),
                "pid_alive": s.get("pid_alive"),
                "heartbeat_fresh": s.get("heartbeat_fresh"),
                "heartbeat_age_seconds": s.get("heartbeat_age_seconds"),
                "state": s.get("state", "unknown"),
            })
        except Exception:
            targets.append({"name": "video-task-worker", "state": "unknown", "error": "import_failed"})

        # 3) background-scheduler
        try:
            from services.background_scheduler_manager import get_background_scheduler_status
            s = get_background_scheduler_status()
            targets.append({
                "name": "background-scheduler",
                "pid": s.get("pid"),
                "pid_alive": s.get("pid_alive"),
                "heartbeat_fresh": s.get("heartbeat_fresh"),
                "heartbeat_age_seconds": s.get("heartbeat_age_seconds"),
                "active_task_count": s.get("active_task_count", 0),
                "state": s.get("state", "unknown"),
            })
        except Exception:
            targets.append({"name": "background-scheduler", "state": "unknown", "error": "import_failed"})

        # 4) health-monitor-worker
        try:
            from services.health_monitor_manager import get_health_monitor_status
            s = get_health_monitor_status()
            targets.append({
                "name": "health-monitor-worker",
                "pid": s.get("pid"),
                "pid_alive": s.get("pid_alive"),
                "heartbeat_fresh": s.get("heartbeat_fresh"),
                "heartbeat_age_seconds": s.get("heartbeat_age_seconds"),
                "state": s.get("state", "unknown"),
            })
        except Exception:
            targets.append({"name": "health-monitor-worker", "state": "unknown", "error": "import_failed"})

        # 5) startup-recovery-worker
        try:
            from services.startup_recovery_manager import get_startup_recovery_status
            s = get_startup_recovery_status()
            targets.append({
                "name": "startup-recovery-worker",
                "pid": s.get("pid"),
                "pid_alive": s.get("pid_alive"),
                "heartbeat_fresh": s.get("heartbeat_fresh"),
                "heartbeat_age_seconds": s.get("heartbeat_age_seconds"),
                "state": s.get("state", "unknown"),
            })
        except Exception:
            targets.append({"name": "startup-recovery-worker", "state": "unknown", "error": "import_failed"})

        # 6) frpc-reverse-proxy — NSSM 探活（SSOT: scripts/ops/nssm_path.py）
        targets.append(_probe_frpc_nssm_state())

        # —— 表驱动过滤（风险审计 R2，2026-09-06）——
        # config/deployed_services.json 是部署形态 SSOT：未部署≠故障，静默跳过；
        # 未登记项保守照巡并在告警尾注提醒补登记（防漏巡）。
        try:
            _svc_tbl = json.loads((BASE_DIR / "config" / "deployed_services.json").read_text(encoding="utf-8")).get("services", {})
        except Exception:
            _svc_tbl = {}

        def _lookup_svc(tname: str):
            head = str(tname).split("/")[0]
            cand = (head, head.replace("-", "_"))
            for k in _svc_tbl:
                if k in cand or k.replace("_", "-") == head:
                    return _svc_tbl[k]
            return None

        kept, skipped_undeployed, unregistered = [], [], []
        for t in targets:
            rec = _lookup_svc(t.get("name", ""))
            if rec is None:
                unregistered.append(str(t.get("name")))
                kept.append(t)
            elif rec.get("deployed", True):
                kept.append(t)
            else:
                skipped_undeployed.append(str(t.get("name")))
        targets = kept

        # —— 判定与告警 ——
        _HEALTHY_STATES = {"running", "inprocess"}
        unhealthy = [
            t for t in targets
            if t.get("state") not in _HEALTHY_STATES
        ]
        unknown_count = sum(1 for t in targets if t.get("state") == "unknown")

        if unhealthy:
            from scripts.agent.agent_inbox_utils import write_message
            preview = "; ".join(
                f"{t['name']}={t.get('state')}"
                for t in unhealthy[:8]
            )
            tail = ""
            if unregistered:
                tail = f"（未登记部署形态表，请补 config/deployed_services.json：{', '.join(unregistered[:6])}）"
            write_message(
                source="patrol_execution_engine_health",
                title=f"执行引擎健康告警：{len(unhealthy)} 个 worker 异常",
                body=(
                    f"在册 {len(targets)} 个目标中 {len(unhealthy)} 个不健康（含 {unknown_count} 个 unknown）"
                    f"，未部署跳过 {len(skipped_undeployed)} 个。详情：{preview}{tail}"
                ),
                priority="important",
                action_required="检查在册 worker 管理器和 NSSM 服务，手动启动缺失 worker；确属不部署的登记 deployed=false",
                dedup_key="patrol_execution_engine",
            )
            logger.warning("PATROL-28 执行引擎健康告警：%d 异常 / %d unknown / 跳过未部署 %d",
                           len(unhealthy), unknown_count, len(skipped_undeployed))
        else:
            logger.debug("PATROL-28 执行引擎健康正常：在册 %d 目全活，跳过未部署 %d", len(targets), len(skipped_undeployed))
    except Exception as e:
        logger.error("PATROL-28 执行引擎健康巡检异常: %s", e, exc_info=True)


def _patrol_sse_connection_pressure() -> None:
    """PATROL-29 / ADR-0232 P5: SSE 连接压力巡检。

    查询 lab 服务的 SSE runtime-snapshot 端点，
    在单执行订阅数超过软限制或总连接数异常时告警。

    告警条件：
      - 任何 execution_id 的 active_connections >= soft_limit → important
      - 总活跃连接数 > 20 → important（连接泄漏）
    """
    try:
        import http.client
        import json

        # 通过 nginx 代理查询（绕过端口差异）
        conn = http.client.HTTPConnection("127.0.0.1", 80, timeout=10)
        conn.request("GET", "/api/execution-stream/runtime-snapshot")
        resp = conn.getresponse()
        if resp.status != 200:
            logger.warning("PATROL-29 SSE runtime-snapshot 查询失败: HTTP %s", resp.status)
            conn.close()
            return
        body = resp.read().decode("utf-8")
        conn.close()
        data = json.loads(body)
    except Exception as e:
        logger.debug("PATROL-29 SSE runtime-snapshot 查询异常: %s", e)
        return

    active_connections: dict[str, int] = data.get("active_connections", {})
    soft_limit: int = data.get("soft_limit", 6)
    overloaded: dict[str, int] = data.get("overloaded_executions", {})

    total = sum(active_connections.values())
    total_threshold = 20

    alerts: list[str] = []
    if overloaded:
        preview = "; ".join(f"{eid}={cnt}" for eid, cnt in list(overloaded.items())[:5])
        alerts.append(
            f"{len(overloaded)} 个 execution 超过软限制({soft_limit}): {preview}"
        )
    if total > total_threshold:
        alerts.append(f"总 SSE 连接数 {total} > 阈值 {total_threshold}，可能存在连接泄漏")

    if alerts:
        from scripts.agent.agent_inbox_utils import write_message
        write_message(
            source="patrol_sse_connection_pressure",
            title=f"SSE 连接压力告警: total={total}, overloaded={len(overloaded)}",
            body="; ".join(alerts),
            priority="important",
            action_required="检查 SSE 订阅者数量，排查连接泄漏或异常高频订阅",
            dedup_key="patrol_sse_pressure",
        )
        logger.warning("PATROL-29 SSE 连接压力告警: %s", "; ".join(alerts))
    else:
        logger.debug("PATROL-29 SSE 连接压力正常: total=%s, overloaded=0", total)

# ────────────────────────────────────────────────────────────────
# repo_pulse (ADR-0297 PATROL-30 → ADR-0377 W2 升格): 母子仓脉动 — 母仓全局 × 分身自治
# 黑盒看门狗：只读子仓 git 三态 + 分身自愿 export + 声明过的端口，只报警不代修。
# 与 PATROL-30 的关键差别：健康也要留痕。没异常 ≠ 没记录（v1 只写异常，导致
# “子仓健康”与“子仓不行到达/不被巡逻”在运行时同形）。
# 两个产物各管一件事：
#   repo_pulse.jsonl               正向面 — 每仓每轮一行（含 healthy）
#   patrol_30_subrepo_integrity.jsonl 异常面 — 只装事故（ADR-0297 原语义不变）
# ────────────────────────────────────────────────────────────────

_PULSE_REGISTRY = BASE_DIR / "config" / "repo_registry.json"
_PULSE_REPORT = BASE_DIR / "data" / "patrol" / "patrol_30_subrepo_integrity.jsonl"
_PULSE_STATE = BASE_DIR / "data" / "patrol" / "repo_pulse_state.json"
_PULSE_LOG = BASE_DIR / "data" / "patrol" / "repo_pulse.jsonl"
_PULSE_ALERT_THRESHOLD = 3      # 连续异常周期数 → 升级心跳告警（沿用 ADR-0297 阈值）
_PULSE_GIT_RETRIES = 3
_PULSE_GIT_TIMEOUT = 30
_PULSE_SAMPLE_LIMIT = 20
_PULSE_REPO_BUDGET = 60.0       # 单仓整轮观测预算（秒）：超时也要写清楚，不许静默丢仓
_PULSE_GLOBAL_BUDGET = 180.0   # 本轮脉动总预算（秒）：daemon 单线程，用尽后剩下仓记 not_observed_budget
_PULSE_EXPORT_MAX_BYTES = 262144
_PULSE_REGISTRY_SCHEMA = "siqqis_core.repo_registry.v3"


def _pulse_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _pulse_load_registry() -> tuple:
    """读连仓唯一真源。缺失/损坏/非 v2 → 报错开声，不再像 v1 那样“降级返回空清单继续跑”。

    返回 (repos, ignore, err, meta)；meta 携 export_contract / patrol 等全局声明。
    拒收 v1 是故意的：两份仓表无声并存 = 母仓以为自己在看 A 表实际在看 B 表。
    """
    try:
        data = json.loads(_PULSE_REGISTRY.read_text(encoding="utf-8"))
    except Exception as e:
        return [], [], f"repo_registry.json 读取失败: {type(e).__name__}: {e}", {}
    if str(data.get("schema") or "") != _PULSE_REGISTRY_SCHEMA:
        return [], [], (f"repo_registry.json schema={data.get('schema')!r} 非 {_PULSE_REGISTRY_SCHEMA}"
                        "（拒收旧表，避免两份仓清单无声并存）"), {}
    repos = [r for r in data.get("repos") or []
             if isinstance(r, dict) and r.get("path") and r.get("id")]
    ignore = [i.get("path") for i in data.get("ignore") or [] if isinstance(i, dict) and i.get("path")]
    return repos, ignore, "", data


def _pulse_run_git(repo: str, args, timeout: int = _PULSE_GIT_TIMEOUT, retries: int = _PULSE_GIT_RETRIES) -> tuple:
    """黑盒 git 调用：subprocess 数组参数直启 git，禁 shell（沙箱/环境血证）；失败三重试。

    返回 (returncode, stdout)。returncode != 0 表示 git 不可用（沙箱/环境问题）。
    retries=1 用于“合法失败”类探测（如无 upstream 的 ahead/behind），避免三重试白等 3 倍超时。
    """
    import subprocess as _sp
    last_err = ""
    for attempt in range(1, max(1, retries) + 1):
        try:
            proc = _sp.run(
                ["git", "-C", repo, *args],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=timeout, shell=False,
                creationflags=getattr(_sp, "CREATE_NO_WINDOW", 0),
            )
            if proc.returncode == 0:
                return 0, proc.stdout
            last_err = f"rc={proc.returncode}: {(proc.stderr or '').strip()[:200]}"
        except (_sp.TimeoutExpired, OSError) as e:
            last_err = str(e)[:200]
        if attempt < retries:
            time.sleep(attempt)  # 1s / 2s 退避
    return 1, last_err


def _pulse_append(path: Path, entry: dict, *, source: str = "repo_pulse") -> None:
    """追加写一行 jsonl（正向面与异常面共用）。

    source 必须跟着调用方走：写失败日志里的名字要是固定成 repo_pulse，
    别的巡逻踩了同一个写盘 helper 就会被归因到隔壁身上（取证时找错人）。
    """
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError as e:
        logger.error("%s 写入失败(%s): %s", source, path.name, e)


def _pulse_load_state() -> dict:
    try:
        if _PULSE_STATE.exists():
            return json.loads(_PULSE_STATE.read_text(encoding="utf-8"))
    except Exception:
        pass
    return {"repos": {}}


def _pulse_save_state(state: dict) -> None:
    try:
        _PULSE_STATE.parent.mkdir(parents=True, exist_ok=True)
        tmp = _PULSE_STATE.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, _PULSE_STATE)
    except OSError as e:
        logger.error("repo_pulse 状态写入失败: %s", e)


def _pulse_send_inbox_alert(repo: str, count: int, consecutive: int, sample, acked: int = 0) -> None:
    """连续异常升级：inbox 告警（对表 PATROL-29 告警先例）。

    `acked` 只用来把话说完整：告警的是“未定性的 N 个”，大王得知道后面还有
    “已定性的 M 个”被排除了，否则同一仓的告警数字从上轮的 54 默默变成 2 会看着像“修好了”。
    """
    try:
        from scripts.agent.agent_inbox_utils import write_message
        tail = f"；另有 {acked} 个已定性豁免（不计入本告警，见注册表 silent_delete_ack）" if acked else ""
        write_message(
            source="repo_pulse",
            title=f"子仓无声删除持续告警: {repo} ({count} 文件, 连续 {consecutive} 周期)",
            body="; ".join(sample[:5]) + "; 修复指引: git -C " + repo + " restore -- <paths>" + tail,
            priority="important",
            action_required=f"通知子仓分身自查并 git restore 恢复（母仓不代修）; repo={repo}, count={count}",
            dedup_key=f"patrol30_silent_{repo}",
        )
    except Exception as e:
        logger.debug("repo_pulse inbox 告警发送异常: %s", e)


def _pulse_probe_port(host: str, port, timeout: float = 0.5) -> str:
    """TCP 连通探测（不开 HTTP、不启进程、不依赖子仓代码）：open|closed|invalid。"""
    import socket

    try:
        p = int(port)
    except (TypeError, ValueError):
        return "invalid"
    try:
        with socket.create_connection((host, p), timeout=timeout):
            return "open"
    except OSError:
        return "closed"


def _pulse_port_owner(port, repos) -> str:
    """这个端口实际由谁在听 —— 按注册表路径反查监听进程的归属（只读，不连 HTTP）。

    血证（2026-09-06 W6）：onetake-mvp 声明了 king-daemon-8099，而 8099 此刻是
    母仓自己的 king_agent_daemon.py（cwd=<母仓>）在听。只探 TCP 通不通，就会把
    具身的进程当成肢体的健康 —— 铁律 2 不只防“肢体红混进具身分”，也得防“具身的
    东西被当成肢体的东西”：两者都是假信号，后者还会让肢体矩阵报出漂亮的假健康。
    返回：注册表 id / unregistered（听的人不在表里）/ no_listener / unknown:原因。
    """
    try:
        pnum = int(port)
    except (TypeError, ValueError):
        return "invalid"
    try:
        import psutil
    except ImportError:
        return "unknown:psutil_missing"
    index = []
    for r in repos or []:
        pfx = str(r.get("path") or "").replace("\\", "/").rstrip("/").lower()
        if pfx:
            index.append((pfx, str(r.get("id") or "")))
    index.sort(key=lambda kv: -len(kv[0]))          # 最长前缀优先：子仓不该被判成父目录那个仓
    try:
        conns = psutil.net_connections(kind="tcp")
    except Exception as e:  # noqa: BLE001 — 探不到归属就明说，不拿“开着”当“是他的”
        return f"unknown:{type(e).__name__}"
    pids = {c.pid for c in conns
            if c.status == psutil.CONN_LISTEN and c.laddr and c.laddr.port == pnum and c.pid}
    if not pids:
        return "no_listener"
    owners = set()
    for pid in sorted(pids):
        try:
            pr = psutil.Process(pid)
            cwd = str(pr.cwd() or "").replace("\\", "/").rstrip("/").lower()
        except Exception:  # noqa: BLE001 — 进程读不到（权限/已退出）本身是一种事实
            owners.add("unreadable")
            continue
        # 只拿 cwd 做「路径段边界」匹配，不把命令行文本纳进归属判定（2026-09-06 复查修正）：
        # 旧写法是 `(cwd + " " + cmdline) 里包含某仓路径` 就算它的人，两处都会误归属 ——
        # 一是 `f:/siqqis_core` 能命中 `f:/siqqis_core_limb/...` 这种同前缀不同仓；二是母仓 daemon 的命令行
        # 常带肢体重建/引擎路径，最长前缀排序会把端口判给「命令行里提过的最长那条」而非真 owner。
        # 铁律 2 防的是跨仓错账，宁可退到 unregistered（显式未知），也不拿一个猜出来的仓名下结论。
        rid = ""
        for pfx, cand in index:                      # index 已按最长前缀降序，先匹到的是最精确的
            if cwd == pfx or cwd.startswith(pfx + "/"):
                rid = cand
                break
        owners.add(rid or "unregistered")
    return "|".join(sorted(owners))


def _export_clip(v, n: int):
    """分身写什么都能卡住长度：母仓产物不能被一份 export 正文灌掉。"""
    if isinstance(v, str):
        return v if len(v) <= n else v[:n] + "…"
    return v


def _export_cap(value, *, max_items: int, max_str_len: int, max_depth: int = 4,
                depth: int = 0, path: str = "") -> tuple[object, int]:
    if depth > max_depth:
        return "<max_depth>", 1
    if isinstance(value, str):
        clipped = _export_clip(value, max_str_len)
        return clipped, int(len(clipped) > max_str_len)
    if isinstance(value, list):
        out = []
        dropped = max(0, len(value) - max_items)
        for index, item in enumerate(value[:max_items]):
            child, child_dropped = _export_cap(
                item, max_items=max_items, max_str_len=max_str_len, max_depth=max_depth,
                depth=depth + 1, path=f"{path}[{index}]",
            )
            out.append(child)
            dropped += child_dropped
        return out, dropped
    if isinstance(value, dict):
        out = {}
        items = list(value.items())
        dropped = max(0, len(items) - max_items)
        for key, item in items[:max_items]:
            safe_key = _export_clip(str(key), max_str_len)
            child, child_dropped = _export_cap(
                item, max_items=max_items, max_str_len=max_str_len, max_depth=max_depth,
                depth=depth + 1, path=f"{path}.{safe_key}",
            )
            out[safe_key] = child
            dropped += child_dropped
        return out, dropped
    if value is None or isinstance(value, (int, float, bool)):
        return value, 0
    return f"<{type(value).__name__}>", 1


def _export_project(data: dict, cfg: dict, contract: dict) -> dict:
    """白名单投影（ADR-0377 W5）：只摄声明过的字段，所有嵌套层均受限。"""
    wl = [str(x) for x in (contract.get("whitelist") or [])]
    required = [str(x) for x in (contract.get("required_fields") or [])]
    if not wl or not required:
        return {"state": "export_contract_invalid", "reason": "whitelist_or_required_empty"}
    try:
        max_items = max(1, int(contract.get("max_items") or 20))
    except (TypeError, ValueError):
        max_items = 20
    try:
        max_str = max(1, int(contract.get("max_str_len") or 120))
    except (TypeError, ValueError):
        max_str = 120

    keys = [str(k) for k in data]
    missing = [k for k in required if k not in data
               or (isinstance(data.get(k), str) and not str(data.get(k)).strip())]
    extra = [k for k in keys if k not in wl]
    declared_rid = str(data.get("repo_id") or "")
    out = {"state": "export_ok", "schema": str(data.get("schema") or ""),
           "fields": sorted(k for k in wl if k != "schema" and k in data), "extra_fields": extra}
    if missing:
        return {"state": "export_missing_required", "schema": str(data.get("schema") or ""),
                "missing_fields": missing, "extra_fields": extra}
    if declared_rid != str(cfg.get("id") or ""):
        return {"state": "export_repo_mismatch", "declared_repo_id": _export_clip(declared_rid, max_str),
                "expected_repo_id": str(cfg.get("id") or ""), "extra_fields": extra}

    from scripts.governance.export_siqqis_core_substatus import validate_learning_methods, validate_learning_privacy
    from utils.repo_identity import load_registry

    registered_repo_ids = {
        str(row.get("id") or "") for row in load_registry().get("repos") or []
        if isinstance(row, dict) and row.get("id")
    }
    proj: dict = {}
    for k in wl:
        if k == "schema" or k not in data:
            continue
        value = data.get(k)
        if k == "learning":
            if not isinstance(value, dict):
                out["learning_rejected"] = ["learning: 必须是对象"]
                continue
            privacy_errors = validate_learning_privacy(value)
            if privacy_errors:
                out["learning_rejected"] = privacy_errors
                continue
            accepted, _ = validate_learning_methods(
                value, repo_id=declared_rid, registered_repo_ids=registered_repo_ids,
                max_items=max_items, max_str_len=max_str,
            )
            invalid_methods = []
            raw_methods = value.get("methods")
            if isinstance(raw_methods, list):
                for index, raw in enumerate(raw_methods[:max_items]):
                    _, errors = validate_learning_methods(
                        {"methods": [raw]}, repo_id=declared_rid,
                        registered_repo_ids=registered_repo_ids,
                        max_items=max_items, max_str_len=max_str,
                    )
                    if errors:
                        invalid_methods.append({"index": index, "reason": errors[0]})
                if len(raw_methods) > max_items:
                    invalid_methods.append({"index": max_items, "reason": "learning.methods: 超过数量上限"})
            elif "methods" in value:
                invalid_methods.append({"index": None, "reason": "learning.methods: 必须是数组"})
            learning = {
                key: item for key, item in value.items()
                if key not in {"methods", "invalid_methods"}
            }
            learning, dropped = _export_cap(
                learning, max_items=max_items, max_str_len=max_str,
            )
            invalid_capacity = max(0, max_items - 1)
            invalid_dropped = max(0, len(invalid_methods) - invalid_capacity)
            invalid_methods = invalid_methods[:invalid_capacity]
            combined = {"methods": accepted, "invalid_methods": invalid_methods}
            if isinstance(learning, dict):
                combined.update(learning)
            dropped += invalid_dropped
            proj[k] = combined
            if dropped:
                proj[k + "_truncated"] = dropped
        else:
            projected, dropped = _export_cap(value, max_items=max_items, max_str_len=max_str)
            proj[k] = projected
            if dropped:
                proj[k + "_truncated"] = dropped
    out["substatus"] = proj
    return out


def _pulse_read_export(cfg: dict, contract: dict, *, observe_methods: bool = True) -> dict:
    """只读注册表声明的那一个文件名（仓根直属），不爬子仓目录、不读其它内容。

    分身自愿 export = ADR-0297「禁读子仓文件内容」的唯一授权例外：写不写由分身决定，
    写哪个文件由注册表声明，母仓只认这一份。缺失/过期都不算故障，也不算健康。
    新鲜度优先用分身自报的 pulse_at（“你以为你多新”），自报不可解才退回文件 mtime。
    """
    from pathlib import Path

    fname = str(cfg.get("status_export") or "").strip()
    if not fname:
        return {"state": "export_not_declared"}
    if "/" in fname or "\\" in fname or ".." in fname:
        return {"state": "export_path_invalid", "reason": "只允许仓根直属文件名"}
    p = Path(str(cfg.get("path") or "")) / fname
    if not p.is_file():
        return {"state": "export_missing"}
    try:
        size = p.stat().st_size
    except OSError as e:
        return {"state": "export_unreadable", "reason": str(e)[:120]}
    try:
        max_bytes = int(contract.get("max_bytes") or _PULSE_EXPORT_MAX_BYTES)
    except (TypeError, ValueError):
        max_bytes = _PULSE_EXPORT_MAX_BYTES
    if size > max_bytes:
        return {"state": "export_too_large", "size": size, "max_bytes": max_bytes}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception as e:
        return {"state": "export_unparseable", "reason": f"{type(e).__name__}: {str(e)[:120]}"}
    if not isinstance(data, dict):
        return {"state": "export_not_object", "got": type(data).__name__}
    want = str(contract.get("schema") or "")
    got = str(data.get("schema") or "")
    if want and got != want:
        # 伪造/陈旧版本一律拒读，不“猜个相近版本接着用”
        return {"state": "export_schema_mismatch", "declared": got, "expected": want}
    out = _export_project(data, cfg, contract)
    try:
        out["file_age_hours"] = round((time.time() - p.stat().st_mtime) / 3600.0, 1)
    except OSError:
        pass
    self_age = None
    pulse_at = str(data.get("pulse_at") or "")
    try:
        t = datetime.fromisoformat(pulse_at.replace("Z", "+00:00"))
        if t.tzinfo is None:
            t = t.replace(tzinfo=timezone.utc)
        self_age = (datetime.now(timezone.utc) - t).total_seconds() / 3600.0
        out["self_reported_age_hours"] = round(self_age, 1)
    except (TypeError, ValueError):
        if pulse_at:
            out["pulse_at_unparseable"] = _export_clip(pulse_at, 40)
    try:
        max_age = float(contract.get("max_age_hours") or 24)
        out["max_age_hours"] = max_age
        age = self_age if self_age is not None else out.get("file_age_hours")
        if age is not None:
            # 不论新陈都写清“这个年龄是从哪来的”：面板只在 stale 时才标，就会把
            # “按 mtime 判的新鲜”说成“按分身自报时刻判的”，那也是一句不准的话。
            out["age_basis"] = "pulse_at" if self_age is not None else "file_mtime"
        if age is not None and age > max_age:
            out["state"] = "export_stale"
    except (TypeError, ValueError):
        pass
    if observe_methods and out.get("state") == "export_ok":
        learning = (out.get("substatus") or {}).get("learning")
        methods = learning.get("methods") if isinstance(learning, dict) else None
        if isinstance(methods, list) and methods:
            try:
                from scripts.agent.method_absorption import observe_export_methods

                observation = observe_export_methods(
                    str(cfg.get("id") or ""), methods,
                    evidence_refs=[f"repo_pulse:{cfg.get('id')}:{pulse_at}"[:120]],
                )
                out["method_observation"] = {
                    "recorded": int(observation.get("recorded") or 0),
                    "status": "partial" if observation.get("error") else "ok",
                    "reason": str(observation.get("error") or "candidate_observation_complete"),
                }
            except Exception as e:  # noqa: BLE001 — 账本故障不得把可读 export 变成假故障
                out["method_observation"] = {
                    "recorded": 0, "status": "partial",
                    "reason": f"method_observation_failed:{type(e).__name__}",
                }
    return out


def _pulse_services(cfg: dict) -> dict:
    """full 档才采；走 psutil 只读枚举（禁裸调 nssm，AGENTS §8）。

    血证（ADR-0377 W6 取证实测）：psutil 7.2.2 的 WindowsService.as_dict() 不接字段名参数，
    旧写法 svc.as_dict(["name","status"]) 对**每一个**服务都抛 TypeError，又被内层
    `except Exception: continue` 静默吞掉 → matched 永远为空，等于把「本机的服务」
    全报成「未安装」。那是一种最难查的假信号：接口没报错，结论全错。
    改直取 svc.name()/svc.status()，并把读失败的个数当事实回写：读不到 ≠ 没装。

    可见性定性（实测）：当前注册表里没有肢体开 tier=full、也没人声明 services，所以这条路径
    今天在生产里打不到——病灶属**潜伏**（谁一开 full 档就踩），不是「已经给大王看过错数」。
    """
    names = [str(s).strip() for s in (cfg.get("services") or []) if str(s).strip()]
    if not names:
        return {"state": "not_declared"}
    try:
        import psutil
    except ImportError:
        return {"state": "not_probeable", "reason": "psutil 不可用"}
    want = {n.lower(): n for n in names}
    found: dict = {}
    seen = read_failed = 0
    try:
        for svc in psutil.win_service_iter():
            seen += 1
            try:
                nm = str(svc.name() or "")
                st = str(svc.status() or "?")
            except Exception:  # noqa: BLE001 — 单个服务读不动不能拖死整轮
                read_failed += 1
                continue
            hit = want.get(nm.lower())
            if hit:
                found[hit] = st
    except Exception as e:  # noqa: BLE001 — 枚举本身失败必须开声，不得退化成「都没装」
        return {"state": "probe_failed", "reason": f"{type(e).__name__}: {str(e)[:120]}",
                "matched": found, "services_scanned": seen}
    if seen == 0:
        return {"state": "probe_failed", "reason": "服务枚举返回 0 条（权限或 API 变更）→ 不下「都没装」的结论"}
    out = {"state": "ok", "matched": found,
           "not_found": [n for n in names if n not in found],
           "services_scanned": seen}
    if read_failed:
        out["read_failed"] = read_failed   # 其中多少个服务读不动：计入而不是当成不存在
    return out


def _pulse_split_ack(silent, ack):
    """按注册表里的「已定性豁免」把删除分成豁免 / 仍异常两堆（ADR-0379）。

    为什么不自动识别搬迁：ADR-0297 §2.5 禁读子仓文件内容 → 母仓没资格自己判定
    「这个删除是搬家还是丢了」。子仓有自己的治理逻辑与留痕方式（如 LLM_Local 的
    SIQQIS_LINK.md），母仓去猜 = 越权。唯一诚实的通道是：查清后在母仓侧记一笔
    带证据、带复核期的定性账，本函数只做「照账豁免」，不做推断。

    三条硬约束（缺一条这个豁免就会腐化成永久消音）：
      ① 只豁免声明过的前缀，前缀外一律算异常（新删除不会被旧账护住）；
      ② 必须带 verified 证据，空口豁免不认；
      ③ 超 review_after 整条失效并重新报警（定性有有效期）。

    返回 (acked, unacked, note)；note 非空 = 豁未生效的原因（要开声，不得默默失效）。
    """
    silent = list(silent or [])
    if not silent:
        return [], [], ""
    if not isinstance(ack, dict) or not ack:
        return [], silent, ""
    prefixes = [str(p).replace("\\", "/") for p in (ack.get("prefixes") or []) if str(p).strip()]
    evidence = str(ack.get("verified") or "").strip()
    if not prefixes or not evidence:
        return [], silent, "silent_delete_ack 缺 prefixes 或 verified 证据 → 不生效（空口豁免=自己给自己消音）"
    review = str(ack.get("review_after") or "").strip()
    if not review:
        return [], silent, "silent_delete_ack 缺 review_after → 不生效（无复核期的豁免等于永久消音）"
    try:
        exp = datetime.fromisoformat(review.replace("Z", "+00:00"))
    except ValueError:
        return [], silent, f"silent_delete_ack.review_after 不可解析({review[:20]}) → 不生效"
    if exp.tzinfo is None:
        exp = exp.replace(tzinfo=timezone.utc)
    if datetime.now(timezone.utc) > exp:
        return [], silent, f"silent_delete_ack 已过复核期({review}) → 整条失效，重新报警"
    hit = tuple(prefixes)
    acked = [p for p in silent if p.replace("\\", "/").startswith(hit)]
    unacked = [p for p in silent if not p.replace("\\", "/").startswith(hit)]
    return acked, unacked, ""


def _pulse_apply_ack(entry: dict, cfg: dict, silent_all: list) -> list:
    """把「未暂存的删除」按定性账拆分，并回写 entry.git 的观测字段。返回仍算异常的那批。

    为什么拆成独立函数（而不是内联在 _pulse_collect 里）：这段判据直接决定
    「哪些删除会刷到大王收件箱」，必须能被不依赖真实 git 仓的单测钉住。

    豁免面恒写（只要仓里声明了账）：只在命中时才写字段，会让面板在 0 命中时
    把「有账且账仍成立」看成「根本没有账」，定性就只能翻注册表才知道。
    """
    ack = cfg.get("silent_delete_ack")
    acked, silent, note = _pulse_split_ack(silent_all, ack)
    entry["git"]["silent_delete_count"] = len(silent)
    entry["git"]["silent_sample"] = silent[:_PULSE_SAMPLE_LIMIT]
    if isinstance(ack, dict) and ack:
        entry["git"]["acked_delete_count"] = len(acked)
        entry["git"]["acked_sample"] = acked[:_PULSE_SAMPLE_LIMIT]
        entry["git"]["ack_kind"] = str(ack.get("kind") or "")
        entry["git"]["ack_review_after"] = str(ack.get("review_after") or "")
    if note:
        entry["git"]["ack_note"] = note
    return silent


def _pulse_collect(cfg: dict, contract: dict, deadline: float, repos=None, *, observe_methods: bool = True) -> dict:
    """单仓一轮观测：git 三态（所有档）+ export/端口（light 及以上）+ 服务（full）。

    无声删除检测逐字沿用 ADR-0297：index 有磁盘无 差 已暂存删除 = 无声删除。
    超预算不静默丢仓：拿不到的字段写 skipped_budget，status=budget_exceeded。
    """
    from pathlib import Path

    repo = str(cfg.get("path") or "")
    entry = {
        "repo_id": cfg.get("id"), "repo": repo, "role": cfg.get("role"),
        "tier": str(cfg.get("tier") or "passive"), "vcs": cfg.get("vcs") or "git",
        "observed_at": _pulse_now_iso(), "status": "clean", "git": {}, "signals": {},
    }
    if not repo or not Path(repo).exists():
        entry["status"] = "unreachable"
        return entry

    # 1) 无声删除（ADR-0297 原检测链）
    ok, deleted_out = _pulse_run_git(repo, ["ls-files", "--deleted", "-z"])
    if ok != 0:
        entry["status"] = "git_failed"
        entry["error"] = deleted_out
        return entry
    deleted = [p for p in deleted_out.split("\0") if p]
    ok2, staged_out = _pulse_run_git(repo, ["diff", "--cached", "--name-only", "--diff-filter=D", "-z"])
    if ok2 != 0:
        entry["status"] = "git_failed"
        entry["error"] = staged_out
        return entry
    staged = {p for p in staged_out.split("\0") if p}
    silent_all = [p for p in deleted if p not in staged]
    # 已定性豁免（ADR-0379）：分身自己整批搬走且母仓已核实的，不再当事故刷大王收件箱
    silent = _pulse_apply_ack(entry, cfg, silent_all)
    entry["git"]["staged_delete_count"] = len(staged)

    # 2) git 三态（passive 也要 — 这是 ADR-0297 唯一授权的最小面）
    for key, args, retries in (
        ("branch", ["branch", "--show-current"], _PULSE_GIT_RETRIES),
        ("head", ["rev-parse", "--short", "HEAD"], _PULSE_GIT_RETRIES),
        ("porcelain_count", ["status", "--porcelain"], 1),
        ("ahead_behind", ["rev-list", "--left-right", "--count", "@{u}...HEAD"], 1),
    ):
        if time.monotonic() > deadline:
            entry["git"][key] = "skipped_budget"
            entry["status"] = "budget_exceeded"
            continue
        rc, out = _pulse_run_git(repo, args, timeout=20, retries=retries)
        if key == "porcelain_count":
            entry["git"][key] = len([l for l in out.splitlines() if l.strip()]) if rc == 0 else "probe_failed"
        elif key == "ahead_behind":
            # 无 upstream 是合法状态不是故障：记字面量，不三重试
            entry["git"][key] = out.strip().replace("\t", "/") if rc == 0 else "no_upstream"
        else:
            entry["git"][key] = out.strip() if rc == 0 else "probe_failed"

    # 3) tier 驱动的附加信号
    tier = entry["tier"]
    if tier in ("light", "full"):
        entry["signals"]["export"] = _pulse_read_export(
            cfg, contract, observe_methods=observe_methods,
        )
        ports = {}
        for ep in cfg.get("endpoints") or []:
            name = str(ep.get("name") or ep.get("port"))
            # 缺省 = 要探；只有显式写了 false/0 才不探（初版把 None 也归入不探，导致整列端点静默不采）
            if str(ep.get("probe", True)).lower() in ("false", "0"):
                ports[name] = "not_probed"
                continue
            st = _pulse_probe_port("127.0.0.1", ep.get("port"))
            if st == "open":
                # 端口开着不等于“是这个仓的服务”：得看谁在听
                owner = _pulse_port_owner(ep.get("port"), repos)
                if owner and owner != str(cfg.get("id") or ""):
                    st = f"open_but_owned_by:{owner}"
            ports[name] = st
        entry["signals"]["ports"] = ports or "none_declared"
    else:
        entry["signals"]["export"] = {"state": "not_in_tier"}
        entry["signals"]["ports"] = "not_in_tier"
    entry["signals"]["services"] = _pulse_services(cfg) if tier == "full" else "not_in_tier"

    if silent and entry["status"] == "clean":
        entry["status"] = "silent_delete"
    return entry


def repo_pulse(dry_run: bool = False) -> dict:
    """母子仓脉动（ADR-0297 PATROL-30 → ADR-0377 W2 升格）：母仓全局 × 分身自治。

    与 PATROL-30 的关键差别是「健康也要留痕」（v1 只写异常，导致“子仓健康”与
    “子仓不行到达/根本没被巡逻”在运行时同形）：
      • 正向面 data/patrol/repo_pulse.jsonl — 每个肢体每轮必落一行（含 clean），带 observed_at
      • 状态面 repo_pulse_state.json — 为**全部**登记仓记 last_status/last_observed_at（不只是异常仓）
      • 覆盖度 repos_expected / repos_observed / coverage_gap — “少了哪个仓”本身就是一个发现
    异常面沿用 ADR-0297：silent_delete/unreachable/git_failed 写 patrol_30_subrepo_integrity.jsonl；
    无声删除连续 3 周期 → 心跳 _state['patrol30_heartbeat_alert'].subrepo_integrity_alert + inbox 升级
    （心跳字段名不改：它是 ADR-0297 已公开产物契约的一部分）；恢复即清零。

    边界（ADR-0297 §2.5）：只读 git 三态 + 分身自愿 export（只读注册表声明的那一个文件）
    + 已声明端口 TCP；禁止爬子仓文件内容、禁止执行子仓脚本、禁止代修（只附 git restore 指引）。
    dry_run=True：全量检测但不写任何文件/不置心跳/不发 inbox（验收与内测走查用）。

    子仓只报警不越权（ADR-0379）：无声删除的判据是「index 有磁盘无且未暂存」，这个
    判据分不出“丢了”与“分身自己整批搬走但没提交”——后者在子仓自有治理里是正常事。
    所以母仓不自己判“搬家”，只按已登记的定性账（注册表 repos[].silent_delete_ack）豁免：
    前缀外新删除照常报警，超复核期整条失效重新报警。血证：LLM_Local 被以 54 文件连续
    41 周期刷屏，实际 52 个早在 2026-04-28 整批搬进子仓自己的 _legacy_siqqis_core_backup/ 并留了
    说明，只有 2 个根级文件是真异常。
    """
    t0 = time.monotonic()
    summary = {"patrol": "repo_pulse", "dry_run": dry_run, "observed_at": _pulse_now_iso(),
               "repos": [], "silent_found": 0, "alerts": {}, "status_counts": {}}
    repos, ignore, reg_err, meta = _pulse_load_registry()
    if reg_err:
        summary["registry_error"] = reg_err
        logger.error("repo_pulse %s（本轮不巡检，但已开声）", reg_err)
        if not dry_run:
            _pulse_append(_PULSE_REPORT, {"kind": "registry_unavailable", "error": reg_err,
                                          "detected_at": _pulse_now_iso()})
            _state["repo_pulse_registry_error"] = reg_err
        return summary
    if not dry_run:
        _state.pop("repo_pulse_registry_error", None)

    contract = meta.get("export_contract") or {}
    threshold = int((meta.get("patrol") or {}).get("alert_consecutive") or _PULSE_ALERT_THRESHOLD)
    all_limbs = [c for c in repos if str(c.get("role") or "") != "mother"]
    # ignore 白名单 = 故意不观测，不能反过来被算成 coverage_gap（故意不看 ≠ 漏看）
    limbs = [c for c in all_limbs if c.get("path") not in ignore]
    state = {} if dry_run else _pulse_load_state()
    prev_repos = state.get("repos") or {}
    new_state: dict = {}
    heartbeat_alert: dict = {}
    global_deadline = t0 + _PULSE_GLOBAL_BUDGET
    # 单仓预算吃注册表声明（旧写法只吃常量，而声明只被现采路径读 → “表里改了没改一样”）
    try:
        repo_budget = int((meta.get("patrol") or {}).get("repo_budget_seconds") or _PULSE_REPO_BUDGET)
    except (TypeError, ValueError):
        repo_budget = _PULSE_REPO_BUDGET

    for cfg in all_limbs:
        rid = str(cfg.get("id") or cfg.get("path"))
        prev = prev_repos.get(rid) or {}
        if cfg.get("path") in ignore:
            entry = {"repo_id": rid, "repo": cfg.get("path"), "status": "ignored",
                     "observed_at": _pulse_now_iso(), "git": {}, "signals": {}}
            summary["repos"].append(entry)
            new_state[rid] = {"status": "ignored", "last_observed_at": entry["observed_at"],
                             "consecutive": int(prev.get("consecutive") or 0)}
            continue
        if time.monotonic() > global_deadline:
            # 全局预算用尽：剩下的仓记为未观测（携旧状态），绝不静默丢条目
            entry = {"repo_id": rid, "repo": cfg.get("path"), "status": "not_observed_budget",
                     "observed_at": _pulse_now_iso(), "git": {}, "signals": {}}
            summary["repos"].append(entry)
            new_state[rid] = dict(prev) or {}
            new_state[rid]["not_observed_at"] = entry["observed_at"]
            summary["status_counts"]["not_observed_budget"] = summary["status_counts"].get("not_observed_budget", 0) + 1
            continue

        entry = _pulse_collect(
            cfg, contract, min(global_deadline, t0 + repo_budget), repos,
            observe_methods=not dry_run,
        )
        st = entry["status"]
        summary["repos"].append(entry)
        summary["status_counts"][st] = summary["status_counts"].get(st, 0) + 1
        repo_path = str(entry.get("repo") or "")

        if not dry_run:
            _pulse_append(_PULSE_LOG, entry)  # 正向面：每仓每轮一行（健康也落）
            if st == "silent_delete":
                _pulse_append(_PULSE_REPORT, {
                    "kind": "silent_delete", "repo": repo_path, "repo_id": rid,
                    "count": entry["git"].get("silent_delete_count"),
                    "sample": entry["git"].get("silent_sample"),
                    "legit_deleted": entry["git"].get("staged_delete_count"),
                    # 已定性豁免掉多少、凭什么豁免：异常面只留一个更小的数字 = 下一位
                    # 调查者无从知道这个数字是被“判过”的，只能重查一遍（ADR-0379）
                    "acked_excluded": entry["git"].get("acked_delete_count"),
                    "ack_review_after": entry["git"].get("ack_review_after"),
                    "guidance": f"git -C {repo_path} restore -- <paths>（子仓分身自愈，母仓不代修）",
                    "detected_at": _pulse_now_iso(),
                })
            elif st == "unreachable":
                _pulse_append(_PULSE_REPORT, {"kind": "repo_unreachable", "repo": repo_path,
                                              "repo_id": rid, "detected_at": _pulse_now_iso()})
            elif st == "git_failed":
                _pulse_append(_PULSE_REPORT, {"kind": "git_unavailable", "repo": repo_path,
                                              "repo_id": rid, "error": entry.get("error"),
                                              "detected_at": _pulse_now_iso()})

        rec = {"status": st, "last_observed_at": entry["observed_at"],
               "last_clean_at": entry["observed_at"] if st == "clean" else prev.get("last_clean_at")}
        abnormal = st in ("silent_delete", "unreachable", "git_failed",
                          "budget_exceeded", "not_observed_budget")
        rec["abnormal_streak"] = (int(prev.get("abnormal_streak") or 0) + 1) if abnormal else 0
        if st == "silent_delete":
            summary["silent_found"] += 1
            rec["consecutive"] = int(prev.get("consecutive") or 0) + 1
            rec["last_count"] = entry["git"].get("silent_delete_count")
            logger.warning("repo_pulse 子仓无声删除: %s (%s 文件)", repo_path, rec["last_count"])
            if not dry_run and rec["consecutive"] >= threshold:
                heartbeat_alert[repo_path] = rec["last_count"]
                summary["alerts"][repo_path] = {"count": rec["last_count"],
                                                "consecutive": rec["consecutive"]}
                _pulse_send_inbox_alert(repo_path, int(rec["last_count"] or 0),
                                        rec["consecutive"], entry["git"].get("silent_sample") or [],
                                        acked=int(entry["git"].get("acked_delete_count") or 0))
        else:
            rec["consecutive"] = 0
            rec.pop("last_count", None)
        new_state[rid] = rec

    observed = [e for e in summary["repos"] if e["status"] != "ignored"]
    summary["repos_expected"] = len(limbs)
    summary["repos_observed"] = len(observed)
    summary["coverage_gap"] = sorted({str(c.get("id")) for c in limbs} - {e.get("repo_id") for e in observed})
    summary["duration_ms"] = int((time.monotonic() - t0) * 1000)
    summary["budget_ms"] = int(_PULSE_GLOBAL_BUDGET * 1000)
    summary["budget_exceeded"] = summary["duration_ms"] > summary["budget_ms"]

    if not dry_run:
        _pulse_save_state({"repos": new_state, "registry": _PULSE_REGISTRY_SCHEMA,
                           "updated_at": _pulse_now_iso()})
        # 心跳携带紧凑脉动摘要：“我看过几仓 / 缺哪个 / 花了多久”必须向上传得上去，
        # 否则脉动产物只有奴家手动去读 data/patrol/ 才能发现。
        _state["repo_pulse_summary"] = {"repo_pulse": {
            "observed_at": summary["observed_at"],
            "repos_expected": summary["repos_expected"],
            "repos_observed": summary["repos_observed"],
            "coverage_gap": summary["coverage_gap"],
            "status_counts": summary["status_counts"],
            "duration_ms": summary["duration_ms"],
            "budget_exceeded": summary["budget_exceeded"],
        }}
        if heartbeat_alert:
            _state["patrol30_heartbeat_alert"] = {"subrepo_integrity_alert": heartbeat_alert}
            logger.warning("repo_pulse 连续 %d 周期无声删除 → 心跳升级告警: %s", threshold, heartbeat_alert)
        else:
            # 全部解除 → 移除心跳标记（心跳文件由主循环携带写入）
            _state.pop("patrol30_heartbeat_alert", None)
    else:
        summary["dry_plan"] = {
            "reports_would_append": summary["silent_found"],
            "pulse_lines_would_append": len(observed),
            "alerts_would_raise": bool(heartbeat_alert),
        }
        summary["alerts"].update(heartbeat_alert)
    return summary


def pulse_one_repo(repo_id: str) -> dict:
    """单仓即时现采（ADR-0377 W4 肢体矩阵「按需」按钮）：复用 _pulse_collect，绝不写任何产物。

    为什么不落盘：repo_pulse.jsonl 的「每仓每轮一行」是巡逻轮次的记账 —— 人工点一下
    就算一轮会把 2h 节奏的 abnormal_streak / consecutive 连续性冲垮（一个手动动作能假装
    “已连续异常 3 轮”）。现采是“看一眼”，不是“巡逻一轮”，所以明写 persisted=False。

    只接注册表里的 repo_id：本函数不得接受任意路径，否则这个入口就变成一台
    「对任意目录跑 git」的执行器（ADR-0297 只读黑盒看门狗的边界）。
    """
    repos, ignore, reg_err, meta = _pulse_load_registry()
    want = str(repo_id or "").strip()
    if reg_err:
        return {"probe": "on_demand", "status": "registry_unavailable", "reason": reg_err}
    cfg = next((c for c in repos if str(c.get("id") or "") == want), None)
    if cfg is None:
        return {"probe": "on_demand", "status": "repo_not_registered", "repo_id": want,
                "reason": "不在连仓注册表里 → 拒采（本端点只认登记过的仓身份）",
                "registered": sorted(str(c.get("id")) for c in repos)}
    if str(cfg.get("role") or "") == "mother":
        return {"probe": "on_demand", "status": "probe_refused", "repo_id": want,
                "reason": "具身不在肢体矩阵里现采（母仓自感知另有 52 项全检与 /siqqis_core）"}
    if cfg.get("path") in ignore:
        return {"probe": "on_demand", "status": "probe_refused", "repo_id": want,
                "reason": "该仓在注册表 ignore 名单里（故意不观测 ≠ 漏观测）"}
    contract = meta.get("export_contract") or {}
    patrol_meta = meta.get("patrol") or {}
    try:
        repo_budget = float(patrol_meta.get("repo_budget_seconds") or _PULSE_REPO_BUDGET)
    except (TypeError, ValueError):
        repo_budget = _PULSE_REPO_BUDGET
    entry = _pulse_collect(
        cfg, contract, time.monotonic() + repo_budget, repos, observe_methods=False,
    )
    entry["probe"] = "on_demand"
    entry["persisted"] = False
    entry["budget_seconds"] = repo_budget
    entry["note"] = "即时现采不写 repo_pulse.jsonl/state/异常面；下一次正式观测仍由 daemon 相位负责"
    return entry


# ────────────────────────────────────────────────────────────────
# PATROL-31 (ADR-0377 W8-E): 尊卑表自检接入常态调度
# 病灶：check_repo_registry.py 的调用点只有单测与人工 CLI → 产物「有但不会自己更新」
#       （初版实测：在盘快照 11.9h 未动，而全仓零地方说这件事）。
# 两个产物各管一件事（与 repo_pulse 同规）：
#   data/governance/repo_registry_health.json          当前态快照 — 由自检器自己的唯一门写
#   data/governance/repo_registry_health_history.jsonl 正向面流水 — 每轮必落一行（含 ok），
#       否则「自检跑了且没问题」与「自检根本没跑」在运行时同形。
# 铁律②：本巡逻只写治理面，绝不进 52 项分母 / governance_score / 九链分。
# ────────────────────────────────────────────────────────────────

_REGCHK_WRITER_ID = "daemon_patrol_repo_registry"
# 产物路径不在这里定：快照与流水的户主是 scripts/governance/check_repo_registry.py，
# 巡逻只在调用时取 `_mod.HISTORY_ARTIFACT` —— 定两份路径 = 两边各写一个文件。


def _patrol_repo_registry_health(dry_run: bool = False, *, runner: str = "daemon_patrol") -> dict:
    """PATROL-31：跑尊卑表自检并自更新产物（每 720 cycles ≈ 6h，偏移 300 与脉动错开）。

    返值必须交给调用方开声：丢弃 summary 等于回到「没跑」与「跑得很好」同形。
    跑不动也要往流水里写一行带原因（模块本身导不进来时无从定路径，改写明 `history_skipped`）。

    runner 必须区分「相位到的巡逻」与「人手动跑一次」：后者会碰快照的 mtime/checked_at，
    署成 daemon_patrol 就等于允许人工点击伪装「daemon 一直在调度」——同
    pulse_one_repo 拒绝落盘的道理（ADR-0377 W4）。
    """
    t0 = time.monotonic()
    summary: dict = {"patrol": "repo_registry_health", "observed_at": _pulse_now_iso(),
                     "dry_run": dry_run, "runner": runner,
                     "scheduled": runner == "daemon_patrol"}
    prev_wid = os.environ.get("SIQQIS_WRITER_ID")
    os.environ["SIQQIS_WRITER_ID"] = _REGCHK_WRITER_ID   # 同进程 import 也要显式署名（第九班 §14.1）
    try:
        try:
            from scripts.governance import check_repo_registry as _mod
        except Exception as e:  # noqa: BLE001 — 连模块都导不进来，产物路径也无从谈起
            summary.update({"ok": False, "error": f"import {type(e).__name__}: {e}", "issue_kinds": []})
            _regchk_finish(summary, t0, history=None, alert_title="尊卑表自检模块导不进来",
                           alert_body=summary["error"],
                           action="查 scripts/governance/check_repo_registry.py 是否还在原位/能否导入")
            return summary
        try:
            res = _mod.run()
        except Exception as e:  # noqa: BLE001 — 不得炸死主循环，但跑不动也必须入账
            # 与上一个分支的关键差别：模块已导进来，所以流水路径已知 —— 必须落那一行。
            # 只在成功时留痕 = PATROL-30 v1 的原罪（出事的那轮恰好查不到记录）。
            summary.update({"ok": False, "error": f"{type(e).__name__}: {e}", "issue_kinds": []})
            _regchk_finish(summary, t0, history=getattr(_mod, "HISTORY_ARTIFACT", None),
                           alert_title="尊卑表自检跑不起来",
                           alert_body=summary["error"],
                           action="查 config/repo_registry.json 是否可读/合法（自检器只报不修）")
            return summary
    finally:
        if prev_wid is None:
            os.environ.pop("SIQQIS_WRITER_ID", None)
        else:
            os.environ["SIQQIS_WRITER_ID"] = prev_wid

    issues = res.get("issues") or []
    # ADR-0402（2026-11-24）：登记 × 磁盘实况对账并入**同一相位、同一产物、同一告警**——
    # 观测面总数冻结，不新开第四第五处。旧账：zhangdan/onetakesketch 的引擎 junction
    # 双双指向已暂停的旧混合母仓，而 note 级的 secondary_engine_mother 从未有人看。
    try:
        from scripts.governance import repo_registration_audit as _regaudit

        _rep = _regaudit.audit(_mod.load_registry())
        issues = list(issues) + [
            {"kind": f"reg_{i.get('judge')}", "repo": i.get("repo"), "detail": i.get("detail")}
            for i in (_rep.get("issues") or [])
        ]
        summary["registration_audit"] = {
            "ok": bool(_rep.get("ok")),
            "issues": len(_rep.get("issues") or []),
            "notes": [str(n.get("judge")) for n in (_rep.get("notes") or [])],
        }
    except Exception as e:  # noqa: BLE001 — 对账本身跑不动也必须红，不许静默跳过
        issues = list(issues) + [{"kind": "reg_audit_error", "detail": f"{type(e).__name__}: {e}"}]
        summary["registration_audit"] = {"ok": False, "error": f"{type(e).__name__}: {e}"}
    summary.update({
        "ok": bool(res.get("ok")) and bool((summary.get("registration_audit") or {}).get("ok")),
        "repos_total": res.get("repos_total"),
        "mother_id": res.get("mother_id"),
        "issue_kinds": [str(i.get("kind")) for i in issues],
        "note_kinds": [str(n.get("kind")) for n in (res.get("notes") or [])],
        "scheduler": res.get("scheduler") or {},
    })
    if not dry_run:
        try:
            # 快照走自检器自己的唯一门：巡逻不另开第二个写口，runner 归因也只有一条路
            summary["snapshot"] = str(_mod.write_artifact(res, runner=runner))
        except OSError as e:
            summary["snapshot_error"] = f"{type(e).__name__}: {e}"
    else:
        summary["snapshot"] = "(dry_run 未写盘)"
    _regchk_finish(
        summary, t0, history=_mod.HISTORY_ARTIFACT,
        alert_title=(f"尊卑表自检 {len(issues)} 项 fail: "
                     + ", ".join(summary["issue_kinds"][:6])) if issues else "",
        alert_body="; ".join(str(i.get("detail"))[:160] for i in issues[:8]),
        action="按 ADR-0377 修尊卑表/代码（自检只报不修，母仓不代改子仓）",
    )
    return summary


def _regchk_finish(summary: dict, t0: float, *, history, alert_title: str, alert_body: str,
                   action: str) -> None:
    """收尾三件事：计时 → 正向面留痕（无论结论如何）→ 只有问题才开收件箱。

    dry_run 下一件都不做（与 --repo-pulse --dry 的在册语义一致）：内测不得往正向面流水里
    灌假轮，否则「6h 一跳」的连续记录会被自己的一堆手跑冲散。
    """
    from pathlib import Path      # 本模块顶层没 import Path（旧代码只在懒求值注解里用它）
    summary["duration_ms"] = int((time.monotonic() - t0) * 1000)
    dry = bool(summary.get("dry_run"))
    # 先告警、后入账：这样流水里能看到「告警发没发出去」。倒过来的话账上永远只有
    # 「本轮有问题」而没有「大王是否被告知」——而告警发送失败恰恰是最需要被记账的那件事。
    if alert_title and not dry:
        try:
            from scripts.agent.agent_inbox_utils import write_message

            write_message(
                source="patrol_repo_registry",
                title=alert_title,
                body=alert_body or "(无详情)",
                priority="important",
                action_required=action,
                dedup_key="patrol31_registry_health",
            )
            summary["alerted"] = True
        except Exception as e:  # noqa: BLE001 — 告警通道炸了不阻断入账，但必须上账
            summary["alerted"] = False
            summary["alert_error"] = f"{type(e).__name__}: {e}"
            logger.warning("[PATROL-31] 收件箱告警发送失败：%s", summary["alert_error"])
    if dry:
        summary["dry_plan"] = {"history_would_append": bool(history), "would_alert": bool(alert_title)}
    elif history is None:
        # 自检器模块本身导不到 → 连产物路径都无从确定。不编一个路径去写，只把丢账这件事说清楚。
        summary["history_skipped"] = "check_repo_registry 模块不可导 → 无法确定其流水路径，本轮未入账"
        logger.error("[PATROL-31] %s", summary["history_skipped"])
    else:
        _pulse_append(Path(history), summary, source="patrol_repo_registry")
    # 心跳携带紧凑摘要（与 repo_pulse_summary 同规）：key 必须全仓唯一，
    # 共写同名权威字段会让不同巡逻互相盖账（ADR-0377 §11 已血证过一次）。
    if not summary.get("dry_run"):
        _state["repo_registry_check_summary"] = {"repo_registry_check": {
            "observed_at": summary["observed_at"],
            "ok": summary.get("ok"),
            "runner": summary.get("runner"),
            "scheduled": summary.get("scheduled"),
            "issue_kinds": summary.get("issue_kinds", []),
            "error": summary.get("error", ""),
            "duration_ms": summary["duration_ms"],
        }}
    logger.info("[PATROL-31] 尊卑表自检 ok=%s issues=%s %sms%s",
                summary.get("ok"), len(summary.get("issue_kinds") or []), summary["duration_ms"],
                " DRY" if summary.get("dry_run") else "")


def _patrol_offsite_backup() -> None:
    """PATROL-39: 异盘冷备份（风险审计 R1，2026-09-06 大王钦定 L:\\）：母仓无远端 → 异盘冷备份。

    调 scripts/ops/siqqis_core_backup.py：git bundle 全历史 + 运行态 zip + 恢复演练（clone 验证）。
    manifest 最新 ts 距今 <20h 则跳过（外层 2h 轮询→实际日备一次）；L: 盘不在线只告警不崩。
    背景：本机无卷影副本 + 铁律不推远端，单盘单点 = 最高系统性风险。
    """
    import subprocess
    from pathlib import Path

    dest = Path("<灾备位>")
    if not dest.parent.exists():
        logger.warning("[PATROL-BACKUP] L: 盘不在线，跳过本次异盘备份")
        return
    manifest = dest / "manifest.json"
    if manifest.exists():
        try:
            runs = json.loads(manifest.read_text(encoding="utf-8")).get("runs", [])
            if runs:
                last = datetime.fromisoformat(str(runs[-1].get("ts", "")))
                if (datetime.now() - last).total_seconds() < 20 * 3600:
                    return
        except (ValueError, TypeError, json.JSONDecodeError, OSError):
            pass  # manifest 不可读 → 宁多备勿漏备，继续执行
    try:
        r = subprocess.run(
            [sys.executable, str(BASE_DIR / "scripts" / "ops" / "siqqis_core_backup.py")],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            cwd=str(BASE_DIR), timeout=3600,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        ok = r.returncode == 0
        detail = (r.stdout or r.stderr)[-300:]
        if ok:
            logger.info("[PATROL-BACKUP] 异盘备份完成（含恢复演练）")
        else:
            logger.error("[PATROL-BACKUP] 备份失败 rc=%s: %s", r.returncode, detail)
    except Exception as e:  # noqa: BLE001 — 备份哨兵不得炸死 daemon 主循环
        ok, detail = False, f"{type(e).__name__}: {e}"
        logger.error("[PATROL-BACKUP] 异常: %s", e)

    # ADR-0402 U4：失败/超龄必须有告警面。旧实现失败只 logger.warning → 崩 44 天无人报。
    # 龄期判据：备份后 manifest 最新 ts 仍距今 >20h（即本轮没真正产出）→ 红。
    age_h = None
    try:
        runs = json.loads(manifest.read_text(encoding="utf-8")).get("runs", [])
        if runs:
            age_h = (datetime.now() - datetime.fromisoformat(str(runs[-1].get("ts", "")))).total_seconds() / 3600
    except (ValueError, TypeError, json.JSONDecodeError, OSError):
        age_h = None
    stale = age_h is None or age_h > 20
    _state["offsite_backup_summary"] = {"ok": bool(ok) and not stale, "rc_ok": bool(ok),
                                        "last_age_hours": round(age_h, 1) if age_h is not None else None,
                                        "stale": stale, "detail": detail if not ok else ""}
    if not ok or stale:
        try:
            from scripts.agent.agent_inbox_utils import write_message
            write_message(
                source="patrol_offsite_backup",
                title="异盘备份失败或超龄（单盘单点最高风险）",
                body=f"rc_ok={ok} last_age_hours={age_h} detail={detail}"[:300],
                priority="critical",
                action_required="restore_offsite_backup",
                dedup_key="patrol_offsite_backup_alert",
            )
        except Exception:  # noqa: BLE001
            logger.error("[PATROL-BACKUP] 告警通道不可用，红态已入 _state")


if __name__ == "__main__":
    import argparse
    _parser = argparse.ArgumentParser(description="daemon/patrol_impl/_checks.py 单测入口")
    _parser.add_argument("--repo-pulse", "--patrol30", action="store_true", dest="repo_pulse",
                         help="单跑母子仓脉动（--patrol30 是 ADR-0297 旧名，保留作别名：它是验收文档里的可用命令，"
                              "删掉它等于让历史上抄下来的命令当场炸；ADR-0377 W7 补）")
    _parser.add_argument("--dry", action="store_true", help="只检测不落盘/不告警（内测模式）")
    _parser.add_argument("--pulse-repo", metavar="REPO_ID", default="",
                         help="只采单个登记仓并输出 JSON（ADR-0377 W4 即时现采；不落任何产物）")
    _parser.add_argument("--registry-check", action="store_true",
                         help="单跑 PATROL-31 尊卑表自检（ADR-0377 W8-E）：与巡逻同一函数、同一写盘口，"
                              "runner 仍计 daemon_patrol；--dry 则不写盘只出摘要")
    _args = _parser.parse_args()
    if _args.pulse_repo:
        _one = pulse_one_repo(_args.pulse_repo)
        print(json.dumps(_one, ensure_ascii=False, indent=2))
        sys.exit(2 if _one.get("status") in ("registry_unavailable", "repo_not_registered", "probe_refused") else 0)
    if _args.registry_check:
        # 人工入口署 manual_cli：巡逻在岗与否只能由真相位证明，不得被一次手点假扮
        _rc = _patrol_repo_registry_health(dry_run=_args.dry, runner="manual_cli")
        print(json.dumps(_rc, ensure_ascii=False, indent=2))
        # 退出码跟自检结论走（与 scripts/governance/check_repo_registry.py 同口径）：
        # 0=表干净，1=有 fail 级问题，两者都算「跑成了」（跑不成会在 summary.error 里且仍返 1）。
        sys.exit(0 if _rc.get("ok") else 1)
    if _args.repo_pulse:
        _result = repo_pulse(dry_run=_args.dry)
        print(json.dumps(_result, ensure_ascii=False, indent=2))
        # 退出码只说「这次采集成不成立」，不说「仓好不好」（2026-09-06 复查修正）：
        # 旧式 `clean 数 != 观测数 就 rc=1` 会把 silent_delete / unreachable / budget_exceeded 这些
        # **正常的观测结果**当成工具坏了 —— 生产快照长期就是 clean:7 / observed:8（那 1 个是
        # LLM_Local 的已知挂账），导致这条 CLI 每次都稳定报失败；而同一文件的 --pulse-repo
        # 对不健康仓又返 0，两者自相矛盾。面板 POST 早已定了口径：观测结果不是请求失败。
        # 健康告警走产物与心跳，不占退出码；退出码留给「覆盖缺口 / 表不可用 / 采集没跑成」。
        _failed = bool(_result.get("coverage_gap")) or bool(_result.get("registry_unavailable")) \
            or int(_result.get("repos_observed") or 0) < int(_result.get("repos_expected") or 0)
        sys.exit(1 if _failed else 0)
    else:
        _parser.print_help()
