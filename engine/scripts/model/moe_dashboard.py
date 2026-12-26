"""
MoE 仪表盘 CLI — Phase 4 闭环监控入口。

用法：
  python scripts/model/moe_dashboard.py              # 总览
  python scripts/model/moe_dashboard.py --shadow      # 影子学习统计
  python scripts/model/moe_dashboard.py --recent 20   # 最近 N 条调用详情
  python scripts/model/moe_dashboard.py --json        # JSON 格式输出
"""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

MOE_LOG = ROOT / "data" / "moe_execution_log.jsonl"
SHADOW_LOG = ROOT / "data" / "shadow_learning_log.jsonl"


def read_jsonl(path: Path, last_n: int = 500) -> list[dict]:
    if not path.exists():
        return []
    try:
        lines = path.read_text(encoding="utf-8").strip().splitlines()[-last_n:]
        entries = []
        for line in lines:
            try:
                entries.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return entries
    except Exception:
        return []


def moe_overview(entries: list[dict]) -> dict:
    """MoE 总览统计。"""
    if not entries:
        return {"total": 0, "message": "无 MoE 执行记录"}

    total = len(entries)
    by_task = {}
    by_decision = {}
    opus_calls = 0
    total_tokens_saved = 0
    total_retries = 0
    latencies: list[int] = []
    model_calls = {"sub_brain": 0, "legacy_32b_alias": 0}

    for e in entries:
        task = e.get("task_type", "unknown")
        by_task[task] = by_task.get(task, 0) + 1

        dec = e.get("decision", e.get("outcome", "unknown"))
        by_decision[dec] = by_decision.get(dec, 0) + 1

        if e.get("opus_intervened"):
            opus_calls += 1

        total_tokens_saved += e.get("tokens_saved", 0)
        total_retries += e.get("retries", 0)

        for m in e.get("models_invoked", []):
            name = m.get("model", "")
            if "235b" in name.lower() or "sub_brain" in name.lower() or "qwen3-coder-next" in name.lower():
                model_calls["sub_brain"] += 1
            elif "coder" in name.lower() or "qwen25" in name.lower():
                model_calls["legacy_32b_alias"] += 1
            elif "32b" in name.lower() or "32B" in name:
                model_calls["legacy_32b_alias"] += 1
            lat = m.get("latency_ms", 0)
            if lat > 0:
                latencies.append(lat)

    avg_lat = round(sum(latencies) / len(latencies)) if latencies else 0

    opus_rate = round(opus_calls / total * 100, 1)
    return {
        "total_moe_calls": total,
        "by_task_type": by_task,
        "by_decision": by_decision,
        "local_success_rate": f"{round(100 - opus_rate, 1)}%",
        "opus_intervention_rate": f"{opus_rate}%",
        "total_tokens_saved": total_tokens_saved,
        "total_retries": total_retries,
        "model_calls": model_calls,
        "avg_latency_ms": avg_lat,
    }


def shadow_overview(entries: list[dict]) -> dict:
    """影子学习统计。"""
    if not entries:
        return {"total": 0, "message": "无影子学习记录"}

    total = len(entries)
    categories = {}
    parse_8b = parse_32b = 0
    lat_8b = lat_32b = 0

    for e in entries:
        cat = e.get("comparison", {}).get("category", "unknown")
        categories[cat] = categories.get(cat, 0) + 1
        if e.get("8b", {}).get("parsed"):
            parse_8b += 1
        if e.get("32b", {}).get("parsed"):
            parse_32b += 1
        lat_8b += e.get("8b", {}).get("latency_ms", 0)
        lat_32b += e.get("32b", {}).get("latency_ms", 0)

    consensus = sum(1 for e in entries if e.get("comparison", {}).get("models_agree"))

    return {
        "total_shadow_runs": total,
        "categories": categories,
        "8b_parse_rate": f"{round(parse_8b / total * 100, 1)}%",
        "32b_parse_rate": f"{round(parse_32b / total * 100, 1)}%",
        "consensus_rate": f"{round(consensus / total * 100, 1)}%",
        "avg_latency_ms": {
            "8b": round(lat_8b / total),
            "32b": round(lat_32b / total),
        },
    }


def recent_calls(entries: list[dict], n: int = 10) -> list[dict]:
    """最近 N 条调用。"""
    recent = entries[-n:]
    result = []
    for e in recent:
        item = {
            "ts": e.get("ts", ""),
            "task": e.get("task_type", ""),
            "file": e.get("file_path", ""),
            "decision": e.get("decision", e.get("outcome", "")),
            "opus": e.get("opus_intervened", False),
        }
        models = e.get("models_invoked", [])
        if models:
            item["models"] = [f"{m.get('model', '?')}({m.get('latency_ms', 0)}ms)" for m in models]
        result.append(item)
    return result


def print_table(title: str, data: dict):
    """简洁的表格输出。"""
    print(f"\n{'='*50}")
    print(f"  {title}")
    print(f"{'='*50}")
    for k, v in data.items():
        if isinstance(v, dict):
            print(f"  {k}:")
            for k2, v2 in v.items():
                print(f"    {k2}: {v2}")
        else:
            print(f"  {k}: {v}")
    print()


def main():
    parser = argparse.ArgumentParser(description="MoE Dashboard")
    parser.add_argument("--shadow", action="store_true", help="显示影子学习统计")
    parser.add_argument("--recent", type=int, default=0, help="显示最近 N 条调用详情")
    parser.add_argument("--json", action="store_true", help="JSON 格式输出")
    args = parser.parse_args()

    moe_entries = read_jsonl(MOE_LOG)
    shadow_entries = read_jsonl(SHADOW_LOG)

    if args.json:
        output = {}
        output["moe"] = moe_overview(moe_entries)
        if args.shadow:
            output["shadow"] = shadow_overview(shadow_entries)
        if args.recent > 0:
            output["recent"] = recent_calls(moe_entries, args.recent)
        print(json.dumps(output, ensure_ascii=False, indent=2))
        return

    print_table("MoE 执行总览", moe_overview(moe_entries))

    if args.shadow:
        print_table("影子学习统计", shadow_overview(shadow_entries))

    if args.recent > 0:
        calls = recent_calls(moe_entries, args.recent)
        print(f"\n--- 最近 {len(calls)} 条调用 ---")
        for i, c in enumerate(calls, 1):
            models_str = ", ".join(c.get("models", []))
            opus_flag = " [OPUS]" if c.get("opus") else ""
            print(f"  {i}. [{c['ts']}] {c['task']} | {c['file']} | {c['decision']}{opus_flag} | {models_str}")
        print()


if __name__ == "__main__":
    main()
