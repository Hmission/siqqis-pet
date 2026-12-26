#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
集群引脚 YAML 合同校验（波次 A · N1 收尾）。

校验 config/clusters/*.yaml 中 input_ports / output_ports：
- type ∈ {execution, data}
- type=data 时必须带 data_type，且取值在前端 getDataPinTypeClass 可映射集合内（与 pinHelpers 对齐）

用法：
    python scripts/governance/cluster_pin_yaml_contract.py
    python scripts/governance/cluster_pin_yaml_contract.py --json   # 打印摘要 JSON

修改约束: 仅扩展 ALLOWED_DATA_TYPES 时同步 human_review/web_ui/src/core/utils/pinHelpers.ts
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

try:
    import yaml
except ImportError:
    yaml = None  # type: ignore[assignment]

# 与 pinHelpers.ts TYPE_MAP 键一致；集群 YAML 中出现的 data_type 须落在此集合
ALLOWED_DATA_TYPES = frozenset(
    {
        "data",
        "text",
        "json",
        "image",
        "video",
        "audio",
        "audio_voiceover",
        "audio_bgm",
        "audio_sfx",
        "task_batch",
        "any",
        "object",
        "array",
        "storyboard",
        "character",
        "qc_result",
        "number",
        "boolean",
    }
)
ALLOWED_PORT_TYPES = frozenset({"execution", "data"})


def _check_ports(cluster_id: str, ports: object, direction: str) -> list[str]:
    errs: list[str] = []
    if not isinstance(ports, list):
        return [f"{cluster_id}: missing or invalid {direction}_ports"]
    for i, p in enumerate(ports):
        if not isinstance(p, dict):
            errs.append(f"{cluster_id}: {direction}_ports[{i}] not object")
            continue
        name = p.get("name", f"#{i}")
        ptype = p.get("type")
        if ptype not in ALLOWED_PORT_TYPES:
            errs.append(f"{cluster_id}: {direction} {name} invalid type={ptype!r}")
            continue
        if ptype == "data":
            dt = p.get("data_type")
            if not dt or not isinstance(dt, str):
                errs.append(f"{cluster_id}: {direction} {name} data port missing data_type")
                continue
            key = dt.strip().lower()
            if key not in ALLOWED_DATA_TYPES:
                errs.append(f"{cluster_id}: {direction} {name} unknown data_type={dt!r}")
    return errs


def validate_cluster_dir(clusters_dir: Path) -> tuple[list[str], dict]:
    """返回 (errors, summary)。"""
    errors: list[str] = []
    summary: dict = {"files": [], "clusters": []}
    if yaml is None:
        return (["PyYAML 未安装，无法校验集群 YAML"], summary)

    for path in sorted(clusters_dir.glob("*.yaml")):
        summary["files"].append(path.name)
        try:
            raw = path.read_text(encoding="utf-8")
            data = yaml.safe_load(raw)
        except Exception as e:  # noqa: BLE001
            errors.append(f"{path.name}: parse error {e}")
            continue
        if not isinstance(data, dict):
            errors.append(f"{path.name}: root not mapping")
            continue
        cid = str(data.get("cluster_id") or path.stem)
        summary["clusters"].append(cid)
        errors.extend(_check_ports(cid, data.get("input_ports"), "input"))
        errors.extend(_check_ports(cid, data.get("output_ports"), "output"))
    return errors, summary


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--json", action="store_true", help="打印摘要 JSON")
    p.add_argument(
        "--dir",
        default=str(ROOT / "config" / "clusters"),
        help="集群 YAML 目录",
    )
    args = p.parse_args()
    d = Path(args.dir)
    if not d.is_dir():
        print(f"[cluster_pin_yaml] FAIL dir not found: {d}", file=sys.stderr)
        return 2

    errors, summary = validate_cluster_dir(d)
    if args.json:
        print(json.dumps({"ok": not errors, "errors": errors, "summary": summary}, ensure_ascii=False, indent=2))
    else:
        print(f"[cluster_pin_yaml] files={len(summary['files'])} clusters={len(summary['clusters'])}")
        for e in errors:
            print(f"[cluster_pin_yaml] ERROR {e}", file=sys.stderr)

    if errors:
        return 1
    print("[cluster_pin_yaml] OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
