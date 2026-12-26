#!/usr/bin/env python3
"""
夜间治理 backlog 解析与「建议轮次 / 每轮 DoD 草稿」（只读，不改仓库）。

前置: 仓库根目录执行；依赖 PyYAML（requirements.txt 已列）。

用法:
  python scripts/governance/night_governance_prepare.py --file docs/platform/night_backlog/TEMPLATE.md
  python scripts/governance/night_governance_prepare.py --file docs/platform/night_backlog/examples/2026-04-01-governance.example.md
  python scripts/governance/night_governance_prepare.py --file path/to/backlog.json --json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

BASE = Path(__file__).resolve().parent.parent.parent
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))

import yaml  # PyYAML in requirements.txt

FRONT_MATTER = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.DOTALL | re.MULTILINE)

REQUIRED_MD = frozenset(
    {
        "night_backlog_version",
        "session_label",
        "stop_on_first_fail",
        "scope_allow_globs",
        "scope_deny_globs",
        "verify_commands",
        "items",
    }
)
REQUIRED_ITEM = frozenset({"id", "title", "type"})


def _load_json(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("JSON root must be object")
    return data


def _load_md(path: Path) -> dict[str, Any]:
    raw = path.read_text(encoding="utf-8")
    m = FRONT_MATTER.match(raw.lstrip("\ufeff"))
    if not m:
        raise ValueError("Markdown backlog 缺少 YAML frontmatter（应以 --- 开头）")
    block = m.group(1)
    data = yaml.safe_load(block)
    if not isinstance(data, dict):
        raise ValueError("YAML frontmatter 须解析为 mapping")
    return data


def _validate(data: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    missing = REQUIRED_MD - set(data.keys())
    if missing:
        errors.append(f"缺少字段: {sorted(missing)}")
    if data.get("night_backlog_version") != 1:
        errors.append("night_backlog_version 必须为 1")
    items = data.get("items")
    if not isinstance(items, list) or len(items) == 0:
        errors.append("items 必须为非空数组")
    else:
        for i, it in enumerate(items):
            if not isinstance(it, dict):
                errors.append(f"items[{i}] 须为 object")
                continue
            im = REQUIRED_ITEM - set(it.keys())
            if im:
                errors.append(f"items[{i}] 缺少: {sorted(im)}")
            t = it.get("type")
            if t is not None and t not in ("governance", "sop_tail"):
                errors.append(f"items[{i}].type 须为 governance|sop_tail，当前={t!r}")
    for key in ("scope_allow_globs", "scope_deny_globs", "verify_commands"):
        v = data.get(key)
        if v is not None and not isinstance(v, list):
            errors.append(f"{key} 须为数组")
        elif isinstance(v, list) and any(not isinstance(x, str) or not x.strip() for x in v):
            errors.append(f"{key} 须为非空字符串数组")
    return errors


def _suggest_rounds(data: dict[str, Any]) -> tuple[int, list[str]]:
    items = data.get("items") or []
    if not isinstance(items, list):
        items = []
    n = len(items)
    ver = data.get("verify_commands") or []
    has_verify = isinstance(ver, list) and len(ver) > 0
    # 轮 1：核对 backlog；轮 2..n+1：逐条 item；若有 verify：最后一轮验收
    raw = 1 + n + (1 if has_verify else 0)
    cap = data.get("max_rounds")
    if isinstance(cap, int) and cap >= 1:
        suggested = min(raw, cap)
    else:
        suggested = raw

    dods: list[str] = []
    dods.append(
        "第 1 轮 do：读取本 backlog；向大王列出队列编号、scope_allow/deny、是否触及状态/契约变更；无歧义后再进入执行轮。"
    )
    for idx, it in enumerate(items, start=1):
        iid = it.get("id", f"#{idx}") if isinstance(it, dict) else f"#{idx}"
        title = it.get("title", "") if isinstance(it, dict) else ""
        dods.append(f"第 {idx + 1} 轮 do：完成条目 {iid} — {title}；本轮结束附证据（变更列表或只读报告摘要）。")
    if has_verify:
        dods.append(
            f"第 {n + 2} 轮 do：依次执行 verify_commands（共 {len(ver)} 条），全部通过后再收口；失败则 stop_on_first_fail={data.get('stop_on_first_fail', True)}。"
        )

    if suggested < len(dods):
        dods = dods[:suggested]
        dods[-1] += "（注意：已达 max_rounds 上限，本轮可能需合并多项，请大王与专工手工调整。）"
    return suggested, dods


def main() -> int:
    ap = argparse.ArgumentParser(description="解析夜间 backlog，打印建议轮次与 DoD 草稿")
    ap.add_argument("--file", required=True, help="backlog .md（YAML frontmatter）或 .json")
    ap.add_argument("--json", action="store_true", help="仅以 JSON  stdout 输出")
    args = ap.parse_args()

    path = Path(args.file)
    if not path.is_file():
        print(f"文件不存在: {path}", file=sys.stderr)
        return 2

    try:
        if path.suffix.lower() == ".json":
            data = _load_json(path)
        else:
            data = _load_md(path)
    except Exception as e:
        print(f"解析失败: {e}", file=sys.stderr)
        return 2

    errs = _validate(data)
    suggested, dods = _suggest_rounds(data)
    if errs and not args.json:
        for e in errs:
            print(f"[校验警告] {e}", file=sys.stderr)

    out: dict[str, Any] = {
        "file": str(path).replace("\\", "/"),
        "session_label": data.get("session_label"),
        "item_count": len(data.get("items") or []),
        "suggested_rounds": suggested,
        "round_dod_drafts": dods,
        "validation_errors": errs,
    }
    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 1 if errs else 0

    print(f"session_label: {data.get('session_label')}")
    print(f"items: {out['item_count']}")
    print(f"suggested_rounds (上限 max_rounds={data.get('max_rounds', '—')}): {suggested}")
    if errs:
        print("validation: 存在问题，请先修正 YAML/JSON 再执行夜间链。")
    print("--- 每轮 DoD 草稿 ---")
    for i, line in enumerate(dods, start=1):
        print(f"{i}. {line}")
    return 1 if errs else 0


if __name__ == "__main__":
    raise SystemExit(main())
