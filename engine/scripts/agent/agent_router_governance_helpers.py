"""
硅炁智能体路由器 — 治理辅助函数（从 agent_router.py 拆出）。

提供：manifest dangerZones 扫描、自动治理执行、程序化/MoE 治理检查。
供 agent_router.py 的 route/return 命令调用。
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import subprocess
import sys
from pathlib import Path

logger = logging.getLogger(__name__)

_BASE = Path(__file__).resolve().parent.parent.parent
if str(_BASE) not in sys.path:
    sys.path.insert(0, str(_BASE))
from scripts.agent.import_path_guard import sanitize_project_imports

sanitize_project_imports(_BASE)

from scripts.agent.agent_router_state import BASE_DIR
from siqqis_core import binds
from scripts.governance.governance_dformat import text_has_dformat_version_marker

_DFORMAT_REQUIRED_FIELDS = {"doc_id", "module", "type", "status"}


def scan_manifest_dangers(agent_modules: list[str]) -> list[str]:
    """扫描模块相关 TSX/TS 文件的 manifest.aiHints.dangerZones，返回警告列表。"""
    dangers: list[str] = []
    MODULE_SRC_MAP = {
        "canvas": [BASE_DIR / "human_review" / "web_ui" / "src" / "core" / "components"],
        "frontend": [BASE_DIR / "human_review" / "web_ui" / "src"],
    }
    search_dirs: list[Path] = []
    for mod in agent_modules:
        search_dirs.extend(MODULE_SRC_MAP.get(mod, []))
    if not search_dirs:
        return dangers
    seen_files = set()
    for d in search_dirs:
        if not d.exists():
            continue
        for ext in ("*.tsx", "*.ts"):
            for f in d.rglob(ext):
                if f in seen_files or "__tests__" in str(f):
                    continue
                seen_files.add(f)
                try:
                    content = f.read_text(encoding="utf-8", errors="ignore")[:5000]
                    dz_match = re.search(r"dangerZones\s*:\s*\[([^\]]+)\]", content)
                    if dz_match:
                        items = re.findall(r"['\"]([^'\"]+)['\"]", dz_match.group(1))
                        for item in items:
                            dangers.append(f"[{f.name}] {item}")
                except Exception:
                    continue
    return dangers


@binds(agent="lao-gui", pipeline="auto_governance", kg_node="return_gate")
def auto_governance_execute(auto_hints: dict, session_info: dict) -> dict:
    """自动执行可脚本化的治理任务（doc_sync/index_update），无需 LLM/Opus 参与。"""
    log = {"auto_governance": True, "executed": [], "skipped": []}
    governance_mode = str(session_info.get("governance_mode") or "worker").strip() or "worker"

    def _run_gov_script(name: str, script_name: str, timeout_s: int = 30):
        script_path = BASE_DIR / "scripts" / script_name
        if not script_path.exists():
            log["skipped"].append(f"{name}: script not found")
            return
        try:
            _cflags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
            r = subprocess.run(
                [sys.executable, str(script_path)],
                capture_output=True,
                timeout=timeout_s,
                cwd=str(BASE_DIR),
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=_cflags,
            )
            if r.returncode == 0:
                log["executed"].append(name)
            else:
                err = (r.stderr or "")[:150].strip()
                log["skipped"].append(f"{name}: exit {r.returncode}" + (f" ({err})" if err else ""))
        except subprocess.TimeoutExpired:
            log["skipped"].append(f"{name}: timeout {timeout_s}s")
        except Exception as e:
            log["skipped"].append(f"{name}: {e}")

    if auto_hints.get("doc_sync"):
        if governance_mode == "integrator":
            _run_gov_script("doc_sync", "governance/doc_governance_sync.py", 180)
        else:
            log["skipped"].append("doc_sync: deferred to single-writer integrator")

    if auto_hints.get("index_update"):
        if "doc_sync" in log["executed"]:
            log["skipped"].append("index_update: covered by doc_sync")
        elif governance_mode == "integrator":
            _run_gov_script("index_update", "search/build_all_indexes.py", 120)
        else:
            log["skipped"].append("index_update: deferred to single-writer integrator")

    if auto_hints.get("d_format_check"):
        log["skipped"].append("d_format_check: deferred (MoE/gate will try first)")

    if auto_hints.get("git_commit_due"):
        session_id = str(session_info.get("session_id", "")).strip() or "global"
        trigger_path = BASE_DIR / "data" / "governance" / "triggers" / f"{session_id}.json"
        try:
            trigger_path.parent.mkdir(parents=True, exist_ok=True)
            from datetime import datetime, timezone

            trigger_data = {
                "triggered_at": datetime.now(timezone.utc).isoformat(),
                "source": "return_hook",
                "session_id": session_id,
                "agent_id": session_info.get("agent_id", ""),
                "mode": "worker",
            }
            trigger_path.write_text(json.dumps(trigger_data, ensure_ascii=False, indent=2), encoding="utf-8")
            log["executed"].append("git_commit_trigger_written")
        except Exception as _trigger_err:
            log["skipped"].append(f"git_commit: trigger write failed ({_trigger_err})")

    if session_info.get("needs_archive"):
        log["skipped"].append("archive: deferred (needs LLM for summarization)")

    # E10: 扩展治理——DNA一致性检查（轻量，纯文件读取）
    try:
        _run_gov_script("dna_check", "dna_consistency_check.py", 15)
    except Exception:
        pass

    # E10: 扩展治理——缓存过期检查
    try:
        _run_gov_script("cache_expiry", "cache_expiry.py", 10)
    except Exception:
        pass

    return log


def try_programmatic_governance(
    d_format_files: list,
    needs_archive: bool,
    large_file_count: int,
) -> dict:
    """治理前置：程序化检查 → MoE 小模型治理 → 仅消解不了才写门禁。

    1) D-FORMAT：先程序化校验 frontmatter 存在+必填字段（doc_id/module/type/status）；
       若程序化通过 → cleared。若程序化发现缺 frontmatter → 尝试 MoE 治理（双32B）。
    2) MoE 治理：调用 LocalReaderService(mode="governance")，双32B 并行检查，
       overall_pass=true → cleared；否则写门禁等 Opus。
    """
    result = {
        "d_format_cleared": True,
        "needs_archive_cleared": not needs_archive,
        "large_files_cleared": large_file_count == 0,
        "method": "programmatic",
    }
    if not d_format_files:
        return result

    docs_dir = BASE_DIR / "docs"
    _skip_names = {"README.md", "INDEX.md"}
    _skip_dirs = {"_cursor_session"}
    failed_files = []

    for f in d_format_files[:10]:
        fpath = BASE_DIR / f if isinstance(f, str) else BASE_DIR / str(f)
        if not fpath.exists():
            continue
        norm = str(fpath).replace("\\", "/")
        if not norm.startswith(str(docs_dir).replace("\\", "/")):
            continue
        if fpath.name in _skip_names:
            continue
        if any(d in fpath.parts for d in _skip_dirs):
            continue
        if fpath.parent == docs_dir:
            continue
        try:
            content = fpath.read_text(encoding="utf-8", errors="replace")
            m = re.match(r"^---\s*\n(.*?)\n---\s*", content, re.DOTALL)
            yaml_ok = False
            if m:
                fm = {}
                for line in m.group(1).splitlines():
                    kv = line.split(":", 1)
                    if len(kv) == 2:
                        fm[kv[0].strip()] = kv[1].strip().strip('"').strip("'")
                missing = _DFORMAT_REQUIRED_FIELDS - set(k for k, v in fm.items() if v)
                yaml_ok = not missing
            if yaml_ok or text_has_dformat_version_marker(content):
                continue
            failed_files.append(str(f))
        except Exception:
            failed_files.append(str(f))

    if not failed_files:
        return result

    # 程序化检查失败 → 尝试 MoE 小模型治理（治理前置链 3.2）
    moe_result = try_moe_governance_check(failed_files)
    if moe_result.get("all_passed"):
        result["method"] = "moe_governance"
        result["moe_detail"] = moe_result
        return result

    result["d_format_cleared"] = False
    result["failed_files"] = failed_files[:3]
    result["moe_attempted"] = True
    result["moe_detail"] = moe_result
    return result


MOE_GOVERNANCE_TIMEOUT = 45  # 整体超时（秒），防止 return 挂死


def try_moe_governance_check(files: list) -> dict:
    """调用 LocalReaderService(mode="governance") 做 双32B 并行治理检查。
    返回 {"all_passed": bool, "results": [...], "error": str|None}
    整体超时 MOE_GOVERNANCE_TIMEOUT 秒，超时则降级为 pending。
    """
    try:
        from services.local_reader import get_local_reader
    except ImportError as e:
        return {"all_passed": False, "error": f"import_failed: {e}", "results": []}

    reader = get_local_reader()

    async def _check_all():
        results = []
        for f in files[:5]:
            fpath = BASE_DIR / f if isinstance(f, str) else BASE_DIR / str(f)
            try:
                content = fpath.read_text(encoding="utf-8", errors="replace")
                r = await reader.read_file(str(fpath), mode="governance", content=content)
                passed = False
                if r.get("ok") and r.get("summary"):
                    s = r["summary"]
                    passed = s.get("overall_pass", False) and s.get("d_format_ok", False)
                results.append(
                    {
                        "file": str(f),
                        "ok": r.get("ok", False),
                        "passed": passed,
                        "elapsed_ms": r.get("elapsed_ms"),
                        "models_used": [m.get("model") for m in r.get("models_used", [])],
                    }
                )
            except Exception as e:
                results.append({"file": str(f), "ok": False, "passed": False, "error": str(e)[:100]})
        return results

    try:
        loop = asyncio.new_event_loop()
        results = loop.run_until_complete(asyncio.wait_for(_check_all(), timeout=MOE_GOVERNANCE_TIMEOUT))
        loop.close()
    except asyncio.TimeoutError:
        logger.warning("try_moe_governance_check timed out after %ds, degrading to pending", MOE_GOVERNANCE_TIMEOUT)
        return {"all_passed": False, "error": f"timeout_{MOE_GOVERNANCE_TIMEOUT}s", "results": [], "degraded": True}
    except Exception as e:
        return {"all_passed": False, "error": f"async_failed: {e}", "results": []}

    all_passed = all(r.get("passed") for r in results) if results else False
    return {"all_passed": all_passed, "results": results}
