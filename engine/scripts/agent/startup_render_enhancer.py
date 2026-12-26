#!/usr/bin/env python3
"""startup_render_enhancer.py — startup_memory_fetch渲染增强（GAP-F iter-014）

handoff_v2 GAP-F: "startup_memory_fetch 渲染增强 · scoring bar / 友好时间 / markdown 跳转 anchor · 纯体验层 · 非刚需"

增强内容:
    1. scoring_bar — 每条记忆命中附 relevance bar（基于匹配质量：intent/summary长度）
    2. friendly_time — 将绝对时间戳转为 "3分钟前" / "2小时前" / "昨天 14:30"
    3. jump_anchors — 在 markdown 头部生成目录锚点 + 每节 id 属性

使用:
    python scripts/agent/startup_render_enhancer.py --input startup_memory.md
    python scripts/agent/startup_render_enhancer.py --text "2026-05-13T04:00:00"  # 测试时间美化
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path
# Windows 管道/PowerShell 重定向下 stdout 回落 GBK，打印 ✅/❌/🔒/↔ 等字符即 UnicodeEncodeError；
# 本脚本判成败只信退出码 → 崩溃会把全绿伪装成失败（家规先例: safe_stage.py / hook_health.py /
# check_code_norms.py）。自含导入 + 异常不抛：补保护绝不反碎宿主脚本。
try:
    import sys as _siqqis_core_guard_sys
    for _siqqis_core_guard_s in (_siqqis_core_guard_sys.stdout, _siqqis_core_guard_sys.stderr):
        if hasattr(_siqqis_core_guard_s, "reconfigure"):
            _siqqis_core_guard_s.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _now() -> datetime:
    return datetime.now(timezone.utc).astimezone()


def friendly_time(ts_str: str) -> str:
    """将 ISO 时间戳转为人类友好格式。"""
    if not ts_str or ts_str == "?":
        return "未知时间"
    try:
        if ts_str.endswith("Z") or "+" in ts_str:
            ts = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
        else:
            ts = datetime.fromisoformat(ts_str)
    except (ValueError, TypeError):
        return ts_str[:16] if len(ts_str) >= 16 else ts_str

    now = _now()
    delta = now - ts if ts.tzinfo else now - ts.replace(tzinfo=now.tzinfo)

    if delta.total_seconds() < 0:
        return ts.strftime("%m-%d %H:%M")

    seconds = delta.total_seconds()
    if seconds < 60:
        return "刚刚"
    elif seconds < 3600:
        return f"{int(seconds / 60)}分钟前"
    elif seconds < 86400:
        return f"{int(seconds / 3600)}小时前"
    elif seconds < 172800:
        return f"昨天 {ts.strftime('%H:%M')}"
    else:
        return ts.strftime("%m-%d %H:%M")


def scoring_bar(score: float, max_width: int = 10) -> str:
    """生成可视 relevance bar。"""
    score = max(0.0, min(1.0, score))
    filled = int(score * max_width)
    remainder = max_width - filled
    color = "🟢" if score >= 0.85 else ("🟡" if score >= 0.4 else "🔴")
    bar = "█" * filled + "▒" * remainder
    return f"{color} `{bar}` {score*100:.0f}%"


def compute_relevance_score(intent: str, summary: str) -> float:
    """从 intent 和 summary 计算 relevance score。"""
    i = (intent or "").strip()
    s = (summary or "").strip()
    if not i and not s:
        return 0.2
    if not i or not s:
        long_one = i or s
        return 0.4 + min(len(long_one) / 300, 0.3)
    return min(0.6 + min((len(i) + len(s)) / 500, 0.35), 1.0)


def enhance_memory_hit_section(content: str) -> str:
    """增强 D6 Memory Graph Hits 段的渲染。"""
    hit_pattern = re.compile(
        r"^- \x60([^\x60]+)\x60 \x60([^\x60]+)\x60 \*\*(.*?)\*\* — (.*)$",
        re.MULTILINE,
    )

    def replace_hit(match):
        session_id = match.group(1)
        mtime = match.group(2)
        intent = match.group(3)
        summary = match.group(4)
        ft = friendly_time(mtime)
        score = compute_relevance_score(intent, summary)
        bar = scoring_bar(score, max_width=8)
        return f"- {bar} `{session_id}` *{ft}* **{intent}** — {summary}"

    return hit_pattern.sub(replace_hit, content)


def add_jump_anchors(content: str) -> str:
    """在 markdown 头部添加目录跳转锚点。"""
    section_pattern = re.compile(r"^(## .+)$", re.MULTILINE)
    sections = section_pattern.findall(content)
    if len(sections) < 2:
        return content

    toc_lines = ["## 目录", ""]
    for s in sections:
        title = s[3:].strip()
        slug = re.sub(r"[^\w\u4e00-\u9fff]", "-", title).lower()
        slug = re.sub(r"-+", "-", slug).strip("-")
        toc_lines.append(f"- [{title}](#{slug})")
    toc_lines.append("")

    toc = "\n".join(toc_lines)
    first_section = content.find("## ")
    if first_section > 0:
        result = content[:first_section] + toc + "\n" + content[first_section:]
    else:
        result = content

    def add_id(match):
        heading = match.group(0)
        title_text = match.group(1).strip()
        slug = re.sub(r"[^\w\u4e00-\u9fff]", "-", title_text).lower()
        slug = re.sub(r"-+", "-", slug).strip("-")
        return f'<a id="{slug}"></a>\n{heading}'

    return re.sub(r"^## (.+)$", add_id, result, flags=re.MULTILINE)


def enhance(content: str) -> str:
    """对 memory_fetch 输出做完整渲染增强。"""
    # 1. memory hit scoring bar（必须在时间替换前执行，否则时间戳已被替换）
    content = enhance_memory_hit_section(content)

    # 2. 友好时间替换
    ts_pattern = re.compile(r"\x60(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}[^\x60]*)\x60")

    def replace_ts(match):
        ts_str = match.group(1)
        ft = friendly_time(ts_str)
        return f"*{ft}*"

    content = ts_pattern.sub(replace_ts, content)

    # 3. 跳转锚点
    content = add_jump_anchors(content)

    return content


def main():
    parser = argparse.ArgumentParser(description="startup_memory_fetch 渲染增强")
    parser.add_argument("--input", default=None, help="输入 markdown 文件（或 startup_memory.md）")
    parser.add_argument("--output", default=None, help="输出 markdown 文件")
    parser.add_argument("--text", default=None, help="测试时间美化")
    args = parser.parse_args()

    if args.text:
        print(f"友好时间: {args.text} -> {friendly_time(args.text)}")
        return

    if args.input:
        path = Path(args.input)
        if not path.exists():
            path = ROOT / "data" / "agent_inbox" / args.input
        if not path.exists():
            path = ROOT / "data" / "agent_inbox" / "startup_memory.md"

        if path.exists():
            content = path.read_text(encoding="utf-8")
            enhanced = enhance(content)
            out_path = args.output or str(path).replace(".md", "_enhanced.md")
            Path(out_path).write_text(enhanced, encoding="utf-8")
            print(f"enhancement complete -> {out_path}")
        else:
            print(json.dumps({"error": "未找到 startup_memory.md"}, ensure_ascii=False))
        return

    # 测试模式
    test_content = """\
# startup_memory · 测试

## D6 · Memory Graph Hits (top 3)
**source=memory_graph** · 命中 3 条（top 3）：
- `sess-001` `2026-05-13T04:00:00` **修复人审唤醒链路开发** — 审查链路修复完成
- `sess-002` `2026-05-12T22:00:00` **仿生迭代引擎建设** — 假成长检测机制已落盘
- `sess-003` `2026-05-11T12:00:00` **** — (无摘要)

## D7 · King Anchors (最近 5)
"""
    print("=== 增强后 ===")
    print(enhance(test_content))


if __name__ == "__main__":
    main()
