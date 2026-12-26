"""意图分类指标缓存刷新器 — 把正源（PG chat.messages）投影成 genome 探针可读的本地快照。

为什么要有这一层（2026-09-06 评分体检 ADR-0376 L10）：
`king_console/services/intent_classifier.py` 这个器官真实存在，但它的指标正源在
`chat_store.get_intent_metrics_from_db()`（PG `chat.messages.metadata->>'intent'`）；
而 genome 探针过去只看 `data/model_usage_unified.jsonl` 的 `task_type`，关键词降级路径
根本不写用量日志 → 该节点在任何一天都只能是「无样本」（永久假断供）。

但不能把 PG 查询直接塞进 genome 热路径：天体仪重建频率高（进程内缓存 90 分钟 + 多消费方
并发调用），一次慢查询/连接抖动会拖慢整张图。故分工：

- 本脚本（低频·可由 daemon 触发）：读正源 → 写 `data/governance/intent_metrics.json`
- 探针（高频·零副作用）：只读该快照，超 TTL 即如实报断供

诚实性约束：
- 正源不可达（`_is_db()` 为假 = 当前存储后端非 PG，或连接失败）时，**不写假数据、也不覆盖
  上一份好快照**，只回非零 + 指名原因；探针侧因快照陈旧而报断供，这是真状态。
- 不猜 metadata 键名：意图来源分别按 `intent_source` / `classifier` 统计，取不到即计入
  `source_unknown`（不折算成"自动分类成功"）。

用法:
  python scripts/governance/refresh_intent_metrics_cache.py [--days 7]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from utils.env_bootstrap import bootstrap  # noqa: E402

bootstrap(verbose=False)

OUT_PATH = PROJECT_ROOT / "data" / "governance" / "intent_metrics.json"
SCHEMA = "intent_metrics.v1"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _atomic_write(path: Path, payload: dict) -> None:
    """原子写 + 回读校验（与仓内治理产物同一套纪律，禁半截文件被探针当新鲜读）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    json.loads(tmp.read_text(encoding="utf-8"))  # 自检可读
    os.replace(tmp, path)


def _query_source(days: int) -> tuple[dict | None, str | None]:
    """读正源。返回 (指标 dict, 失败原因)。"""
    try:
        from database.storage_bridge import _is_db
    except Exception as e:
        return None, f"storage_bridge 导入失败：{type(e).__name__}: {e}"[:120]
    if not _is_db():
        return None, "当前存储后端非 PostgreSQL（storage_bridge._is_db()=False）→ 正源不可达"

    try:
        from king_console.chat_store import _get_conn, get_intent_metrics_from_db
    except Exception as e:
        return None, f"chat_store 导入失败：{type(e).__name__}: {e}"[:120]

    metrics = get_intent_metrics_from_db(days=days)
    if not isinstance(metrics, dict) or metrics.get("ok") is False:
        return None, f"正源查询失败：{str(metrics.get('message') or metrics)[:140]}"

    conn = _get_conn()
    source_split = {"declared_auto": 0, "declared_keyword": 0, "source_unknown": 0}
    total_tagged = 0
    if conn is not None:
        try:
            # 键名不假设：intent_source 与 classifier 两路都查，取不到归 unknown
            rows = conn.execute(
                """
                SELECT COALESCE(metadata->>'intent_source', metadata->>'classifier') AS src,
                       COUNT(1) AS cnt
                FROM chat.messages
                WHERE role = 'assistant'
                  AND ts >= NOW() - INTERVAL '1 day' * %s
                  AND metadata->>'intent' IS NOT NULL
                GROUP BY 1
                """,
                (days,),
            ).fetchall()
            for src, cnt in rows:
                total_tagged += int(cnt)
                s = str(src or "").strip().lower()
                if not s or s in ("none", "null"):
                    source_split["source_unknown"] += int(cnt)
                elif "keyword" in s or "fallback" in s:
                    source_split["declared_keyword"] += int(cnt)
                else:
                    source_split["declared_auto"] += int(cnt)
        except Exception as e:  # 分类来源统计不了，不影响主指标（但如实标 unknown）
            source_split["note"] = f"来源统计查询失败：{str(e)[:100]}"
        finally:
            try:
                conn.close()
            except Exception:
                pass

    by_intent = metrics.get("by_intent") or {}
    total = int(metrics.get("total") or 0)
    known = source_split["declared_auto"] + source_split["declared_keyword"]
    return {
        "days": days,
        "total_tagged_messages": total or total_tagged,
        "distinct_intents": len(by_intent),
        "by_intent": by_intent,
        "classifier_source_split": source_split,
        # 自动分类占比：只按显式声明算；一条都没声明 → None（不是 0，也不是 1）
        "auto_share": (round(source_split["declared_auto"] / known, 3) if known else None),
        "auto_share_basis": "metadata.intent_source/classifier 显式声明；未声明计入 source_unknown",
    }, None


def main() -> int:
    ap = argparse.ArgumentParser(description="刷新意图分类指标快照（genome 探针的正源代理）")
    ap.add_argument("--days", type=int, default=7, help="统计窗口天数（默认 7）")
    args = ap.parse_args()

    metrics, err = _query_source(args.days)
    if err:
        # 不覆盖上一份快照：探针会因超 TTL 自己报断供，那才是真状态
        print(json.dumps({"ok": False, "reason": err, "out": str(OUT_PATH)}, ensure_ascii=False))
        return 3

    _atomic_write(OUT_PATH, {"schema_version": SCHEMA, "generated_at": _now_iso(),
                             "source": "king_console.chat_store.get_intent_metrics_from_db（PG chat.messages）",
                             **metrics})
    print(json.dumps({"ok": True, "out": str(OUT_PATH), "total": metrics["total_tagged_messages"],
                      "distinct_intents": metrics["distinct_intents"], "auto_share": metrics["auto_share"]},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
