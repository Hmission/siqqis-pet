#!/usr/bin/env python3
"""史料工坊 R+ 阶段 · 同源 paddle v3 重跑（默认体检 + 逐页 retry_page，不擅自启 daemon）

职责：
  1. 体检：archive_engine daemon 心跳是否新鲜、ARCHIVE_OCR_PROVIDER、API gateway 可达
  2. 给 4 页（默认）发 `POST /api/archive/review/retry_page/{page_id}`
  3. 轮询 page 直到 status 不是 retry_requested / pending / queued，或超时
  4. 落审计：每页 before/after 的 updated_at、provenance.engine、provenance.ocr_status、page_objects 计数

行为：
  - 默认 `--dry-run`：只跑体检 + 输出会发的 4 个请求清单，不真发请求
  - `--apply` 才真发；体检不通过仍可加 `--force` 跳过（大王明授）
  - daemon 启动 / provider 切换 是大王显式动作，不在此脚本里做

输出:
  reports/archive_data_hygiene_rerun_<ts>.json · 完整审计
  reports/archive_data_hygiene_rerun_<ts>.md · 大王可读摘要
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
# Windows 管道/PowerShell 重定向下 stdout 回落 GBK，打印 ✅/❌/🔒/↔ 等字符即 UnicodeEncodeError；
# 本脚本判成败只信退出码 → 崩溃会把全绿伪装成失败（家规先例: safe_stage.py / hook_health.py /
# check_code_norms.py）。自含导入 + 异常不抛：补保护绝不反碎宿主脚本。
try:
    import sys as _siqqis_core_guard_sys
    for _siqqis_core_guard_s in (_siqqis_core_guard_sys.stdout, _siqqis_core_guard_sys.stderr):
        if hasattr(_siqqis_core_guard_s, "reconfigure"):
            _siqqis_core_guard_s.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_BASE = "http://127.0.0.1:8001"
DEFAULT_HEARTBEAT = ROOT / "data" / "archive" / "engine" / "engine_heartbeat.json"
DEFAULT_OUT_DIR = ROOT / "reports"

DEFAULT_R_STAGE_PAGE_IDS = [
    "arc-pg-8bbbf9c6bf",
    "arc-pg-4470665ebd",
    "arc-pg-e71ee59a02",
    "arc-pg-984b2bd22f",
]

HEARTBEAT_STALE_S = 60.0


def _utcnow_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _ts_compact() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _http_json(
    url: str, *, method: str = "GET", body: Optional[bytes] = None, timeout: float = 8.0
) -> Tuple[int, Dict[str, Any]]:
    req = urllib.request.Request(url, data=body, method=method, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            text = resp.read().decode("utf-8")
            try:
                return resp.status, json.loads(text)
            except json.JSONDecodeError:
                return resp.status, {"_raw": text}
    except urllib.error.HTTPError as e:
        body_text = e.read().decode("utf-8", errors="replace")
        try:
            return e.code, json.loads(body_text)
        except json.JSONDecodeError:
            return e.code, {"_raw": body_text}
    except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
        return 0, {"_error": f"{type(e).__name__}: {e}"}


def heartbeat_status(hb_path: Path) -> Dict[str, Any]:
    if not hb_path.is_file():
        return {"ok": False, "reason": "heartbeat_file_missing"}
    try:
        hb = json.loads(hb_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        return {"ok": False, "reason": f"heartbeat_unreadable:{e}"}
    last = hb.get("timestamp")
    age: Optional[float] = None
    if isinstance(last, str):
        try:
            dt = _dt.datetime.fromisoformat(last.replace("Z", "+00:00"))
            age = (_dt.datetime.now(_dt.timezone.utc) - dt).total_seconds()
        except ValueError:
            age = None
    fresh = age is not None and age < HEARTBEAT_STALE_S
    return {
        "ok": fresh,
        "reason": "fresh" if fresh else "stale",
        "age_seconds": age,
        "timestamp": last,
        "pid": hb.get("pid"),
        "tick": hb.get("tick"),
        "active_task_count": hb.get("active_task_count"),
    }


def fetch_page(base: str, page_id: str) -> Optional[Dict[str, Any]]:
    code, payload = _http_json(f"{base}/api/archive/pages/{page_id}", method="GET", timeout=8.0)
    if code != 200:
        return None
    return payload.get("page") if isinstance(payload, dict) else None


def page_snapshot(page: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not isinstance(page, dict):
        return {"present": False}
    po = page.get("page_objects") if isinstance(page.get("page_objects"), dict) else {}
    prov = page.get("provenance") if isinstance(page.get("provenance"), dict) else {}
    return {
        "present": True,
        "status": page.get("status"),
        "updated_at": page.get("updated_at"),
        "provenance": {
            "engine": prov.get("engine"),
            "ocr_status": prov.get("ocr_status"),
            "cleared_at": prov.get("cleared_at"),
        },
        "page_objects": {
            "schema_version": po.get("schema_version"),
            "layout_blocks": len(po.get("layout_blocks") or []),
            "objects": len(po.get("objects") or []),
            "tables": len(po.get("tables") or []),
            "projection_contract_version": (po.get("projection") or {}).get("contract_version"),
        },
    }


def retry_page(base: str, page_id: str) -> Dict[str, Any]:
    code, payload = _http_json(
        f"{base}/api/archive/review/retry_page/{page_id}", method="POST", body=b"{}", timeout=15.0
    )
    return {"http_code": code, "response": payload}


def poll_until_done(base: str, page_id: str, *, deadline_s: float, interval_s: float = 5.0) -> Dict[str, Any]:
    start = time.time()
    seen: List[Dict[str, Any]] = []
    while True:
        page = fetch_page(base, page_id)
        snap = page_snapshot(page)
        snap["_elapsed_s"] = round(time.time() - start, 2)
        seen.append(snap)
        status = snap.get("status")
        if status not in {"retry_requested", "pending", "queued", "needs_ocr", "ocr_pending"}:
            snap["terminal"] = True
            return {"final": snap, "history": seen}
        if time.time() - start > deadline_s:
            snap["terminal"] = False
            snap["timeout"] = True
            return {"final": snap, "history": seen}
        time.sleep(interval_s)


def render_markdown(payload: Dict[str, Any]) -> str:
    pre = payload["pre_check"]
    plan_ops = payload["plan"]
    apply_block = payload.get("apply") or {}
    lines: List[str] = []
    head = (
        "# 史料工坊 · 同源 paddle v3 重跑（已 APPLY）"
        if payload.get("applied")
        else "# 史料工坊 · 同源 paddle v3 重跑（DRY-RUN）"
    )
    lines.append(head)
    lines.append("")
    lines.append(f"- 生成时间：{_utcnow_iso()}")
    lines.append(f"- BFF base：`{payload['base']}`")
    lines.append(f"- 目标页：{', '.join(payload['targets'])}")
    lines.append("")
    lines.append("## 体检")
    lines.append("")
    lines.append(
        f"- archive_engine 心跳：`{pre['heartbeat'].get('reason')}` · age={pre['heartbeat'].get('age_seconds')}s · pid={pre['heartbeat'].get('pid')}"
    )
    lines.append(f"- ARCHIVE_OCR_PROVIDER（当前 shell）：`{pre['env_provider']}`")
    lines.append(f"- BFF /api/archive/health：HTTP {pre['health']['http_code']}")
    lines.append("")
    lines.append("## 目标页 before 快照")
    lines.append("")
    lines.append("| page_id | status | updated_at | engine | ocr_status | blocks | objs | tables |")
    lines.append("| :-- | :-- | :-- | :-- | :-- | --: | --: | --: |")
    for op in plan_ops:
        b = op["before"]
        prov = b.get("provenance") or {}
        po = b.get("page_objects") or {}
        lines.append(
            f"| `{op['page_id']}` | {b.get('status')} | {b.get('updated_at')} | {prov.get('engine')} | {prov.get('ocr_status')} | {po.get('layout_blocks')} | {po.get('objects')} | {po.get('tables')} |"
        )
    lines.append("")
    if payload.get("applied") and apply_block.get("results"):
        lines.append("## 重跑结果")
        lines.append("")
        lines.append("| page_id | retry_http | terminal_status | updated_at | engine | ocr_status | timeout |")
        lines.append("| :-- | --: | :-- | :-- | :-- | :-- | :-- |")
        for r in apply_block["results"]:
            f = r.get("final") or {}
            prov = f.get("provenance") or {}
            lines.append(
                f"| `{r['page_id']}` | {r['retry']['http_code']} | {f.get('status')} | {f.get('updated_at')} | {prov.get('engine')} | {prov.get('ocr_status')} | {f.get('timeout', False)} |"
            )
        lines.append("")
        lines.append("## 验收")
        lines.append("")
        for k, ok in apply_block.get("acceptance", {}).items():
            lines.append(f"- {k}: {'✅' if ok else '❌'}")
        lines.append("")
    else:
        lines.append("## 后续步骤")
        lines.append("")
        lines.append(
            "- 体检若有 ❌，按 plan §S3 风险条处理（先启 daemon、再 set ARCHIVE_OCR_PROVIDER=api_gateway，最后 ping api gateway）"
        )
        lines.append("- 体检通过后，加 `--apply` 真发 retry_page；超时默认 600s/页")
    lines.append("")
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=str, default=DEFAULT_BASE)
    parser.add_argument("--page-id", action="append", default=None, help="目标 page_id（可重复）；缺省=R 阶段 4 页")
    parser.add_argument("--heartbeat", type=Path, default=DEFAULT_HEARTBEAT)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--dry-run", action="store_true", default=True)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--force", action="store_true", help="体检 ❌ 也强行 --apply（大王明授）")
    parser.add_argument("--per-page-deadline", type=float, default=600.0)
    parser.add_argument("--poll-interval", type=float, default=5.0)
    args = parser.parse_args(argv)

    targets = args.page_id or list(DEFAULT_R_STAGE_PAGE_IDS)

    pre_check: Dict[str, Any] = {
        "heartbeat": heartbeat_status(args.heartbeat),
        "env_provider": (os.environ.get("ARCHIVE_OCR_PROVIDER") or "<unset>").strip(),
        "health": {},
    }
    code, body = _http_json(f"{args.base}/api/archive/health", method="GET", timeout=5.0)
    pre_check["health"] = {"http_code": code, "ok": code == 200, "body": body if code != 200 else "ok"}

    plan_ops: List[Dict[str, Any]] = []
    for pid in targets:
        page = fetch_page(args.base, pid)
        plan_ops.append({"page_id": pid, "before": page_snapshot(page)})

    payload: Dict[str, Any] = {
        "_type": "archive_data_hygiene_rerun",
        "generated_at": _utcnow_iso(),
        "base": args.base,
        "targets": targets,
        "applied": False,
        "pre_check": pre_check,
        "plan": plan_ops,
    }

    pre_ok = pre_check["heartbeat"]["ok"] and pre_check["health"]["ok"]

    if args.apply:
        if not pre_ok and not args.force:
            payload["apply_blocked"] = {
                "reason": "pre_check_failed",
                "hint": "加 --force 显式跳过体检，或先启动 daemon / 修复 health",
            }
        else:
            results: List[Dict[str, Any]] = []
            for pid in targets:
                retry = retry_page(args.base, pid)
                if retry["http_code"] != 200:
                    results.append({"page_id": pid, "retry": retry, "final": None, "history": []})
                    continue
                poll = poll_until_done(args.base, pid, deadline_s=args.per_page_deadline, interval_s=args.poll_interval)
                results.append({"page_id": pid, "retry": retry, **poll})

            updated_at_set = set()
            engine_ok = True
            ocr_ok = True
            no_timeout = True
            for r in results:
                f = r.get("final") or {}
                if f.get("timeout"):
                    no_timeout = False
                if f.get("updated_at"):
                    updated_at_set.add(f["updated_at"])
                prov = f.get("provenance") or {}
                if prov.get("engine") in {None, "local_text_extract", ""}:
                    engine_ok = False
                if prov.get("ocr_status") in {None, "cleared_pending_rerun", "layout_provider_extracted"} and prov.get(
                    "engine"
                ) in {None, "local_text_extract"}:
                    ocr_ok = False
            payload["apply"] = {
                "results": results,
                "acceptance": {
                    "no_timeout": no_timeout,
                    "updated_at_distinct": len(updated_at_set) >= max(1, len(targets) - 1),
                    "engine_no_longer_local_text_extract": engine_ok,
                    "ocr_status_consistent_with_engine": ocr_ok,
                },
            }
            payload["applied"] = True

    args.out_dir.mkdir(parents=True, exist_ok=True)
    ts = _ts_compact()
    json_path = args.out_dir / f"archive_data_hygiene_rerun_{ts}.json"
    md_path = args.out_dir / f"archive_data_hygiene_rerun_{ts}.md"
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    md_path.write_text(render_markdown(payload), encoding="utf-8")

    print(
        json.dumps(
            {
                "ok": True,
                "applied": payload["applied"],
                "json": str(json_path),
                "markdown": str(md_path),
                "pre_check_ok": pre_ok,
                "apply_blocked": payload.get("apply_blocked"),
                "summary": {
                    "targets": len(targets),
                    "heartbeat_age_s": pre_check["heartbeat"].get("age_seconds"),
                    "env_provider": pre_check["env_provider"],
                },
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
