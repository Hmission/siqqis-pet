"""从 data/_trash/ 把被 longrun_cleanup 误清的 execution/subtask 反向 move 回活跃目录。

TASK_PRESERVATION_GAP_POSTMORTEM_20260422 · Wave S3 · Recall

用法：
  python scripts/governance/recall_trash_execution.py --execution-id <eid>
  python scripts/governance/recall_trash_execution.py --task-id <tid>
  python scripts/governance/recall_trash_execution.py --execution-id <eid> --execute
  python scripts/governance/recall_trash_execution.py --list --execution-id <eid>

策略（简）：
  扫 data/_trash/<date>/<batch>/workflows/executions/<eid>/   → data/workflows/executions/<eid>/
      data/_trash/<date>/<batch>/dispatch/sub_tasks/<tid>/    → data/dispatch/sub_tasks/<tid>/
      data/_trash/<date>/<batch>/review/pending_tasks/<fn>    → data/review/pending_tasks/<fn>（当 json 内 execution_id 匹配）
  默认 dry-run · 加 --execute 才真动文件。

返回结构包含 candidate list + recalled count · 供审计 / manifest。
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from utils.storage_roots import (  # noqa: E402
    dual_write_data_json,
    get_local_data_root,
)

UTC = timezone.utc


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _safe_move(src: Path, dst: Path) -> bool:
    try:
        dst.parent.mkdir(parents=True, exist_ok=True)
        src.rename(dst)
        return True
    except Exception:
        try:
            shutil.move(str(src), str(dst))
            return True
        except Exception:
            return False


def _root_execution_id(execution_id: Any) -> str:
    raw = str(execution_id or "").strip()
    return raw.split(":", 1)[0] if raw else ""


def _load_json_safe(path: Path) -> Optional[Dict[str, Any]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _find_candidates(
    trash_root: Path,
    execution_id: Optional[str],
    task_id: Optional[str],
) -> List[Dict[str, Any]]:
    """在 data/_trash/ 下找目标 execution/task 的归档路径。返回 candidate 列表。

    candidate 形态：
      {kind: "execution_dir"|"subtask_dir"|"review_json", src: str, dst: str}
    """
    out: List[Dict[str, Any]] = []
    if not trash_root.exists():
        return out

    norm_eid = _root_execution_id(execution_id) if execution_id else ""
    # data/_trash/<YYYY-MM-DD>/<batch>/...
    for date_dir in trash_root.iterdir():
        if not date_dir.is_dir():
            continue
        for batch_dir in date_dir.iterdir():
            if not batch_dir.is_dir():
                continue

            # workflows/executions/<eid>/
            if execution_id:
                exec_root = batch_dir / "workflows" / "executions"
                for cand in (execution_id, norm_eid):
                    if not cand:
                        continue
                    src = exec_root / cand
                    if src.exists() and src.is_dir():
                        out.append(
                            {
                                "kind": "execution_dir",
                                "src": str(src),
                                "dst": str(PROJECT_ROOT / "data" / "workflows" / "executions" / cand),
                                "match": cand,
                            }
                        )
                        break

            # dispatch/sub_tasks/<tid>/
            if task_id:
                tsk = batch_dir / "dispatch" / "sub_tasks" / task_id
                if tsk.exists() and tsk.is_dir():
                    out.append(
                        {
                            "kind": "subtask_dir",
                            "src": str(tsk),
                            "dst": str(PROJECT_ROOT / "data" / "dispatch" / "sub_tasks" / task_id),
                            "match": task_id,
                        }
                    )

            # review/pending_tasks/*.json (by execution_id 内容匹配)
            if execution_id:
                review_root = batch_dir / "review" / "pending_tasks"
                if review_root.exists() and review_root.is_dir():
                    for fp in review_root.iterdir():
                        if not fp.is_file() or fp.suffix != ".json":
                            continue
                        payload = _load_json_safe(fp)
                        if not payload:
                            continue
                        cand_ids = [payload.get("execution_id")]
                        inner = payload.get("content_data")
                        if isinstance(inner, dict):
                            cand_ids.append(inner.get("execution_id"))
                        for cid in cand_ids:
                            if not cid:
                                continue
                            norm = _root_execution_id(cid)
                            if str(cid) == execution_id or norm == norm_eid:
                                out.append(
                                    {
                                        "kind": "review_pending_json",
                                        "src": str(fp),
                                        "dst": str(PROJECT_ROOT / "data" / "review" / "pending_tasks" / fp.name),
                                        "match": str(cid),
                                    }
                                )
                                break
    return out


def recall(
    execution_id: Optional[str] = None,
    task_id: Optional[str] = None,
    execute: bool = False,
    trash_root_override: Optional[Path] = None,
) -> Dict[str, Any]:
    if not execution_id and not task_id:
        raise ValueError("至少提供 --execution-id 或 --task-id 其一")

    trash_root = trash_root_override or (PROJECT_ROOT / "data" / "_trash")
    candidates = _find_candidates(trash_root, execution_id, task_id)

    manifest: Dict[str, Any] = {
        "tool": "recall_trash_execution",
        "run_id": datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ"),
        "started_at": _utc_now_iso(),
        "execution_id": execution_id,
        "task_id": task_id,
        "trash_root": str(trash_root),
        "dry_run": not execute,
        "candidates": candidates,
        "recalled": [],
        "failed": [],
    }

    for cand in candidates:
        src = Path(cand["src"])
        dst = Path(cand["dst"])
        if dst.exists():
            manifest["failed"].append({"src": cand["src"], "dst": cand["dst"], "reason": "dst_exists"})
            continue
        if execute:
            ok = _safe_move(src, dst)
            (manifest["recalled"] if ok else manifest["failed"]).append(
                {"src": cand["src"], "dst": cand["dst"], "ok": ok}
            )
        else:
            manifest["recalled"].append({"src": cand["src"], "dst": cand["dst"], "ok": True, "dry_run": True})

    manifest["finished_at"] = _utc_now_iso()

    if execute:
        try:
            rel = f"_governance/recall_trash_{manifest['run_id']}.json"
            paths = dual_write_data_json(rel, json.dumps(manifest, ensure_ascii=False, indent=2))
            manifest["manifest_written_to"] = [str(p) for p in paths]
        except Exception:
            pass
    return manifest


def _summarize(manifest: Dict[str, Any]) -> str:
    lines = [
        f"=== recall_trash · dry_run={manifest['dry_run']} ===",
        f"execution_id={manifest.get('execution_id')}  task_id={manifest.get('task_id')}",
        f"candidates={len(manifest['candidates'])}  "
        f"recalled={len(manifest['recalled'])}  failed={len(manifest['failed'])}",
    ]
    for c in manifest["candidates"]:
        lines.append(f"  [{c['kind']:22s}] {c['src']} → {c['dst']}")
    if manifest["failed"]:
        lines.append("--- failed ---")
        for f in manifest["failed"]:
            lines.append(f"  {f.get('reason') or 'move_fail'}: {f['src']} → {f['dst']}")
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Recall execution/subtask directories from data/_trash/ back to active.")
    ap.add_argument("--execution-id", type=str, help="execution_id (支持 normalize / 原名)")
    ap.add_argument("--task-id", type=str, help="dispatch sub_task task_id")
    ap.add_argument("--execute", action="store_true", help="真动文件（默认 dry-run）")
    ap.add_argument("--list", action="store_true", help="等价 dry-run · 只列 candidate")
    args = ap.parse_args(argv)

    if not args.execution_id and not args.task_id:
        ap.error("必须提供 --execution-id 或 --task-id 其一")

    manifest = recall(
        execution_id=args.execution_id,
        task_id=args.task_id,
        execute=bool(args.execute and not args.list),
    )
    print(_summarize(manifest))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
