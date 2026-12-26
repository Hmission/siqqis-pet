"""Repo registry evidence probe: measure reachability and git HEAD, never stamp by memory.

契约依据：
- SIQQIS_BODY_INTEGRATION_CONTRACT「时间戳不补不造」：probed_at 只能由实测刷新；
- `check_repo_registry` 新判据：声明 probed_at 必须同时给出 `evidence.artifact` 产物指针，
  且 probed_at 不得新于产物 mtime（禁止旧证据盖新戳）。
故顺序固定：先探 → 写产物 `data/_governance/repo_registry_probe.json` → 再把产物指针与
probed_at 写回注册表。探不到的仓如实记 reachable=false + reason，不沿用旧证据。

字段分域铁律（ADR-0401 W1-c，防"旧读数顶新戳"复活）：
- `evidence` **只放本轮实测**，本脚本全量刷新它。任何不被本脚本重测的读数都不得留在里面，
  否则 probed_at 一刷新就等于给旧值盖新戳（正是本轮要根治的病）。
- 定性/裁定/文献指针/历史对照住 `reason` 与 `ruling`（带自己的 as_of），本脚本**绝不触碰**。
  血证：旧版把 doc_refs / ruling_conflict / code_lag_hours_vs_mother 混在 evidence 里，
  一次重测就把人工裁定整块冲掉。
- git 判定按 `.git` 存在性实测，不看 `entry["vcs"]`：挂账条目从来没有 vcs 字段，
  旧写法让三条 watch 的 head/branch 永远 null（静默假空）。
"""
from __future__ import annotations

import json
import os
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

BASE = Path(__file__).resolve().parents[2]
REGISTRY = BASE / "config" / "repo_registry.json"
ARTIFACT_REL = "data/_governance/repo_registry_probe.json"
ARTIFACT = BASE / ARTIFACT_REL


def _git(path: Path, *args: str) -> str | None:
    try:
        result = subprocess.run(
            ["git", "-C", str(path), *args],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=15,
        )
        return result.stdout.strip() if result.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def _newest_log(path: Path) -> dict:
    """最近活动痕迹：logs 下最新 mtime。停摆多日要看得见，不靠印象（ADR-0401 W1-c）。"""
    logs = path / "logs"
    newest, name = 0.0, None
    if logs.is_dir():
        for p in logs.rglob("*"):
            try:
                if p.is_file() and p.stat().st_mtime > newest:
                    newest, name = p.stat().st_mtime, str(p.relative_to(path)).replace("\\", "/")
            except OSError:
                continue
    if not newest:
        return {"newest_log": None, "newest_log_at": None, "idle_days": None}
    return {"newest_log": name,
            "newest_log_at": datetime.fromtimestamp(newest, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "idle_days": round((time.time() - newest) / 86400, 1)}


def _ps(script: str) -> str | None:
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command", script],
                           capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=30,
                           creationflags=0x08000000 if os.name == "nt" else 0)
        return r.stdout.strip() if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def probe(entry: dict) -> dict:
    raw = str(entry.get("path") or "").strip()
    path = Path(raw) if raw else None
    if path is not None and not path.is_absolute():
        path = BASE / path
    if path is None or not path.exists():
        return {"reachable": False, "reason": "path_not_found", "path": raw}
    # git 判定按 .git 存在性实测，不再依赖 entry["vcs"]：挂账条目从来没有 vcs 字段，
    # 旧写法 `if entry.get("vcs") == "git"` 使三条 watch 的 head/branch 永远 null（静默假空）。
    is_git = (path / ".git").exists()
    out = {"reachable": True, "path": raw, "path_kind": "abs", "is_git": is_git}
    if is_git:
        head = _git(path, "rev-parse", "--short", "HEAD")
        out.update({
            "head": head,
            "head_date": _git(path, "log", "-1", "--format=%cI") if head else None,
            "branch": _git(path, "rev-parse", "--abbrev-ref", "HEAD") if head else None,
            "git_commits": _git(path, "rev-list", "--count", "HEAD"),
            "git_remote": _git(path, "remote", "get-url", "origin"),
        })
    # 探测目标住耐久声明位 probe_targets（writer 不刷新它）；回落 evidence 仅为兼容旧条目。
    # 不得只从 evidence 捞：那是本轮实测区，一次重测就把声明冲掉 → 端口/任务从此不再被探。
    targets = entry.get("probe_targets") or {}
    prev = entry.get("evidence") or {}
    out.update(_newest_log(path))
    port = targets.get("port") or prev.get("serves_port")
    if port:
        out["serves_port"] = port
        out["port_state"] = _ps(
            f"if(Get-NetTCPConnection -State Listen -LocalPort {int(port)} -ErrorAction SilentlyContinue)"
            f"{{'LISTEN'}}else{{'FREE'}}") or "probe_failed"
    task = targets.get("scheduled_task") or prev.get("scheduled_task")
    if task:
        n = str(task).lstrip("\\")
        out["scheduled_task"] = task
        out["task_state"] = _ps(
            f"$t=Get-ScheduledTask -TaskName '{n}' -ErrorAction SilentlyContinue;"
            f"if($t){{$i=$t|Get-ScheduledTaskInfo;"
            f"'state='+$t.State+' last='+$i.LastRunTime+' result='+$i.LastTaskResult}}else{{'ABSENT'}}"
        ) or "probe_failed"
    return out


def main() -> int:
    data = json.loads(REGISTRY.read_text(encoding="utf-8"))
    repos = data.get("repos") or data.get("repositories") or []
    watch = data.get("unregistered_watch") or []

    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    measured: dict[str, dict] = {}
    for entry in repos:
        if isinstance(entry, dict) and entry.get("id"):
            measured[str(entry["id"])] = probe(entry)
    for entry in watch:
        if isinstance(entry, dict) and str(entry.get("path") or "").strip():
            measured[str(entry["path"])] = probe(entry)

    ARTIFACT.parent.mkdir(parents=True, exist_ok=True)
    payload = {"schema": "repo_registry_probe.v1", "probed_at": stamp, "results": measured}
    tmp_artifact = ARTIFACT.with_suffix(".json.tmp")
    tmp_artifact.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp_artifact.replace(ARTIFACT)

    evidence_base = {"probed_at": stamp, "source": "probe_repo_registry.py", "artifact": ARTIFACT_REL}
    changed = 0
    for entry in repos:
        if not isinstance(entry, dict) or not entry.get("id"):
            continue
        fresh = {**evidence_base, **measured[str(entry["id"])]}
        if fresh != (entry.get("evidence") or {}):
            entry["evidence"] = fresh
            changed += 1
        status = "reachable" if fresh.get("reachable") else str(fresh.get("reason"))
        print(f"  {str(entry['id']):20s} {status:14s} head={fresh.get('head') or '-'}")
    for entry in watch:
        if not isinstance(entry, dict) or not str(entry.get("path") or "").strip():
            continue
        key = str(entry["path"])
        fresh = {**evidence_base, **measured[key]}
        if fresh != (entry.get("evidence") or {}):
            entry["evidence"] = fresh
            changed += 1
        status = "reachable" if fresh.get("reachable") else str(fresh.get("reason"))
        print(f"  watch:{key:22s} {status:14s}")

    data["updated"] = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    tmp = REGISTRY.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(REGISTRY)
    print(f"[probe] {changed}/{len(repos) + len(watch)} entries updated | artifact={ARTIFACT_REL}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())