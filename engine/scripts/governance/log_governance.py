"""
日志治理引擎 — L1-L4一体化（保留策略/轮转/归档/告警去重/健康仪表盘）

治理范围：
- JSONL日志（data/下所有.jsonl + logs/下所有）
- 链路日志（data/chain_logs/*.jsonl）
- 会话快照（data/session/*.json）
- 治理指标（data/governance/*.jsonl）

用法:
  python scripts/governance/log_governance.py --check             # 检查所有日志健康状况
  python scripts/governance/log_governance.py --rotate --dry-run  # 预览轮转+压缩
  python scripts/governance/log_governance.py --rotate            # 执行轮转+压缩
  python scripts/governance/log_governance.py --clean --dry-run   # 预览过期清理
  python scripts/governance/log_governance.py --clean             # 按保留策略清理过期
  python scripts/governance/log_governance.py --dashboard         # 输出健康仪表盘
  python scripts/governance/log_governance.py --dedupe-alerts     # 告警去重
  python scripts/governance/log_governance.py --full              # 全量治理（check+rotate+clean+dedupe）
"""

import argparse
import gzip
import json
import os
import shutil
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent.parent
from utils.storage_roots import get_log_root
LOG_ROOT = get_log_root()

RETENTION_POLICY = {
    "chain_logs": {"days": 14, "max_files": 200},
    "session": {"hours": 24, "max_files": 100},
    "moe_execution_log.jsonl": {"days": 14, "max_size_mb": 50},
    "thinking_breadcrumbs.jsonl": {"days": 7, "max_size_mb": 20},
    "shadow_learning_log.jsonl": {"days": 14, "max_size_mb": 30},
    "model_usage_unified.jsonl": {"days": 30, "max_size_mb": 50},
    "logs/slowreq.jsonl": {"days": 7, "max_size_mb": 20, "keep_lines": 5000},
    "logs/subprocess_popup_tracker.jsonl": {"days": 7, "max_size_mb": 20, "keep_lines": 2000},
    "logs/execution_stability_packets.jsonl": {"days": 14, "max_size_mb": 20, "keep_lines": 5000},
    # W5c（2026-11-25）：session_mind 审计事件流 22MB 越过 log_health 20MB 告警线，而
    # RETENTION_POLICY 里没有它 —— 告警说该轮转、轮转清单里没有它：修不掉的红灯＝噪音。
    # 阈值与告警线对齐（20MB，不抬），保尾 5000 行（metrics 聚合窗口 24h 足够覆盖）。
    "logs/session_mind_events.jsonl": {"days": 14, "max_size_mb": 20, "keep_lines": 5000},
    "data/king_evolution/daemon.log": {"days": 7, "max_size_mb": 20, "keep_lines": 4000},
    "logs/siqqis_core_admin_8888.log": {"days": 7, "max_size_mb": 30, "keep_lines": 4000},  # 2026-09-19 W2：8888 admin stdout 纳管（41MB 逼近 block 线，超阈轮转保尾）
    # keep_lines：超限时保留尾部行数，与 governance_health_check 的 log_health 告警线对齐
    "data/governance/log_alerts.jsonl": {"days": 30, "max_size_mb": 10, "keep_lines": 35000},
    "data/governance/metrics_history.jsonl": {"days": 90, "max_size_mb": 20},
    "data/governance/runtime_metrics_history.jsonl": {"days": 90, "max_size_mb": 20},
    "data/governance/governance_metrics_history.jsonl": {"days": 90, "max_size_mb": 20},
    "data/governance/kernel_events.jsonl": {"days": 30, "max_size_mb": 10},
    "logs/server_*.jsonl": {"days": 7, "max_size_mb": 100},
    # 画布/流水线调试日志可能单文件极大；超限则尾部保留 + 归档头部
    "logs/workflow_debug_*.log": {"days": 3, "max_size_mb": 20, "keep_lines": 15000},
    # ADR-0351: NSSM stdout/stderr per-service 纳管（保留策略参考，实际清理由 rotate_logs.py 执行）
    "logs/*_stdout.log": {"days": 3, "max_size_mb": 50},
    "logs/*_stderr.log": {"days": 7, "max_size_mb": 100},
    # ADR-0351: NSSM AppRotate .log.gz 归档生命周期（14天过期自动清理）
    "logs/*.log.gz": {"days": 14},
}

ARCHIVE_DIR = BASE_DIR / "backups" / "log_archives"

# ─── 原地轮转安全名单（reopen-append 写者 · W5c 2026-11-25）───
# `_looks_active` 默认拒绝在活文件上原地轮转，理由是"写者 offset 未重置 → 截断必回弹"
# （实测 62.58MB → 保尾 327KB → 秒级回弹 65.7MB）。但那条血证只适用于**长生命周期句柄**
# 的写者。每写一次就重开句柄的写者，截断后追加不会回弹到旧 offset —— 逐条核过 reopen
# 语义才可登记在这里；没登记的一律按默认保护拒绝。
# 反过来说：光在 RETENTION_POLICY 里补一条**不构成**处置路径 —— 活文件被 `_looks_active`
# 挡掉，红灯照样修不掉（W5c 病灶）。登记必须带可核验的 reopen 证据。
INPLACE_ROTATION_SAFE = {
    "logs/session_mind_events.jsonl": (
        "scripts/agent/session_mind_events.py::log_event 与 .qoder|.cursor/hooks/gate-guard.py::"
        "_log_event 每条事件都 open(path,'a') 新建句柄 + file_mutex 串行，无跨写入持久 offset"
    ),
}


def _summary_index_path() -> Path:
    return BASE_DIR / "data" / "cognitive_distill" / "log_archive_summaries.jsonl"


def _extract_jsonl_summary(text: str, max_samples: int = 2000) -> dict:
    """给小脑/蒸馏链使用的轻量结构摘要；只采样归档段，不改写原文。"""
    key_counter: Counter[str] = Counter()
    type_counter: Counter[str] = Counter()
    first_ts = None
    last_ts = None
    parsed = 0

    for raw in text.splitlines()[:max_samples]:
        line = raw.strip()
        if not line or not line.startswith("{"):
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(obj, dict):
            continue
        parsed += 1
        key_counter.update(str(k) for k in obj.keys())
        for key in ("type", "event", "event_type", "kind", "source", "level", "status"):
            value = obj.get(key)
            if value:
                type_counter.update([f"{key}:{str(value)[:80]}"])
        ts = obj.get("timestamp") or obj.get("ts") or obj.get("time") or obj.get("created_at")
        if isinstance(ts, str) and ts:
            first_ts = first_ts or ts
            last_ts = ts

    return {
        "sampled_lines": min(max_samples, len(text.splitlines())),
        "parsed_json_lines": parsed,
        "top_keys": key_counter.most_common(12),
        "top_event_markers": type_counter.most_common(12),
        "first_timestamp": first_ts,
        "last_timestamp": last_ts,
    }


def _write_archive_summary(
    *,
    rel: str,
    archive_path: Path,
    archive_text: str,
    kept_text: str,
    archived_lines: int,
    kept_lines: int,
) -> dict:
    summary = {
        "kind": "log_archive_summary",
        "schema_version": "0.1",
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "source_file": rel,
        "archive": str(archive_path.relative_to(BASE_DIR)).replace("\\", "/"),
        "summary_file": "",
        "archived_lines": archived_lines,
        "kept_lines": kept_lines,
        "archived_bytes": len(archive_text.encode("utf-8", errors="replace")),
        "kept_bytes": len(kept_text.encode("utf-8", errors="replace")),
        "jsonl_summary": _extract_jsonl_summary(archive_text),
    }
    summary_path = archive_path.with_suffix(archive_path.suffix + ".summary.json")
    summary["summary_file"] = str(summary_path.relative_to(BASE_DIR)).replace("\\", "/")
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    index_path = _summary_index_path()
    index_path.parent.mkdir(parents=True, exist_ok=True)
    with index_path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(summary, ensure_ascii=False) + "\n")
    return summary


def _split_log_for_rotation(content: str, max_mb: float, keep_lines: int) -> tuple[str, str] | None:
    """
    将超大日志切分为 (归档段, 保留段)。若体积/行数均不需要切分则返回 None。
    处理「整文件极少换行」导致按行无法归档的情况。
    """
    lines = content.splitlines()
    if len(lines) > keep_lines:
        kept = "\n".join(lines[-keep_lines:]) + ("\n" if lines[-keep_lines:] else "")
        arch = "\n".join(lines[:-keep_lines])
        return arch, kept
    enc = content.encode("utf-8")
    keep_b = int(max(256 * 1024, max_mb * 0.35 * 1024 * 1024))
    if len(enc) <= keep_b:
        return None
    return (
        enc[:-keep_b].decode("utf-8", errors="replace"),
        enc[-keep_b:].decode("utf-8", errors="replace"),
    )


def _rotate_one_oversized_file(f: Path, rel: str, max_mb: float, keep_lines: int, dry_run: bool = False) -> dict | None:
    size_mb = f.stat().st_size / (1024 * 1024)
    if size_mb <= max_mb:
        return None
    content = f.read_text(encoding="utf-8", errors="replace")
    split = _split_log_for_rotation(content, max_mb, keep_lines)
    if not split:
        return None
    archive_text, kept_text = split
    if not archive_text:
        return None
    arch_lines = archive_text.count("\n") + (1 if archive_text and not archive_text.endswith("\n") else 0)
    kept_lines = kept_text.count("\n") + (1 if kept_text and not kept_text.endswith("\n") else 0)
    archive_name = f"{f.stem}_{datetime.now().strftime('%Y%m%d_%H%M%S')}{f.suffix}.gz"
    archive_path = ARCHIVE_DIR / archive_name
    if dry_run:
        return {
            "file": rel,
            "archived_lines": arch_lines,
            "kept_lines": kept_lines,
            "archive": str(archive_path.relative_to(BASE_DIR)),
            "dry_run": True,
        }
    ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
    with gzip.open(archive_path, "wt", encoding="utf-8") as gz:
        gz.write(archive_text)
    out = kept_text if kept_text.endswith("\n") else (kept_text + "\n")
    f.write_text(out, encoding="utf-8")
    summary = _write_archive_summary(
        rel=rel,
        archive_path=archive_path,
        archive_text=archive_text,
        kept_text=kept_text,
        archived_lines=arch_lines,
        kept_lines=kept_lines,
    )
    return {
        "file": rel,
        "archived_lines": arch_lines,
        "kept_lines": kept_lines,
        "archive": str(archive_path.relative_to(BASE_DIR)),
        "summary_file": summary["summary_file"],
    }


def check_all_logs() -> dict:
    """L1: 检查所有日志文件的健康状况。"""
    results = {
        "total_files": 0,
        "total_size_mb": 0,
        "oversized": [],
        "stale": [],
        "empty": [],
        "log_groups": {},
    }

    log_locations = [
        (BASE_DIR / "data", "*.jsonl"),
        (BASE_DIR / "data" / "chain_logs", "*.jsonl"),
        (BASE_DIR / "data" / "governance", "*.jsonl"),
        (BASE_DIR / "data" / "session", "*.json"),
        (LOG_ROOT, "*.jsonl"),
        (LOG_ROOT, "*.log"),
    ]

    now = time.time()

    for directory, pattern in log_locations:
        if not directory.exists():
            continue
        for f in directory.glob(pattern):
            if not f.is_file():
                continue

            results["total_files"] += 1
            size_mb = f.stat().st_size / (1024 * 1024)
            results["total_size_mb"] += size_mb
            age_hours = (now - f.stat().st_mtime) / 3600

            group = str(directory.relative_to(BASE_DIR))
            if group not in results["log_groups"]:
                results["log_groups"][group] = {"count": 0, "size_mb": 0}
            results["log_groups"][group]["count"] += 1
            results["log_groups"][group]["size_mb"] += size_mb

            if size_mb > 50:
                results["oversized"].append(
                    {
                        "file": str(f.relative_to(BASE_DIR)),
                        "size_mb": round(size_mb, 1),
                    }
                )
            if f.stat().st_size == 0:
                results["empty"].append(str(f.relative_to(BASE_DIR)))

    results["total_size_mb"] = round(results["total_size_mb"], 1)
    for g in results["log_groups"].values():
        g["size_mb"] = round(g["size_mb"], 1)

    return results


def _looks_active(p: Path) -> bool:
    """W34：活文件判据——近期仍写入（<300s）或 Windows 句柄占用（原地 rename 被拒）。

    活跃文件不得 in-place 轮转：写者 offset 未重置，截断必回弹
    （实测 62.58MB→保尾327KB→秒级回弹 65.7MB；根治=siqqis_core_boot 日切+停窗处理）。
    """
    try:
        if time.time() - p.stat().st_mtime < 300:
            return True
    except OSError:
        return True
    try:
        os.rename(p, p)  # 同路径 rename：打开中（未 share-delete）会 PermissionError
        return False
    except OSError:
        return True


def rotate_logs(dry_run: bool = False) -> dict:
    """L3: 日志轮转——大文件分片+旧文件压缩归档。"""
    rotated = []
    active_skipped = []

    from utils.storage_roots import get_king_evolution_root  # P3 拆桥(2026-09-05): 热根统一寻址
    rotatable_files = [
        BASE_DIR / "data" / "moe_execution_log.jsonl",
        BASE_DIR / "data" / "thinking_breadcrumbs.jsonl",
        BASE_DIR / "data" / "shadow_learning_log.jsonl",
        BASE_DIR / "data" / "model_usage_unified.jsonl",
        LOG_ROOT / "slowreq.jsonl",
        LOG_ROOT / "subprocess_popup_tracker.jsonl",
        LOG_ROOT / "execution_stability_packets.jsonl",
        # W5c：session_mind 事件流的落点是 BASE_DIR/logs（session_mind_events.py 与
        # .qoder/hooks/gate-guard.py 都按仓库根硬写），不走 SIQQIS_LOG_ROOT 热根 → 用 BASE_DIR，
        # 用 LOG_ROOT 会在他机/热根配置下空转（同下方 stdout 日志的取根纪律）。
        BASE_DIR / "logs" / "session_mind_events.jsonl",
        # W34：admin/daemon stdout 已日切化（siqqis_core_boot 落点带启动时刻）——glob 收纳全部日切件；
        # 根用 BASE_DIR/logs（=boot 写点；LOG_ROOT 经 SIQQIS_LOG_ROOT=./logs 解析到热根会全部空转）。
        *sorted((BASE_DIR / "logs").glob("siqqis_core_admin_8888*.log")),
        *sorted((BASE_DIR / "logs").glob("king_daemon_stdout*.log")),
        get_king_evolution_root() / "daemon.log",
        BASE_DIR / "data" / "governance" / "log_alerts.jsonl",
    ]

    for f in rotatable_files:
        if not f.exists():
            continue
        rel = str(f.relative_to(BASE_DIR)).replace("\\", "/")
        if _looks_active(f) and rel not in INPLACE_ROTATION_SAFE:
            active_skipped.append(rel)
            continue
        policy = RETENTION_POLICY.get(rel, RETENTION_POLICY.get(f.name, {}))
        max_mb = policy.get("max_size_mb", 50)
        keep_lines = policy.get("keep_lines", 1000)
        rec = _rotate_one_oversized_file(f, rel, max_mb, keep_lines, dry_run=dry_run)
        if rec:
            rotated.append(rec)

    # workflow_debug*.log：glob 多文件，策略键为通配前缀
    wf_policy = RETENTION_POLICY.get("logs/workflow_debug_*.log", {"max_size_mb": 20, "keep_lines": 15000})
    _logs = LOG_ROOT
    if _logs.exists():
        for f in sorted(_logs.glob("workflow_debug*.log")):
            if not f.is_file():
                continue
            rel = str(f.relative_to(BASE_DIR)).replace("\\", "/")
            max_mb = wf_policy.get("max_size_mb", 20)
            keep_lines = wf_policy.get("keep_lines", 15000)
            rec = _rotate_one_oversized_file(f, rel, max_mb, keep_lines, dry_run=dry_run)
            if rec:
                rotated.append(rec)

        server_policy = RETENTION_POLICY.get("logs/server_*.jsonl", {"max_size_mb": 100, "keep_lines": 10000})
        for f in sorted(_logs.glob("server_*.jsonl")):
            if not f.is_file():
                continue
            rel = str(f.relative_to(BASE_DIR)).replace("\\", "/")
            max_mb = server_policy.get("max_size_mb", 100)
            keep_lines = server_policy.get("keep_lines", 10000)
            rec = _rotate_one_oversized_file(f, rel, max_mb, keep_lines, dry_run=dry_run)
            if rec:
                rotated.append(rec)

    return {"rotated": rotated, "count": len(rotated), "active_skipped": active_skipped, "dry_run": dry_run}


def clean_expired(dry_run: bool = False) -> dict:
    """L1/L2: 按保留策略清理过期文件。"""
    cleaned = []
    now = time.time()

    chain_logs_dir = BASE_DIR / "data" / "chain_logs"
    if chain_logs_dir.exists():
        max_age = RETENTION_POLICY["chain_logs"]["days"] * 86400
        max_files = RETENTION_POLICY["chain_logs"]["max_files"]
        chain_files = sorted(chain_logs_dir.glob("*.jsonl"), key=lambda p: p.stat().st_mtime)

        for f in chain_files:
            if now - f.stat().st_mtime > max_age:
                if not dry_run:
                    f.unlink()
                cleaned.append({"file": str(f.relative_to(BASE_DIR)), "reason": "expired", "dry_run": dry_run})

        remaining = sorted(chain_logs_dir.glob("*.jsonl"), key=lambda p: p.stat().st_mtime)
        while len(remaining) > max_files:
            oldest = remaining.pop(0)
            if not dry_run:
                oldest.unlink()
            cleaned.append({"file": str(oldest.relative_to(BASE_DIR)), "reason": "over_limit", "dry_run": dry_run})

    session_dir = BASE_DIR / "data" / "session"
    if session_dir.exists():
        max_age = RETENTION_POLICY["session"]["hours"] * 3600
        max_files = RETENTION_POLICY["session"]["max_files"]
        session_files = sorted(session_dir.glob("*.json"), key=lambda p: p.stat().st_mtime)

        for f in session_files:
            if now - f.stat().st_mtime > max_age:
                if not dry_run:
                    f.unlink()
                cleaned.append({"file": str(f.relative_to(BASE_DIR)), "reason": "expired", "dry_run": dry_run})

        remaining = sorted(session_dir.glob("*.json"), key=lambda p: p.stat().st_mtime)
        while len(remaining) > max_files:
            oldest = remaining.pop(0)
            if not dry_run:
                oldest.unlink()
            cleaned.append({"file": str(oldest.relative_to(BASE_DIR)), "reason": "over_limit", "dry_run": dry_run})

    server_logs_dir = LOG_ROOT
    if server_logs_dir.exists():
        max_age = 7 * 86400
        for f in server_logs_dir.glob("server_*.jsonl"):
            if now - f.stat().st_mtime > max_age:
                if not dry_run:
                    f.unlink()
                cleaned.append({"file": str(f.relative_to(BASE_DIR)), "reason": "expired", "dry_run": dry_run})

    # ADR-0351 P3: NSSM AppRotate .log.gz 归档生命周期治理
    # NSSM 内置 AppRotate 产生 .log.gz 无上限，此处按 14 天过期清理
    # 不碰当前活跃的 .log 文件（由 NSSM 和 rotate_logs.py 管理）
    if server_logs_dir.exists():
        gz_max_age_days = RETENTION_POLICY.get("logs/*.log.gz", {}).get("days", 14)
        gz_max_age = gz_max_age_days * 86400
        for f in server_logs_dir.glob("*.log.gz"):
            if now - f.stat().st_mtime > gz_max_age:
                if not dry_run:
                    f.unlink()
                cleaned.append({"file": str(f.relative_to(BASE_DIR)), "reason": "gz_expired", "dry_run": dry_run})

    return {"cleaned": cleaned, "count": len(cleaned), "dry_run": dry_run}


def dedupe_alerts(dry_run: bool = False) -> dict:
    """L4: 告警去重。"""
    alerts_path = BASE_DIR / "data" / "governance" / "log_alerts.jsonl"
    if not alerts_path.exists():
        return {"status": "no_alerts_file"}

    lines = alerts_path.read_text(encoding="utf-8", errors="replace").strip().split("\n")
    seen = set()
    unique_lines = []
    dupes = 0

    for line in lines:
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
            key = f"{entry.get('type', '')}:{entry.get('file', '')}:{entry.get('message', '')[:50]}"
            if key not in seen:
                seen.add(key)
                unique_lines.append(line)
            else:
                dupes += 1
        except json.JSONDecodeError:
            unique_lines.append(line)

    if dupes > 0 and not dry_run:
        alerts_path.write_text("\n".join(unique_lines) + "\n", encoding="utf-8")

    return {"original": len(lines), "unique": len(unique_lines), "duplicates_removed": dupes, "dry_run": dry_run}


def dashboard() -> dict:
    """L4: 日志健康仪表盘。"""
    check = check_all_logs()

    moe_log = BASE_DIR / "data" / "moe_execution_log.jsonl"
    moe_stats = {"entries": 0, "size_mb": 0}
    if moe_log.exists():
        moe_stats["size_mb"] = round(moe_log.stat().st_size / (1024 * 1024), 1)
        try:
            moe_stats["entries"] = sum(1 for _ in open(moe_log, encoding="utf-8", errors="replace"))
        except Exception:
            pass

    chain_logs_dir = BASE_DIR / "data" / "chain_logs"
    chain_count = len(list(chain_logs_dir.glob("*.jsonl"))) if chain_logs_dir.exists() else 0

    session_dir = BASE_DIR / "data" / "session"
    session_count = len(list(session_dir.glob("*.json"))) if session_dir.exists() else 0

    return {
        "overview": {
            "total_log_files": check["total_files"],
            "total_size_mb": check["total_size_mb"],
            "oversized_count": len(check["oversized"]),
            "empty_count": len(check["empty"]),
        },
        "groups": check["log_groups"],
        "moe_log": moe_stats,
        "chain_logs": chain_count,
        "session_checkpoints": session_count,
        "health": "OK" if not check["oversized"] else "NEEDS_ROTATION",
    }


def full_governance(dry_run: bool = False) -> dict:
    """全量日志治理：check → rotate → clean → dedupe。"""
    results = {}
    results["check"] = check_all_logs()
    results["rotate"] = rotate_logs(dry_run=dry_run)
    results["clean"] = clean_expired(dry_run=dry_run)
    results["dedupe"] = dedupe_alerts(dry_run=dry_run)
    results["dashboard"] = dashboard()
    results["dry_run"] = dry_run
    return results


def main():
    parser = argparse.ArgumentParser(description="Log Governance Engine")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--rotate", action="store_true")
    parser.add_argument("--clean", action="store_true")
    parser.add_argument("--dedupe-alerts", action="store_true")
    parser.add_argument("--dashboard", action="store_true")
    parser.add_argument("--full", action="store_true")
    parser.add_argument(
        "--dry-run", action="store_true", help="Preview rotate/clean/dedupe/full without changing files"
    )
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    if args.full:
        result = full_governance(dry_run=args.dry_run)
    elif args.check:
        result = check_all_logs()
    elif args.rotate:
        result = rotate_logs(dry_run=args.dry_run)
    elif args.clean:
        result = clean_expired(dry_run=args.dry_run)
    elif args.dedupe_alerts:
        result = dedupe_alerts(dry_run=args.dry_run)
    elif args.dashboard:
        result = dashboard()
    else:
        parser.print_help()
        return

    if args.json or args.full:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
