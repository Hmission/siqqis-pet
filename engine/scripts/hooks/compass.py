#!/usr/bin/env python3
"""指南针系统共享库 (Compass System Shared Library).

所有钩子必须使用本库格式化指南针输出，禁止内联格式字符串。
SSOT: docs/platform/COMPASS_SYSTEM_SSOT.md
Registry: docs/platform/COMPASS_REGISTRY.md
Upgrade: docs/platform/SIQQIS_6D_COMPASS_UNIVERSAL_UPGRADE_SSOT.md

2026-06-09: 扩展支持六维指南针类型 (TR/CL/LY/CP/ST/SG)

Usage:
    from scripts.hooks.compass import format_compass_point, write_compass_to_stderr

    note = format_compass_point(
        note_id="CP-002",
        location="会话锚点过期 (>30min)，gate 失效",
        navigation="python scripts/agent/agent_router.py gate",
        deep_dive=["AGENTS.md §3.1", ".qoder/hooks/gate-guard.py:L148"],
    )
    write_compass_to_stderr(note)

    # 六维指南针类型
    trace_note = format_compass_point(
        note_id="TR-001",
        compass_type="trace",
        location="太极引擎 · 节点 3/7 · dispatch",
        navigation="等待 llm_call 返回后进入 post_process",
        deep_dive=["execution_engine/pipeline.py:L234"],
    )
"""
from __future__ import annotations

import json
import locale
import os
import sys
import threading
from pathlib import Path
from typing import Sequence

# 项目根目录
_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent

# 标签映射表路径
_LABEL_MAP_PATH = _PROJECT_ROOT / ".qoder" / "hooks" / "hooks_label_map.json"

# 缓存标签映射表
_label_map_cache: dict | None = None

# 六维指南针类型标签 (2026-06-09)
COMPASS_TYPE_LABELS: dict[str, str] = {
    "anchor": "锚点指南针",    # D4 锚 #CP-NNN
    "trace": "链路指南针",     # D1 链 #TR-NNN
    "cluster": "簇群指南针",   # D2 簇 #CL-NNN
    "layer": "层面指南针",     # D3 面 #LY-NNN
    "state": "状态指南针",     # D5 态 #ST-NNN
    "strategy": "策略指南针",  # D6 策 #SG-NNN
}

# 六维指南针前缀映射
COMPASS_PREFIX_MAP: dict[str, str] = {
    "anchor": "CP",
    "trace": "TR",
    "cluster": "CL",
    "layer": "LY",
    "state": "ST",
    "strategy": "SG",
}


def _load_label_map() -> dict:
    """加载中文标签映射表（带缓存）。"""
    global _label_map_cache
    if _label_map_cache is not None:
        return _label_map_cache
    try:
        with open(_LABEL_MAP_PATH, "r", encoding="utf-8") as f:
            _label_map_cache = json.load(f)
    except (OSError, json.JSONDecodeError):
        _label_map_cache = {}
    return _label_map_cache


def get_trigger_name(hook_filename: str, fallback: str) -> str:
    """从标签映射表获取钩子的中文名称。

    Args:
        hook_filename: 钩子文件名，如 "gate-guard.py"
        fallback: 映射表不可用时的回退名称

    Returns:
        中文名称字符串
    """
    label_map = _load_label_map()
    return label_map.get(hook_filename, {}).get("zh_name", fallback)


def format_compass_point(
    note_id: str,
    location: str,
    navigation: str,
    deep_dive: str | Sequence[str],
    *,
    compass_type: str = "anchor",
    max_width: int = 48,
) -> str:
    """格式化标准指南针便签。

    Args:
        note_id: 指南针编号，如 "CP-002" 或 "TR-001"
        location: 定位字段（当前状态一句话）
        navigation: 导航字段（可执行动作）
        deep_dive: 深入字段（文档/代码/图谱指针），可以是字符串或字符串列表
        compass_type: 指南针类型 (anchor/trace/cluster/layer/state/strategy)
        max_width: 便签最大宽度（默认 48 字符）

    Returns:
        格式化后的指南针字符串
    """
    # 处理 deep_dive 参数
    if isinstance(deep_dive, str):
        deep_dive_lines = [deep_dive]
    else:
        deep_dive_lines = list(deep_dive)

    # 构建深入字段文本
    if len(deep_dive_lines) == 1:
        deep_text = f"→ {deep_dive_lines[0]}"
    else:
        deep_parts = [f"→ {line}" for line in deep_dive_lines]
        deep_text = "\n│       ".join(deep_parts)

    # 指南针类型标签
    type_label = COMPASS_TYPE_LABELS.get(compass_type, "指南针")

    # 构建指南针格式
    header = f"┌─ {type_label} #{note_id} "
    header_pad = "─" * max(0, max_width - len(header) - 1)
    header_line = header + header_pad + "┐"

    footer = "└" + "─" * (max_width - 2) + "┘"

    # 构建内容行
    def _wrap_line(prefix: str, content: str, width: int = max_width) -> list[str]:
        """将内容包装为固定宽度的行。"""
        available = width - len(prefix) - 2  # -2 for │ on each side
        if len(content) <= available:
            padded = content.ljust(available)
            return [f"│ {prefix}{content}{padded[len(content):]}│"]
        else:
            # 多行包装
            lines = []
            first_chunk = content[:available]
            lines.append(f"│ {prefix}{first_chunk.ljust(available)}│")
            remaining = content[available:]
            continuation_prefix = "│       "
            while remaining:
                chunk = remaining[:available - len(continuation_prefix) + 2]
                remaining = remaining[len(chunk):]
                padded = chunk.ljust(available - len(continuation_prefix) + 2)
                lines.append(f"{continuation_prefix}{padded}│")
            return lines

    lines = [header_line]
    lines.extend(_wrap_line("定位：", location))
    lines.extend(_wrap_line("导航：", navigation))

    # 深入字段可能有多行
    for i, line in enumerate(deep_dive_lines):
        prefix = "深入：" if i == 0 else "      "
        lines.extend(_wrap_line(prefix, f"→ {line}"))

    lines.append(footer)
    return "\n".join(lines) + "\n"


_CJK_CODEPAGES = frozenset({"cp936", "gbk", "gb2312", "cp950", "big5"})


def cjk_stream_needs_recode(is_tty: bool, preferred: str | None, current: str | None) -> bool:
    """ADR-0399 闸三的纯判据：仅当 tty + 机器首选码页为 CJK + 当前流编码非 CJK 时才需要改。

    非 tty 管道一律 False（Codex / WorkBuddy / Qoder 国际版零影响）。
    """
    if not is_tty:
        return False
    pref = (preferred or "").strip().lower().replace("-", "")
    cur = (current or "").strip().lower().replace("-", "")
    return pref in _CJK_CODEPAGES and cur not in _CJK_CODEPAGES


def ensure_host_stream_encoding(stream=None) -> None:
    """指南针写入前的编码安全网（ADR-0399 / W8c③）。

    Qoder CN 给 hook 子进程分配 pty 且宿主按机器 ANSI 码页解码；若守卫把流钉成 UTF-8，
    框线中文会整片乱码。这里只做「不撞车」的最小纠偏：tty + CJK 码页 + 当前非 CJK 才切。
    """
    s = stream if stream is not None else sys.stderr
    try:
        is_tty = bool(getattr(s, "isatty", None) and s.isatty())
        if cjk_stream_needs_recode(is_tty, locale.getpreferredencoding(False), getattr(s, "encoding", "")):
            s.reconfigure(encoding="gbk", errors="replace")  # type: ignore[attr-defined]
    except Exception:
        pass  # 编码纠偏失败不得阻断指南针输出


def write_compass_to_stderr(note: str) -> None:
    """将指南针写入 stderr。

    Args:
        note: 格式化后的指南针字符串
    """
    try:
        ensure_host_stream_encoding()
        sys.stderr.write(note)
        sys.stderr.flush()
    except Exception:
        pass  # 指南针写入失败不应阻断主流程


# 线程安全锁 — 防止高并发流水线 stderr 指南针交错 (2026-06-09 风险收束)
_stderr_lock = threading.Lock()


def write_compass_safe(note: str) -> None:
    """线程安全地将指南针写入 stderr (2026-06-09 风险收束)。

    在高并发流水线中，多个线程可能同时写 stderr 导致输出交错。
    本函数使用全局锁确保每次只有一个线程在写。
    """
    try:
        with _stderr_lock:
            ensure_host_stream_encoding()
            sys.stderr.write(note)
            sys.stderr.flush()
    except Exception:
        pass  # 指南针写入失败不阻断主流程


def format_and_write(
    note_id: str,
    location: str,
    navigation: str,
    deep_dive: str | Sequence[str],
    *,
    compass_type: str = "anchor",
    hook_filename: str | None = None,
    fallback_name: str = "系统",
) -> None:
    """格式化并写入 stderr 的便捷函数。

    Args:
        note_id: 指南针编号
        location: 定位字段
        navigation: 导航字段
        deep_dive: 深入字段
        compass_type: 指南针类型 (anchor/trace/cluster/layer/state/strategy)
        hook_filename: 钩子文件名（用于获取中文名称）
        fallback_name: 回退名称
    """
    note = format_compass_point(
        note_id=note_id,
        compass_type=compass_type,
        location=location,
        navigation=navigation,
        deep_dive=deep_dive,
    )
    write_compass_safe(note)


# ── 向后兼容：旧便签格式 ──

def format_sticky_note(
    note_id: str,
    problem: str,
    action: str,
    doc: str,
    code: str,
) -> str:
    """向后兼容的旧便签格式函数。

    已废弃，请使用 format_compass_point。
    本函数将旧的五字段格式转换为新的三字段指南针格式。
    """
    # 合并 doc 和 code 为 deep_dive
    deep_dive = []
    if doc:
        deep_dive.append(doc)
    if code:
        deep_dive.append(code)

    return format_compass_point(
        note_id=note_id,
        location=problem,
        navigation=action,
        deep_dive=deep_dive if deep_dive else "→ docs/platform/COMPASS_SYSTEM_SSOT.md",
    )


# ── 711 辅助函数 (2026-06-25) ──


def format_711_header(
    name: str,
    *,
    where_file: str = "",
    where_layer: str = "",
    where_role: str = "",
    docs_ssot: str = "",
    docs_adr: str = "",
    compass_6d: str = "",
    compass_error_anchor: str = "",
    tests_file: str = "",
    iron_rules: str = "",
    context_entry: str = "",
    context_exit: str = "",
    context_side_effects: str = "",
    reinforce: str = "",
    compact: bool = False,
) -> str:
    """生成 #711 自描述注释头。

    全量版（compact=False）: 7维度完整指针，用于核心类/大函数。
    精简版（compact=True）: 一行摘要，用于短函数/工具函数。

    Args:
        name: 类名/函数名
        where_file: 文件路径:行号
        where_layer: 模块.类.方法
        where_role: 职责描述
        docs_ssot: SSOT 文档路径
        docs_adr: ADR 引用
        compass_6d: 六维坐标 "TR=x|CL=x|LY=x|CP=x|ST=x|SG=x"
        compass_error_anchor: 错误锚点 "CP-NNN 场景描述"
        tests_file: 测试文件路径
        iron_rules: 铁律编号 "BT01|BT03|..."
        context_entry: 入口路径
        context_exit: 出口路径
        context_side_effects: 副作用描述
        reinforce: 自增强检查项
        compact: True=精简版, False=全量版

    Returns:
        格式化后的 #711 自描述注释头（Python docstring格式）

    SSOT: docs/platform/COMPASS_711_TEMPLATE_SSOT.md
    """
    if compact:
        # 精简版
        parts = [f"#711 {name}"]
        if compass_error_anchor:
            parts.append(f"CP={compass_error_anchor}")
        if tests_file:
            parts.append(f"测试: {tests_file}")
        header = " | ".join(parts)
        lines = [f'"""{header}']
        if docs_ssot:
            lines.append(f"  SSOT: {docs_ssot} | 铁律: {iron_rules}")
        if context_entry or context_exit:
            ctx = f"  入口: {context_entry} → 出口: {context_exit}" if context_entry and context_exit else f"  入口: {context_entry}" if context_entry else f"  出口: {context_exit}"
            lines.append(ctx)
        lines.append('"""')
        return "\n".join(lines)

    # 全量版
    lines = [
        f'"""',
        f"#711 {name}",
        "",
    ]
    if where_file or where_layer or where_role:
        lines.append("## 位置指针 (WHERE)")
        if where_file:
            lines.append(f"  文件: {where_file}")
        if where_layer:
            lines.append(f"  层级: {where_layer}")
        if where_role:
            lines.append(f"  角色: {where_role}")
        lines.append("")
    if docs_ssot or docs_adr:
        lines.append("## 文档指针 (DOCS)")
        if docs_ssot:
            lines.append(f"  SSOT: {docs_ssot}")
        if docs_adr:
            lines.append(f"  ADR: {docs_adr}")
        lines.append("")
    if compass_6d or compass_error_anchor:
        lines.append("## 心智指针 (COMPASS)")
        if compass_6d:
            lines.append(f"  六维坐标: {compass_6d}")
        if compass_error_anchor:
            lines.append(f"  错误锚点: {compass_error_anchor}")
        lines.append("")
    if tests_file:
        lines.append("## 测试指针 (TESTS)")
        lines.append(f"  测试文件: {tests_file}")
        if iron_rules:
            lines.append(f"  覆盖铁律: {iron_rules}")
        lines.append("")
    if iron_rules:
        lines.append("## 铁律指针 (IRON_RULES)")
        for rule in iron_rules.split("|"):
            rule = rule.strip()
            if rule:
                lines.append(f"  {rule}: 参见 services/execution_engine/iron_rules.py")
        lines.append("")
    if context_entry or context_exit or context_side_effects:
        lines.append("## 上下文锚点 (CONTEXT)")
        if context_entry:
            lines.append(f"  入口: {context_entry}")
        if context_exit:
            lines.append(f"  出口: {context_exit}")
        if context_side_effects:
            lines.append(f"  副作用: {context_side_effects}")
        lines.append("")
    if reinforce:
        lines.append("## 自增强 (REINFORCE)")
        for item in reinforce.split("|"):
            item = item.strip()
            if item:
                lines.append(f"  → {item}")
        lines.append("")
    lines.append('"""')
    return "\n".join(lines)


def format_iron_rules_table() -> str:
    """生成铁律速查表注释块（BT01-BT10）。

    供每个执行器文件在模块docstring后粘贴。

    Returns:
        格式化后的铁律速查表字符串

    SSOT: docs/platform/COMPASS_711_TEMPLATE_SSOT.md §5
    """
    return (
        "# ═══════════════════════════════════════════════════════════════════\n"
        "# 太极引擎执行铁律速查 (BT01-BT10)\n"
        "# ═══════════════════════════════════════════════════════════════════\n"
        "# BT01: 每个return点必须带 status_compass (state_compass.inject_status_compass)\n"
        "# BT02: 每个raise前必须plant指南针锚点 + CompassError包裹\n"
        "# BT03: 请求必须排队不拒绝 — 超时/瞬时失败自动重试（指数退避），不跳过\n"
        "# BT04: 数据不落地 — 所有执行状态通过 checkpointer 持久化，不用进程内存\n"
        "# BT05: 向前兼容 — 新字段以 dict key 增量注入，不修改/删除已有字段\n"
        "# BT06: 事件不可丢失 — 关键状态变更必须 publish 事件到 ObserverBus/EventSink\n"
        "# BT07: 观测不为SPOF — compass/event/log 失败必须静默降级，绝不阻断业务\n"
        "# BT08: 错误须带上下文 — 错误消息必须包含 node_id/execution_id/链路线索\n"
        "# BT09: 代码自描述 — 每个函数/方法必须有 #711 注释头\n"
        "# BT10: 三重点锚定 — 入口(enter)/出口(return)/错误点(raise) 全部 plant 锚点\n"
        "# ═══════════════════════════════════════════════════════════════════\n"
    )


def format_711_self_check_table() -> str:
    """生成711三重锚定自检表注释块。

    供每个执行器文件在末尾粘贴。

    Returns:
        格式化后的自检表字符串

    SSOT: docs/platform/COMPASS_711_TEMPLATE_SSOT.md §6
    """
    return (
        "# ═══════════════════════════════════════════════════════════════════\n"
        "# 711三重锚定自检表 (每次修改本文件后必须对勾)\n"
        "# ═══════════════════════════════════════════════════════════════════\n"
        "# [ ] 入口锚点: 所有公开入口函数第一行有 _compass_plant(\"enter\",...)\n"
        "# [ ] 出口锚点: 所有 return 点注入 status_compass\n"
        "# [ ] 错误锚点: 所有 raise 点包裹 CompassError + plant failed 锚点\n"
        "# [ ] 测试自检: 对应测试文件存在且覆盖所有铁律\n"
        "# [ ] 文档自检: SSOT 文档引用有效\n"
        "# [ ] 指南针自检: 新错误场景分配了 CP 编号并注册到 COMPASS_REGISTRY.md\n"
        "# ═══════════════════════════════════════════════════════════════════\n"
    )


# ── 模块自测 ──

if __name__ == "__main__":
    # 打印示例指南针
    print("=== 指南针系统示例 ===\n")

    print("示例 1: Gate 过期 (CP-002 锚点指南针)")
    print(format_compass_point(
        note_id="CP-002",
        location="会话锚点过期 (>30min)，gate 失效",
        navigation="python scripts/agent/agent_router.py gate",
        deep_dive=["AGENTS.md §3.1", ".qoder/hooks/gate-guard.py:L148"],
    ))

    print("示例 2: 搜索深度超限 (CP-003 锚点指南针)")
    print(format_compass_point(
        note_id="CP-003",
        location="搜索工具调用已达上限，上下文累积",
        navigation="① 停止搜索 ② 基于已有结果输出结论 ③ 建议 /compact",
        deep_dive=["AGENTS.md §5.6", ".qoder/hooks/search-depth-guard.py:L160"],
    ))

    print("示例 3: 非法 nginx 重启 (CP-005 锚点指南针)")
    print(format_compass_point(
        note_id="CP-005",
        location="非法 nginx stop/kill 操作被拦截",
        navigation="改用 nginx -s reload（热重载零宕机）",
        deep_dive=[
            "docs/platform/NGINX_RESTART_DISCIPLINE_SSOT.md",
            ".qoder/hooks/nginx-restart-guard.py:L125",
        ],
    ))

    # ── 六维指南针示例 (2026-06-09) ──

    print("\n=== 六维指南针示例 (2026-06-09) ===\n")

    print("示例 4: 链路指南针 TR-001 (D1 链)")
    print(format_compass_point(
        note_id="TR-001",
        compass_type="trace",
        location="太极引擎 · 节点 3/7 · dispatch 失败",
        navigation="排查 executor 节点 n2 timeout",
        deep_dive=[
            "upstream=[n1] downstream=[n3,n4]",
            "services/execution_engine/compass.py",
        ],
    ))

    print("示例 5: 簇群指南针 CL-001 (D2 簇)")
    print(format_compass_point(
        note_id="CL-001",
        compass_type="cluster",
        location="认证模块 3 个文件同频修改，簇内聚度下降",
        navigation="检查 auth_service / auth_middleware / auth_utils 耦合",
        deep_dive=[
            "cluster=Auth cohesion=0.72",
            "docs/platform/COMPASS_REGISTRY.md",
        ],
    ))

    print("示例 6: 状态指南针 ST-001 (D5 态)")
    print(format_compass_point(
        note_id="ST-001",
        compass_type="state",
        location="系统状态: 开发期 · 治理分 74 · 711成熟度 90.5%",
        navigation="继续落代码，完成后走 git_governance_run",
        deep_dive=[
            "phase=development governance_score=74",
            "docs/platform/SIQQIS_6D_COMPASS_UNIVERSAL_UPGRADE_SSOT.md",
        ],
    ))
