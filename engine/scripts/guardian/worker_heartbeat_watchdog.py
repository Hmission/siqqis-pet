r"""
ADR-0226 §L3+L6: Worker 心跳看门狗 Daemon

职责:
- 每 30s 检查 D:\OneTakeHot\runtime_health\execution_worker_heartbeat_*.json 的 mtime
- 超过 120s 无心跳 → 通过 NSSM 重启该 Worker
- 超过 300s → 发布告警事件到 ObserverBus
- 自身也注册为 NSSM 服务 onetake-worker-heartbeat-watchdog

启动:
  python scripts/guardian/worker_heartbeat_watchdog.py --check-interval 30

SSOT: docs/engine/TAIJI_ENGINE_SELF_HEAL_711_KG_CORE.md §L3+L6 + ADR-0226
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Optional

# ── Bootstrap ──
try:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
    from utils.env_bootstrap import bootstrap
    bootstrap()
except Exception:
    pass

from scripts.ops.nssm_path import get_nssm

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s %(message)s",
)
logger = logging.getLogger("worker_heartbeat_watchdog")

# ── 常量 ──
# 默认心跳目录
DEFAULT_HEARTBEAT_DIR = Path(os.environ.get("SIQQIS_RUNTIME_HEALTH_DIR", r"D:\OneTakeHot\runtime_health"))

# 心跳过期阈值 (秒)
HEARTBEAT_STALE_SECONDS = int(os.environ.get("WORKER_HEARTBEAT_STALE_SECONDS", "120"))
HEARTBEAT_ALERT_SECONDS = int(os.environ.get("WORKER_HEARTBEAT_ALERT_SECONDS", "300"))

# 检查间隔 (秒)
DEFAULT_CHECK_INTERVAL = int(os.environ.get("WORKER_WATCHDOG_CHECK_INTERVAL", "30"))

# NSSM Worker 服务前缀
NSSM_WORKER_PREFIX = "onetake-execution-worker-pool"

# ObserverBus 事件目录
OBSERVER_EVENTS_DIR = Path(os.environ.get("OBSERVER_EVENTS_DIR", "data/observer_events"))

# ADR-0226: 僵死检测：任务执行时间超过此阈值视为僵死（即使心跳正常）
TASK_ZOMBIE_SECONDS = int(os.environ.get("WORKER_TASK_ZOMBIE_SECONDS", "7200"))  # 默认 2h


def _parse_heartbeat_file(path: Path) -> Optional[Dict]:
    """解析心跳文件，返回 dict 或 None（格式错误/不可读）。"""
    try:
        raw = path.read_text(encoding="utf-8").strip()
        if not raw:
            return None
        return json.loads(raw)
    except (json.JSONDecodeError, OSError) as e:
        logger.debug("心跳文件解析失败 %s: %s", path.name, e)
        return None


def _find_stale_workers(
    heartbeat_dir: Path,
    stale_seconds: int,
) -> list[dict]:
    """扫描心跳文件，返回过期 Worker 列表。

    Returns:
        [{path, worker_id, pid, heartbeat_age_seconds, pool_index, data}, ...]
    """
    stale = []
    now = time.time()

    pattern = "execution_worker_heartbeat_*.json"
    for hp in heartbeat_dir.glob(pattern):
        try:
            mtime = os.path.getmtime(str(hp))
        except OSError:
            continue

        age = now - mtime
        if age <= stale_seconds:
            continue  # 心跳新鲜，跳过

        data = _parse_heartbeat_file(hp)
        worker_id = str(data.get("worker_id") or hp.stem.replace("execution_worker_heartbeat_", "")) if data else hp.stem.replace("execution_worker_heartbeat_", "")
        pid = int(data.get("pid", 0)) if data else 0
        pool_index = data.get("pool_index") if data else None

        stale.append({
            "path": hp,
            "worker_id": worker_id,
            "pid": pid,
            "heartbeat_age_seconds": round(age, 1),
            "pool_index": pool_index,
            "data": data,
        })

    # 按 age 降序（最旧的最先处理）
    stale.sort(key=lambda x: x["heartbeat_age_seconds"], reverse=True)
    return stale


def _find_zombie_workers(heartbeat_dir: Path) -> list:
    """检测僵死 worker：心跳新鲜但当前任务执行时间超限。

    Returns:
        [{path, worker_id, pid, task_age_seconds, current_task, pool_index, data}, ...]
    """
    zombies = []
    now = time.time()

    pattern = "execution_worker_heartbeat_*.json"
    for hp in heartbeat_dir.glob(pattern):
        data = _parse_heartbeat_file(hp)
        if not data:
            continue

        # 只看 state=busy 且心跳新鲜的 worker
        state = data.get("state", "idle")
        if state != "busy":
            continue

        # 计算当前任务执行时间
        task_started_at = data.get("current_task_started_at")
        if not task_started_at:
            continue

        try:
            started = datetime.fromisoformat(task_started_at)
            task_age = (datetime.now(timezone.utc) - started).total_seconds()
        except (ValueError, TypeError):
            continue

        if task_age <= TASK_ZOMBIE_SECONDS:
            continue

        worker_id = str(data.get("worker_id") or hp.stem.replace("execution_worker_heartbeat_", ""))
        pid = int(data.get("pid", 0))
        pool_index = data.get("pool_index")

        zombies.append({
            "path": hp,
            "worker_id": worker_id,
            "pid": pid,
            "task_age_seconds": round(task_age, 1),
            "current_task": data.get("current_task"),
            "pool_index": pool_index,
            "data": data,
        })

    return zombies


def _publish_zombie_alert(zombie: dict) -> None:
    """发布 worker 僵死告警到 ObserverBus。"""
    try:
        OBSERVER_EVENTS_DIR.mkdir(parents=True, exist_ok=True)
        event_path = OBSERVER_EVENTS_DIR / "worker_zombie_alert.jsonl"

        event = {
            "type": "worker.task.zombie",
            "ts": datetime.now(timezone.utc).isoformat(),
            "worker_id": zombie["worker_id"],
            "pid": zombie["pid"],
            "task_age_seconds": zombie["task_age_seconds"],
            "current_task": zombie["current_task"],
            "pool_index": zombie["pool_index"],
            "severity": "critical",
            "source": "worker_heartbeat_watchdog",
            "adr": "ADR-0226",
        }

        with open(str(event_path), "a", encoding="utf-8") as f:
            f.write(json.dumps(event, ensure_ascii=False) + "\n")

        logger.info(
            "[watchdog] 僵死告警已发布: worker_id=%s task_age=%.0fs",
            zombie["worker_id"], zombie["task_age_seconds"],
        )
    except Exception as e:
        logger.warning("[watchdog] 僵死告警发布失败: %s", e)


def _infer_nssm_service_name(worker_id: str, pool_index: Optional[int]) -> Optional[str]:
    """从 worker_id 推断 NSSM 服务名。

    匹配规则:
    - worker_id 格式 "nssm-pool{N}-w{M}" → onetake-execution-worker-pool{N}-w{M}
    - 有 pool_index → onetake-execution-worker-pool{pool_index}-w*
    """
    # 直接匹配 nssm 命名
    if worker_id.startswith("nssm-pool"):
        parts = worker_id.replace("nssm-", "").split("-")
        if len(parts) >= 2:
            return f"onetake-execution-worker-{parts[0]}-{parts[1]}"

    return None


def _restart_worker_via_nssm(service_name: str) -> bool:
    """通过 NSSM 重启 Worker 服务。返回是否成功。"""
    try:
        nssm = get_nssm()
        result = subprocess.run(
            [nssm, "restart", service_name],
            capture_output=True,
            text=True,
            timeout=30, encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if result.returncode == 0:
            logger.info("[watchdog] NSSM restart 成功: %s", service_name)
            return True
        else:
            logger.warning(
                "[watchdog] NSSM restart 失败: %s, returncode=%d, stderr=%s",
                service_name, result.returncode, result.stderr.strip(),
            )
            return False
    except Exception as e:
        logger.error("[watchdog] NSSM restart 异常: %s, err=%s", service_name, e)
        return False


def _publish_alert_to_observer_bus(
    worker_id: str,
    pid: int,
    heartbeat_age_seconds: float,
    pool_index: Optional[int],
) -> None:
    """发布 Worker 心跳异常告警到 ObserverBus 事件总线。

    事件写入 data/observer_events/worker_heartbeat_alert.jsonl。
    L6: 同时写入 9D 记忆总线事件格式。
    """
    try:
        OBSERVER_EVENTS_DIR.mkdir(parents=True, exist_ok=True)
        event_path = OBSERVER_EVENTS_DIR / "worker_heartbeat_alert.jsonl"

        event = {
            "type": "worker.heartbeat.stale",
            "ts": datetime.now(timezone.utc).isoformat(),
            "worker_id": worker_id,
            "pid": pid,
            "heartbeat_age_seconds": heartbeat_age_seconds,
            "pool_index": pool_index,
            "severity": "warning" if heartbeat_age_seconds < HEARTBEAT_ALERT_SECONDS else "critical",
            "source": "worker_heartbeat_watchdog",
            "adr": "ADR-0226",
        }

        with open(str(event_path), "a", encoding="utf-8") as f:
            f.write(json.dumps(event, ensure_ascii=False) + "\n")

        logger.info(
            "[watchdog] 告警事件已发布: worker_id=%s age=%.0fs severity=%s",
            worker_id, heartbeat_age_seconds, event["severity"],
        )
    except Exception as e:
        logger.warning("[watchdog] 告警事件发布失败: %s", e)


def _check_and_revive(
    heartbeat_dir: Path,
    nssm: str,
) -> dict:
    """执行一次检查-复苏周期。

    Returns:
        {"checked": int, "stale": int, "restarted": int, "alerted": int}
    """
    stats = {"checked": 0, "stale": 0, "zombie": 0, "restarted": 0, "alerted": 0}

    stale_workers = _find_stale_workers(heartbeat_dir, HEARTBEAT_STALE_SECONDS)
    stats["checked"] = len(list(heartbeat_dir.glob("execution_worker_heartbeat_*.json")))
    stats["stale"] = len(stale_workers)

    for w in stale_workers:
        worker_id = w["worker_id"]
        age = w["heartbeat_age_seconds"]

        logger.warning(
            "[watchdog] 检测到过期心跳: worker_id=%s pid=%d age=%.0fs pool_index=%s",
            worker_id, w["pid"], age, w["pool_index"],
        )

        # 超过告警阈值 → 发布事件
        if age > HEARTBEAT_ALERT_SECONDS:
            _publish_alert_to_observer_bus(
                worker_id=worker_id,
                pid=w["pid"],
                heartbeat_age_seconds=age,
                pool_index=w["pool_index"],
            )
            stats["alerted"] += 1

        # 尝试通过 NSSM 重启
        service_name = _infer_nssm_service_name(worker_id, w["pool_index"])
        if service_name:
            if _restart_worker_via_nssm(service_name):
                stats["restarted"] += 1
        else:
            logger.warning(
                "[watchdog] 无法推断 NSSM 服务名: worker_id=%s pool_index=%s — 跳过重启",
                worker_id, w["pool_index"],
            )

    # ── ADR-0226: 僵死检测（心跳正常但任务卡死）──
    zombie_workers = _find_zombie_workers(heartbeat_dir)
    stats["zombie"] = len(zombie_workers)

    for z in zombie_workers:
        logger.error(
            "[watchdog] 检测到僵死 worker: worker_id=%s pid=%d task_age=%.0fs "
            "current_task=%s pool_index=%s",
            z["worker_id"], z["pid"], z["task_age_seconds"],
            z["current_task"], z["pool_index"],
        )

        _publish_zombie_alert(z)

        service_name = _infer_nssm_service_name(z["worker_id"], z["pool_index"])
        if service_name:
            if _restart_worker_via_nssm(service_name):
                stats["restarted"] += 1

    return stats


def _run_watchdog_loop(
    heartbeat_dir: Path,
    check_interval: int,
    stop_event: "asyncio.Event | None" = None,
) -> None:
    """主看门狗循环（同步版本，适合 NSSM 托管）。

    每 check_interval 秒检查一次心跳文件。"""

    logger.info(
        "[watchdog] 启动心跳看门狗: dir=%s interval=%ds stale=%ds alert=%ds zombie=%ds",
        heartbeat_dir, check_interval, HEARTBEAT_STALE_SECONDS, HEARTBEAT_ALERT_SECONDS, TASK_ZOMBIE_SECONDS,
    )

    loop_count = 0
    while True:
        loop_count += 1
        try:
            stats = _check_and_revive(heartbeat_dir, get_nssm())

            if stats["stale"] > 0 or stats["zombie"] > 0 or loop_count % 20 == 0:  # 每 10min 或有问题时日志
                logger.info(
                    "[watchdog] 周期 #%d: checked=%d stale=%d zombie=%d restarted=%d alerted=%d",
                    loop_count, stats["checked"], stats["stale"], stats["zombie"],
                    stats["restarted"], stats["alerted"],
                )
        except Exception as e:
            logger.error("[watchdog] 检查周期异常: %s", e, exc_info=True)

        time.sleep(check_interval)


# ── CLI ──

def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="ADR-0226 Worker 心跳看门狗")
    p.add_argument(
        "--heartbeat-dir",
        default=str(DEFAULT_HEARTBEAT_DIR),
        help=f"心跳文件目录 (默认: {DEFAULT_HEARTBEAT_DIR})",
    )
    p.add_argument(
        "--check-interval",
        type=int,
        default=DEFAULT_CHECK_INTERVAL,
        help=f"检查间隔秒数 (默认: {DEFAULT_CHECK_INTERVAL})",
    )
    p.add_argument(
        "--once",
        action="store_true",
        help="只检查一次，然后退出（调试/ci 用）",
    )
    return p.parse_args()


def main() -> None:
    args = _parse_args()
    heartbeat_dir = Path(args.heartbeat_dir)

    if not heartbeat_dir.exists():
        logger.warning("[watchdog] 心跳目录不存在: %s — 等待创建", heartbeat_dir)
        heartbeat_dir.mkdir(parents=True, exist_ok=True)

    if args.once:
        stats = _check_and_revive(heartbeat_dir, get_nssm())
        logger.info(
            "[watchdog] 单次检查完成: checked=%d stale=%d restarted=%d alerted=%d",
            stats["checked"], stats["stale"], stats["restarted"], stats["alerted"],
        )
        return

    # 注册信号处理 (Windows NSSM 优雅停止)
    stop_flag = [False]

    def _handle_stop(signum, frame):
        logger.info("[watchdog] 收到停止信号 signal=%d, 优雅退出", signum)
        stop_flag[0] = True
        sys.exit(0)

    signal.signal(signal.SIGINT, _handle_stop)
    signal.signal(signal.SIGTERM, _handle_stop)
    if hasattr(signal, "SIGBREAK"):
        signal.signal(signal.SIGBREAK, _handle_stop)

    try:
        _run_watchdog_loop(heartbeat_dir, args.check_interval)
    except KeyboardInterrupt:
        logger.info("[watchdog] 看门狗已停止")


if __name__ == "__main__":
    main()
