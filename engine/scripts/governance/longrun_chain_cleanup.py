"""长跑链路归档清理器 (longrun chain archival cleaner).

用于把调度-审校长跑链路上 **超过指定阈值（默认 2 天）未动** 的所有残留一次性
归档到 `data/_trash/<date>/longrun_cleanup_day_over_<N>/`，链路角度七处联动：

  1. `system_state.json::dispatch_review_longrun`   · 本地 + UNC 双写
  2. `dispatch/sub_tasks/<task_id>/`                · 子任务目录
  3. `workflows/executions/<exec_id>/`              · 工作流执行实例目录
  4. `review/pending_tasks/*.json`                  · 人审队列
  5. `review/qc_outputs/*.json`                     · QC 输出
  6. `events/pipeline_failures/*.json`              · 流水线失败事件
  7. （可选） `events/*` 其它按需扩展

设计:
  - dry-run 默认，只有显式 `--execute` 才真动文件。
  - 归档结构保留相对路径，便于回滚。
  - 每次运行落一份 `manifest.json`（归档对象 + 原路径 + mtime + 分类）。
  - 同卷 rename 快；跨卷 fallback shutil.move。
  - UNC / 本地双根同时扫描，`get_data_root()` + `get_local_data_root()`。

修改前置:
  - 读过 `.cursor/rules/disk-maintenance.mdc` + `.cursor/rules/data-root-consistency.mdc`
  - 归档是 `mv` 不是 `rm`；7 天后由主洗澡流程做二次下沉（见 `workspace_hygiene.py`）。
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from utils.env_bootstrap import bootstrap; bootstrap(verbose=False)  # C11-fix
from utils.storage_roots import (  # noqa: E402
    dual_write_data_json,
    get_data_root,
    get_local_data_root,
)

UTC = timezone.utc


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _age_of_mtime_sec(p: Path) -> Optional[int]:
    try:
        return int(time.time() - p.stat().st_mtime)
    except Exception:
        return None


def _age_of_iso_sec(ts: Optional[str]) -> Optional[int]:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        return int(time.time() - dt.timestamp())
    except Exception:
        return None


def _roots() -> List[Tuple[str, Path]]:
    seen: set[str] = set()
    out: List[Tuple[str, Path]] = []
    for tag, root in (("data_root", get_data_root()), ("local", get_local_data_root())):
        resolved = str(Path(root).resolve())
        if resolved in seen:
            continue
        seen.add(resolved)
        out.append((tag, Path(root)))
    return out


def _ensure_dir(p: Path) -> None:
    p.mkdir(parents=True, exist_ok=True)


def _safe_move(src: Path, dst: Path) -> bool:
    try:
        _ensure_dir(dst.parent)
        src.rename(dst)
        return True
    except Exception:
        try:
            shutil.move(str(src), str(dst))
            return True
        except Exception:
            return False


def _collect_stale_children(parent: Path, threshold_sec: int, include_files: bool = False) -> List[Tuple[Path, int]]:
    """Return list of (child_path, age_sec) for children older than threshold.

    - Directories: use top-level mtime (shallow, fast).
    - Files: only when include_files=True.
    """
    out: List[Tuple[Path, int]] = []
    if not parent.exists():
        return out
    try:
        for child in parent.iterdir():
            if child.is_dir():
                age = _age_of_mtime_sec(child)
            elif include_files and child.is_file():
                age = _age_of_mtime_sec(child)
            else:
                continue
            if age is not None and age > threshold_sec:
                out.append((child, age))
    except Exception:
        return out
    return out


# ADR-2026-04-22 · TASK_PRESERVATION_GAP_POSTMORTEM_20260422 · Wave S3
# 引用感知保护集 —— 不归档仍被引用的 execution 目录
# 与 .cursor/rules/longrun-cleanup-reference-aware.mdc 及
#   tests/governance/test_longrun_chain_cleanup.py 契约对齐：
#   • DB 侧保护：status ∈ _PROTECTED_STATUSES 或 output_data.blocking_node_id 存在
#   • FS 侧保护：dispatch/projects/*.json 的 linked_execution_id
#                review/pending_tasks/*.json + review/qc_outputs/*.json 的 execution_id（normalize 去 namespace）
#   • 关联任务保护：dispatch/projects/*.json 的 task_id/project_id → dispatch/sub_tasks/<task_id>/
_PROTECTED_STATUSES = frozenset({"running", "paused", "queued", "leased", "blocked"})


def _root_execution_id(execution_id: Any) -> str:
    """Normalize `exec-root:c1` → `exec-root`（保留首冒号前段）· None/空串返 ""。"""
    raw = str(execution_id or "").strip()
    if not raw:
        return ""
    return raw.split(":", 1)[0]


def _iter_json_files(root: Path) -> Iterable[Path]:
    if not root.exists() or not root.is_dir():
        return []
    try:
        return [p for p in root.iterdir() if p.is_file() and p.suffix == ".json"]
    except Exception:
        return []


def _load_json_safe(path: Path) -> Optional[Dict[str, Any]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _build_protected_ids_from_filesystem(
    data_root: Path,
) -> Tuple[set[str], set[str]]:
    """从文件系统引用产出（execution_ids, task_ids）保护集。

    扫描三处（与测试契约一致）：
      A. <root>/dispatch/projects/*.json · 取 linked_execution_id 与 task_id/project_id
      B. <root>/review/pending_tasks/*.json · 取 execution_id（含 content_data 兜底）
      C. <root>/review/qc_outputs/*.json · 取 execution_id

    execution_id 统一做 namespace 归一（split(":")[0]）· 兼容 `exec-root:c1` 这种 fanout 子作用域写法。
    任一文件读失败仅跳过 · 不抛异常。
    """
    protected_exec: set[str] = set()
    protected_tasks: set[str] = set()

    # A. dispatch/projects
    for fp in _iter_json_files(data_root / "dispatch" / "projects"):
        payload = _load_json_safe(fp)
        if not payload:
            continue
        le = payload.get("linked_execution_id")
        norm = _root_execution_id(le)
        if norm:
            protected_exec.add(norm)
            protected_exec.add(str(le))
        tid = payload.get("task_id") or payload.get("project_id")
        if tid:
            protected_tasks.add(str(tid))

    # B. review/pending_tasks
    for fp in _iter_json_files(data_root / "review" / "pending_tasks"):
        payload = _load_json_safe(fp)
        if not payload:
            continue
        cands = [payload.get("execution_id")]
        inner = payload.get("content_data")
        if isinstance(inner, dict):
            cands.append(inner.get("execution_id"))
        for cand in cands:
            norm = _root_execution_id(cand)
            if norm:
                protected_exec.add(norm)
                protected_exec.add(str(cand))

    # C. review/qc_outputs
    for fp in _iter_json_files(data_root / "review" / "qc_outputs"):
        payload = _load_json_safe(fp)
        if not payload:
            continue
        cand = payload.get("execution_id")
        norm = _root_execution_id(cand)
        if norm:
            protected_exec.add(norm)
            protected_exec.add(str(cand))

    return protected_exec, protected_tasks


def _build_protected_execution_ids() -> set[str]:
    """聚合"正在使用/被引用"的 execution_id 集合 · 用于 cleanup 保护判断。

    聚合源：
      1. workflow_executions.status ∈ _PROTECTED_STATUSES 或 blocking_node_id IS NOT NULL
      2. execution_queue.status ∈ {queued, leased, blocked}
      3. fanout_subtask_outputs 任一行存在（保障 output_ref 有处可查）

    任一源读取失败（DB 未配置、表不存在）均视为空集 · 不阻塞 cleanup 主流程。
    文件系统 refs 由 `_build_protected_ids_from_filesystem` 在 run() 中并入。
    """
    protected: set[str] = set()

    # 1/2/3: PG 后端统一通过 _get_conn 扫
    try:
        from database.bridges.common import _is_pg, _get_conn
    except Exception:
        return protected

    try:
        if not _is_pg():
            return protected
    except Exception:
        return protected

    try:
        conn = _get_conn()
    except Exception:
        return protected

    try:
        with conn.cursor() as cur:
            # workflow_executions · status ∈ _PROTECTED_STATUSES 或 output_data 带 blocking_node 的都保护
            try:
                cur.execute(
                    """
                    SELECT id FROM workflow_executions
                     WHERE status = ANY(%s::text[])
                        OR (output_data IS NOT NULL
                            AND btrim(output_data) <> ''
                            AND (output_data::jsonb ? 'blocking_node_id'))
                    """,
                    (list(_PROTECTED_STATUSES),),
                )
                protected.update(str(r[0]) for r in cur.fetchall() if r and r[0])
            except Exception:
                pass

            # execution_queue · 未完成的任务保护
            try:
                cur.execute("""
                    SELECT execution_id FROM execution_queue
                     WHERE status IN ('queued','leased','blocked')
                    """)
                protected.update(str(r[0]) for r in cur.fetchall() if r and r[0])
            except Exception:
                pass

            # fanout_subtask_outputs · 只要有行就保护（合成层要回读）
            try:
                cur.execute("""
                    SELECT DISTINCT execution_id FROM fanout_subtask_outputs
                    """)
                protected.update(str(r[0]) for r in cur.fetchall() if r and r[0])
            except Exception:
                pass
    except Exception:
        pass
    finally:
        try:
            conn.close()
        except Exception:
            pass

    return protected


def _file_refs_protected_execution(path: Path, protected_ids: set[str]) -> bool:
    """判断 review/pending_tasks 或 review/qc_outputs 下的 json 文件
    是否引用某个被保护的 execution_id（从而本身也应保护）。

    - 读取 execution_id（normalize 后）· 或嵌套 content_data.execution_id
    - 任一匹配即为受保护 · 读失败视为不保护（回退默认行为）
    """
    if not protected_ids or not path.is_file() or path.suffix != ".json":
        return False
    payload = _load_json_safe(path)
    if not payload:
        return False
    cands: List[Any] = [payload.get("execution_id")]
    inner = payload.get("content_data")
    if isinstance(inner, dict):
        cands.append(inner.get("execution_id"))
    for cand in cands:
        if not cand:
            continue
        raw = str(cand)
        if raw in protected_ids:
            return True
        norm = _root_execution_id(cand)
        if norm and norm in protected_ids:
            return True
    return False


def _should_protect_execution_dir(child: Path, protected_ids: set[str]) -> bool:
    """判断 workflows/executions/<eid>/ 是否应被保护（不归档）。

    - child.name 通常就是 execution_id 或 safe_path 版本
    - 匹配原则：任一 protected_id 是 child.name 的前缀（_safe_path_segment 只是加 _ 占位）
    """
    if not protected_ids:
        return False
    name = str(child.name or "")
    if not name:
        return False
    for eid in protected_ids:
        if not eid:
            continue
        if name == eid:
            return True
        # _safe_path_segment 版本：把非字母数字换成 _，长度一致
        safe = "".join(c if (c.isalnum() or c in "-_.") else "_" for c in eid)
        if name == safe:
            return True
    return False


def _snapshot_longrun_block(root: Path) -> Dict[str, Any]:
    """Read dispatch_review_longrun block from `<root>/agent_inbox/system_state.json`."""
    p = root / "agent_inbox" / "system_state.json"
    if not p.exists():
        return {"path": str(p), "exists": False}
    try:
        state = json.loads(p.read_text(encoding="utf-8-sig"))
    except Exception as exc:
        return {"path": str(p), "exists": True, "error": str(exc)}
    lr = state.get("dispatch_review_longrun") or {}
    tasks = lr.get("active_longrun_tasks") or []
    ages: List[Dict[str, Any]] = []
    for t in tasks:
        ages.append(
            {
                "task_id": t.get("task_id"),
                "activated_at": t.get("activated_at"),
                "last_seen_at": t.get("last_seen_at"),
                "age_activated_sec": _age_of_iso_sec(t.get("activated_at")),
                "age_last_seen_sec": _age_of_iso_sec(t.get("last_seen_at")),
            }
        )
    return {
        "path": str(p),
        "exists": True,
        "active_task_id": lr.get("active_task_id"),
        "updated_at": lr.get("updated_at"),
        "tasks": ages,
        "block": lr,
    }


def _clear_longrun_block(root: Path, manifest: Dict[str, Any]) -> Dict[str, Any]:
    """Remove dispatch_review_longrun key from system_state.json, archiving old block."""
    p = root / "agent_inbox" / "system_state.json"
    if not p.exists():
        return {"path": str(p), "action": "skip_missing"}
    try:
        state = json.loads(p.read_text(encoding="utf-8-sig"))
    except Exception as exc:
        return {"path": str(p), "action": "parse_error", "error": str(exc)}
    old = state.pop("dispatch_review_longrun", None)
    state["dispatch_review_longrun_cleared_at"] = _utc_now_iso()
    p.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    return {
        "path": str(p),
        "action": "cleared",
        "archived_active_task_id": (old or {}).get("active_task_id"),
    }


def run(
    threshold_days: float = 2.0,
    execute: bool = False,
    archive_trash_subpath: str = "",
) -> Dict[str, Any]:
    threshold_sec = int(threshold_days * 86400)
    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    trash_rel = (
        archive_trash_subpath or f"_trash/{datetime.now(UTC):%Y-%m-%d}/longrun_cleanup_day_over_{int(threshold_days)}"
    )
    manifest: Dict[str, Any] = {
        "run_id": run_id,
        "threshold_days": threshold_days,
        "dry_run": not execute,
        "archive_trash_subpath": trash_rel,
        "started_at": _utc_now_iso(),
        "roots": [tag for tag, _ in _roots()],
        "phase_1_longrun_snapshots": [],
        "phase_2_archive_candidates": [],
        "phase_2_protected_execution_ids": [],
        "phase_3_archive_results": [],
        "phase_4_longrun_cleared": [],
    }

    # ADR-2026-04-22 · TASK_PRESERVATION_GAP_POSTMORTEM_20260422 · Wave S3
    # 归档前先拉出被引用的 execution_id 集合 · 保证 cleanup 不吃掉仍活跃的上下文
    # 聚合两路：DB 侧（_build_protected_execution_ids）+ FS 侧（dispatch/projects + review/*）
    protected_ids = _build_protected_execution_ids()
    protected_task_ids: set[str] = set()
    for _tag, _root in _roots():
        fs_exec, fs_tasks = _build_protected_ids_from_filesystem(_root)
        protected_ids.update(fs_exec)
        protected_task_ids.update(fs_tasks)
    manifest["phase_2_protected_execution_ids"] = sorted(protected_ids)
    manifest["phase_2_protected_task_ids"] = sorted(protected_task_ids)

    # Phase 1 — snapshot current longrun state for both roots
    for tag, root in _roots():
        snap = _snapshot_longrun_block(root)
        snap["root"] = tag
        manifest["phase_1_longrun_snapshots"].append(snap)

    # Phase 2 — enumerate archive candidates per root
    #   * dispatch/sub_tasks/*        (dirs)
    #   * workflows/executions/*      (dirs, filter by mtime)
    #   * review/pending_tasks/*.json (files)
    #   * review/qc_outputs/*.json    (files)
    #   * events/pipeline_failures/*  (files)
    scan_specs: List[Tuple[str, bool]] = [
        ("dispatch/sub_tasks", False),
        ("workflows/executions", False),
        ("review/pending_tasks", True),
        ("review/qc_outputs", True),
        ("events/pipeline_failures", True),
    ]
    for tag, root in _roots():
        trash_root = root / trash_rel
        for rel, include_files in scan_specs:
            parent = root / rel
            if not parent.exists():
                continue
            stale_all = _collect_stale_children(parent, threshold_sec, include_files=include_files)
            # S3 · 引用感知保护：workflows/executions 按 exec_id · dispatch/sub_tasks 按 task_id
            #                      review/pending_tasks + review/qc_outputs 按文件内 execution_id 回指
            if rel == "workflows/executions" and protected_ids:
                stale = [(c, a) for c, a in stale_all if not _should_protect_execution_dir(c, protected_ids)]
                protected_skip_count = len(stale_all) - len(stale)
            elif rel == "dispatch/sub_tasks" and protected_task_ids:
                stale = [(c, a) for c, a in stale_all if str(c.name) not in protected_task_ids]
                protected_skip_count = len(stale_all) - len(stale)
            elif rel in ("review/pending_tasks", "review/qc_outputs") and protected_ids:
                stale = []
                for child, age in stale_all:
                    if _file_refs_protected_execution(child, protected_ids):
                        continue
                    stale.append((child, age))
                protected_skip_count = len(stale_all) - len(stale)
            else:
                stale = stale_all
                protected_skip_count = 0
            manifest["phase_2_archive_candidates"].append(
                {
                    "root": tag,
                    "rel": rel,
                    "parent": str(parent),
                    "stale_count": len(stale),
                    # 新字段（与 test_longrun_chain_cleanup.py 契约一致）
                    "protected_skip_count": protected_skip_count,
                    # 旧字段（向下兼容既有 dashboard / reference_aware 报表）
                    "protected_count": protected_skip_count,
                    "trash_target": str(trash_root / rel),
                }
            )
            # Phase 3 — archive
            archived = 0
            failed = 0
            for child, age in stale:
                dst = trash_root / rel / child.name
                if execute:
                    ok = _safe_move(child, dst)
                    if ok:
                        archived += 1
                    else:
                        failed += 1
                else:
                    archived += 1
            manifest["phase_3_archive_results"].append(
                {
                    "root": tag,
                    "rel": rel,
                    "candidates": len(stale),
                    "archived": archived,
                    "failed": failed,
                    "executed": execute,
                }
            )

    # Phase 4 — clear `dispatch_review_longrun` from system_state (archive block inline)
    for tag, root in _roots():
        if execute:
            result = _clear_longrun_block(root, manifest)
        else:
            snap = _snapshot_longrun_block(root)
            result = {
                "path": snap.get("path"),
                "action": "would_clear",
                "active_task_id": snap.get("active_task_id"),
            }
        result["root"] = tag
        manifest["phase_4_longrun_cleared"].append(result)

    manifest["finished_at"] = _utc_now_iso()

    # Drop manifest (dual-write governance file)
    payload = json.dumps(manifest, ensure_ascii=False, indent=2)
    rel_manifest = f"_governance/longrun_cleanup_{run_id}.json"
    if execute:
        paths = dual_write_data_json(rel_manifest, payload)
        manifest["manifest_written_to"] = [str(p) for p in paths]
    else:
        # Dry-run still persist so inspection works; write local only
        target = get_local_data_root() / rel_manifest
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(payload, encoding="utf-8")
        manifest["manifest_written_to"] = [str(target)]
    return manifest


def _summarize(manifest: Dict[str, Any]) -> str:
    lines = [
        f"=== longrun cleanup · threshold={manifest['threshold_days']}d · dry_run={manifest['dry_run']} ===",
        f"run_id={manifest['run_id']}  trash={manifest['archive_trash_subpath']}",
    ]
    for snap in manifest["phase_1_longrun_snapshots"]:
        lines.append(
            f"[snap:{snap.get('root')}] active_task={snap.get('active_task_id')} tasks={len(snap.get('tasks') or [])}"
        )
    lines.append("--- archive candidates (stale>threshold) ---")
    for row in manifest["phase_2_archive_candidates"]:
        lines.append(f"  {row['root']:9s} {row['rel']:30s} stale={row['stale_count']:>5d}  → {row['trash_target']}")
    lines.append("--- archive results ---")
    for row in manifest["phase_3_archive_results"]:
        lines.append(
            f"  {row['root']:9s} {row['rel']:30s} cand={row['candidates']:>5d} archived={row['archived']:>5d} failed={row['failed']:>3d} executed={row['executed']}"
        )
    lines.append("--- longrun block cleared ---")
    for row in manifest["phase_4_longrun_cleared"]:
        lines.append(
            f"  {row['root']:9s} action={row.get('action')} task={row.get('archived_active_task_id') or row.get('active_task_id')}"
        )
    lines.append(f"manifest → {manifest.get('manifest_written_to')}")
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="长跑链路归档清理器 · 超过阈值的链路状态一并归档")
    ap.add_argument(
        "--threshold-days",
        type=float,
        default=2.0,
        help="阈值（天）· 超过这个时间未动的链路状态将被归档 (default: 2.0)",
    )
    ap.add_argument(
        "--execute",
        action="store_true",
        help="真动文件。未带此参数时只 dry-run 并输出清单。",
    )
    ap.add_argument(
        "--trash-subpath",
        default="",
        help="自定义归档子路径（相对 data/ 根）。默认 _trash/<date>/longrun_cleanup_day_over_<N>",
    )
    args = ap.parse_args(argv)
    manifest = run(
        threshold_days=args.threshold_days,
        execute=args.execute,
        archive_trash_subpath=args.trash_subpath,
    )
    print(_summarize(manifest))
    return 0


if __name__ == "__main__":
    sys.exit(main())
