"""心跳 / 任务队列 / 清理模块。"""
from __future__ import annotations

import json
import os
import threading
import time
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from .presence import missing_is_normal

from . import (
    BASE_DIR,
    DATA_DIR,
    FAILED_DIR,
    HEARTBEAT_FILE,
    KING_DIR,
    PROCESSED_DIR,
    PROMPTS_FILE,
    TASK_QUEUE_DIR,
    _state,
    logger,
)


def write_heartbeat(status: str = "running", extra: Optional[Dict] = None) -> None:
    """写入心跳文件。"""
    KING_DIR.mkdir(parents=True, exist_ok=True)
    data = {
        "pid": os.getpid(),
        "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "status": status,
        "uptime_seconds": int(time.time() - _state["start_time"]) if _state["start_time"] else 0,
    }
    prewarm = _state.get("subconscious_prewarm")
    if isinstance(prewarm, dict) and prewarm:
        data["subconscious_prewarm"] = prewarm
    if extra:
        data.update(extra)
    try:
        with open(HEARTBEAT_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except OSError as e:
        logger.error("心跳写入失败: %s", e)


# ── 独立心跳写线程（2026-09-19 W1 · 与主循环解耦）───────────────────────
# 根因：主循环每 cycle 写一次心跳，分钟级重活（patrol/子进程）把心跳拖到 >2min，
# guardian 误报「心跳超时」。线程每 30s 如实写：timestamp=进程活着、
# cycle=最近完成轮次、loop_age_s=主循环自开轮的秒数（长任务占轮时如实增长，不掩真）。
_heartbeat_stop = threading.Event()
_heartbeat_thread: Optional[threading.Thread] = None


def _heartbeat_writer_loop(interval: float) -> None:
    while not _heartbeat_stop.is_set():
        try:
            extra: Dict[str, Any] = {
                "cycle": _state.get("cycle", 0),
                **_state.get("hb_extra", {}),
            }
            loop_ts = _state.get("loop_ts")
            if loop_ts:
                extra["loop_age_s"] = round(time.time() - loop_ts, 1)
            write_heartbeat("running", extra)
        except Exception as e:  # noqa: BLE001 - 线程不得静默死
            logger.error("心跳线程写入异常: %s", e)
        _heartbeat_stop.wait(interval)


def start_heartbeat_writer(interval: float = 30.0) -> None:
    """启动心跳写线程（幂等；主循环只更新 _state，写盘收口在此）。"""
    global _heartbeat_thread
    if _heartbeat_thread is not None and _heartbeat_thread.is_alive():
        return
    _heartbeat_stop.clear()
    _heartbeat_thread = threading.Thread(
        target=_heartbeat_writer_loop,
        args=(float(interval),),
        name="siqqis_core-heartbeat-writer",
        daemon=True,
    )
    _heartbeat_thread.start()


def stop_heartbeat_writer(timeout: float = 5.0) -> None:
    """停心跳线程（退出前调用；随后由调用方写最终状态心跳）。"""
    _heartbeat_stop.set()
    t = _heartbeat_thread
    if t is not None and t.is_alive():
        t.join(timeout)


def consume_task_queue() -> int:
    """扫描任务队列，处理后移到 processed/ 或 failed/。返回处理数量。"""
    TASK_QUEUE_DIR.mkdir(parents=True, exist_ok=True)
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    FAILED_DIR.mkdir(parents=True, exist_ok=True)

    count = 0
    for task_file in sorted(TASK_QUEUE_DIR.glob("*.json")):
        if not task_file.is_file():
            continue
        try:
            with open(task_file, "r", encoding="utf-8") as f:
                task = json.load(f)
            task_type = task.get("task_type", "unknown")
            logger.info("处理任务: %s (type=%s)", task_file.name, task_type)

            result = _process_task(task)
            task["result"] = result
            task["processed_at"] = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

            dest = PROCESSED_DIR / task_file.name
            with open(dest, "w", encoding="utf-8") as f:
                json.dump(task, f, ensure_ascii=False, indent=2)
            task_file.unlink()
            count += 1
            logger.info("任务完成: %s → processed/", task_file.name)

        except Exception as e:
            logger.error("任务处理失败: %s - %s", task_file.name, e)
            try:
                dest = FAILED_DIR / task_file.name
                # 写入错误信息
                try:
                    with open(task_file, "r", encoding="utf-8") as f:
                        task = json.load(f)
                except Exception:
                    task = {}
                task["error"] = str(e)
                task["failed_at"] = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
                with open(dest, "w", encoding="utf-8") as f:
                    json.dump(task, f, ensure_ascii=False, indent=2)
                task_file.unlink()
            except Exception:
                pass

    return count


def _process_task(task: Dict[str, Any]) -> Dict[str, Any]:
    """处理单个任务。根据 task_type 分发。"""
    task_type = task.get("task_type", "unknown")
    payload = task.get("payload", {})

    if task_type == "read_status":
        return _task_read_status(payload)
    elif task_type == "generate_report":
        return _task_generate_report(payload)
    elif task_type == "evolution_suggest":
        from .llm import _task_evolution_suggest
        return _task_evolution_suggest(payload)
    else:
        return {"status": "skipped", "reason": f"未知任务类型: {task_type}"}


def _task_read_status(payload: Dict) -> Dict:
    """读取系统状态（不需要 LLM）。"""
    status = {}
    # ADR-0380 W2：旧实现读 KING_DIR/main_service_heartbeat.json，实测全仓 0 写者、
    # 唯一实体停在 2026-08-03 的 legacy 归档 → 这个键永远是 "no_heartbeat"，
    # 把「没部署」谎报成「心跳丢了」。改读部署声明表（SSOT），不猜也不兜底。
    from .health import _service_deployed

    deployed = _service_deployed("main_service_8001", default=False)
    status["main_service"] = "declared_deployed" if deployed else "not_deployed_in_mother"
    status["main_service_source"] = "config/deployed_services.json#main_service_8001"
    return {"status": "completed", "data": status}


def _task_generate_report(payload: Dict) -> Dict:
    """生成统计报告（不需要 LLM）。"""
    return {"status": "completed", "data": {"message": "报告生成功能待实现"}}


def _load_prompts_config() -> Dict[str, Any]:
    """加载提示词配置。"""
    if PROMPTS_FILE.exists():
        try:
            with open(PROMPTS_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, OSError):
            pass
    return {}


def _cleanup_stale_tasks() -> None:
    """E4-A6: 清理超过7天的已完成/取消任务状态文件。"""
    try:
        task_dir = KING_DIR / "task_states"
        # ADR-0380 W2：队列目录不存在 = 从没跑过后台任务，属正常空态；
        # 但「正常」是需要理由的判断，判错了就成新的静默 → 首次命中仍记 INFO。
        if not missing_is_normal(
            task_dir, label="task_states",
            why="E4-A6 清理器无历史任务状态可清（首轮或已清空），非故障"):
            return
        from datetime import timedelta
        cutoff = datetime.now(timezone.utc) - timedelta(days=7)
        removed = 0
        for f in task_dir.glob("*.json"):
            try:
                state = json.loads(f.read_text(encoding="utf-8"))
                if state.get("status") not in ("completed", "cancelled"):
                    continue
                updated = datetime.fromisoformat(state.get("updated_at", ""))
                if updated < cutoff:
                    f.unlink()
                    removed += 1
            except Exception:
                continue
        if removed > 0:
            logger.info("清理了 %d 个过期任务状态文件", removed)
    except Exception as e:
        logger.debug("task cleanup: %s", e)


def _rotate_decision_logs() -> None:
    """E6-A3: 决策链/执行日志轮转，保留最近1000条；chain_logs 超30天删除。"""
    try:
        # 1. king_evolution/agent_routing_log.jsonl
        log_file = KING_DIR / "agent_routing_log.jsonl"
        if log_file.exists():
            lines = log_file.read_text(encoding="utf-8").splitlines()
            if len(lines) > 1000:
                log_file.write_text("\n".join(lines[-1000:]) + "\n", encoding="utf-8")
                logger.info("决策日志轮转：%d -> 1000 行", len(lines))

        # 2. moe_execution_log.jsonl
        moe_log = KING_DIR / "moe_execution_log.jsonl"
        if moe_log.exists():
            lines = moe_log.read_text(encoding="utf-8").splitlines()
            if len(lines) > 1000:
                moe_log.write_text("\n".join(lines[-1000:]) + "\n", encoding="utf-8")
                logger.info("MOE执行日志轮转：%d -> 1000 行", len(lines))

        # 3. chain_logs/*.jsonl 超30天删除
        chain_dir = DATA_DIR / "chain_logs"
        if chain_dir.exists():
            from datetime import timedelta
            cutoff = datetime.now(timezone.utc) - timedelta(days=30)
            removed = 0
            for f in chain_dir.glob("*.jsonl"):
                try:
                    mtime = datetime.fromtimestamp(f.stat().st_mtime, tz=timezone.utc)
                    if mtime < cutoff:
                        f.unlink()
                        removed += 1
                except Exception:
                    continue
            if removed > 0:
                logger.info("chain_logs 过期清理：%d 个文件", removed)
    except Exception as e:
        logger.debug("decision log rotation: %s", e)
