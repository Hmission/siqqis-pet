"""
链路维度治理检查（chain_completeness / chain_continuity）。

2026-11-24 W15（ADR-0407）：pipeline_monitor_health 与 plana_chain_inspection 退役——
它们量的是 OneTakeMVP / Workflow Studio 的运行时（业务仓域），母仓没有生产方。

从 governance_health_check 拆出以降低单文件行数；签名与返回值保持兼容。
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Optional

BASE_DIR = Path(__file__).resolve().parent.parent.parent

try:
    from utils.env_bootstrap import bootstrap as _bootstrap

    _bootstrap(verbose=False)
    from utils.storage_roots import get_data_root as _get_data_root

    DATA_ROOT = _get_data_root()
except Exception:
    DATA_ROOT = BASE_DIR / "data"


def _read_json_if_exists(path: Path) -> Optional[Any]:
    try:
        if not path.exists():
            return None
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _load_chain_map() -> Optional[Any]:
    """加载 chain_map.json，优先本地 data/，其次 DATA_ROOT。"""
    for path in [BASE_DIR / "data" / "chain_map.json", DATA_ROOT / "chain_map.json"]:
        result = _read_json_if_exists(path)
        if result is not None:
            return result
    return None


# ADR-0407：这三类链没有母仓生产方（监控链 M1-M8 是空壳；PLANA 验收/治理投影链属业务仓域）。
# 只从**分母**剔除——分子仍按实际执行匹配；剔除后覆盖率仍 50%（warn），本刀不为凑绿。
NON_MOTHER_CHAIN_TYPES = frozenset({"监控链", "业务验收链", "治理投影链"})

# 全量扫描是默认口径：采样截断会漏掉窗口内的链 → 假低覆盖
# （同 ADR-0408 A1：链连续性按 mtime 只取 20 文件曾造 16 处假断裂）。
# 上限只作安全阀；命中必须显式写 scan_capped，读数按下界标注，绝不静默截断。
MAX_SCAN_FILES = 5000


def _mother_executable_chains(chains: list) -> tuple[list, list]:
    """按类型把链分成（母仓可执行, 非母仓）两桶；类型缺失一律保留（不拿没声明当业务链）。"""
    kept: list = []
    excluded: list = []
    for c in chains or []:
        if not isinstance(c, dict):
            kept.append(c)
            continue
        (excluded if str(c.get("type") or "") in NON_MOTHER_CHAIN_TYPES else kept).append(c)
    return kept, excluded


def check_chain_completeness(policy: Dict[str, Any]) -> Dict[str, Any]:
    """检查 chain_map 中定义的链路 vs chain_logs 中实际执行的链路覆盖率.

    chain_logs 既可能按 trace_id 分文件，也可能按日期聚合。覆盖分子必须从
    JSONL 行内读取 trace_id/chain_id，不能把文件 stem 当作执行 trace。
    """
    import json, time
    from datetime import datetime, timezone, timedelta
    from pathlib import Path
    from collections import Counter
    
    try:
        from utils.storage_roots import get_data_root as _get_data_root
        _data_root = Path(_get_data_root())
    except Exception:
        _data_root = BASE_DIR
    
    report = {
        "check": "chain_completeness",
        "chain_map_count": 0,
        "mother_chain_count": 0,
        "files_matched": 0,
        "scanned_files": 0,
        "scanned_entries": 0,
        "scan_capped": False,
        "executed_trace_ids": [],
        "executed_trace_count": 0,
        "force_returned_trace_count": 0,
        "executed_chain_ids": [],
        "coverage_pct": 0,
        "status": "error",
        "message": "",
    }
    
    # ── 1. 加载 chain_map ──────────────────────────────────
    chain_map = _load_chain_map()
    if not chain_map:
        report["message"] = "chain_map 未定义或为空"
        return report
    
    chains_all = chain_map if isinstance(chain_map, list) else chain_map.get("chains", [])
    chains, excluded_chains = _mother_executable_chains(chains_all)
    total_chains = len(chains)
    report["chain_map_count"] = len(chains_all)
    report["mother_chain_count"] = total_chains
    report["excluded_non_mother_chains"] = {
        "count": len(excluded_chains),
        "types": sorted({str(c.get("type") or "") for c in excluded_chains if isinstance(c, dict)}),
    }
    if total_chains == 0:
        report["message"] = "母仓可执行链为 0（全部命中业务/空壳域）→ 判据不空转，拒报覆盖率"
        report["status"] = "error"
        return report
    
    # ── 2. 扫描 chain_logs ─────────────────────────────────
    chain_logs_dirs = [
        DATA_ROOT / "chain_logs",
        BASE_DIR / "data" / "chain_logs",
        _data_root / "chain_logs",
    ]
    logs_dir = None
    for d in chain_logs_dirs:
        if d.exists():
            logs_dir = d
            break
    
    if not logs_dir:
        report["message"] = f"chain_logs 目录不存在 (checked: {[str(d) for d in chain_logs_dirs]})"
        return report
    
    files = sorted(logs_dir.glob("*.jsonl"))
    report["files_matched"] = len(files)
    
    if not files:
        report["message"] = "chain_logs 目录下无 .jsonl 文件"
        report["status"] = "fail"
        return report
    
    seven_days_ago = datetime.now(timezone.utc) - timedelta(days=7)
    executed_trace_ids: set = set()
    force_returned_trace_ids: set = set()
    executed_chain_ids: set = set()
    force_returned_count = 0
    scanned = 0
    log_count = 0
    log_count_excluding_force_returned = 0
    
    for f in files:
        if scanned >= MAX_SCAN_FILES:
            report["scan_capped"] = True
            break
        try:
            mtime = datetime.fromtimestamp(f.stat().st_mtime, tz=timezone.utc)
        except Exception:
            mtime = seven_days_ago
        if mtime < seven_days_ago:
            continue
        scanned += 1
        try:
            for line in f.read_text(encoding="utf-8").split("\n"):
                line = line.strip()
                if not line:
                    continue
                log_count += 1
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    continue
                
                # force_returned entry 天生无 chain_id（agent 从未 route 到具体链）
                # 计数单列，既不计入覆盖率也不计入执行 trace 体量
                if entry.get("status") == "force_returned":
                    force_returned_count += 1
                    trace_id = entry.get("trace_id")
                    if trace_id:
                        force_returned_trace_ids.add(trace_id)
                    continue
                
                log_count_excluding_force_returned += 1
                trace_id = entry.get("trace_id")
                if trace_id:
                    executed_trace_ids.add(trace_id)
                
                # 扩展 chain_id 提取深度，覆盖 extra.chain_decision.recommended_chain
                chain_id = (
                    entry.get("chain_id")
                    or entry.get("recommended_chain")
                    or (entry.get("extra") or {}).get("recommended_chain")
                    or (entry.get("extra") or {}).get("chain_id")
                    # 实际数据将 recommended_chain 嵌套在 extra.chain_decision 中
                    or (entry.get("extra") or {}).get("chain_decision", {}).get("recommended_chain")
                    or (entry.get("extra") or {}).get("specialist_decision", {}).get("recommended_chain")
                )
                if chain_id:
                    executed_chain_ids.add(chain_id)
        except Exception:
            continue
    
    report["scanned_files"] = scanned
    report["scanned_entries"] = log_count
    report["force_returned_entries"] = force_returned_count
    report["force_returned_trace_count"] = len(force_returned_trace_ids)
    report["executed_trace_ids"] = sorted(executed_trace_ids)
    report["executed_trace_count"] = len(executed_trace_ids)
    report["executed_chain_ids"] = sorted(executed_chain_ids)
    cap_note = (
        f"（扫描达上限 {MAX_SCAN_FILES} 文件，覆盖率为下界）" if report["scan_capped"] else ""
    )
    
    # ── 3. 计算覆盖率 ──────────────────────────────────────
    
    # 无任何带 chain_id 的执行记录 = 覆盖不可测（ADR-0406 三态）。
    # trace 体量证明不了链覆盖，不拿体量冒充 100%（旧兜底 = 假绿）。
    if not executed_chain_ids:
        report["coverage_pct"] = 0.0
        report["status"] = "skip"
        report["skip_kind"] = "unmeasured"
        report["message"] = (
            f"chain_map {total_chains} 条母仓可执行链，"
            f"7 天内扫描 {scanned} 个日志文件/{log_count} 行，"
            f"无任何带 chain_id 的执行记录（{len(executed_trace_ids)} 个执行 trace）"
            f"→ 覆盖率不可测{cap_note}"
        )
        return report
    
    covered_chain_ids = sorted(
        str(c.get("chain_id")) for c in chains if c.get("chain_id") in executed_chain_ids
    )
    uncovered_chain_ids = sorted(
        str(c.get("chain_id")) for c in chains if c.get("chain_id") not in executed_chain_ids
    )
    covered = len(covered_chain_ids)
    report["covered_chain_ids"] = covered_chain_ids
    report["uncovered_chain_ids"] = uncovered_chain_ids
    report["coverage_pct"] = round(covered / total_chains * 100, 1)
    report["status"] = "pass" if report["coverage_pct"] >= 80 else "warn"
    uncovered_note = ""
    if uncovered_chain_ids:
        shown = ", ".join(uncovered_chain_ids[:8])
        more = "…" if len(uncovered_chain_ids) > 8 else ""
        uncovered_note = f"；未覆盖链 {len(uncovered_chain_ids)} 条: {shown}{more}"
    report["message"] = (
        f"chain_map {total_chains} 条母仓可执行链，"
        f"{scanned} 个日志文件/{log_count} 行，"
        f"链 ID 匹配 {len(executed_chain_ids)} 个，"
        f"映射 {covered}/{total_chains} ({report['coverage_pct']}%)"
        f"（口径=母仓可执行链；已排除业务/空壳链 {len(excluded_chains)} 条；未活跃≠链路缺失，W3-a 2026-09-17 补注）"
        f"{uncovered_note}"
        f"{cap_note}"
    )
    return report


def check_chain_continuity(policy: Dict[str, Any]) -> Dict[str, Any]:
    """检查 chain_logs 的全局区块链式哈希连续性。

    注意：DATA_ROOT 可能指向 NAS（utils.storage_roots.get_data_root）。
    测试若以 tmp_path 隔离，必须同时 monkeypatch BASE_DIR 与 DATA_ROOT，
    只 monkeypatch 其中之一会留下"半模拟"缺口。详见 pitfall EXP-GOV-006。
    """
    chain_logs_dir = DATA_ROOT / "chain_logs"
    baseline = None
    try:
        baseline_path = DATA_ROOT / "cip_baseline.json"
        if baseline_path.exists():
            baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
    except Exception:
        baseline = None

    try:
        if not chain_logs_dir.exists():
            return {
                "check": "chain_continuity",
                "status": "skip",
                "skip_kind": "unmeasured",
                "details": "no data",
                "message": "chain_logs 目录不存在，跳过检查",
                "break_buckets": {},
            }
        # ADR-0408 A1：全量读取（当前 121 文件 / 336 条哈希记录，开销可忽略）。
        # 旧实现按 mtime 只取 20 个文件 → 中间文件未入样 → 前驱哈希找不到 → 假断裂
        # （2026-11-24 实测：20 文件 82 条 → 16 断；全量 336 条 → 0 断）。
        files = sorted(chain_logs_dir.glob("*.jsonl"))
    except OSError as e:
        return {
            "check": "chain_continuity",
            "status": "skip",
            "skip_kind": "unmeasured",
            "details": "no data",
            "message": f"读取chain_logs异常，跳过检查: {str(e)[:100]}",
            "break_buckets": {},
        }

    entries_with_hash = []
    for f in files:
        try:
            with open(f, "r", encoding="utf-8", errors="replace") as fh:
                for line_idx, line in enumerate(fh):
                    if not line.strip():
                        continue
                    try:
                        entry = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if "prev_hash" not in entry or "block_hash" not in entry:
                        continue
                    entries_with_hash.append(
                        {
                            "ts": entry.get("ts", ""),
                            "prev_hash": entry.get("prev_hash"),
                            "block_hash": entry.get("block_hash"),
                            "trace_id": entry.get("trace_id"),
                            "agent_id": entry.get("agent_id"),
                            "_file": f.name,
                            "_line_idx": line_idx,
                        }
                    )
        except OSError:
            continue

    if not entries_with_hash:
        return {
            "check": "chain_continuity",
            "status": "pass",
            "continuous": True,
            "breaks": 0,
            "total_entries": 0,
            "sampled_files": len(files),
            "details": "无含 prev_hash/block_hash 的记录",
            "baseline": baseline,
            "break_samples": [],
            "break_buckets": {},
        }

    def _parse_ts(value: str) -> datetime:
        if not value:
            return datetime.min.replace(tzinfo=timezone.utc)
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return datetime.min.replace(tzinfo=timezone.utc)

    entries_with_hash.sort(key=lambda entry: (_parse_ts(entry["ts"]), entry["_file"], entry["_line_idx"]))

    baseline_hash = None
    if baseline:
        baseline_ts = _parse_ts(str(baseline.get("ts", "")))
        baseline_hash = baseline.get("last_hash")
        entries_with_hash = [entry for entry in entries_with_hash if _parse_ts(entry["ts"]) >= baseline_ts]

    if not entries_with_hash:
        return {
            "check": "chain_continuity",
            "status": "pass",
            "continuous": True,
            "breaks": 0,
            "total_entries": 0,
            "sampled_files": len(files),
            "details": "baseline 生效后暂无新链路记录" if baseline else "无含 prev_hash/block_hash 的记录",
            "baseline": baseline,
            "break_samples": [],
            "break_buckets": {},
        }

    total_entries = len(entries_with_hash)
    total_breaks = 0
    break_samples = []
    break_buckets: Dict[str, int] = {
        "rebaseline_or_baseline_drift": 0,
        "prev_hash_mismatch": 0,
    }
    # ADR-0408 A1：链是全局单链（chain_logger 在 CIP 锁下读取全局 last_hash）。
    # 判据 = 按 ts 全局排序后逐条验 prev_hash ↔ 上一条 block_hash：
    #   · 内部错链 → prev_hash_mismatch（可行动，真断裂）
    #   · 链首与 cip_baseline 快照不接 → rebaseline_or_baseline_drift（信息项，不计 warn；
    #     基线是本地快照，不是链契约。2026-11-24 实测该基线停在 2026-05-11）
    for i, entry in enumerate(entries_with_hash):
        if i == 0:
            if baseline_hash and entry["prev_hash"] != baseline_hash:
                total_breaks += 1
                break_buckets["rebaseline_or_baseline_drift"] += 1
                if len(break_samples) < 5:
                    break_samples.append(
                        {
                            "trace_id": entry["trace_id"],
                            "agent_id": entry["agent_id"],
                            "ts": entry["ts"],
                            "file": entry["_file"],
                            "expected_prev_hash": str(baseline_hash)[:12],
                            "actual_prev_hash": str(entry["prev_hash"])[:12],
                            "break_bucket": "rebaseline_or_baseline_drift",
                            "prev_file": None,
                        }
                    )
            continue
        prev = entries_with_hash[i - 1]
        if entry["prev_hash"] != prev["block_hash"]:
            total_breaks += 1
            break_buckets["prev_hash_mismatch"] += 1
            if len(break_samples) < 5:
                break_samples.append(
                    {
                        "trace_id": entry["trace_id"],
                        "agent_id": entry["agent_id"],
                        "ts": entry["ts"],
                        "file": entry["_file"],
                        "expected_prev_hash": str(prev["block_hash"])[:12],
                        "actual_prev_hash": str(entry["prev_hash"])[:12],
                        "break_bucket": "prev_hash_mismatch",
                        "prev_file": prev["_file"],
                    }
                )

    # 只有内部错链可行动；基线漂移是信息项（ADR-0408 A1）
    actionable_breaks = break_buckets["prev_hash_mismatch"]
    status = "warn" if actionable_breaks > 0 else "pass"
    details = (
        f"baseline 后共 {total_entries} 条含哈希记录，{total_breaks} 处断裂"
        if baseline
        else f"共 {total_entries} 条含哈希记录，{total_breaks} 处断裂"
    )
    if break_buckets["rebaseline_or_baseline_drift"]:
        details += (
            f"（其中基线漂移 {break_buckets['rebaseline_or_baseline_drift']} 条属信息项，不计 warn）"
        )
    return {
        "check": "chain_continuity",
        "status": status,
        "continuous": actionable_breaks == 0,
        "breaks": total_breaks,
        "actionable_breaks": actionable_breaks,
        "total_entries": total_entries,
        "sampled_files": len(files),
        "details": details,
        "baseline": baseline,
        "break_samples": break_samples,
        "break_buckets": break_buckets,
    }
