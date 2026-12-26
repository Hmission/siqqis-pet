#!/usr/bin/env python3
"""sync_from_bundle.py — 发行仓 → 母仓 反向文档同步（2026-08-18 · ADR-0365）

背景：siqqisSIQQIS_CORE 是"发行包仓"（release-bundle）。其**根级自有文档**
（ATLAS/README/LINEAGE/UPGRADE_MANIFEST）的 SSOT 在发行仓侧（母仓 ADR-0365 §1.1），
本工具将其反向同步到母仓 `docs/siqqis_core_release/` 对齐镜像区，保持两仓发行态口径一致。

与正向机制的分工：
  - 正向（refresh-bundle + check_bundle_drift）：母仓 SIQQIS_CORE 能力文件 → bundle
  - 反向（本工具）：发行仓自有发行态文档 → 母仓 docs/siqqis_core_release/

用法:
  python scripts/governance/sync_from_bundle.py --release-repo <外部仓> [--apply]
  默认 dry-run（只报告差异）；--apply 实际复制。

退出码：0 无差异或 apply 成功 / 1 有差异(dry-run) / 2 参数错误
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parent.parent.parent
MIRROR_DIR = ROOT / "docs" / "siqqis_core_release"

# 发行仓根级自有文档（SSOT 在发行仓 · ADR-0365 §1.1）
# 目标名加 RELEASE_ 前缀避免与母仓根级文档混淆（README 除外，镜像区独立目录）
RELEASE_REPO_DOCS = {
    "SIQQIS_SIQQIS_ATLAS.md": "SIQQIS_SIQQIS_ATLAS.md",
    "SIQQIS_LINEAGE.md": "SIQQIS_LINEAGE.md",
    "UPGRADE_V1_ABILITY_MANIFEST.md": "UPGRADE_V1_ABILITY_MANIFEST.md",
    "README.md": "RELEASE_README.md",
}


def _md5(path: Path) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser(description="发行仓 → 母仓 反向文档同步（ADR-0365）")
    ap.add_argument("--release-repo", type=Path, default=Path("<外部仓>"),
                    help="发行仓根目录")
    ap.add_argument("--apply", action="store_true", help="实际复制（默认 dry-run）")
    args = ap.parse_args()

    if not (args.release_repo / "bundle_manifest.json").is_file():
        print(f"[sync_from_bundle] FATAL · 不是发行仓根: {args.release_repo}", file=sys.stderr)
        return 2

    diffs, missing, synced = [], [], []
    for src_name, dst_name in RELEASE_REPO_DOCS.items():
        src = args.release_repo / src_name
        dst = MIRROR_DIR / dst_name
        if not src.is_file():
            missing.append(src_name)
            continue
        if dst.is_file() and _md5(src) == _md5(dst):
            synced.append(dst_name)
            continue
        diffs.append((src, dst, dst_name))

    print(f"# reverse sync report · mirror={MIRROR_DIR.relative_to(ROOT)}")
    print(f"  same={len(synced)}  diff={len(diffs)}  source_missing={len(missing)}")
    for m in missing:
        print(f"  SRC-MISSING {m}")

    if not diffs:
        print("\n✅ 镜像区与发行仓一致")
        return 0

    for src, dst, dst_name in diffs:
        tag = "UPDATE" if dst.is_file() else "NEW   "
        print(f"  {tag} {dst_name}  ({src.stat().st_size} B)")
        if args.apply:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)

    if args.apply:
        print(f"\n✅ 已同步 {len(diffs)} 个文件到 {MIRROR_DIR.relative_to(ROOT)}")
        return 0
    print("\n⚠️ 有差异（dry-run）· 加 --apply 实际同步")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
