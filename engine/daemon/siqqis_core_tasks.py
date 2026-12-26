"""SIQQIS_CORE 采集任务 — daemon 集成 collector_pipeline。

D2: 每 N cycles 执行采集/聚合/清理，单任务失败不影响其他任务。
Wave 44.6: 反馈聚合任务 — 定期执行 FeedbackAnalyzer 聚合与建议生成。
"""
from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime, timezone

from . import BASE_DIR, KING_DIR, logger


def _siqqis_core_collect() -> None:
    """每 120 cycles 运行：调用 collector_pipeline 全量采集。"""
    try:
        py = sys.executable
        result = subprocess.run(
            [py, "-m", "siqqis_core.collector_pipeline", "--all"],
            capture_output=True,
            text=True,
            cwd=str(BASE_DIR),
            timeout=120, encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if result.returncode == 0:
            logger.info("[SIQQIS_CORE] 采集完成")
        else:
            logger.debug("[SIQQIS_CORE] 采集异常: %s", (result.stderr or "")[:200])
    except subprocess.TimeoutExpired:
        logger.warning("[SIQQIS_CORE] 采集超时")
    except Exception as e:
        logger.debug("[SIQQIS_CORE] 采集失败: %s", e)


def _siqqis_core_aggregate_hourly() -> None:
    """每 60 cycles：小时聚合。"""
    try:
        py = sys.executable
        subprocess.run(
            [py, "-m", "siqqis_core.collector_pipeline", "--aggregate-hourly"],
            capture_output=True,
            text=True,
            cwd=str(BASE_DIR),
            timeout=60, encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        logger.debug("[SIQQIS_CORE] 小时聚合完成")
    except Exception as e:
        logger.debug("[SIQQIS_CORE] 小时聚合失败: %s", e)


def _siqqis_core_aggregate_daily() -> None:
    """每 480 cycles：日聚合。"""
    try:
        py = sys.executable
        subprocess.run(
            [py, "-m", "siqqis_core.collector_pipeline", "--aggregate-daily"],
            capture_output=True,
            text=True,
            cwd=str(BASE_DIR),
            timeout=120, encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        logger.info("[SIQQIS_CORE] 日聚合完成")
    except Exception as e:
        logger.debug("[SIQQIS_CORE] 日聚合失败: %s", e)


def _siqqis_core_cleanup() -> None:
    """每 1440 cycles：清理过期数据。"""
    try:
        py = sys.executable
        subprocess.run(
            [py, "-m", "siqqis_core.collector_pipeline", "--cleanup"],
            capture_output=True,
            text=True,
            cwd=str(BASE_DIR),
            timeout=60, encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        logger.info("[SIQQIS_CORE] 过期数据清理完成")
    except Exception as e:
        logger.debug("[SIQQIS_CORE] 清理失败: %s", e)


def _feedback_bridge_aggregation() -> None:
    """每 240 cycles（2小时）：反馈聚合分析 + 修订建议生成。

    1. aggregate(days=7) 生成聚合报告
    2. generate_revision_suggestions(days=30) 生成修订建议
    3. 若有高优先级建议 → 写入 AI 收件箱通知大王
    4. 不自动提交提案（需大王手动 --submit）
    5. 聚合结果缓存到 data/siqqis_core/feedback_aggregation.json
    """
    try:
        py = sys.executable
        script = BASE_DIR / "siqqis_core" / "src" / "siqqis_core" / "scripts" / "feedback_analyzer.py"
        if not script.exists():
            logger.debug("[SIQQIS_CORE] feedback_analyzer 脚本不存在: %s", script)
            return
        result = subprocess.run(
            [py, str(script), "aggregation"],
            capture_output=True,
            text=True,
            cwd=str(BASE_DIR),
            timeout=120, encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if result.returncode != 0 or not result.stdout.strip():
            logger.debug("[SIQQIS_CORE] 反馈聚合执行异常: %s", (result.stderr or "")[:200])
            return
        data = json.loads(result.stdout)
        if "error" in data:
            logger.debug("[SIQQIS_CORE] 反馈聚合错误: %s", data["error"])
            return

        # 缓存到 data/siqqis_core/
        cache_dir = KING_DIR / "siqqis_core"
        cache_dir.mkdir(parents=True, exist_ok=True)
        cache_file = cache_dir / "feedback_aggregation.json"
        cache_payload = {
            "updated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "aggregate": data.get("aggregate", {}),
            "suggestions": data.get("suggestions", []),
            "high_priority_count": data.get("high_priority_count", 0),
            "high_priority": data.get("high_priority", []),
        }
        cache_file.write_text(json.dumps(cache_payload, ensure_ascii=False, indent=2), encoding="utf-8")
        logger.info("[SIQQIS_CORE] 反馈聚合已缓存至 %s", cache_file)

        # 若有高优先级建议 → 写入收件箱通知
        high_count = data.get("high_priority_count", 0)
        if high_count > 0:
            try:
                from scripts.agent.agent_inbox_utils import write_message
                high_list = data.get("high_priority", [])[:5]
                summaries = [f"{s.get('file_path', '?')}: {s.get('reason', '')[:60]}" for s in high_list]
                body = f"共 {high_count} 条高优先级规则修订建议。示例: " + "; ".join(summaries)[:180]
                write_message(
                    source="feedback_bridge_aggregation",
                    title=f"反馈聚合：{high_count} 条高优先级规则修订建议",
                    body=body,
                    priority="normal",
                    action_required="feedback_suggestions_review",
                    dedup_key="feedback_bridge_aggregation_high_priority",
                )
                logger.info("[SIQQIS_CORE] 高优先级建议已写入收件箱: %d 条", high_count)
            except Exception:
                pass
    except subprocess.TimeoutExpired:
        logger.warning("[SIQQIS_CORE] 反馈聚合超时 120s")
    except Exception as e:
        logger.debug("[SIQQIS_CORE] 反馈聚合失败: %s", e)
