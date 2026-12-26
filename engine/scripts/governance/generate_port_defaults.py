"""
SSOT Auto-Sync: 从 data/port_service_map.json 自动生成端口常量 + lint 规则 + 文档参考。

ADR-0195 Phase 3 交付物。

生成产物:
    scripts/generated/port_defaults.py       — Python 端口常量 (import 替代硬编码字面量)
    scripts/generated/port_lint_rules.py     — 端口 lint 规则 (允许端口清单)
    docs/generated/port_defaults_reference.md — 文档 SSOT 自动同步

用法:
    python scripts/governance/generate_port_defaults.py           # 全量生成
    python scripts/governance/generate_port_defaults.py --check   # 仅校验一致性 (CI 用)

触发时机:
    pre-commit: 若 data/port_service_map.json 在暂存区 → 自动重生成
"""

import argparse
import json
import sys
from datetime import datetime, timezone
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

BASE_DIR = Path(__file__).resolve().parent.parent.parent
PORT_MAP_PATH = BASE_DIR / "data" / "port_service_map.json"
OUT_DIR = BASE_DIR / "scripts" / "generated"
DOCS_DIR = BASE_DIR / "docs" / "generated"


def load_port_map() -> dict:
    """加载 SSOT 端口映射。"""
    if not PORT_MAP_PATH.exists():
        print(f"[生成器] SSOT 缺失: {PORT_MAP_PATH}")
        sys.exit(1)
    data = json.loads(PORT_MAP_PATH.read_text(encoding="utf-8"))
    return data.get("services", {})


def generate_port_defaults(services: dict) -> str:
    """生成 scripts/generated/port_defaults.py 内容。"""
    lines = [
        '"""',
        "SSOT 自动生成: 端口常量。",
        "",
        f"生成时间: {datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}",
        "来源: data/port_service_map.json",
        "",
        "用法:",
        "    from scripts.generated.port_defaults import PORT_PROD_API, PORT_ARCHIVE_SERVER",
        "",
        "禁止手动编辑。修改 port_service_map.json 后重新运行生成器。",
        '"""',
        "",
    ]

    for port_str, info in sorted(services.items(), key=lambda x: int(x[0])):
        name = info.get("name", "unknown")
        const = f"PORT_{name.upper().replace('-', '_')}"
        retired = info.get("retired", False)
        deprecated = info.get("deprecated", False)
        note = info.get("note", "")
        display = info.get("display_name", name)

        if retired or deprecated:
            lines.append(f"# {display} (已退役/废弃) — {note}")
            lines.append(f"{const}_RETIRED = {port_str}")
        else:
            lines.append(f"# {display}")
            lines.append(f"{const} = {port_str}")

        lines.append("")

    # 便捷别名 (仅当别名名与主常量不同时)
    alias_map = {
        "prod-api": "PORT_PROD_API",
        "archive-server": "PORT_ARCHIVE",
        "pipeline-server": "PORT_PIPELINE",
        "kg-server": "PORT_KG",
        "creative-server": "PORT_CREATIVE",
    }
    alias_lines = []
    for port_str, info in services.items():
        name = info.get("name", "")
        if name in alias_map:
            alias = alias_map[name]
            main_const = f"PORT_{name.upper().replace('-', '_')}"
            if alias != main_const:
                alias_lines.append(f"{alias} = {port_str}")
    if alias_lines:
        lines.append("")
        lines.append("# ── 常用别名 ──")
        lines.extend(alias_lines)

    # 活跃端口集合
    active = [
        port_str
        for port_str, info in services.items()
        if not info.get("retired", False) and not info.get("deprecated", False)
    ]
    lines.append("")
    lines.append("")
    lines.append("# ── 活跃端口集合 ──")
    lines.append(f"ACTIVE_PORTS = frozenset({{{', '.join(repr(p) for p in sorted(active, key=int))}}})")
    lines.append("")

    return "\n".join(lines)


def generate_port_lint_rules(services: dict) -> str:
    """生成 scripts/generated/port_lint_rules.py 内容。"""
    allowed = set()
    for port_str, info in services.items():
        if not info.get("retired", False) and not info.get("deprecated", False):
            allowed.add(port_str)

    lines = [
        '"""',
        "SSOT 自动生成: 端口 lint 规则 (允许端口清单)。",
        "",
        f"生成时间: {datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}",
        "来源: data/port_service_map.json",
        "",
        "用于 pre-commit 漂移门禁和 CI 周级巡检:",
        "    代码中出现的 localhost:NNNN / 127.0.0.1:NNNN 必须在此清单内。",
        "",
        "禁止手动编辑。",
        '"""',
        "",
        f"ALLOWED_PORTS = frozenset({{{', '.join(repr(p) for p in sorted(allowed, key=int))}}})",
        "",
        f"RETIRED_PORTS = frozenset({{{', '.join(repr(p) for p in sorted(set(services.keys()) - allowed, key=int))}}})",
        "",
    ]

    return "\n".join(lines)


def generate_docs_reference(services: dict) -> str:
    """生成 docs/generated/port_defaults_reference.md 内容。"""
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    lines = [
        "---",
        f"generated: {ts}",
        "source: data/port_service_map.json",
        "---",
        "",
        "# 端口 SSOT 参考文档 (自动生成)",
        "",
        f"> 自动生成于 {ts}，来源 `data/port_service_map.json`。",
        "> 修改 SSOT 后运行 `python scripts/governance/generate_port_defaults.py` 重生成。",
        "",
        "| 端口 | 服务名 | 显示名 | 产品组 | NSSM | 状态 |",
        "|------|--------|--------|--------|------|------|",
    ]

    for port_str, info in sorted(services.items(), key=lambda x: int(x[0])):
        name = info.get("name", "—")
        display = info.get("display_name", name)
        group = info.get("product_group", "—")
        nssm = info.get("nssm") or "—"
        retired = info.get("retired", False)
        deprecated = info.get("deprecated", False)
        if retired:
            status = "已退役"
        elif deprecated:
            status = "已废弃"
        else:
            status = "活跃"
        lines.append(f"| {port_str} | `{name}` | {display} | {group} | {nssm} | {status} |")

    lines.append("")
    lines.append("## 活跃端口列表")
    lines.append("")
    active = sorted(
        [
            (p, info)
            for p, info in services.items()
            if not info.get("retired", False) and not info.get("deprecated", False)
        ],
        key=lambda x: int(x[0]),
    )
    for port_str, info in active:
        name = info.get("name", "")
        display = info.get("display_name", name)
        lines.append(f"- **{port_str}** — {display} (`{name}`)")

    lines.append("")
    lines.append("## 退役端口")
    lines.append("")
    retired = sorted(
        [
            (p, info)
            for p, info in services.items()
            if info.get("retired", False) or info.get("deprecated", False)
        ],
        key=lambda x: int(x[0]),
    )
    for port_str, info in retired:
        name = info.get("name", "")
        note = info.get("note", "")
        lines.append(f"- **{port_str}** — `{name}` (已退役/废弃) — {note}")

    lines.append("")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description="SSOT 端口常量生成器")
    parser.add_argument("--check", action="store_true", help="仅校验一致性，不生成文件")
    args = parser.parse_args()

    services = load_port_map()

    if args.check:
        # 校验模式: 比对现有文件与重新生成的内容
        py_path = OUT_DIR / "port_defaults.py"
        lint_path = OUT_DIR / "port_lint_rules.py"
        ok = True
        if py_path.exists():
            existing = py_path.read_text(encoding="utf-8")
            # 忽略时间戳行
            existing_lines = [l for l in existing.splitlines() if "生成时间" not in l]
            gen_lines = [l for l in generate_port_defaults(services).splitlines() if "生成时间" not in l]
            if existing_lines != gen_lines:
                print("[生成器] ❌ port_defaults.py 与 SSOT 不一致，需重新生成")
                ok = False
        else:
            print("[生成器] ❌ port_defaults.py 不存在")
            ok = False

        if lint_path.exists():
            existing = lint_path.read_text(encoding="utf-8")
            existing_lines = [l for l in existing.splitlines() if "生成时间" not in l]
            gen_lines = [l for l in generate_port_lint_rules(services).splitlines() if "生成时间" not in l]
            if existing_lines != gen_lines:
                print("[生成器] ❌ port_lint_rules.py 与 SSOT 不一致，需重新生成")
                ok = False
        else:
            print("[生成器] ❌ port_lint_rules.py 不存在")
            ok = False

        if ok:
            print("[生成器] ✅ 全部一致")
        sys.exit(0 if ok else 1)

    # 生成模式
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    DOCS_DIR.mkdir(parents=True, exist_ok=True)

    py_content = generate_port_defaults(services)
    (OUT_DIR / "port_defaults.py").write_text(py_content, encoding="utf-8")
    print(f"[生成器] ✅ scripts/generated/port_defaults.py ({len(py_content)} bytes)")

    lint_content = generate_port_lint_rules(services)
    (OUT_DIR / "port_lint_rules.py").write_text(lint_content, encoding="utf-8")
    print(f"[生成器] ✅ scripts/generated/port_lint_rules.py ({len(lint_content)} bytes)")

    md_content = generate_docs_reference(services)
    (DOCS_DIR / "port_defaults_reference.md").write_text(md_content, encoding="utf-8")
    print(f"[生成器] ✅ docs/generated/port_defaults_reference.md ({len(md_content)} bytes)")

    print(f"\n[生成器] 共 {len(services)} 个服务端口已生成。")


if __name__ == "__main__":
    main()
