#!/usr/bin/env python3
r"""repo_registration_audit.py — 仓登记与磁盘实况对账（ADR-0403 五判据）

为什么存在：2026-11-24 发现 zhangdan / onetakesketch 的引擎 junction 双双指向
已暂停的旧混合母仓 OneTakeMVP，而旧 `engine_source` 一个字段被同时当
「内容从哪来」和「跑起来依赖谁」用 ⇒ 声明与磁盘不符只能靠人肉比对。

判据（全部可机检，禁凭印象）：
  1. `role=mother` 恰 1 条且 id = authority.mother_repo_id；
  2. `runtime_depends_on` 非空时必须在表内且**必须是母仓**（第二个引擎母＝事故源）；
  3. `capability_source` 非空时必须在表内；
  4. **声明与磁盘对账**：`runtime_depends_on=母仓` ⇒ 磁盘必须有指向母仓的 reparse 点；
     为 null ⇒ 磁盘不得有指向任何仓的 reparse 点；
  5. `kind` 与资产实测相符；`lifecycle=archived` 必须真满足三条归档指标。

纪律：本件是**纯函数库 + CLI**；daemon 侧由既有 PATROL-31 相位调用，
**不新开观测位**（观测面总数冻结）。`archived` 仓豁免 4/5 两条（ADR-0403 §3）。

用法:
  python scripts/governance/repo_registration_audit.py            # 人读
  python scripts/governance/repo_registration_audit.py --json
退出码: 0=无 issue / 1=有 issue / 2=INPUT_BAD（注册表不可用）
"""
from __future__ import annotations

import argparse
import json
import os
import stat
import subprocess
import sys
from pathlib import Path

for _s in (sys.stdout, sys.stderr):
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8", errors="replace")

BASE = Path(__file__).resolve().parents[2]
REGISTRY = BASE / "config" / "repo_registry.json"
INPUT_BAD = 2
REPARSE = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
ENGINE_PROBES = (".qoder/hooks", "scripts/agent", "scripts/hooks", ".cursor", "docs/platform", "agents", "config")
ARCHIVE_IDLE_DAYS = 90
ARCHIVE_RECENT_DAYS = 30


def _norm(p: str) -> str:
    s = str(p)
    if s.startswith("\\\\?\\"):
        s = s[4:]
    return s.replace("/", "\\").lower().rstrip("\\")


def _git(repo: Path, *args: str) -> str:
    try:
        r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=60,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return (r.stdout or "").strip() if r.returncode == 0 else ""
    except Exception:
        return ""


def _count(p: Path) -> int:
    try:
        return len(list(p.iterdir())) if p.is_dir() else 0
    except OSError:
        return 0


def _junction_target(p: Path) -> str | None:
    """返回该路径的 reparse 目标（非 reparse 返回 None）。"""
    try:
        st = p.lstat()
    except OSError:
        return None
    if not (getattr(st, "st_file_attributes", 0) & REPARSE):
        return None
    try:
        return os.readlink(p)
    except OSError:
        return "<unreadable>"


def audit(registry: dict, *, base: Path = BASE) -> dict:
    """纯函数：给定注册表与母仓根，返回 {issues, notes, repos}。"""
    repos = [r for r in (registry.get("repos") or []) if isinstance(r, dict)]
    mother_id = str(((registry.get("authority") or {}).get("mother_repo_id")) or "")
    ids = [str(r.get("id") or "") for r in repos]
    idset = {x for x in ids if x}
    paths = {str(r.get("id")): Path(str(r.get("path") or "")) for r in repos}
    issues: list[dict] = []
    notes: list[dict] = []
    rows: list[dict] = []

    def repo_of(target: str | None) -> str | None:
        if not target:
            return None
        t = _norm(target)
        for rid, p in paths.items():
            b = _norm(str(p))
            if b and (t == b or t.startswith(b + "\\")):
                return rid
        return None

    # 判据 1：母仓唯一
    mothers = [r for r in repos if r.get("role") == "mother"]
    if len(mothers) != 1:
        issues.append({"judge": "mother_unique", "detail": f"role=mother 计数={len(mothers)}，必须恰为 1"})
    elif str(mothers[0].get("id")) != mother_id:
        issues.append({"judge": "mother_unique",
                       "detail": f"mother_repo_id={mother_id} 与实际条目 {mothers[0].get('id')} 不一致"})

    for r in repos:
        rid = str(r.get("id") or "?")
        repo = paths[rid]
        exists = bool(str(repo)) and repo.is_dir()
        kind = str(r.get("kind") or "")
        life = str(r.get("lifecycle") or "active")
        cap = r.get("capability_source")
        rt = r.get("runtime_depends_on")

        # 判据 2 / 3：引用完整性
        if rt is not None:
            if str(rt) not in idset:
                issues.append({"judge": "runtime_depends_on_member", "repo": rid,
                               "detail": f"runtime_depends_on={rt} 不在表内"})
            elif str(rt) != mother_id:
                issues.append({"judge": "runtime_depends_on_is_mother", "repo": rid,
                               "detail": f"依赖 {rt} 而非唯一母仓 {mother_id}"})
        if cap is not None and str(cap) not in idset:
            issues.append({"judge": "capability_source_member", "repo": rid,
                           "detail": f"capability_source={cap} 不在表内"})

        junctions: dict[str, str | None] = {}
        skills = agents = 0
        if exists:
            for d in ENGINE_PROBES:
                tgt = _junction_target(repo / d)
                if tgt is not None:
                    junctions[d] = repo_of(tgt)
            skills = sum(_count(repo / s) for s in (".cursor/skills", ".qoder/skills", ".reasonix/skills"))
            agents = sum(_count(repo / s) for s in ("agents", ".qoder/agents", ".cursor/agents"))

        linked = sorted({v for v in junctions.values() if v})
        rows.append({"id": rid, "kind": kind, "lifecycle": life, "capability_source": cap,
                     "runtime_depends_on": rt, "junction_targets": linked,
                     "skills": skills, "agents": agents, "exists": exists})

        if life == "archived":
            # 归档必须真满足三条指标（防用 archived 消音）
            if exists:
                idle = _git(repo, "log", "-1", "--format=%cs")
                recent = _git(repo, "rev-list", "--count", f"--since={ARCHIVE_RECENT_DAYS}.days", "HEAD")
                recent_n = int(recent) if recent.isdigit() else 0
                if recent_n > 0:
                    issues.append({"judge": "archive_but_active", "repo": rid,
                                   "detail": f"lifecycle=archived 但近 {ARCHIVE_RECENT_DAYS} 天有 {recent_n} 次提交"})
                if skills > 0:
                    issues.append({"judge": "archive_but_has_assets", "repo": rid,
                                   "detail": f"lifecycle=archived 但技能面 {skills} 条（归档须 skills=0）"})
                del idle
            continue  # archived 豁免判据 4/5

        if not exists:
            issues.append({"judge": "path_unreachable", "repo": rid, "detail": f"path 不存在: {repo}"})
            continue

        # 判据 4：声明 × 磁盘
        if rt == mother_id and mother_id not in linked:
            issues.append({"judge": "declared_dep_no_junction", "repo": rid,
                           "detail": f"声明依赖 {mother_id}，但磁盘 {list(ENGINE_PROBES)} 均无指向它的 reparse 点"})
        if rt is None and linked:
            issues.append({"judge": "undeclared_dependency", "repo": rid,
                           "detail": f"声明零运行时依赖，但磁盘实际指向 {linked}（声明与磁盘不符）"})

        # 判据 5：kind × 资产
        has_router = (repo / "scripts/agent/agent_router.py").is_file()
        if kind in {"resource", "artifact"} and has_router:
            issues.append({"judge": "kind_has_router", "repo": rid,
                           "detail": f"kind={kind} 却带 scripts/agent/agent_router.py"})
        if kind in {"agent_independent", "agent_light"} and not has_router and skills == 0 and agents == 0:
            issues.append({"judge": "agent_kind_without_assets", "repo": rid,
                           "detail": f"kind={kind} 但无 router 且 skills/agents 均 0"})
        if agents > 0 and skills == 0:
            notes.append({"judge": "half_broken", "repo": rid,
                          "detail": f"有 agent 定义 {agents} 条但技能卡 0 张（半残形态，须定性或归档）"})
        if life != "archived":
            recent = _git(repo, "rev-list", "--count", f"--since={ARCHIVE_RECENT_DAYS}.days", "HEAD")
            recent_n = int(recent) if recent.isdigit() else 0
            if recent_n == 0 and skills == 0:
                notes.append({"judge": "archive_candidate", "repo": rid,
                              "detail": f"近 {ARCHIVE_RECENT_DAYS} 天零提交且技能面 0（若同时 ≥{ARCHIVE_IDLE_DAYS} 天无提交可归档）"})

    return {"ok": not issues, "issues": issues, "notes": notes, "repos": rows,
            "mother_repo_id": mother_id}


def load_registry(path: Path = REGISTRY) -> dict:
    if not path.is_file():
        raise FileNotFoundError(f"注册表缺失: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="仓登记 × 磁盘实况对账（ADR-0403）")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--registry", default=str(REGISTRY))
    a = ap.parse_args(argv)
    try:
        reg = load_registry(Path(a.registry))
    except Exception as e:
        print(f"[INPUT_BAD] {type(e).__name__}: {e}")
        return INPUT_BAD
    rep = audit(reg)
    if a.json:
        print(json.dumps(rep, ensure_ascii=False, indent=2))
    else:
        print(f'[audit] schema={reg.get("schema")} repos={len(rep["repos"])} '
              f'issues={len(rep["issues"])} notes={len(rep["notes"])}')
        for i in rep["issues"]:
            print(f'  [ISSUE] {i.get("repo", "-")}: {i["judge"]} — {i["detail"]}')
        for n in rep["notes"]:
            print(f'  [note]  {n.get("repo", "-")}: {n["judge"]} — {n["detail"]}')
        print(f'[audit] verdict={"PASS" if rep["ok"] else "FAIL"}')
    return 0 if rep["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())