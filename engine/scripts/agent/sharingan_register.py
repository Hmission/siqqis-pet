#!/usr/bin/env python3
"""sharingan_register.py — 技能自登记闭环（W3.1 · ADR-0030 生命周期第二站）。

链路位置：reflect → learn(patterns) → promote(embryo → candidate_skills.json)
          → **人审批准 + 人工补 self_verify_script** → 【本件】自验证 → 安装 → 投影 → 检索面命中

为什么需要本件：promote 明写「不直写 .cursor/skills/**：declared 属人审后动作」
（sharingan_promote.py:295），于是 embryo 到「新窗只凭检索就能命中」之间一直是断的。
本件补这一站，且只补这一站。

硬闸（任一不过即拒，检索面零变化）：
  G1 批准态：candidate.status 必须为 approved；embryo / candidate_pending_human_review → rc=2
  G2 成熟度：evidence_count >= 2（与 promote/learn 同阈，不另立一把尺）
  G3 入库前自验证：必须有人工补的 self_verify_script，真跑一次且 rc=0；缺脚本或跑不过 → 拒
  G4 核心身份不可改：复用 promote._check_core_identity，不另写一份判据
  G5 内容不自造：name/description/body_md 必须由人审件提供，缺则 rc=2（不兜底生成）
  G6 只增不改 + 幂等：同 slug 同内容 → rc=0 空操作；同 slug 异内容 → rc=3 拒覆盖

红线：
  · **只安装技能，绝不安装规则**（不写 docs/proposals/rule_drafts、不写 .cursor/rules）
  · 安装落**单源** .cursor/skills/，再走 export_ide_assets 投影到各宿主；禁直接写生成物
  · 溯源必带：pattern_id + 证据 SHA + 批准记录 + 原始 trace 指针 + 自验证 rc
  · 台账 append-only：data/sharingan/registered_skills.jsonl

用法：
  python scripts/agent/sharingan_register.py --list
  python scripts/agent/sharingan_register.py --slug <skill_slug> --dry-run
  python scripts/agent/sharingan_register.py --slug <skill_slug>
  python scripts/agent/sharingan_register.py --pattern-id pat_xxxx

退出码：0=已登记/幂等空操作 · 2=INPUT_BAD(未批准/不成熟/缺件/形状错) · 3=拒覆盖 · 4=自验证不过
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shlex
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

for _s in (sys.stdout, sys.stderr):
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.agent.sharingan_promote import (  # noqa: E402
    CAND_SKILLS,
    _check_core_identity,
    _load_jsonl,
)

PATTERNS_PATH = ROOT / "data" / "sharingan" / "patterns" / "patterns.jsonl"
SKILL_SOURCE_DIR = ROOT / ".cursor" / "skills"          # 单源（export_ide_assets.py:5）
LEDGER_PATH = ROOT / "data" / "sharingan" / "registered_skills.jsonl"
PROJECTOR = ROOT / "scripts" / "agent" / "export_ide_assets.py"

MIN_EVIDENCE = 2
APPROVED_STATUS = "approved"
PENDING_STATUSES = {"embryo", "candidate_pending_human_review", "draft", "proposed"}

RC_OK = 0
RC_INPUT_BAD = 2
RC_REFUSE_OVERWRITE = 3
RC_VERIFY_FAILED = 4


def _utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def load_candidates() -> tuple[list[dict[str, Any]], str]:
    """读候选真源。读失败与空态不得同形（promote:315 已登记坑），一律拒用。"""
    if not CAND_SKILLS.exists():
        return [], f"候选真源不存在: {CAND_SKILLS}"
    try:
        data = json.loads(CAND_SKILLS.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
        return [], f"候选真源解析失败: {type(e).__name__}（拒当空态）"
    cands = data.get("candidates")
    if not isinstance(cands, list):
        return [], "候选真源缺 candidates[] → 形状非法，拒用"
    return [c for c in cands if isinstance(c, dict)], ""


def _evidence_sha(cand: dict[str, Any]) -> str:
    refs = cand.get("evidence_refs") or []
    return _sha(json.dumps(refs, ensure_ascii=False, sort_keys=True))


def _run_self_verify(cand: dict[str, Any]) -> tuple[int, str]:
    """G3：真跑一次人工补的自验证脚本。shell=False + shlex，不做字符串插值。"""
    script = cand.get("self_verify_script")
    if not script:
        return RC_INPUT_BAD, "缺 self_verify_script（ADR-0030 §二：declared 前须人工补）→ 不过不入库"
    argv = shlex.split(script) if isinstance(script, str) else list(script)
    if not argv:
        return RC_INPUT_BAD, "self_verify_script 为空"
    try:
        r = subprocess.run(argv, cwd=str(ROOT), capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=300, shell=False)
    except (OSError, subprocess.SubprocessError) as e:
        return RC_VERIFY_FAILED, f"自验证无法执行: {type(e).__name__}: {e}"
    if r.returncode != 0:
        return RC_VERIFY_FAILED, f"自验证 rc={r.returncode}（须 0）: {(r.stderr or r.stdout or '')[-300:]}"
    return RC_OK, "self_verify rc=0"


def render_skill(cand: dict[str, Any]) -> str:
    """G5：内容全部来自人审件，本件不自造一个字。"""
    name = str(cand.get("name") or cand.get("skill_slug") or "").strip()
    desc = str(cand.get("description") or "").strip()
    body = str(cand.get("body_md") or "").strip()
    prov = cand.get("provenance") or []
    lines = [
        "---",
        f"name: {name}",
        f"description: {desc}",
        "---",
        "",
        "<!-- SIQQIS_REGISTERED_SKILL: 由 sharingan_register.py 安装，改内容须回人审件重登记 -->",
        "",
        f"# {name}",
        "",
        body,
        "",
        "## 溯源（append-only 台账同款）",
        "",
        f"- source_pattern_id: `{cand.get('source_pattern_id', '')}`",
        f"- evidence_count: {cand.get('evidence_count', 0)}",
        f"- evidence_sha256: `{_evidence_sha(cand)}`",
        f"- approved_by: {cand.get('approved_by', '')}",
        f"- approved_at: {cand.get('approved_at', '')}",
        f"- trace: {cand.get('trace_id') or cand.get('source_trace') or '(未提供)'}",
        f"- registered_at: {_utc()}",
        "",
        "## 出处（公理#5 技能必有出处）",
        "",
    ]
    lines += [f"- {u}" for u in prov if u] or ["- (人审件未提供 provenance)"]
    lines += ["", "> 本件只安装技能，不安装规则。规则线走 rule_drafts 人审，与本件无关。", ""]
    return "\n".join(lines)


def _rel(p: Path) -> str:
    """台账路径：能相对本仓就相对，源根被重定位时如实报绝对路径（同 promote._rel 范式）。"""
    try:
        return str(p.relative_to(ROOT)).replace("\\", "/")
    except ValueError:
        return str(p).replace("\\", "/")


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp_register")
    os.close(fd)
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    os.replace(tmp, path)


def _append_ledger(entry: dict[str, Any]) -> None:
    LEDGER_PATH.parent.mkdir(parents=True, exist_ok=True)
    with LEDGER_PATH.open("a", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")


def register_one(cand: dict[str, Any], *, dry_run: bool = False, project: bool = True) -> int:
    slug = str(cand.get("skill_slug") or "").strip()
    status = str(cand.get("status") or "").strip()

    if not slug:
        print("[G1] INPUT_BAD: 候选缺 skill_slug")
        return RC_INPUT_BAD
    if status in PENDING_STATUSES or status != APPROVED_STATUS:
        print(f"[G1] INPUT_BAD: status={status!r} 非 {APPROVED_STATUS!r} → 未批准不得登记，检索面零变化")
        return RC_INPUT_BAD
    if not cand.get("approved_by") or not cand.get("approved_at"):
        print("[G1] INPUT_BAD: 缺批准记录 approved_by/approved_at → 溯源不完整，拒")
        return RC_INPUT_BAD

    try:
        ec = int(cand.get("evidence_count") or 0)
    except (TypeError, ValueError):
        print("[G2] INPUT_BAD: evidence_count 非整数")
        return RC_INPUT_BAD
    if ec < MIN_EVIDENCE:
        print(f"[G2] INPUT_BAD: evidence_count={ec} < {MIN_EVIDENCE} → 未成熟不得登记")
        return RC_INPUT_BAD

    for field in ("name", "description", "body_md"):
        if not str(cand.get(field) or "").strip():
            print(f"[G5] INPUT_BAD: 人审件缺 {field} → 本件不自造技能内容")
            return RC_INPUT_BAD

    text = render_skill(cand)
    identity_errors = _check_core_identity(text)
    if identity_errors:
        print(f"[G4] INPUT_BAD: 触碰核心身份锚 {identity_errors}")
        return RC_INPUT_BAD

    rc, msg = _run_self_verify(cand)
    if rc != RC_OK:
        print(f"[G3] 拒入库: {msg}")
        return RC_VERIFY_FAILED if rc == RC_VERIFY_FAILED else RC_INPUT_BAD
    print(f"[G3] 自验证通过: {msg}")

    target = SKILL_SOURCE_DIR / slug / "SKILL.md"
    if target.exists():
        old = target.read_text(encoding="utf-8")
        # 幂等比对口径：去掉 registered_at 时间行后比内容（时间戳每次不同不算异内容）
        strip_ts = lambda s: "\n".join(  # noqa: E731
            l for l in s.splitlines() if not l.startswith("- registered_at:")
        )
        if strip_ts(old) == strip_ts(text):
            print(f"[G6] 幂等空操作: {slug} 已登记且内容一致")
            return RC_OK
        print(f"[G6] 拒覆盖: {slug} 已存在且内容不同 → 只增不改（回人审件改后重登记）")
        return RC_REFUSE_OVERWRITE

    entry = {
        "ts": _utc(),
        "skill_slug": slug,
        "source_pattern_id": cand.get("source_pattern_id", ""),
        "evidence_count": ec,
        "evidence_sha256": _evidence_sha(cand),
        "approved_by": cand.get("approved_by"),
        "approved_at": cand.get("approved_at"),
        "trace_id": cand.get("trace_id") or cand.get("source_trace") or "",
        "self_verify": msg,
        "installed_path": _rel(target),
        "installed_sha256": _sha(text),
        "dry_run": dry_run,
        "installs_rules": False,
    }

    if dry_run:
        print("[dry-run] 将安装 →", entry["installed_path"])
        print(json.dumps(entry, ensure_ascii=False, indent=2))
        return RC_OK

    _atomic_write(target, text)
    _append_ledger(entry)
    print(f"[install] {entry['installed_path']} sha={entry['installed_sha256'][:16]}")

    if project:
        # 单源多投影：禁直接写 .qoder/skills 等生成物（export_ide_assets 纪律）
        r = subprocess.run([sys.executable, str(PROJECTOR), "skills", "--apply"],
                           cwd=str(ROOT), capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=600)
        if r.returncode != 0:
            print(f"[project] 投影失败 rc={r.returncode} → 技能已落单源但未达宿主，须修后重投影")
            print((r.stdout or "")[-400:], (r.stderr or "")[-400:])
            return RC_VERIFY_FAILED
        print("[project] 已走 export_ide_assets skills --apply（单源→各宿主）")
    return RC_OK


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="技能自登记闭环（只安装技能，不安装规则）")
    ap.add_argument("--slug")
    ap.add_argument("--pattern-id")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--no-project", action="store_true", help="只落单源，不触发投影")
    args = ap.parse_args(argv)

    cands, err = load_candidates()
    if err:
        print(f"[INPUT_BAD] {err}")
        return RC_INPUT_BAD

    if args.list:
        for c in cands:
            print(f"  {c.get('status', '?'):28s} {c.get('skill_slug', '?'):36s} "
                  f"evidence={c.get('evidence_count', 0)} verify={'Y' if c.get('self_verify_script') else 'N'}")
        print(f"共 {len(cands)} 个候选；可登记须 status={APPROVED_STATUS} 且带 self_verify_script")
        return RC_OK

    if not args.slug and not args.pattern_id:
        print("[INPUT_BAD] 须给 --slug 或 --pattern-id（或 --list）")
        return RC_INPUT_BAD
    hits = [c for c in cands
            if (args.slug and c.get("skill_slug") == args.slug)
            or (args.pattern_id and c.get("source_pattern_id") == args.pattern_id)]
    if not hits:
        print("[INPUT_BAD] 候选真源里找不到该件（不猜、不新建）")
        return RC_INPUT_BAD
    if len(hits) > 1:
        print(f"[INPUT_BAD] 命中 {len(hits)} 个候选，须唯一")
        return RC_INPUT_BAD
    return register_one(hits[0], dry_run=args.dry_run, project=not args.no_project)


if __name__ == "__main__":
    sys.exit(main())