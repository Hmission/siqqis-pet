#!/usr/bin/env python3
"""
export_release_sbom.py — 导出最小第三方依赖 SBOM

基于当前 Python 环境的 installed distributions 生成 JSON/Markdown，
为 Enterprise Beta 发行包提供 NOTICE/SBOM 基线材料。

修改前置条件:
- 已确认当前环境是本仓发行所使用的 Python 环境

修改约束:
- 这里只导出 Python 发行包层 SBOM，不伪装成系统级全量物料清单
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from importlib import metadata
from pathlib import Path
from typing import Any, Dict, List


def build_sbom() -> Dict[str, Any]:
    packages: List[Dict[str, Any]] = []
    for dist in sorted(metadata.distributions(), key=lambda d: (d.metadata.get("Name") or "").lower()):
        name = dist.metadata.get("Name") or dist.metadata.get("Summary") or "unknown"
        packages.append(
            {
                "name": name,
                "version": dist.version,
                "license": dist.metadata.get("License", ""),
                "summary": dist.metadata.get("Summary", ""),
                "home_page": dist.metadata.get("Home-page", ""),
            }
        )
    return {
        "generated_at": datetime.now().isoformat(),
        "generator": "scripts/governance/export_release_sbom.py",
        "package_count": len(packages),
        "packages": packages,
    }


def render_markdown(sbom: Dict[str, Any]) -> str:
    lines = [
        "# SIQQIS_CORE Release SBOM",
        "",
        f"- generated_at: `{sbom['generated_at']}`",
        f"- package_count: `{sbom['package_count']}`",
        "",
        "| Package | Version | License | Home |",
        "|---------|---------|---------|------|",
    ]
    for pkg in sbom["packages"]:
        lines.append(f"| {pkg['name']} | {pkg['version']} | {pkg['license'] or '-'} | {pkg['home_page'] or '-'} |")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Export Python-package SBOM for release bundle.")
    parser.add_argument("--json-out", type=Path, default=Path("output/release_sbom.json"))
    parser.add_argument("--md-out", type=Path, default=Path("output/release_sbom.md"))
    args = parser.parse_args()

    sbom = build_sbom()
    for out, content in (
        (args.json_out, json.dumps(sbom, ensure_ascii=False, indent=2)),
        (args.md_out, render_markdown(sbom)),
    ):
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(content, encoding="utf-8")

    print(json.dumps({"json_out": str(args.json_out), "md_out": str(args.md_out)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
