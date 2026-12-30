#!/usr/bin/env python
"""Qoder PreToolUse hook — 星图作用域 + PUA文件名 合并守卫 (v2 Hook精简).

合并 starmap-scope-guard.py + pua-filename-guard.py，减少 hook 链调用次数。
- Write/Edit: 检测 PUA 文件名 + 星图作用域
- Read/Glob/Grep: 检测星图作用域
- 其他: 放行

SSOT: starmap-scope-guard.py + pua-filename-guard.py

--- 2026-08-09 修复 (P0-2 死锁 + P1-4 + P1-7, 用户钦定: 门禁不挡正常执行) ---
1. P0-2a: 错误提示修正 — 原提示 `scripts/governance/starmap_query.py subgraph
   --cache-session` 参数不存在 (argparse 直接报错), 且 subgraph 需必填
   domain。改为: `python scripts/agent/starmap_query.py --check` 查看定界
   状态 / `subgraph <domain> --cache-session` 重新定界
2. P0-2b/c: 星图无数据/损坏自动放行 — nodes.jsonl 不存在、size==0、或
   内容损坏 (逐行 json.loads 全部失败, 如仅含 \r\n) 时不再强制定界,
   文档仓库星图为空不再被拦
3. P1-7: BASE_DIR 优先 SIQQIS_REPO_ROOT (由 _guard_runner 注入, 连仓场景)
4. P1-4: stdout/stderr 跟随流编码 + errors=replace (2026-08-09 复查修正 —
   宿主 GBK 解码 hook 输出, 强制 UTF-8 会触发宿主 UnicodeDecodeError),
   阻断信息附 ASCII 逃生码
"""

import json
import os
import sys
import time
from pathlib import Path

# P1-4 (2026-08-09 复查修正): 保持流编码 + errors=replace, 不强制 UTF-8.
# 宿主 GBK 链路下 UTF-8 输出会触发宿主解码崩 → 工具调用失败 (死锁级)。
for _s in (sys.stdout, sys.stderr):
    try:
        if _s.isatty():
            _s.reconfigure(encoding="utf-8", errors="replace")
        else:
            _s.reconfigure(encoding="gbk", errors="replace")
    except Exception:
        try:
            _s.reconfigure(errors="replace")
        except Exception:
            pass

BASE_DIR = Path(os.environ.get("SIQQIS_REPO_ROOT") or Path(__file__).resolve().parent.parent.parent)
TRACKER_TTL = 3600  # 星图作用域 TTL: 1 hour
PUA_BMP = range(0xE000, 0xF900)  # BMP Private Use Area


# ── 公共工具函数 ──

def _session_id() -> str:
    return os.environ.get("DWS_SESSION", "unknown")


def _extract_tool_name(payload: dict) -> str:
    for k in ("tool_name", "toolName", "name"):
        v = payload.get(k)
        if isinstance(v, str) and v:
            return v
    return ""


def _extract_file_path(payload: dict) -> str:
    ti = payload.get("tool_input") or payload.get("toolInput") or {}
    if isinstance(ti, dict):
        return str(ti.get("file_path", "") or ti.get("path", ""))
    return str(ti)


# ── PUA 检测 ──

def _has_pua(s: str) -> list[str]:
    return [f"U+{ord(c):04X}" for c in s if ord(c) in PUA_BMP]


def _check_pua(payload: dict, tool_name: str) -> tuple[bool, str]:
    """检测 PUA 文件名。返回 (should_block, reason)。"""
    if "Write" not in tool_name and "Edit" not in tool_name:
        return False, ""
    fp = _extract_file_path(payload)
    if not fp:
        return False, ""
    pua_codes = _has_pua(fp)
    if pua_codes:
        return True, f"PUA_DETECT: 文件路径含非法PUA字符 {pua_codes}: {fp}"
    return False, ""


# ── 根目录临时文件命名规范 (S1.2 链路净化) ──

# 仓库根目录一级禁止直接创建 _ 前缀 / .tmp_ 前缀文件（历史遗留已迁移归档）。
# 一次性排查脚本 → scripts/scratch/；探针/调试输出 → _hot_data/_probe/。
# SSOT: 2026-08-07 S1 链路净化 · scripts/scratch/ · _hot_data/_probe/
_ROOT_TMP_PREFIX = ("_", ".tmp_")
_ALLOWED_ROOT_TMP = frozenset({"_index", "_hot_data", ".gitignore", ".gitattributes"})


def _check_root_tmp_filename(payload: dict, tool_name: str) -> tuple[bool, str]:
    """检测仓库根目录一级的临时命名文件写入。返回 (should_block, reason)。"""
    if "Write" not in tool_name and "Edit" not in tool_name:
        return False, ""
    fp = _extract_file_path(payload)
    if not fp:
        return False, ""
    # 归一化为仓库根相对路径
    p = Path(fp)
    try:
        rel = p.resolve().relative_to(BASE_DIR.resolve())
    except (ValueError, OSError):
        return False, ""
    # 仅约束仓库根目录一级（不含子目录）
    if len(rel.parts) != 1:
        return False, ""
    name = rel.parts[0]
    if name in _ALLOWED_ROOT_TMP:
        return False, ""
    if name.startswith(_ROOT_TMP_PREFIX[0]) or name.startswith(_ROOT_TMP_PREFIX[1]):
        return True, (
            f"ROOT_TMP_FILENAME: 仓库根目录禁止创建临时命名文件 {name!r}。"
            f"一次性排查脚本 → scripts/scratch/，探针/调试输出 → _hot_data/_probe/。"
            f"逃生口: SIQQIS_ALLOW_ROOT_TMP=1"
        )
    return False, ""


# ── 星图作用域检测 ──

_SCOPE_TOOLS = frozenset({"read", "glob", "grep", "search_file", "write", "edit"})


def _scope_path(sid: str) -> Path:
    return BASE_DIR / "data" / "session_runtime" / sid / "starmap_scope.json"


def _load_scope(path: Path) -> dict:
    try:
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            if time.time() - data.get("updated_at", 0) < TRACKER_TTL:
                return data
    except Exception:
        pass
    return {}


def _starmap_has_data() -> bool:
    """P0-2b (2026-08-09): 星图是否有可用数据.

    不存在 / size==0 / 内容损坏 (前 5 行 json.loads 全部失败, 如仅含
    \r\n) 均视为无数据 → 放行, 不再强制定界 (文档仓库星图常为空).
    """
    try:
        nodes_file = BASE_DIR / "data" / "starmap" / "nodes.jsonl"
        if not nodes_file.exists():
            return False
        if nodes_file.stat().st_size == 0:
            return False
        # 内容完整性抽查: 前 5 行至少 1 行是合法 JSON
        with open(nodes_file, "r", encoding="utf-8", errors="replace") as f:
            ok_lines = 0
            for _ in range(5):
                line = f.readline()
                if not line:
                    break
                line = line.strip()
                if not line:
                    continue
                try:
                    json.loads(line)
                    ok_lines += 1
                except (json.JSONDecodeError, ValueError):
                    continue
            if ok_lines == 0:
                return False  # 全损坏 → 视为无数据, 放行
        return True
    except OSError:
        return False


def _check_starmap_scope(payload: dict, tool_name: str) -> tuple[bool, str]:
    """检测星图作用域。返回 (should_block, reason)。"""
    tl = tool_name.lower()
    if not any(st in tl for st in _SCOPE_TOOLS):
        return False, ""
    # P0-2b/c: 星图无数据/损坏时自动放行 — 没有节点就不需要定界
    if not _starmap_has_data():
        return False, ""

    sid = _session_id()
    scope = _load_scope(_scope_path(sid))

    if scope.get("starmap_scope_bounded"):
        return False, ""  # 已定界, 放行

    # P0-2a: 未定界 — 阻断 (提示命令已修正为实际存在的 CLI)
    return True, (
        "STARMAP_UNBOUNDED: 星图未定界，禁止文件操作。"
        "查看定界状态: python scripts/agent/starmap_query.py --check"
        " | 重新定界: python scripts/agent/starmap_query.py subgraph <domain> --cache-session"
    )


# ── 指南针输出 ──

def _emit_escape() -> None:
    """P1-4: ASCII 逃生码 (GBK 控制台下中文乱码仍可读)."""
    sys.stderr.write(
        "[ESCAPE] SIQQIS_SKIP_STARMAP_SCOPE=1 | touch .qoder/hooks/.skip-scope-filename-guard\n"
    )


def _emit_compass(reason: str, note_id: str = "CP-043") -> None:
    try:
        sys.path.insert(0, str(BASE_DIR))
        from scripts.hooks.compass import format_compass_point, write_compass_to_stderr
        note = format_compass_point(
            note_id,
            "文件操作前置检查失败",
            reason,
            [
                "AGENTS.md §2 自检四问: 工具选对了吗？",
                "starmap-scope-guard.py / pua-filename-guard.py",
            ],
        )
        write_compass_to_stderr(note)
    except Exception:
        sys.stderr.write(f"[scope-filename-guard] {reason}\n")


# ── 主入口 ──

def main() -> None:
    if os.environ.get("SIQQIS_SKIP_STARMAP_SCOPE") == "1":
        sys.exit(0)
    # BUGFIX: 逃生提示承诺的 marker 文件, 原代码从不读取
    if (BASE_DIR / ".qoder" / "hooks" / ".skip-scope-filename-guard").exists():
        sys.exit(0)

    raw = ""
    payload: dict = {}
    try:
        raw = sys.stdin.read()
        if raw.strip():
            payload = json.loads(raw)
    except (json.JSONDecodeError, Exception):
        pass

    tool_name = _extract_tool_name(payload)

    # 1. PUA 文件名检测
    pua_block, pua_reason = _check_pua(payload, tool_name)
    if pua_block:
        _emit_compass(pua_reason, "CP-043")
        _emit_escape()
        sys.exit(2)

    # 1.5. 根目录临时命名检测 (S1.2 链路净化)
    if os.environ.get("SIQQIS_ALLOW_ROOT_TMP") != "1":
        root_block, root_reason = _check_root_tmp_filename(payload, tool_name)
        if root_block:
            _emit_compass(root_reason, "CP-043")
            _emit_escape()
            sys.exit(2)

    # 2. 星图作用域检测
    scope_block, scope_reason = _check_starmap_scope(payload, tool_name)
    if scope_block:
        _emit_compass(scope_reason, "CP-043")
        _emit_escape()
        sys.exit(2)

    sys.exit(0)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception:
        sys.exit(0)  # fail-open
