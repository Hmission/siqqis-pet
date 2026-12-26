#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""具身自感扫描器 self_sense_scan（2026-09-28 立 · 大王令"增强自我感知"）。

背景：OTMV（<业务仓>）为 SIQQIS_CORE 的生长前身，历次迁移靠偶然发现。
本器把"自感"机制化，双模式：

  --parity  OTMV vs SIQQIS_CORE 机制域资产对账：找"OTMV 有而 SIQQIS_CORE 无"的机制候选
            （内核域优先；业务域过滤）→ data/governance/self_sense_parity_<date>.json
  --ide     SIQQIS_CORE 对宿主目录（.cursor/.qoder/...）依赖审计：可运行依赖 vs 配置 vs 文档
            → 回答"拔掉某 IDE 后 SIQQIS_CORE 还转不转" → data/governance/self_sense_ide_<date>.json

用法：
  python scripts/governance/self_sense_scan.py --parity
  python scripts/governance/self_sense_scan.py --ide
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BASE_DIR))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # noqa: BLE001
    pass

SIQQIS_CORE = BASE_DIR
OTMV = Path(r"<业务仓>")
OUT_DIR = SIQQIS_CORE / "data" / "governance"

MECH_DOMAINS = [
    ".cursor/rules", ".cursor/skills", ".cursor/hooks", ".cursor/commands",
    ".qoder/hooks", ".qoder/skills", ".qoder/agents",
    "scripts/agent", "scripts/guardian", "scripts/research", "scripts/survival",
    "scripts/governance", "config",
]

BUSINESS_HINTS = ("business", "canvas", "course", "video", "site", "meiyu",
                  "dispatch", "editing", "cover", "drama", "short")

HOST_DIRS = [".cursor", ".qoder", ".codex", ".opencode", ".reasonix", ".workbuddy"]

SKIP_DIRS = {".git", "data", "tmp", "node_modules", ".venv", "__pycache__", "backups",
             "logs", ".pytest_cache", "output", "artifacts", "dist", "build", "site",
             ".tmp_cu", "temp", "temp_backup", ".cache"}

SCAN_EXTS = {".py", ".ps1", ".bat", ".sh", ".json", ".toml", ".yml", ".yaml",
             ".md", ".mdc", ".txt", ".cfg", ".ini"}

RUN_EXTS = {".py", ".ps1", ".bat", ".sh"}
CFG_EXTS = {".json", ".toml", ".yml", ".yaml", ".cfg", ".ini"}


def _collect(root: Path, rel: str) -> dict[str, int]:
    """收集某域下全部文件（相对路径->size）。"""
    base = root / rel
    out: dict[str, int] = {}
    if not base.exists():
        return out
    for p in base.rglob("*"):
        if p.is_file():
            if "__pycache__" in p.parts or p.suffix == ".pyc":
                continue
            try:
                out[str(p.relative_to(base))] = p.stat().st_size
            except OSError:
                continue
    return out


def _is_business(name: str) -> bool:
    low = name.lower()
    return any(h in low for h in BUSINESS_HINTS)


def cmd_parity() -> int:
    if not OTMV.exists():
        print(f"[parity] FAIL: {OTMV} 不存在")
        return 1
    report: dict = {"generated_at": datetime.now().isoformat(), "domains": {}, "kernel_candidates": []}
    for rel in MECH_DOMAINS:
        a = _collect(SIQQIS_CORE, rel)
        b = _collect(OTMV, rel)
        otmv_only = sorted(set(b) - set(a))
        siqqis_core_only = sorted(set(a) - set(b))
        kernel = [f for f in otmv_only if not _is_business(f)]
        report["domains"][rel] = {
            "siqqis_core_files": len(a), "otmv_files": len(b),
            "otmv_only": len(otmv_only), "siqqis_core_only": len(siqqis_core_only),
            "otmv_only_kernel": kernel[:80],
        }
        for f in kernel:
            report["kernel_candidates"].append(f"{rel}/{f}")
        print(f"[parity] {rel}: siqqis_core={len(a)} otmv={len(b)} otmv_only={len(otmv_only)} (kernel={len(kernel)})")
    report["kernel_candidates"] = report["kernel_candidates"][:300]
    print(f"\n[parity] kernel candidates total: {len(report['kernel_candidates'])}")
    for c in report["kernel_candidates"][:40]:
        print(f"  - {c}")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    dest = OUT_DIR / f"self_sense_parity_{datetime.now().strftime('%Y%m%d')}.json"
    dest.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[parity] report -> {dest}")
    return 0


def cmd_ide() -> int:
    report: dict = {"generated_at": datetime.now().isoformat(), "hosts": {}}
    stats = {h: {"runnable": {}, "config": {}, "doc": {}} for h in HOST_DIRS}
    import os as _os

    for dirpath, dirnames, filenames in _os.walk(SIQQIS_CORE):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for fn in filenames:
            p = Path(dirpath) / fn
            if p.suffix.lower() not in SCAN_EXTS:
                continue
            try:
                if p.stat().st_size > 2 * 1024 * 1024:
                    continue
                text = p.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            rel = str(p.relative_to(SIQQIS_CORE))
            for host in HOST_DIRS:
                n = text.count(host)
                if n <= 0:
                    continue
                bucket = "runnable" if p.suffix.lower() in RUN_EXTS else (
                    "config" if p.suffix.lower() in CFG_EXTS else "doc")
                stats[host][bucket][rel] = n
    for host in HOST_DIRS:
        hits = stats[host]
        total_files = sum(len(v) for v in hits.values())
        report["hosts"][host] = {
            "files": total_files,
            "by_role": {k: len(v) for k, v in hits.items()},
            "runnable_top": sorted(hits["runnable"].items(), key=lambda kv: -kv[1])[:15],
        }
        print(f"[ide] {host}: files={total_files} runnable={len(hits['runnable'])} config={len(hits['config'])} doc={len(hits['doc'])}")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    dest = OUT_DIR / f"self_sense_ide_{datetime.now().strftime('%Y%m%d')}.json"
    dest.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[ide] report -> {dest}")
    return 0


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--parity", action="store_true")
    ap.add_argument("--ide", action="store_true")
    args = ap.parse_args(argv)
    if args.parity:
        return cmd_parity()
    if args.ide:
        return cmd_ide()
    print(__doc__)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))