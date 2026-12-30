#!/usr/bin/env python
"""Qoder PreToolUse hook — 工具序合并守卫：KG 追踪 + 问谱优先硬阻断 (v2 Hook精简).

合并 tool-sequence-tracker.py + tool-sequence-guard.py，减少 hook 链调用次数。
- Bash: 检测 KG CLI 命令并置标 kg_used
- Grep/Glob/Read/SearchWorkspace: 检查 kg_used，未走 KG 则阻断

SSOT: tool-sequence-tracker.py + tool-sequence-guard.py

--- 2026-08-09 修复 (P0-3 死锁 + P1-4 + P1-7, 用户钦定: 门禁不挡正常执行) ---
1. P0-3a: 文档类路径跳过 KG 预检 (.md/.txt/.json/.csv/.xlsx/.docx 或
   路径含 docs/ doc/), 路径提取兼容 toolInput/arguments 字段
   (与 _guard_runner 规范化后的 payload 配合)
2. P0-3b: tracker 状态机修正 —
   · DWS_SESSION=unknown 且 tracker 不存在时, 扫描 session_runtime 下
     最新修改的 tracker, 消除 hook 进程与工具进程环境变量不一致导致的
     手动标记 kg_used=true 被忽略/覆盖
   · TTL 过期时保留 violation_count 累计与手动置标 kg_used, 不再整体重置
3. P0-3c: 硬阻断信息附带 kg_budget / violation_count / 跳过次数
4. P1-7: BASE_DIR 优先 SIQQIS_REPO_ROOT (由 _guard_runner 注入, 连仓场景)
5. P1-4: stdout/stderr 跟随流编码 + errors=replace (2026-08-09 复查修正 —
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
TRACKER_TTL = 1800  # 30 min
KG_BUDGET_DEFAULT = 5  # 每次 KG 调用授予 N 次搜索额度（替代原来的一次性耗材）

_SEARCH_TOOLS = frozenset({"grep", "glob", "read", "searchworkspace", "search_workspace"})  # 需要问谱的搜索工具

_KG_KEYWORDS = (
    "kg_wenpu", "knowledge_graph_query", "Wenpu.find", "Wenpu.ask",
    "Wenpu.who_calls", "Wenpu.impact", "Wenpu.blast",
)


def _session_id() -> str:
    return os.environ.get("DWS_SESSION", "unknown")


def _find_freshest_tracker() -> Path | None:
    """P0-3b: 扫描 session_runtime 下最新修改的 tool_sequence_tracker.json.

    hook 进程与工具调用进程的 DWS_SESSION 环境变量可能不一致,
    sid=unknown 时按"最近活跃"兜底, 保证手动标记/AI 跑的 KG 置标可见。
    """
    try:
        base = BASE_DIR / "data" / "session_runtime"
        if not base.is_dir():
            return None
        best: Path | None = None
        best_mtime = 0.0
        for sid in os.listdir(base):
            p = base / sid / "tool_sequence_tracker.json"
            if p.is_file():
                try:
                    mt = p.stat().st_mtime
                except OSError:
                    continue
                if mt > best_mtime:
                    best, best_mtime = p, mt
        return best
    except OSError:
        return None


def _tracker_path(sid: str) -> Path:
    p = BASE_DIR / "data" / "session_runtime" / sid / "tool_sequence_tracker.json"
    # P0-3b: 环境变量缺失 (unknown) 且目标不存在 → 扫描最新 tracker 兜底
    if sid == "unknown" and not p.exists():
        freshest = _find_freshest_tracker()
        if freshest is not None:
            return freshest
    return p


def _extract_tool_name(payload: dict) -> str:
    for k in ("tool_name", "toolName", "name"):
        v = payload.get(k)
        if isinstance(v, str) and v:
            return v
    return ""


def _extract_command(payload: dict) -> str:
    for field in ("tool_input", "toolInput", "input", "arguments"):
        nested = payload.get(field)
        if isinstance(nested, dict):
            for k in ("command", "cmd"):
                v = nested.get(k)
                if isinstance(v, str):
                    return v
        elif isinstance(nested, str):
            return nested
    return ""


def _extract_file_path(payload: dict) -> str:
    """P0-3a: 提取目标文件路径 (兼容 tool_input/toolInput/arguments 字段)."""
    for field in ("tool_input", "toolInput", "arguments", "input"):
        ti = payload.get(field)
        if isinstance(ti, dict):
            for k in ("file_path", "path", "pattern"):
                v = ti.get(k)
                if isinstance(v, str) and v:
                    return v
        elif isinstance(ti, str):
            return ti
    return ""


def _load_tracker(path: Path) -> dict:
    try:
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            stale = time.time() - data.get("last_update", 0) >= TRACKER_TTL
            if not stale:
                # 兼容旧格式：无 kg_budget 则从 kg_used 推导
                if "kg_budget" not in data:
                    data["kg_budget"] = 1 if data.get("kg_used") else 0
                return data
            # P0-3b: TTL 过期不再整体重置 —
            # 保留 violation_count 累计与手动置标 kg_used (AI 手动写入的值),
            # 仅重置预算, 避免"查了 KG 仍被拦"和"手动标记被覆盖"的状态漂移
            return {
                "kg_used": bool(data.get("kg_used")),
                "kg_budget": 1 if data.get("kg_used") else 0,
                "violation_count": int(data.get("violation_count", 0)),
                "last_update": time.time(),
            }
    except Exception:
        pass
    return {"kg_used": False, "kg_budget": 0, "last_update": time.time(), "violation_count": 0}


def _save_tracker(path: Path, data: dict) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        data["last_update"] = time.time()
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def _is_kg_command(command: str) -> bool:
    return any(kw.lower() in command.lower() for kw in _KG_KEYWORDS)


def _is_exempt_path(fpath: str) -> bool:
    """文档/产物目录/外仓绝对路径不做 KG 预检（外仓不受本仓 KG 覆盖）。"""
    p = str(fpath or "").strip().replace("\\", "/")
    if not p:
        return False
    pl = p.lower()
    if (
        pl.endswith((".md", ".txt", ".json", ".csv", ".xlsx", ".docx", ".yaml", ".yml", ".toml", ".ini"))
        or pl.startswith(("docs/", "doc/")) or "/docs/" in pl or "/doc/" in pl
        or pl.endswith("/docs") or pl.endswith("/doc")
    ):
        return True
    if pl.startswith(("output/", "logs/", "/output/", "/logs/")) or "/output/" in pl or "/logs/" in pl:
        return True
    try:
        candidate = Path(fpath)
        if candidate.is_absolute():
            resolved = candidate.resolve()
            base = BASE_DIR.resolve()
            if resolved != base and base not in resolved.parents:
                return True
    except Exception:
        pass
    return False


def _emit_compass(reason: str) -> None:
    try:
        sys.path.insert(0, str(BASE_DIR))
        from scripts.hooks.compass import format_compass_point, write_compass_to_stderr
        note = format_compass_point(
            "CP-042",
            "问谱优先协议 — 先问谱再搜索",
            reason,
            [
                "AGENTS.md §2 自检四问: 代码定位必先 Wenpu(KG)",
                "KG CLI: kg_wenpu.py find/who_calls/impact/blast/ask",
                "若锚点已过期，先重跑 python scripts/agent/agent_router.py gate 再查 KG",
            ],
        )
        write_compass_to_stderr(note)
    except Exception:
        sys.stderr.write(f"[tool-sequence-combined] {reason}\n")


def main() -> None:
    if os.environ.get("SIQQIS_TOOL_SEQUENCE_DISABLE") == "1":
        sys.exit(0)
    # BUGFIX: 逃生提示承诺的 marker 文件, 原代码从不读取
    if (BASE_DIR / ".qoder" / "hooks" / ".skip-tool-sequence-combined").exists():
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
    tl = tool_name.lower()

    sid = _session_id()
    tp = _tracker_path(sid)
    tracker = _load_tracker(tp)

    # ── 1. Bash 工具: 检测 KG CLI → 置标 ──
    if "bash" in tl:
        command = _extract_command(payload)
        if _is_kg_command(command):
            tracker["kg_used"] = True
            tracker["kg_budget"] = KG_BUDGET_DEFAULT
            _save_tracker(tp, tracker)
        sys.exit(0)

    # ── 2. 搜索工具: 检查 kg_used + 预算 ──
    if any(st in tl for st in _SEARCH_TOOLS):
        # P0-3a: 文档/产物/外仓放行 — KG预检只针对本仓代码定位
        fpath = _extract_file_path(payload)
        if _is_exempt_path(fpath):
            sys.exit(0)
        budget = tracker.get("kg_budget", 0)
        if not tracker.get("kg_used") or budget <= 0:
            tracker["violation_count"] = tracker.get("violation_count", 0) + 1
            _save_tracker(tp, tracker)
            # P0-3c: 阻断信息附带预算/累计/跳过次数, 并附 ASCII 逃生码 (P1-4)
            _emit_compass(
                f"KG_PRIORITY: 未先查知识图谱就调用 {tool_name}。"
                f"累计 {tracker['violation_count']} 次, kg_budget={budget}。"
                f"请先运行 KG CLI: kg_wenpu.py find <关键词> 或 Wenpu.ask()"
            )
            sys.stderr.write(
                "[ESCAPE] SIQQIS_TOOL_SEQUENCE_DISABLE=1 | "
                "touch .qoder/hooks/.skip-tool-sequence-combined\n"
            )
            sys.exit(2)
        # 预算消费：每次搜索消耗 1 点额度
        tracker["kg_budget"] = budget - 1
        # budget 耗尽时置 kg_used=False（后续搜索需重新 KG）
        if tracker["kg_budget"] <= 0:
            tracker["kg_used"] = False
        _save_tracker(tp, tracker)

    sys.exit(0)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception:
        sys.exit(0)  # fail-open
