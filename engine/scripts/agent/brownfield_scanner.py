#!/usr/bin/env python3
"""SIQQIS_CORE 棕地扫描器 v0.1 · 开工前自动检测既有代码库结构

SSOT: .cursor/rules/shift-opening.mdc §第一眼半
缺05 对标: Ouroboros Brownfield Explorer + capacity_manifest 双向对齐

功能：
  · 自动检测项目类型（Python 包 / TS 包 / Monorepo / 混合）
  · 列出关键配置文件的发现/缺失
  · 对照 capability_manifest.json 找出未登记的能力孤岛
  · 输出 data/temp/brownfield_scan_<session>.json

用法：
  python scripts/agent/brownfield_scanner.py --auto-detect
  python scripts/agent/brownfield_scanner.py --auto-detect --json

幂等：同目录多次扫描输出一致（不产生副作用）
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List


def _utc_now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _session_id() -> str:
    return os.environ.get("DWS_SESSION", "unknown")


def detect_project_type(root: Path) -> str:
    """检测项目类型"""
    has_pyproject = (root / "pyproject.toml").exists()
    has_setup = (root / "setup.py").exists() or (root / "setup.cfg").exists()
    has_requirements = (root / "requirements.txt").exists()
    has_package_json = (root / "package.json").exists()
    has_tsconfig = (root / "tsconfig.json").exists()
    has_workspace = (root / "pnpm-workspace.yaml").exists() or (root / "lerna.json").exists()

    types: List[str] = []
    if has_pyproject or has_setup or has_requirements:
        types.append("python")
    if has_package_json or has_tsconfig:
        types.append("typescript")
    if has_workspace:
        types.append("monorepo")

    if not types:
        return "unknown"
    if len(types) >= 2:
        return "hybrid:" + "+".join(types)
    return types[0]


def find_config_files(root: Path) -> Dict[str, bool]:
    """扫描关键配置文件是否存在"""
    targets = [
        "pyproject.toml",
        "package.json",
        "tsconfig.json",
        ".env",
        ".env.example",
        ".gitignore",
        ".cursor/rules",
        ".cursor/skills",
        "Dockerfile",
        "docker-compose.yml",
        "Makefile",
        "config/capability_manifest.json",
        "AGENTS.md",
        "CONTEXT.md",
    ]
    result: Dict[str, bool] = {}
    for t in targets:
        result[t] = (root / t).exists()
    return result


def find_capability_gaps(root: Path) -> List[Dict[str, Any]]:
    """对比 capability_manifest.json，找未登记的代码模块"""
    manifest_path = root / "config" / "capability_manifest.json"
    if not manifest_path.exists():
        return []

    # 读 manifest 已登记 capabilities
    registered: set[str] = set()
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        for cap in manifest.get("capabilities", []):
            cid = cap.get("id", "")
            if cid:
                registered.add(cid)
    except Exception:
        return []

    gaps: List[Dict[str, Any]] = []

    # 扫描 services/ 下 .py 文件
    services_dir = root / "services"
    if services_dir.exists():
        for f in sorted(services_dir.glob("*.py")):
            name = f.stem
            if name.startswith("_") or name in registered:
                continue
            # 检查是否包含 __siqqis_core_manifest__
            try:
                content = f.read_text(encoding="utf-8", errors="replace")
                if "__siqqis_core_manifest__" not in content:
                    gaps.append({
                        "path": str(f.relative_to(root)),
                        "type": "service_no_manifest",
                        "suggested_cap_id": name.replace("_", "-"),
                    })
                else:
                    # 有 manifest 但未登记到 manifest.json，由其他工具补
                    pass
            except Exception:
                pass

    # 扫描 api/ 下 .py 文件（排除 __init__）
    api_dir = root / "api"
    if api_dir.exists():
        for f in sorted(api_dir.glob("*.py")):
            name = f.stem
            if name.startswith("_") or name in registered:
                continue
            try:
                content = f.read_text(encoding="utf-8", errors="replace")
                if "__siqqis_core_manifest__" not in content:
                    gaps.append({
                        "path": str(f.relative_to(root)),
                        "type": "api_no_manifest",
                        "suggested_cap_id": name.replace("_", "-"),
                    })
            except Exception:
                pass

    return gaps


def find_unknown_patterns(root: Path) -> List[str]:
    """检测文件名 / import 路径显示为独立模块但无 __siqqis_core_manifest__ 声明的文件"""
    unknown: List[str] = []
    for d in ["services", "api", "scripts"]:
        dir_path = root / d
        if not dir_path.exists():
            continue
        for f in sorted(dir_path.glob("*.py")):
            if f.stem.startswith("_"):
                continue
            try:
                content = f.read_text(encoding="utf-8", errors="replace")
                if "__siqqis_core_manifest__" not in content and ("def " in content or "class " in content):
                    unknown.append(str(f.relative_to(root)))
            except Exception:
                pass
    return unknown


def scan(root: Path) -> Dict[str, Any]:
    project_type = detect_project_type(root)
    config_files = find_config_files(root)
    capability_gaps = find_capability_gaps(root)
    unknown_patterns = find_unknown_patterns(root)

    return {
        "scan_ts": _utc_now(),
        "session_id": _session_id(),
        "root": str(root),
        "project_type": project_type,
        "config_files": config_files,
        "config_present_count": sum(1 for v in config_files.values() if v),
        "config_missing_count": sum(1 for v in config_files.values() if not v),
        "capability_gaps": capability_gaps,
        "capability_gap_count": len(capability_gaps),
        "unknown_patterns": unknown_patterns,
        "unknown_pattern_count": len(unknown_patterns),
    }


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="SIQQIS_CORE 棕地扫描器 v0.1")
    ap.add_argument("--auto-detect", action="store_true", help="基于当前工作目录自动检测")
    ap.add_argument("--json", action="store_true", help="输出 JSON 而非人读格式")
    args = ap.parse_args(argv)

    if not args.auto_detect:
        print("ERROR: 需要 --auto-detect 标志")
        return 1

    root = Path.cwd()
    result = scan(root)

    # 写入 temp
    temp_dir = root / "data" / "temp"
    temp_dir.mkdir(parents=True, exist_ok=True)
    out_path = temp_dir / f"brownfield_scan_{_session_id()}.json"
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"棕地扫描 · {result['scan_ts']}")
        print(f"    项目类型: {result['project_type']}")
        print(f"    配置发现: {result['config_present_count']} / 缺失: {result['config_missing_count']}")
        print(f"    能力缺口: {result['capability_gap_count']}")
        for g in result["capability_gaps"][:5]:
            print(f"      - {g['path']} ({g['type']})")
        if result["capability_gap_count"] > 5:
            print(f"      ... 以及其余 {result['capability_gap_count'] - 5} 个")
        print(f"    未登记模块: {result['unknown_pattern_count']}")
        for p in result["unknown_patterns"][:5]:
            print(f"      - {p}")
        print(f"    报告 → {out_path.relative_to(root)}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
