#!/usr/bin/env python3
"""
初始化獬豸督查告警流文件（Wave 68 / 长短链 S6 审计落盘）。

`data/governance/` 目录通常被 .gitignore 忽略；克隆仓库后本地可运行本脚本一次，
生成空的 `supervision_alerts.jsonl`，供督查逻辑按行追加 JSON。

用法:
  python scripts/governance/ensure_supervision_alerts_stream.py

修改约束:
- 仅创建空文件或保留已有内容，不做破坏性写入
"""

from __future__ import annotations

from pathlib import Path

BASE = Path(__file__).resolve().parent.parent.parent
TARGET = BASE / "data" / "governance" / "supervision_alerts.jsonl"


def main() -> int:
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    if TARGET.exists():
        print(f"[ok] already exists: {TARGET}")
        return 0
    TARGET.write_text("", encoding="utf-8")
    print(f"[ok] created empty: {TARGET}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
