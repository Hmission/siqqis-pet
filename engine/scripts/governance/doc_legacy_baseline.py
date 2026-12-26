#!/usr/bin/env python3
"""doc_legacy_baseline.py — 文档存量债基线闸（W1.7 · 加框不改造既有审计器）。

口径（取 manju 11-23 落位存量裁定的机制，表内容按母仓 DOC_GOVERNANCE_SPEC 自定）：
  · **新件零容忍**：不在基线里的违规 → rc=1，必须当场归位。
  · **存量基线只报**：基线内的违规 → 如实列出但不阻断，分批归位。
  · **基线缺失即 INPUT_BAD**：rc=2，不兜底当「没有存量」报绿。
  · **先归位再建账**：--build-baseline 拒绝把未入库/新 staged 的文档写进基线，
    否则等于把本窗违规写进白名单凑绿。
  · **归位后须删行、禁加新件**：--prune 只删已消失的违规，绝不新增条目。

为什么不改 doc_naming_audit / doc_frontmatter_audit 本体：两件是既有报告面，
改它们的退出码会牵动未知调用方；本件包住它们取违规集，另立闸口（新增件最小）。

用法：
  python scripts/governance/doc_legacy_baseline.py --check
  python scripts/governance/doc_legacy_baseline.py --build-baseline   # 一次性建账
  python scripts/governance/doc_legacy_baseline.py --prune            # 归位后删行

退出码：0=无新件违规 / 1=有新件违规或建账被拒 / 2=INPUT_BAD（基线缺失或损坏）
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

for _s in (sys.stdout, sys.stderr):
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DOCS = ROOT / "docs"
BASELINE_PATH = ROOT / "config" / "doc_legacy_baseline.json"
INPUT_BAD = 2


def _rel(p: Path) -> str:
    try:
        return p.relative_to(DOCS).as_posix()
    except ValueError:
        return p.as_posix()


def collect_violations() -> set[str]:
    """稳定键集：`<源>|<docs 相对路径>|<问题类型>`。不含 detail（detail 会随文案漂）。"""
    keys: set[str] = set()

    from scripts.governance import doc_naming_audit as naming

    nv = naming.audit()
    for kind in ("naming", "chinese", "cjk"):
        for rel in nv.get(kind) or []:
            keys.add(f"naming|{str(rel).replace(os.sep, '/')}|{kind}")

    from scripts.governance import doc_frontmatter_audit as fm

    for dirpath, dirnames, filenames in os.walk(DOCS):
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        for f in filenames:
            if not f.endswith(".md"):
                continue
            fp = Path(dirpath) / f
            for issue in fm.audit_file(fp) or []:
                keys.add(f"frontmatter|{_rel(fp)}|{issue.get('issue', 'unknown')}")
    return keys


def new_doc_files() -> set[str]:
    """未入库 + 新 staged 的文档（这些不得进基线：先归位再建账）。"""
    out: set[str] = set()
    for args in (
        ["git", "ls-files", "--others", "--exclude-standard", "docs/"],
        ["git", "diff", "--cached", "--name-only", "--diff-filter=A", "docs/"],
    ):
        try:
            r = subprocess.run(args, cwd=str(ROOT), capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=60)
        except (OSError, subprocess.SubprocessError):
            continue
        for line in (r.stdout or "").splitlines():
            line = line.strip()
            if line.endswith(".md"):
                out.add(line)
    return out


def load_baseline() -> tuple[set[str], str]:
    try:
        raw = BASELINE_PATH.read_text(encoding="utf-8")
    except OSError:
        return set(), f"基线不存在: {BASELINE_PATH}（先跑 --build-baseline 建账；缺失不得当无存量报绿）"
    try:
        data = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        return set(), f"基线解析失败: {type(e).__name__}"
    entries = data.get("entries")
    if not isinstance(entries, list):
        return set(), "基线缺 entries[] → 形状不对，拒用"
    return {str(x) for x in entries}, ""


def _atomic_write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        bak = path.with_suffix(path.suffix + ".bak")
        bak.write_bytes(path.read_bytes())
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp_baseline")
    os.close(fd)
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2, sort_keys=True)
        fh.write("\n")
    os.replace(tmp, path)


def cmd_check() -> int:
    baseline, err = load_baseline()
    if err:
        print(f"[INPUT_BAD] {err}")
        return INPUT_BAD
    current = collect_violations()
    new = sorted(current - baseline)
    resolved = sorted(baseline - current)
    print(f"[check] 存量基线 {len(baseline)} 条｜当前违规 {len(current)} 条")
    print(f"[check] 新件违规 {len(new)} 条（零容忍）｜已归位待删行 {len(resolved)} 条")
    for k in new[:40]:
        print(f"  [NEW] {k}")
    if len(new) > 40:
        print(f"  ... 共 {len(new)} 条新件违规")
    for k in resolved[:20]:
        print(f"  [RESOLVED] {k} → 跑 --prune 删行")
    if new:
        print("[check] 结果: 新件违规须当场归位（不得加进基线凑绿）")
        return 1
    print("[check] 结果: 无新件违规（存量只报，不阻断）")
    return 0


def cmd_build() -> int:
    if BASELINE_PATH.exists():
        print(f"[INPUT_BAD] 基线已存在: {BASELINE_PATH} → 一次性建账不得重跑覆盖（用 --prune 收敛）")
        return INPUT_BAD
    current = collect_violations()
    fresh = new_doc_files()
    offenders = sorted(k for k in current if k.split("|")[1] in {f[len("docs/"):] for f in fresh})
    if offenders:
        print(f"[build] 拒绝建账：{len(offenders)} 条违规属未入库/新 staged 文档 → 先归位再建账")
        for k in offenders[:20]:
            print(f"  [MUST-FIX-FIRST] {k}")
        return 1
    _atomic_write(BASELINE_PATH, {
        "_type": "doc_legacy_baseline",
        "_note": "存量债基线：只减不增。新件违规零容忍；归位后跑 --prune 删行。禁把新件加进来凑绿。",
        "entries": sorted(current),
    })
    print(f"[build] 已建账 {len(current)} 条存量违规 → {BASELINE_PATH}")
    return 0


def cmd_prune() -> int:
    baseline, err = load_baseline()
    if err:
        print(f"[INPUT_BAD] {err}")
        return INPUT_BAD
    current = collect_violations()
    kept = sorted(baseline & current)
    removed = sorted(baseline - current)
    added = sorted(current - baseline)
    if added:
        print(f"[prune] 注意：另有 {len(added)} 条新件违规，**不会**被写进基线（禁加新件凑绿）")
    _atomic_write(BASELINE_PATH, {
        "_type": "doc_legacy_baseline",
        "_note": "存量债基线：只减不增。新件违规零容忍；归位后跑 --prune 删行。禁把新件加进来凑绿。",
        "entries": kept,
    })
    print(f"[prune] 删行 {len(removed)} 条｜保留 {len(kept)} 条｜基线只减不增")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="文档存量债基线闸（新件零容忍 / 存量只报 / 基线缺失 INPUT_BAD）")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--check", action="store_true")
    g.add_argument("--build-baseline", action="store_true")
    g.add_argument("--prune", action="store_true")
    args = ap.parse_args(argv)
    if args.build_baseline:
        return cmd_build()
    if args.prune:
        return cmd_prune()
    return cmd_check()


if __name__ == "__main__":
    sys.exit(main())