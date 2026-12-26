#!/usr/bin/env python3
r"""agent_asset_check.py — 专工资产成对机检（技能位 × agent 位 × 注册表）

判据（manju 范式，连仓改法）：
  · 技能位与 agent 位必须成对、id 集合一致（归一化去掉 -agent 变体后缀）
  · 注册表 skill_path 必须落在该仓**声明的宿主技能根**内，或为 limb:<repo_id>:<rel> 跨仓指针
    —— 指向别的宿主目录＝指向已废弃副本落位，判违例
  · **空表也判 2**（无数据不得报绿）
  · 未知 repo_id / 无宿主档案 / 宿主歧义 → INPUT_BAD，不猜

口径声明：
  · 落位与宿主真源＝config/ide_hosts.json（repos[].hosts → hosts[].projection），
    仓根真源＝config/repo_registry.json；本工具不另立映射表。
  · 解析实现复用 sync_registry_to_mirrors.coverage_rows（在目标仓进程内跑它自己的
    resolver），**不另写一份解析** —— 两份解析必漂移。
  · 声明不投影的技能（repos[].exclude_skills）缺失属分区设计，单独对账不判红。
  · 技能面有而注册表无的 id＝该仓业务自持技能，报数不判红。

用法:
  python scripts/governance/agent_asset_check.py --repo bugshangxue
  python scripts/governance/agent_asset_check.py --repo bugshangxue --json

退出码: 0=成对且合规 / 1=检出违例 / 2=INPUT_BAD（含空表）
"""
from __future__ import annotations

import argparse
import ast
import json
import sys
from pathlib import Path

for _s in (sys.stdout, sys.stderr):
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

IDE_HOSTS = ROOT / "config" / "ide_hosts.json"
MIRROR_REL = "scripts/agent/agent_router_registry.py"
LIMB_PREFIX = "limb:"
INPUT_BAD = 2


def _core(sid: str) -> str:
    return sid[:-6] if sid.endswith("-agent") else sid


def _load_hosts() -> dict:
    if not IDE_HOSTS.is_file():
        print(f"[input_bad] 宿主档案缺失: {IDE_HOSTS}")
        raise SystemExit(INPUT_BAD)
    try:
        return json.loads(IDE_HOSTS.read_text(encoding="utf-8"))
    except ValueError as exc:
        print(f"[input_bad] 宿主档案解析失败: {type(exc).__name__}")
        raise SystemExit(INPUT_BAD)


def _target(repo_id: str, cfg: dict) -> tuple[Path, dict, set]:
    """派生 (仓根, 宿主 projection, 声明不投影的技能 id)。任一环缺失即 INPUT_BAD。"""
    from utils.repo_identity import load_registry_with_status, registry_paths

    reg, err = load_registry_with_status()
    if err:
        print(f"[input_bad] 仓清单不可用: {err}")
        raise SystemExit(INPUT_BAD)
    root = registry_paths(reg).get(repo_id)
    if not root:
        print(f"[input_bad] repo_id={repo_id!r} 不在 config/repo_registry.json → 不猜路径")
        raise SystemExit(INPUT_BAD)
    profile = (cfg.get("repos") or {}).get(repo_id)
    if not profile:
        print(f"[input_bad] ide_hosts.repos 无 {repo_id!r} 档案 → 不猜它用什么宿主")
        raise SystemExit(INPUT_BAD)
    host_ids = profile.get("hosts") or []
    hosts = {h.get("id"): h for h in (cfg.get("hosts") or []) if isinstance(h, dict)}
    usable = [hosts[h] for h in host_ids if h in hosts and (hosts[h].get("projection") or {}).get("skills")]
    if len(usable) != 1:
        print(f"[input_bad] {repo_id} 可用宿主数={len(usable)}（须恰 1）→ 歧义不猜")
        raise SystemExit(INPUT_BAD)
    return Path(root), usable[0]["projection"], {str(x) for x in (profile.get("exclude_skills") or [])}


def _registry_skill_paths(root: Path) -> dict:
    p = root / MIRROR_REL
    if not p.is_file():
        print(f"[input_bad] 注册表缺失: {p}")
        raise SystemExit(INPUT_BAD)
    out: dict = {}
    for node in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
        if not (isinstance(node, ast.Assign) and getattr(node.targets[0], "id", None) == "AGENT_REGISTRY"):
            continue
        for k, v in zip(node.value.keys, node.value.values):
            if not (isinstance(k, ast.Constant) and isinstance(v, ast.Dict)):
                continue
            for ik, iv in zip(v.keys, v.values):
                if isinstance(ik, ast.Constant) and ik.value == "skill_path" and isinstance(iv, ast.Constant):
                    out[k.value] = iv.value
    return out


def _skill_ids(root: Path, rel: str) -> set:
    base = root / rel
    if not base.is_dir():
        return set()
    return {d.name for d in base.iterdir() if d.is_dir() and (d / "SKILL.md").is_file()}


def _agent_ids(root: Path, rel: str, agent_format: str) -> set:
    base = root / rel
    if not base.is_dir():
        return set()
    suffix = ".prompt.md" if agent_format == "reasonix" else ".md"
    return {f.name[: -len(suffix)] for f in base.iterdir() if f.is_file() and f.name.endswith(suffix)}


def check(repo_id: str) -> tuple[int, dict]:
    from scripts.agent.sync_registry_to_mirrors import coverage_rows

    cfg = _load_hosts()
    root, proj, excluded = _target(repo_id, cfg)
    skills_rel, agents_rel = proj["skills"], proj.get("agents") or ""
    reg = _registry_skill_paths(root)
    skills = _skill_ids(root, skills_rel)
    agents = _agent_ids(root, agents_rel, proj.get("agent_format") or "")

    rep = {"repo_id": repo_id, "root": str(root), "skills_dir": skills_rel, "agents_dir": agents_rel,
           "registry_with_skill": len(reg), "skill_ids": len(skills), "agent_ids": len(agents),
           "violations": [], "warnings": [], "excluded_missing": []}

    # 空表判 2：无数据不得报绿
    for label, table in (("注册表技能位", reg), ("技能面", skills), ("agent 面", agents)):
        if not table:
            rep["violations"].append(f"{label}为空表 → INPUT_BAD（防假绿）")
            print(f"[input_bad] {repo_id} {label}为空表 → 判 2，不报绿")
            return INPUT_BAD, rep

    rows, err = coverage_rows(root)
    if err:
        print(f"[input_bad] {repo_id} 解析覆盖失败: {err}")
        raise SystemExit(INPUT_BAD)
    by_agent = {r["agent"]: r for r in rows}

    skill_prefix = skills_rel.rstrip("/") + "/"
    for aid, sp in sorted(reg.items()):
        if not sp.startswith(LIMB_PREFIX) and not sp.startswith(skill_prefix):
            rep["violations"].append(f"{aid}: skill_path={sp} 不在声明宿主技能根 {skill_prefix} 内 → 疑指向废弃副本落位")
        r = by_agent.get(aid) or {}
        if r.get("state") and r["state"] != "no_skill_key":
            rep["violations"].append(f"{aid}: 解析异常 {r['state']} {r.get('error', '')}")
        elif not r.get("exists"):
            if aid in excluded:
                rep["excluded_missing"].append(aid)
            else:
                rep["violations"].append(f"{aid}: 技能件不在盘 {sp}")

    skill_core = {_core(s) for s in skills}
    for aid in sorted(reg):
        if aid in excluded:
            continue
        if _core(aid) not in skill_core:
            rep["violations"].append(f"{aid}: 注册表在册但技能面无卡（不成对）")
    for aid in sorted(agents):
        if _core(aid) not in skill_core:
            rep["violations"].append(f"{aid}: agent 定义无对应技能源（不成对）")

    # 双源风险：同一仓存在多个宿主技能面（只报数，处置属治理裁决）
    candidates = {(h.get("projection") or {}).get("skills") for h in (cfg.get("hosts") or []) if isinstance(h, dict)}
    candidates.add((cfg.get("sources") or {}).get("skills"))
    present = sorted(c for c in candidates if c and (root / c).is_dir())
    if len(present) > 1:
        rep["warnings"].append(f"多个技能面并存 {present} → 双源风险，须治理裁定唯一真源")
    business_only = sorted(skill_core - {_core(a) for a in reg})
    rep["business_skill_ids"] = business_only

    # 视野补全：不止看声明的投影宿主，逐个宿主面报 presence。
    # 否则「.qoder/agents 6 件而 .qoder/skills 缺失」这个原始缺口会被漏掉（黑名单#3 视野漏一处）。
    # 硬判据只锁**声明在效的投影宿主**；其余宿主面的成对缺口报 WARN 交治理裁决，不擅自判红或消音。
    surfaces = {}
    for h in (cfg.get("hosts") or []):
        if not isinstance(h, dict):
            continue
        hp = h.get("projection") or {}
        if not hp.get("skills"):
            continue
        s_n = len(_skill_ids(root, hp["skills"]))
        a_n = len(_agent_ids(root, hp.get("agents") or "", hp.get("agent_format") or ""))
        s_present, a_present = (root / hp["skills"]).is_dir(), (root / (hp.get("agents") or "")).is_dir()
        surfaces[h["id"]] = {"skills_dir": hp["skills"], "agents_dir": hp.get("agents"),
                             "skills_present": s_present, "agents_present": a_present,
                             "skill_ids": s_n, "agent_ids": a_n,
                             "declared_projection_host": hp["skills"] == skills_rel}
        if a_present and not s_present:
            rep["warnings"].append(
                f"宿主 {h['id']} agent 面 {a_n} 件而技能面 {hp['skills']} 缺失 → 不成对，须治理裁定该宿主是否在本仓生效")
    rep["host_surfaces"] = surfaces

    stray = sorted(d.name for d in (root / skills_rel).iterdir()
                   if d.is_dir() and not (d / "SKILL.md").is_file())
    if stray:
        rep["warnings"].append(f"技能面有目录无 SKILL.md（半成品卡）: {stray}")
    rep["stray_skill_dirs"] = stray

    rep["excluded_missing"] = sorted(rep["excluded_missing"])
    rc = 1 if rep["violations"] else 0
    return rc, rep


def main() -> int:
    ap = argparse.ArgumentParser(description="专工资产成对机检（技能位 × agent 位 × 注册表）")
    ap.add_argument("--repo", required=True, help="目标 repo_id（须在 ide_hosts.repos 有宿主档案）")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    rc, rep = check(args.repo)
    if args.json:
        print(json.dumps({"rc": rc, **rep}, ensure_ascii=False, indent=2))
    else:
        print(f"[asset] {rep['repo_id']} registry={rep['registry_with_skill']} "
              f"skills={rep['skill_ids']} agents={rep['agent_ids']} "
              f"violations={len(rep['violations'])} excluded_missing={len(rep['excluded_missing'])} "
              f"business_skills={len(rep.get('business_skill_ids') or [])}")
        for v in rep["violations"]:
            print(f"[asset] VIOLATION {v}")
        for w in rep["warnings"]:
            print(f"[asset] WARN {w}")
        print(f"[asset] verdict={'PASS' if rc == 0 else ('INPUT_BAD' if rc == INPUT_BAD else 'FAIL')}")
    return rc


if __name__ == "__main__":
    sys.exit(main())