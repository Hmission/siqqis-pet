# -*- coding: utf-8 -*-
"""
静态扫描：哪些代码路径读取 payload/reference_image_groups，并汇总视频执行链事实。

输出 data/governance/reference_image_groups_adapter_matrix.json

用法:
  python scripts/governance/build_reference_image_groups_matrix.py
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List

_REPO_ROOT = Path(__file__).resolve().parents[2]


def _scan_files(paths: List[Path], needle: str) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for p in paths:
        if not p.is_file():
            continue
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        hits = len(re.findall(re.escape(needle), text))
        rows.append(
            {
                "path": str(p.relative_to(_REPO_ROOT)).replace("\\", "/"),
                "reference_image_groups_occurrences": hits,
                "consumes_semantic_groups": hits > 0,
            }
        )
    return rows


def main() -> int:
    image_adapters = sorted((_REPO_ROOT / "api_gateway" / "adapters" / "image").glob("*.py"))
    vdir = _REPO_ROOT / "api_gateway" / "adapters" / "video"
    video_adapters = sorted(vdir.glob("*.py")) if vdir.is_dir() else []
    # 去重（跳过 __init__）
    seen = set()
    vpaths: List[Path] = []
    for p in video_adapters:
        if p.name == "__init__.py":
            continue
        rp = p.resolve()
        if rp in seen:
            continue
        seen.add(rp)
        vpaths.append(p)

    needle = "reference_image_groups"
    image_rows = _scan_files(image_adapters, needle)
    video_adapter_rows = _scan_files(vpaths, needle)

    execution_notes = {
        "dispatcher_build_gateway_payload": {
            "image_includes_reference_image_groups": True,
            "video_includes_reference_image_groups": False,
            "source_file": "api_gateway/dispatcher.py",
            "notes": "build_gateway_payload：image 分支拷贝 reference_image_groups；video 分支未映射 reference_images/reference_image_groups。",
        },
        "api_node_executor": {
            "execute_image_node_passes_groups_to_payload": True,
            "execute_video_node_signature_includes_groups": False,
            "source_files": [
                "services/api_node_executor_core.py",
                "services/api_node_executor_parts/media_executor.py",
            ],
            "notes": "execute_video_node 未将 reference_image_groups 写入 VideoTask.request_params；kwargs 落入 extra_params。",
        },
        "video_task_model": {
            "video_task_has_reference_image_groups_field": False,
            "source_file": "services/video_task_models.py",
        },
    }

    payload: Dict[str, Any] = {
        "schema_version": 1,
        "needle": needle,
        "image_adapters_py": image_rows,
        "video_adapter_files_scanned": video_adapter_rows,
        "summary": {
            "image_adapters_consuming_groups": [r["path"] for r in image_rows if r.get("consumes_semantic_groups")],
            "assertion": "仅当适配器源码出现 reference_image_groups 字符串时标为 consumes_semantic_groups；"
            "当前仅 gemini_image 实现分组多模态 parts。",
        },
        "execution_chain": execution_notes,
    }

    # data/governance 可能被 .gitignore；默认写入 docs/platform 供仓库内审阅
    out = _REPO_ROOT / "docs" / "platform" / "reference_image_groups_adapter_matrix.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    print(f"\n# Wrote {out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
