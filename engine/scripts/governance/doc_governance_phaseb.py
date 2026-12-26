#!/usr/bin/env python3
"""
doc_governance_phaseb.py — 文档治理 PhaseB 全量执行脚本 (ADR-0341)

B1: Engine 子系统 README.md 骨架内容质量升级 + 13个缺失补齐
B2: KG 知识图谱知识点逐篇刷新
B3: D-FORMAT 自动检查门禁 (pre-commit hook)

用法:
    python scripts/governance/doc_governance_phaseb.py all        # 全量执行
    python scripts/governance/doc_governance_phaseb.py b1-upgrade # B1 仅升级描述
    python scripts/governance/doc_governance_phaseb.py b1-create  # B1 仅补缺失
    python scripts/governance/doc_governance_phaseb.py b2         # B2 KG刷新
    python scripts/governance/doc_governance_phaseb.py b3         # B3 门禁
    python scripts/governance/doc_governance_phaseb.py all --dry-run
"""

import argparse
import os
import re
import subprocess
import sys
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

ROOT = Path(__file__).resolve().parents[2]
ENGINE_DIR = ROOT / "docs" / "engine" / "subsystems"
KG_DIR = ENGINE_DIR / "kg"
KG_GOV_DIR = ENGINE_DIR / "knowledge_governance"
ADR_DIR = ROOT / "docs" / "adr"
HOOK_FILE = ROOT / ".githooks" / "pre-commit"
DRY_RUN = False

# ── 子系统中文职责描述映射 ──────────────────────────
SUBSYSTEM_DESCRIPTIONS = {
    "archive_ocr_review_kg": "存档OCR与审校知识图谱 — 管理已存档项目的OCR文本及审校结果的知识表示",
    "awakeable_registry": "可唤醒组件注册表 — 系统各组件的唤醒/生命周期注册管理",
    "canvas": "画布引擎 — 流程画布的可视化渲染、节点布局与交互处理",
    "capability_manifest": "能力清单 — 系统所有能力的注册、发现与版本声明",
    "chat": "聊天引擎 — 用户对话交互管理，消息路由与上下文维护",
    "checkpoint": "检查点引擎 — 执行快照的创建、恢复与完整性校验",
    "cip_report": "CIP报告引擎 — 持续改进流程的报告生成与追踪",
    "compass": "指南针引擎 — 系统策略导航，决策推荐与方向指引",
    "config": "配置引擎 — 系统配置的加载、验证与热更新管理",
    "context_data_store": "上下文数据存储 — 跨步骤、跨节点的上下文数据持久化",
    "context_port_mapping": "上下文端口映射 — 节点间数据端口的动态绑定与转换",
    "siqqis": "硅炁控制面 — 门禁、路由与治理控制平面核心",
    "dispatch": "分发引擎 — 任务分发、负载均衡与worker路由",
    "dsl": "DSL引擎 — 领域特定语言的解析、编译与执行",
    "evidence_projection": "证据投影引擎 — 知识图谱证据链的投影与可视化",
    "exec_body_parts": "执行器肢体 — 执行引擎的模块化肢体组件（读写、操作等）",
    "fanout": "扇出引擎 — DAG节点的并行扇出执行与结果聚合",
    "feed_engine": "馈送引擎 — 事件/数据的持续馈送与流式处理",
    "final_qc": "最终质检引擎 — 产出的最终质量检查与验证",
    "flatten": "扁平化引擎 — 嵌套DAG结构的扁平化展开与依赖分析",
    "governance": "治理引擎 — 系统治理规则执行、审计追踪与合规检查",
    "human_gate": "人工门禁 — 需要人工审核的暂停点与审批流程管理",
    "kg": "知识图谱引擎 — 洋葱知识图谱的存储、查询与推理核心",
    "knowledge_governance": "知识治理 — 知识图谱的治理策略、质量控制与生命周期管理",
    "launcher_killer": "启动器与幽灵杀手 — 进程启动管理、僵尸进程检测与清理",
    "perf-async": "异步性能引擎 — 异步任务调度、性能监控与优化",
    "resume": "恢复引擎 — 中断执行上下文的保存、恢复与续跑",
    "review_bridge": "审校桥接 — 审校系统的数据桥接、同步与状态映射",
    "review_token": "审校令牌 — 审校操作的令牌权限管理与竞态控制",
    "self_description": "自我描述引擎 — 系统元信息自描述与运行状态自报告",
    "sharingan_engine": "写轮眼引擎 — 运行时自我演化与自动化洞察",
    "symplectic_potential": "辛势引擎 — 系统状态空间的势能分析与平衡计算",
    "taiji_execution_core": "太极执行核心 — 工作流执行引擎的核心调度与状态机",
    "taiji_interpreter": "太极解释器 — 工作流定义的解释执行与指令翻译",
    "think_tool": "思考工具 — 链式思维推理工具，支持Graph-of-Thought",
    "thinking_framework": "思维框架 — 高层次思考框架，管理推理策略与思维模式",
    "web_lifespan": "Web生命周期 — HTTP服务生命周期管理，启动/优雅关闭/健康检查",
    "worker": "Worker引擎 — 分布式工作节点管理，任务执行与心跳检测",
    # ── 13个缺失子系统 ──
    "siqqis_core_sdk": "SIQQIS_CORE SDK — SIQQIS_CORE外部集成编程接口与客户端库",
    "archive_workspace_store": "存档工作区存储 — 项目存档的工作区存储与版本管理",
    "course_server": "课程服务 — 数字教师课程内容的服务器端管理与分发",
    "creative_qg": "创意质量门禁 — 创意内容的质量审核与门禁决策",
    "editing_preview": "剪辑预览引擎 — 剪辑产出的实时预览与渲染管理",
    "event_sink": "事件汇 — 系统事件的统一汇入、分类与持久化",
    "execution_order": "执行排序引擎 — DAG节点的拓扑排序与执行顺序优化",
    "execution_storage": "执行存储 — 执行记录的存储、查询与归档管理",
    "fanout_fanin_batch": "扇出扇入批处理 — 批量任务的扇出分发与扇入聚合",
    "recovery_protocol": "恢复协议引擎 — 故障恢复协议的定义、协商与执行",
    "taiji_fanout_continuation_identity": "太极扇出延续身份 — 扇出子任务的延续身份管理与溯源",
    "taiji_fanout_data_flow": "太极扇出数据流 — 扇出场景下的数据流分区与路由",
    "_template": "子系统模板 — 新子系统创建使用的模板目录",
}

# ── 文件名 → 中文描述智能映射 ────────────────────
def smart_description(filename: str) -> str:
    """根据文件名生成可读的中文描述"""
    name = filename.replace(".md", "")
    # 去掉路径前缀
    name = re.sub(r'.*[/\\]', '', name)

    # 特化规则
    special = {
        "00_component_sketch": "组件草图 — 子系统整体架构与组件设计",
        "10_invariants": "不变量 — 子系统核心不变量的形式化定义",
        "20_contracts": "合约 — 子系统的接口合约与服务契约",
        "40_gap_log": "缺口日志 — 子系统的已知缺口与技术债务记录",
    }
    if name in special:
        return special[name]

    # 设计增量文档
    m = re.match(r'\d+_design_deltas[/\\\\]', str(filename))
    if m:
        inner = filename[m.end():]
        return f"设计增量 — {inner.replace('.md','').replace('_',' ').title()}"

    m2 = re.match(r'\d{8}.*\.md', name)
    if m2:
        return f"设计文档 — {name.replace('.md','').replace('_',' ')}"

    # 兜底：用文件名
    readable = name.replace("_", " ").replace("-", " ").title()
    if len(readable) > 60:
        readable = readable[:57] + "..."
    return readable


def list_docs(dir_path: Path) -> list[Path]:
    """列出子系统目录下的所有文档文件（不含README.md）"""
    if not dir_path.exists():
        return []
    return sorted([
        f for f in dir_path.iterdir()
        if f.is_file() and f.suffix == ".md" and f.name != "README.md"
    ])


def generate_readme(subsys_name: str, description: str = "") -> str:
    """为子系统生成 README.md"""
    subsys_path = ENGINE_DIR / subsys_name
    docs = list_docs(subsys_path)
    desc = description or SUBSYSTEM_DESCRIPTIONS.get(subsys_name, f"引擎子系统：{subsys_name}")

    lines = [
        f"# {subsys_name}",
        "",
        f"> {desc}",
        f"> 文档数：{len(docs)}",
        "",
    ]

    if docs:
        lines.append("| 文档 | 说明 |")
        lines.append("|------|------|")
        for doc in docs:
            rel = doc.name
            # 如果有子目录（如 30_design_deltas/xxx.md）
            if doc.parent.name != subsys_name:
                rel = str(doc.relative_to(subsys_path))
            desc_text = smart_description(rel)
            lines.append(f"| [{rel}]({rel}) | {desc_text} |")

    lines.append("")
    return "\n".join(lines)


def cmd_b1_create():
    """B1: 补齐13个缺失子系统的 README.md"""
    existing = set()
    for d in ENGINE_DIR.iterdir():
        if d.is_dir() and (d / "README.md").exists():
            existing.add(d.name)

    created = 0
    for d in sorted(ENGINE_DIR.iterdir()):
        if not d.is_dir():
            continue
        if d.name in existing:
            continue
        if d.name == "_template":
            continue

        readme_path = d / "README.md"
        content = generate_readme(d.name)

        if DRY_RUN:
            print(f"  [DRY-RUN] 将创建: {d.name}/README.md ({len(content)} chars)")
            created += 1
            continue

        readme_path.write_text(content, encoding="utf-8")
        print(f"  ✅ 创建: {d.name}/README.md")
        created += 1

    print(f"\n  B1-创建: 完成 {created} 个 README.md")
    return created


def cmd_b1_upgrade():
    """B1: 升级现有38个README.md的描述质量为中文"""
    upgraded = 0
    for d in sorted(ENGINE_DIR.iterdir()):
        if not d.is_dir():
            continue
        readme_path = d / "README.md"
        if not readme_path.exists():
            continue

        new_content = generate_readme(d.name)

        # 只有内容有实质变化才替换
        old_content = readme_path.read_text(encoding="utf-8") if readme_path.exists() else ""

        # 检查描述是否过于简单（只有英文文件名重复）
        old_lines = old_content.split("\n")
        needs_upgrade = False
        for line in old_lines:
            if "|" in line and ".md" in line and "说明" not in line:
                parts = line.split("|")
                if len(parts) >= 3:
                    desc = parts[2].strip()
                    # 正确解析Markdown链接 [file.md](file.md) → 提取纯文件名
                    fname_match = re.search(r'\[([^]]+)\]\(([^)]+)\)', parts[1])
                    if fname_match:
                        fname = fname_match.group(1).replace(".md", "")
                    else:
                        fname = parts[1].strip().replace(".md", "").replace("]", "").replace("[", "")
                    fname_clean = re.sub(r'[\(\)\\/]', '', fname).lower().replace('_', ' ').replace('-', ' ')
                    desc_clean = desc.lower().replace('_', ' ').replace('-', ' ')
                    # 如果描述只是文件名去掉扩展名，需要升级
                    if desc_clean.strip() == fname_clean.strip() or desc_clean.strip().startswith(fname_clean.strip()[:20]):
                        needs_upgrade = True
                        break
                    # 新增检测：英文描述（全大写或首字母大写+空格 = 文件名重复）
                    if desc_clean.strip() and not any(c in desc_clean for c in '—─│') and len(desc_clean) > 3:
                        # 检查是否包含中文字符
                        has_chinese = any('\u4e00' <= c <= '\u9fff' for c in desc)
                        if not has_chinese:
                            needs_upgrade = True
                            break

        if not needs_upgrade:
            continue

        if DRY_RUN:
            print(f"  [DRY-RUN] 将升级: {d.name}/README.md")
            upgraded += 1
            continue

        readme_path.write_text(new_content, encoding="utf-8")
        print(f"  ✅ 升级: {d.name}/README.md (描述质量提升)")
        upgraded += 1

    print(f"\n  B1-升级: 完成 {upgraded} 个 README.md 描述升级")
    return upgraded


def cmd_b2():
    """B2: KG知识图谱知识点刷新"""
    changed = 0

    # B2.1: 确保 kg/ 子系统有 README.md
    kg_readme = KG_DIR / "README.md"
    if not kg_readme.exists() or DRY_RUN:
        # 查找 kg/ 下的文档
        kg_docs = list_docs(KG_DIR)
        content = f"""# kg

> 知识图谱引擎 — 洋葱知识图谱的存储、查询与推理核心
> 文档数：{len(kg_docs)}

"""
        if kg_docs:
            content += "| 文档 | 说明 |\n|------|------|\n"
            for doc in kg_docs:
                content += f"| [{doc.name}]({doc.name}) | {smart_description(doc.name)} |\n"

        content += """
## 关联 ADR

| ADR | 说明 |
|-----|------|
| [ADR-0248](../adr/ADR-0248_KG_CHINESE_AND_TTL_ADAPTIVE.md) | KG 中文支持与 TTL 自适应 |
| [ADR-0281](../adr/ADR-0281_ROAD_KG_COCKPIT_CHAT_COMPLETION.md) | Road KG 驾驶舱聊天补全 |
| [ADR-0282](../adr/ADR-0282_ROAD_ONION_KG_FUSION.md) | Road 洋葱知识图谱融合 |
| [ADR-0327](../adr/ADR-0327_KG_CAPABILITY_ABSORPTION.md) | KG 能力吸收 — 自我演化 |
| [ADR-20260713_KG_ORBIT_RING_SECTOR_FIX.md](../adr/ADR-20260713_KG_ORBIT_RING_SECTOR_FIX.md) | KG 轨道环扇区修复 |

## CLI 工具链

- `scripts/search/kg_preflight.py` — KG 预检与策略推荐
- `scripts/search/kg_query.py` — KG 查询（节点/影响面/热点/耦合）
"""
        if DRY_RUN:
            print(f"  [DRY-RUN] 将更新: kg/README.md")
        else:
            kg_readme.parent.mkdir(parents=True, exist_ok=True)
            kg_readme.write_text(content, encoding="utf-8")
            print(f"  ✅ 更新: kg/README.md")
        changed += 1

    # B2.2: 确保 knowledge_governance/README.md 已包含最新 ADR 引用
    kgov_readme = KG_GOV_DIR / "README.md"
    if kgov_readme.exists():
        content = kgov_readme.read_text(encoding="utf-8")
        # 如果已有 ADR 引用但缺最新的，追加
        if "ADR-0327" not in content or "ADR-20260713" not in content:
            new_section = """
## 关联 ADR

| ADR | 说明 |
|-----|------|
| [ADR-0248](../adr/ADR-0248_KG_CHINESE_AND_TTL_ADAPTIVE.md) | KG 中文支持与 TTL 自适应 |
| [ADR-0282](../adr/ADR-0282_ROAD_ONION_KG_FUSION.md) | Road 洋葱知识图谱融合 |
| [ADR-0327](../adr/ADR-0327_KG_CAPABILITY_ABSORPTION.md) | KG 能力吸收 — 自我演化 |
| [ADR-20260713_KG_ORBIT_RING_SECTOR_FIX.md](../adr/ADR-20260713_KG_ORBIT_RING_SECTOR_FIX.md) | KG 轨道环扇区修复 |
"""
            if "关联 ADR" not in content:
                content += new_section
                if DRY_RUN:
                    print(f"  [DRY-RUN] 将更新: knowledge_governance/README.md (追加ADR引用)")
                else:
                    kgov_readme.write_text(content, encoding="utf-8")
                    print(f"  ✅ 更新: knowledge_governance/README.md (追加ADR引用)")
                changed += 1
    else:
        # 不存在则创建
        content = f"""# knowledge_governance

> 知识治理 — 知识图谱的治理策略、质量控制与生命周期管理
> 文档数：{len(list_docs(KG_GOV_DIR))}

## 关联 ADR

| ADR | 说明 |
|-----|------|
| [ADR-0248](../adr/ADR-0248_KG_CHINESE_AND_TTL_ADAPTIVE.md) | KG 中文支持与 TTL 自适应 |
| [ADR-0282](../adr/ADR-0282_ROAD_ONION_KG_FUSION.md) | Road 洋葱知识图谱融合 |
| [ADR-0327](../adr/ADR-0327_KG_CAPABILITY_ABSORPTION.md) | KG 能力吸收 — 自我演化 |
| [ADR-20260713_KG_ORBIT_RING_SECTOR_FIX.md](../adr/ADR-20260713_KG_ORBIT_RING_SECTOR_FIX.md) | KG 轨道环扇区修复 |
"""
        if DRY_RUN:
            print(f"  [DRY-RUN] 将创建: knowledge_governance/README.md")
        else:
            kgov_readme.write_text(content, encoding="utf-8")
            print(f"  ✅ 创建: knowledge_governance/README.md")
        changed += 1

    print(f"\n  B2: 完成 {changed} 个 KG 文档更新")
    return changed


def cmd_b3():
    """B3: D-FORMAT 自动检查门禁 — 在 pre-commit 中添加 D-FORMAT 校验"""
    if not HOOK_FILE.exists():
        print(f"  ❌ pre-commit hook 不存在: {HOOK_FILE}")
        return 0

    old_content = HOOK_FILE.read_text(encoding="utf-8")

    # 检查是否已有 D-FORMAT 检查
    if "D-FORMAT" in old_content and "check_dformat" in old_content and "dformat_check" in old_content:
        print(f"  ℹ️  D-FORMAT 门禁已存在，跳过")
        return 0

    # 在 gzip 检查之后添加 D-FORMAT 检查
    dformat_section = """

# ── D-FORMAT 合规检查（ADR-0341 PhaseB） ──────────
# 当有 ADR 文件 staged 时，检查是否包含 <!-- D-FORMAT:v3 -->
check_dformat() {
    STAGED_ADR=$(git diff --cached --name-only --diff-filter=ACM | grep -E 'ADR-[0-9]+.*[.]md$' || true)
    if [ -z "$STAGED_ADR" ]; then
        return 0
    fi

    HAS_ISSUE=0
    for adr_file in $STAGED_ADR; do
        FULL_PATH="$REPO_ROOT/$adr_file"
        if [ -f "$FULL_PATH" ]; then
            if ! grep -q '<!-- D-FORMAT:' "$FULL_PATH" 2>/dev/null; then
                echo "❌ [dformat-check] 缺少 D-FORMAT 头部: $adr_file"
                echo "   请先执行: python scripts/governance/doc_governance_batch.py fix-dformat"
                HAS_ISSUE=1
            fi
        fi
    done

    if [ "$HAS_ISSUE" = "1" ]; then
        echo "❌ [dformat-check] D-FORMAT 检查未通过，提交被阻止"
        echo "   可通过 SKIP_DFORMAT_CHECK=1 跳过（紧急情况）"
        exit 1
    fi
}

# 执行 D-FORMAT 检查
if [ "${SKIP_DFORMAT_CHECK}" != "1" ]; then
    check_dformat
fi
"""

    # 在 pre-commit 末尾的 exit 0 之前插入
    if "exit 0" in old_content:
        new_content = old_content.replace(
            "exit 0",
            dformat_section.strip() + "\n\nexit 0"
        )
    else:
        new_content = old_content.rstrip() + "\n" + dformat_section

    if DRY_RUN:
        print(f"  [DRY-RUN] 将更新: .githooks/pre-commit (追加 D-FORMAT 门禁)")
        print(dformat_section)
        return 1

    HOOK_FILE.write_text(new_content, encoding="utf-8")
    print(f"  ✅ D-FORMAT 门禁已添加到: .githooks/pre-commit")
    return 1


# ── 主命令 ──────────────────────────────────────
def main():
    global DRY_RUN
    parser = argparse.ArgumentParser(description="文档治理 PhaseB")
    parser.add_argument("command", choices=["b1-create", "b1-upgrade", "b1", "b2", "b3", "all"])
    parser.add_argument("--dry-run", action="store_true", help="试运行模式")
    args = parser.parse_args()
    DRY_RUN = args.dry_run

    mode = "DRY-RUN" if DRY_RUN else "EXECUTE"
    print(f"📋 文档治理 PhaseB ({mode})")
    print("=" * 50)

    total = 0

    if args.command in ("b1", "b1-create", "all"):
        print("\n## B1: 补齐缺失 README.md")
        total += cmd_b1_create()

    if args.command in ("b1", "b1-upgrade", "all"):
        print("\n## B1: 升级现有 README.md 描述")
        total += cmd_b1_upgrade()

    if args.command in ("b2", "all"):
        print("\n## B2: KG 知识点刷新")
        total += cmd_b2()

    if args.command in ("b3", "all"):
        print("\n## B3: D-FORMAT 门禁")
        total += cmd_b3()

    print("\n" + "=" * 50)
    print(f"PhaseB 完成: {total} 个变更")
    print("=" * 50)
    return 0


if __name__ == "__main__":
    sys.exit(main())
