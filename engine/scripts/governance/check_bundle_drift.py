#!/usr/bin/env python3
"""check_bundle_drift.py — 母仓 ↔ 发行包 bundle 漂移检测（2026-08-17 · ADR 收束纪律）

背景：siqqisSIQQIS_CORE 是"发行包仓"（release-bundle），通过
`refresh-bundle --source 母仓` 从 siqqis_core_manifest/（SSOT）逐文件重建 bundle。
母仓 SIQQIS_CORE 能力演进后若未收束，bundle 与母仓漂移 → 发行包带旧能力出厂。

本工具对比"应进 bundle 的文件集"（core/shared 命中）的母仓内容与
bundle 实际内容（MD5），漂移即告警。用途：
  1. 手动巡检：python scripts/governance/check_bundle_drift.py --bundle-root F:/siqqisSIQQIS_CORE/bundle
  2. 收束纪律：母仓 hook/路由/专工变更后跑一次，漂移 → 提示 refresh-bundle
  3. CI/PostToolUse 钩子接入

判定：
  - core/shared 命中且母仓与 bundle 均存在 → hash 不一致 = 漂移（DIFF）
  - core/shared 命中但 bundle 缺失 = 漂移（MISSING）
  - core/shared 命中且列入 bundle/.sanitize_manifest.json（发行态脱敏投影声明）→ 只验存在性
    （机器路径脱敏由 installer 确定性生成，每次 refresh 重建；2026-09-20 纯净度治理）
  - bundle 多出但母仓无 = 非漂移（bundle 允许运行时生成物，交由 siqqis_core_release_gate redline 把关）

退出码：0 无漂移 / 1 有漂移 / 2 参数错误
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Tuple

# Windows 控制台默认 GBK 代码页无法输出 ✅/❌ 等非 ASCII 字符（UnicodeEncodeError 崩溃），
# 统一 UTF-8 输出 + errors=replace（先例: scripts/hooks/hook_health.py）
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parent.parent.parent
MANIFEST_DIR = ROOT / "siqqis_core_manifest"

# 复用 validator 的 glob→regex 编译匹配（lru_cache · 根锚定 · 14928×500 匹配秒级完成），
# 避免自写 Path.match 的 750 万次逐次编译开销（曾导致 180s 超时）
sys.path.insert(0, str(Path(__file__).resolve().parent))
import siqqis_core_manifest_validator as _V  # noqa: E402


def _git_tracked_files(repo: Path) -> List[str]:
    out = subprocess.run(
        ["git", "ls-files"], capture_output=True, text=True, encoding="utf-8", cwd=str(repo), timeout=60
    )
    return [f for f in out.stdout.splitlines() if f]


def _md5(path: Path) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _head_blob_sha_index() -> Dict[str, str]:
    """v0.9.11：母仓 HEAD rel→blobsha 索引（与 installer HEAD 纯净口径同源）。"""
    out = subprocess.run(
        ["git", "ls-tree", "-r", "HEAD", "--format=%(objectname) %(path)"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        cwd=str(ROOT), timeout=120,
    )
    idx: Dict[str, str] = {}
    for ln in out.stdout.splitlines():
        if not ln.strip():
            continue
        sha, _, path = ln.partition(" ")
        idx[path.replace("\\", "/")] = sha
    return idx


def _bundle_expected_files() -> List[str]:
    """按 siqqis_core_manifest 优先级（denylist > historical > business > core > shared）算应进 bundle 的文件集。"""
    manifests = _V._load_manifests()
    files = _git_tracked_files(ROOT)
    return [f for f in files if _V.classify_for_bundle(f, manifests)[0] in ("core", "shared")]


def _load_sanitize_manifest(bundle_root: Path) -> set:
    """读 bundle/.sanitize_manifest.json（installer 生成）→ 脱敏投影文件集。

    该清单声明"经发行态脱敏变换"的文件（机器路径/用户名等），其 hash 必然
    与母仓 blob 不同；此处只验存在性，不入 DIFF。文件缺失或损坏 → 空集（回退严格口径）。
    """
    p = bundle_root / ".sanitize_manifest.json"
    if not p.is_file():
        return set()
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return {str(it.get("rel", "")) for it in (data.get("files") or []) if it.get("rel")}
    except Exception:
        return set()


def check_drift(bundle_root: Path) -> Tuple[bool, Dict[str, List[dict]]]:
    expected = _bundle_expected_files()
    head_shas = _head_blob_sha_index()  # v0.9.11：比对口径 = 母仓 HEAD 对象 vs bundle 落盘
    sanitized = _load_sanitize_manifest(bundle_root)  # 2026-09-20：脱敏投影豁免集
    diffs: List[dict] = []
    missing: List[dict] = []
    for rel in expected:
        dst = bundle_root / rel
        if not dst.is_file():
            missing.append({"rel": rel})
            continue
        if rel in sanitized:
            continue  # 脱敏投影文件：只验存在性（内容由 installer sanitize 确定性生成）
        sha = head_shas.get(rel)
        if sha is None:
            continue  # tracked 但未提交进 HEAD：installer 亦不收，不算漂移
        r = subprocess.run(
            ["git", "hash-object", str(dst)],
            capture_output=True, text=True, timeout=60, cwd=str(ROOT), encoding="utf-8", errors="replace",
        )
        if r.returncode != 0 or r.stdout.strip() != sha:
            diffs.append({"rel": rel})

    return (not diffs and not missing), {
        "diffs": diffs,
        "missing": missing,
        "expected_total": len(expected),
        "sanitized_total": len(sanitized),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="母仓 ↔ bundle 漂移检测")
    ap.add_argument("--bundle-root", type=Path, required=True, help="发行包 bundle 目录（如 F:/siqqisSIQQIS_CORE/bundle）")
    ap.add_argument("--limit", type=int, default=30, help="输出样本上限")
    args = ap.parse_args()

    if not (args.bundle_root / ".cursorignore").exists() and not (args.bundle_root / "siqqis_core").exists():
        print(f"[check_bundle_drift] FATAL · 不是合法 bundle 根: {args.bundle_root}", file=sys.stderr)
        return 2

    ok, det = check_drift(args.bundle_root)
    print(
        f"# bundle drift report · expected={det['expected_total']} diff={len(det['diffs'])} "
        f"missing={len(det['missing'])} sanitized_skip={det.get('sanitized_total', 0)}"
    )
    for item in det["diffs"][: args.limit]:
        print(f"  DIFF    {item['rel']}")
    for item in det["missing"][: args.limit]:
        print(f"  MISSING {item['rel']}")
    if len(det["diffs"]) > args.limit:
        print(f"  ... and {len(det['diffs']) - args.limit} more diffs")

    if not ok:
        print("\n❌ 漂移：母仓 SIQQIS_CORE 能力未收束到发行包")
        print("   → 运行: 在发行包仓 cd <siqqisSIQQIS_CORE> 后执行 python -m siqqissiqqis_core refresh-bundle --source <母仓路径>")
        return 1
    print("\n✅ 无漂移：bundle 与母仓对齐")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
