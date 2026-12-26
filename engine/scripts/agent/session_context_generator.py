# D-FORMAT:v1
"""
从 ``docs/_cursor_session`` 最近若干篇日报提炼结构化摘要，写入 ``.cursor/rules/session-context.mdc``。

- 默认调用本地 32B（``call_vllm_general_sync``）；不可用时 **不覆盖** 现有 mdc，仅 JSON 报告失败。
- 与 ``write_session_context_bridge.py`` 分工：bridge=机读链路摘要；本脚本=面向规则的跨会话条文化稿。

Usage（项目根）::

    python scripts/agent/session_context_generator.py
    python scripts/agent/session_context_generator.py --last 3 --dry-run
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

_SCRIPT_DIR = Path(__file__).resolve().parent
_PROJECT_ROOT = _SCRIPT_DIR.parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

SESSION_DIR = _PROJECT_ROOT / "docs" / "_cursor_session"
OUT_FILE = _PROJECT_ROOT / ".cursor" / "rules" / "session-context.mdc"

_DATE_FILE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})\.md$")


def _pick_session_files(last_n: int) -> List[Path]:
    if not SESSION_DIR.is_dir():
        return []
    cands: List[Tuple[str, Path]] = []
    for p in SESSION_DIR.iterdir():
        if not p.is_file() or p.suffix.lower() != ".md":
            continue
        if "_archive" in p.name or p.name.startswith("README"):
            continue
        m = _DATE_FILE_RE.match(p.name)
        if not m:
            continue
        cands.append((m.group(1), p))
    cands.sort(key=lambda x: x[0], reverse=True)
    return [p for _d, p in cands[: max(1, last_n)]]


def _read_trunc(path: Path, max_chars: int) -> str:
    try:
        t = path.read_text(encoding="utf-8")
    except OSError:
        return ""
    if len(t) > max_chars:
        return t[:max_chars] + "\n\n… [truncated] …"
    return t


def _build_prompt(chunks: List[Tuple[str, str]]) -> str:
    parts = []
    for name, body in chunks:
        parts.append(f"### 文件: {name}\n\n{body}\n")
    return (
        "你是 SIQQIS_CORE 会话上下文编辑。根据下列 `docs/_cursor_session` 日报摘录，"
        "生成**一份**新的「跨会话上下文」正文，供写入 `.cursor/rules/session-context.mdc`。\n\n"
        "硬性要求：\n"
        "1) 使用简体中文。\n"
        "2) 结构必须包含二级标题：`近期关键决策`、`未解决问题/待办事项`、`架构变更与重要结论`；"
        "每条用有序或无序列表，短句，不写代码块。\n"
        "3) 总长度建议 400～900 汉字，不要复述日报全文。\n"
        "4) 不要输出 YAML frontmatter；不要输出 ``` 围栏；从第一个 `##` 或 `**近期` 开始输出均可，"
        "但若用 `##` 请从 `## 近期关键决策` 起笔。\n\n"
        "--- 日报摘录 ---\n\n" + "\n".join(parts)
    )


def generate_body(
    *,
    paths: List[Path],
    max_chars_per_file: int,
) -> str:
    if not paths:
        return ""
    chunks: List[Tuple[str, str]] = []
    for p in paths:
        chunks.append((p.name, _read_trunc(p, max_chars_per_file)))
    prompt = _build_prompt(chunks)

    try:
        from services.local_llm_client import call_vllm_general_sync
    except ImportError as e:
        raise RuntimeError(f"local_llm_client 不可用: {e}") from e

    result = call_vllm_general_sync(
        prompt=prompt,
        system_prompt="你只输出会话摘要正文，遵守用户给出的结构与长度。",
        max_tokens=1800,
        temperature=0.25,
    )
    if not result.ok or not (result.content or "").strip():
        raise RuntimeError(getattr(result, "error", None) or "empty_llm_response")
    raw = (result.content or "").strip()
    if "<redacted_thinking>" in raw:
        raw = re.sub(
            r"<redacted_thinking>[\s\S]*?(?:</redacted_thinking>|$)",
            "",
            raw,
            flags=re.DOTALL | re.IGNORECASE,
        ).strip()
    return raw


def assemble_mdc(body: str) -> str:
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    desc = "跨会话上下文压缩（32B生成，按需继续回忆）；机读桥接见 data/session_context/bridge.json"
    return f"""---
description: "{desc}"
alwaysApply: false
---
<!-- D-FORMAT:v3 -->
# 跨会话上下文 [{ts} UTC]
{body.strip()}
"""


def main() -> None:
    ap = argparse.ArgumentParser(description="生成 session-context.mdc")
    ap.add_argument("--last", type=int, default=3, help="使用最近 N 篇 YYYY-MM-DD.md")
    ap.add_argument("--max-chars", type=int, default=8000, help="单文件最大纳入字符")
    ap.add_argument("--dry-run", action="store_true", help="成功生成后只打印 JSON（含 preview），不写文件")
    ap.add_argument(
        "--list-only",
        action="store_true",
        help="仅列出将纳入的日报文件，不调用 32B（用于巡检源数据）",
    )
    args = ap.parse_args()

    paths = _pick_session_files(args.last)
    names = [p.name for p in paths]
    out: Dict[str, Any] = {"ok": False, "source_files": names, "out": str(OUT_FILE)}

    if args.list_only:
        out["ok"] = True
        out["list_only"] = True
        print(json.dumps(out, ensure_ascii=False))
        return

    if not paths:
        out["error"] = "no_session_files"
        print(json.dumps(out, ensure_ascii=False))
        sys.exit(0)

    try:
        body = generate_body(paths=paths, max_chars_per_file=args.max_chars)
        if not body.strip():
            out["error"] = "empty_body"
            print(json.dumps(out, ensure_ascii=False))
            sys.exit(0)
        mdc = assemble_mdc(body)
        out["bytes"] = len(mdc.encode("utf-8"))
        if args.dry_run:
            out["ok"] = True
            out["dry_run"] = True
            out["preview"] = mdc[:1200]
            print(json.dumps(out, ensure_ascii=False))
            return
        OUT_FILE.parent.mkdir(parents=True, exist_ok=True)
        OUT_FILE.write_text(mdc, encoding="utf-8")
        out["ok"] = True
        print(json.dumps(out, ensure_ascii=False))
    except Exception as e:
        out["error"] = str(e)[:500]
        print(json.dumps(out, ensure_ascii=False))
        sys.exit(0)


if __name__ == "__main__":
    main()
