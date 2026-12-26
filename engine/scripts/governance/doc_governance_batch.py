#!/usr/bin/env python3
"""
doc_governance_batch.py — 文档全量治理批处理脚本 (ADR-0341 Phase A)

功能:
  1. scan_adrs: 检测所有 ADR 文件的 D-FORMAT 合规状态
  2. fix_dformat: 自动补齐缺失的 D-FORMAT:v3 头部
  3. rebuild_adr_index: 重建 adr/INDEX.md 覆盖全部 399 篇 ADR
  4. scan_missing_index: 检测 lack INDEX.md 的目录
  5. create_missing_index: 自动补齐缺失的 INDEX.md

用法:
  python scripts/governance/doc_governance_batch.py scan         # 仅扫描
  python scripts/governance/doc_governance_batch.py fix-dformat  # 修复 D-FORMAT
  python scripts/governance/doc_governance_batch.py rebuild-index # 重建 ADR INDEX
  python scripts/governance/doc_governance_batch.py create-index # 补子目录 INDEX
  python scripts/governance/doc_governance_batch.py all          # 全量执行
  python scripts/governance/doc_governance_batch.py all --dry-run # 试运行
"""

import argparse
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path
# Windows 管道/PowerShell 重定向下 stdout 回落 GBK，打印 ✅/❌/🔒/↔ 等字符即 UnicodeEncodeError；
# 守卫类脚本判成败只信退出码 → 全绿会被伪装成失败（家规先例: safe_stage.py / hook_health.py）。
# 自含块（不依赖本文件已有 import sys）+ 异常不抛（绝不因补保护而反碎宿主脚本）。
try:
    import sys as _siqqis_core_guard_sys
    for _siqqis_core_guard_s in (_siqqis_core_guard_sys.stdout, _siqqis_core_guard_sys.stderr):
        if hasattr(_siqqis_core_guard_s, "reconfigure"):
            _siqqis_core_guard_s.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
ADR_DIR = DOCS / "adr"
DRY_RUN = False


# ── D-FORMAT 头部模板 ──────────────────────────────────────────
DFORMAT_TEMPLATE = """\
---
doc_id: {doc_id}
module: {module}
type: adr
status: accepted
created: {created}
updated: {updated}
author: {author}
D-FORMAT: v3
---

<!-- D-FORMAT:v3 -->
"""

# 模块推断关键词表 — 从 ADR 文件名匹配
MODULE_KEYWORDS = {
    "security":       ["auth", "jwt", "password", "rbac", "rls", "session", "identity", "audit-", "token", "encrypt"],
    "architecture":   ["arch", "service", "ssot", "contract", "gateway", "port", "split", "migration", "dns"],
    "infrastructure": ["nssm", "nginx", "launcher", "deploy", "startup", "daemon", "service-", "cold-boot", "ghost-killer", "guardian", "watcher", "monitor", "watchdog", "preflight", "self-heal"],
    "ai-agent":       ["agent", "llm", "stream", "prompt", "completion", "seedance", "seedream", "ai-", "workflow", "regen"],
    "kg":             ["kg", "knowledge", "graph", "onion", "wenpu", "wenlu", "query"],
    "frontend":       ["ui", "ux", "css", "js", "frontend", "canvas", "timeline", "button", "modal", "dialog", "layout", "fixed", "scroll", "toolbar"],
    "product":        ["editing", "creative", "video-center", "dashboard", "export", "preview", "clip", "upload", "download", "archive", "review"],
    "network":        ["nginx", "frp", "proxy", "dns", "port", "smb", "cors"],
    "ops":            ["launcher", "deploy", "startup", "installer", "env", "config", "log", "backup", "restart"],
    "meta":           ["doc", "index", "format", "governance", "norm", "rule", "readme", "template", "quality", "audit"],
}

# ADR INDEX 的 10 个域分类（与现有 INDEX.md 对齐）
DOMAIN_LABELS = {
    "security":       "安全与身份 (Security & Identity)",
    "architecture":   "架构与服务设计 (Architecture & Service)",
    "infrastructure": "基础设施与运维 (Infrastructure & Ops)",
    "ai-agent":       "AI Agent 与工作流 (AI Agent & Workflow)",
    "kg":             "知识图谱与数据 (KG & Data)",
    "frontend":       "前端与体验 (Frontend & UX)",
    "product":        "产品功能 (Product Features)",
    "network":        "NGINX 与网络 (NGINX & Network)",
    "ops":            "启动器与部署 (Launcher & Deployment)",
    "meta":           "开发规范与元治理 (Meta & Governance)",
}

# 反向排序 key 用于 INDEX 归类
# 当 ADR 匹配多个关键词时，优先级从高到低
DOMAIN_PRIORITY = list(DOMAIN_LABELS.keys())


def git_log_date(rel_path: str) -> str:
    """从 git log 获取文件首次创建日期 — 带缓存"""
    _ensure_git_cache()
    return _DATE_CACHE.get(rel_path, "2026-07-15")


def git_log_author(rel_path: str) -> str:
    """从 git log 获取文件作者"""
    _ensure_git_cache()
    return _AUTHOR_CACHE.get(rel_path, "zensign_zmh")


def git_log_updated(rel_path: str) -> str:
    """从 git log 获取最近更新日期"""
    _ensure_git_cache()
    return _UPDATED_CACHE.get(rel_path, "2026-07-16")


# Git 缓存 — 一次性批量查询避免 N×3 次 git 调用
_GIT_CACHE_LOADED = False
_DATE_CACHE: dict = {}
_AUTHOR_CACHE: dict = {}
_UPDATED_CACHE: dict = {}


def _ensure_git_cache():
    """预热 git 缓存：一次性从 git log 获取所有 ADR 文件的元数据"""
    global _GIT_CACHE_LOADED, _DATE_CACHE, _AUTHOR_CACHE, _UPDATED_CACHE
    if _GIT_CACHE_LOADED:
        return
    _GIT_CACHE_LOADED = True
    
    # 从文件系统 mtime 获取日期（快速）
    for f in sorted(ADR_DIR.glob("ADR-*.md")):
        mtime = datetime.fromtimestamp(f.stat().st_mtime).strftime("%Y-%m-%d")
        rel = str(f.relative_to(ROOT).as_posix())
        _DATE_CACHE[rel] = mtime
        _UPDATED_CACHE[rel] = mtime
    
    # 从 git 批量获取创建日期和作者
    try:
        # 批量获取首次创建记录
        res = subprocess.run(
            ["git", "log", "--all", "--diff-filter=A", "--name-only", "--format=%H|%as|%an", "--", "docs/adr/ADR-*.md"],
            capture_output=True, text=True, cwd=ROOT, timeout=60
, encoding="utf-8", errors="replace"        )
        if res.returncode == 0:
            current_date = ""
            current_author = ""
            for line in res.stdout.strip().split("\n"):
                if "|" in line:
                    parts = line.split("|", 2)
                    if len(parts) == 3:
                        current_date = parts[1]
                        current_author = parts[2]
                elif line.startswith("docs/adr/"):
                    rel_path = line.strip()
                    if rel_path and current_date and rel_path not in _AUTHOR_CACHE:
                        _DATE_CACHE[rel_path] = current_date
                        na = {"zhangmingheng": "zensign_zmh"}
                        _AUTHOR_CACHE[rel_path] = na.get(current_author, current_author)
    except Exception as exc:
        print(f"  [warn] git 缓存加载失败: {exc}")

    print(f"  [cache] 日期/作者缓存加载完成: {len(_DATE_CACHE)} 个 ADR")


def read_adr_content(adr_path: Path) -> str:
    """尝试多种编码读取文件"""
    for enc in ["utf-8-sig", "utf-8", "gbk", "latin-1"]:
        try:
            return adr_path.read_text(encoding=enc)
        except UnicodeDecodeError:
            continue
    return adr_path.read_text(encoding="utf-8", errors="replace")


def has_dformat(content: str) -> bool:
    """检查是否已有 D-FORMAT 标记"""
    return "<!-- D-FORMAT:" in content


def has_yaml_frontmatter(content: str) -> bool:
    """检查是否已有 YAML frontmatter"""
    return content.startswith("---") and "---" in content[3:10]


def infer_module(filename: str, content: str = "") -> str:
    """从文件名和内容推断 ADR 所属模块"""
    name_lower = filename.lower()
    for domain in DOMAIN_PRIORITY:
        keywords = MODULE_KEYWORDS[domain]
        if any(kw in name_lower for kw in keywords):
            return domain
    # 如果文件名未匹配，尝试内容前 20 行
    if content:
        lines = content.split("\n")[:30]
        for line in lines:
            line_lower = line.lower()
            for domain in DOMAIN_PRIORITY:
                keywords = MODULE_KEYWORDS[domain]
                if any(kw in line_lower for kw in keywords):
                    return domain
    return "unclassified"


def build_dformat_header(adr_path: Path, rel_path: str, content: str) -> str:
    """为 ADR 构建 D-FORMAT 头部"""
    stem = adr_path.stem  # e.g. ADR-0288-launcher-three-tier-acceleration
    match = re.match(r"(ADR-\d+)", stem)
    doc_id = match.group(1) if match else stem

    module = infer_module(stem, content)
    created = git_log_date(rel_path)
    updated = git_log_updated(rel_path)
    author = git_log_author(rel_path)

    return DFORMAT_TEMPLATE.format(
        doc_id=doc_id, module=module,
        created=created, updated=updated, author=author
    )


def scan_adrs():
    """扫描并汇报 ADR D-FORMAT 合规状态"""
    adr_files = sorted(ADR_DIR.glob("ADR-*.md"))
    total = len(adr_files)
    ok = []
    missing = []

    for f in adr_files:
        content = read_adr_content(f)
        if has_dformat(content):
            ok.append(f.name)
        else:
            missing.append(f.name)

    print(f"\n📊 ADR D-FORMAT 扫描结果:")
    print(f"   总计: {total}")
    print(f"   合规: {len(ok)} ({100*len(ok)//total}%)")
    print(f"   缺失: {len(missing)} ({100*len(missing)//total}%)")
    if missing:
        print(f"\n   缺失列表 ({len(missing)}):")
        for m in missing:
            print(f"     ❌ {m}")
    return missing


def fix_dformat_single(adr_path: Path, rel_path: str) -> bool:
    """为单个 ADR 补 D-FORMAT 头部"""
    content = read_adr_content(adr_path)
    if has_dformat(content):
        return False  # already ok

    header = build_dformat_header(adr_path, rel_path, content)

    if has_yaml_frontmatter(content):
        # 已有 YAML frontmatter → 在 --- 结束标记后追加 D-FORMAT 注释
        end_idx = content.index("---", 3) + 3
        # 检查是否已有 D-FORMAT 字段
        if "D-FORMAT" not in content[:end_idx]:
            # 在 frontmatter 中补 D-FORMAT: v3
            front = content[:end_idx].rstrip() + "\nD-FORMAT: v3\n"
            rest = content[end_idx:]
            if "<!-- D-FORMAT" not in rest:
                rest = "\n<!-- D-FORMAT:v3 -->\n" + rest.lstrip()
            new_content = front + rest
        else:
            new_content = content
    else:
        # 无 YAML frontmatter → 在文件头顶追加
        # 提取第 1 行如果是 # Title 开头，则在其后插入
        if content.startswith("#") or content.startswith("**"):
            new_content = header + "\n" + content
        else:
            new_content = header + "\n" + content

    if DRY_RUN:
        print(f"   [DRY-RUN] 将修复: {adr_path.name}")
        return True

    adr_path.write_text(new_content, encoding="utf-8")
    print(f"   ✅ 修复: {adr_path.name} (module={header.split('module:')[1].split()[0]})")
    return True


def cmd_scan():
    scan_adrs()


def cmd_fix_dformat():
    adr_files = sorted(ADR_DIR.glob("ADR-*.md"))
    fixed = 0
    for f in adr_files:
        rel = f.relative_to(ROOT)
        if fix_dformat_single(f, str(rel.as_posix())):
            fixed += 1
    if not DRY_RUN:
        print(f"\n🎯 共修复 {fixed} 个 ADR 的 D-FORMAT 头部")
    return fixed


def categorize_adr(filename: str, content: str = "") -> str:
    """将 ADR 归类到 10 个域"""
    name_lower = filename.lower()
    # 更精确的优先匹配
    # Ops 相关
    if any(kw in name_lower for kw in ["launcher", "startup", "installer", "cold-boot", "ghost-killer", "guardian"]):
        # 但 nssm 属于 infrastructure
        if "nssm" in name_lower:
            return "infrastructure"
        return "ops"
    # Infrastructure
    if any(kw in name_lower for kw in ["nssm", "preflight", "self-heal", "watchdog", "monitor", "daemon", "health", "port-release", "log-path", "staggered", "frpc", "infra"]):
        return "infrastructure"
    return infer_module(filename, content)


def rebuild_adr_index():
    """重建 adr/INDEX.md — 覆盖全部 399 篇 ADR"""
    adr_files = sorted(ADR_DIR.glob("ADR-*.md"))
    print(f"\n📝 重建 ADR INDEX: 共 {len(adr_files)} 篇 ADR")

    # 按域分类
    domains: dict[str, list[tuple[str, str, str]]] = {d: [] for d in DOMAIN_LABELS}
    domains["unclassified"] = []

    for f in adr_files:
        content = read_adr_content(f)
        domain = categorize_adr(f.name, content)
        # 提取标题
        title_line = ""
        for line in content.split("\n")[:20]:
            if line.startswith("# ADR-") or line.startswith("# ADR"):
                title_line = line.lstrip("# ").strip()
                break
        if not title_line:
            # fallback: 从文件名生成
            stem = f.stem
            title_line = stem.replace("ADR-", "ADR-").replace("_", " ").replace("-", " ")

        # 提取日期
        date_str = ""
        for line in content.split("\n")[:30]:
            dm = re.search(r"(?:created|日期|date)\s*[:：]\s*(\d{4}-\d{2}-\d{2})", line)
            if dm:
                date_str = dm.group(1)
                break
        if not date_str:
            date_str = git_log_date(str(f.relative_to(ROOT).as_posix()))

        title_short = title_line
        if len(title_short) > 80:
            title_short = title_short[:77] + "..."
        domains.setdefault(domain, []).append((f.stem, title_short, date_str))

    # 生成 INDEX.md 内容
    # R4 幂等修复（2026-09-06 评分体检 ADR-0376）：旧行嵌 `datetime.now()` 运行时日期，
    # 而 docs/adr/INDEX.md 是**受跟踪生成物**（PATROL 定期重建）→ 跨日重跑必产生
    # “一行无实义 churn”，污染 diff 与回滚定位。改为从 ADR 语料派生（取最大日期），
    # 内容不变则产物不变。
    _all_dates = [d for _rows in domains.values() for _r in _rows for d in [_r[2]] if d]
    _index_date = max(_all_dates) if _all_dates else "—"
    lines = []
    lines.append("# ADR INDEX — OneTakeMVP Architecture Decision Record 索引")
    lines.append("")
    lines.append(f"> **最后更新**: {_index_date}（派生自语料中最新 ADR 日期，非重建时刻，保证幂等）")
    lines.append(f"> **总计**: {len(adr_files)} ADR, 涵盖安全/架构/基础设施/AI Agent/知识图谱/前端/产品/Nginx/启动器/治理 10 个域")
    lines.append(f"> **编号规则**: `ADR-{{NNNN}}-{{slug}}.md`，点号用于子 ADR（如 `ADR-0007.1`）")
    lines.append("")
    lines.append("---")
    lines.append("")

    for domain_key in DOMAIN_PRIORITY + (["unclassified"] if "unclassified" in domains else []):
        if domain_key not in domains or not domains[domain_key]:
            continue
        label = DOMAIN_LABELS.get(domain_key, f"未分类 ({domain_key})")
        lines.append(f"## {label}")
        lines.append("")
        lines.append("| ADR | 标题 | 日期 |")
        lines.append("|-----|------|------|")
        for stem, title, date_str in sorted(domains[domain_key], key=lambda x: x[0]):
            # 子 ADR 用点号显示
            display_stem = stem.replace("ADR-", "ADR-")
            if "." in display_stem.replace("ADR-", ""):
                pass  # 保持原样
            lines.append(f"| {display_stem} | {title} | {date_str} |")
        lines.append("")

    # 附录
    lines.append("---")
    lines.append("")
    lines.append("## 附录 A: 编号注意事项")
    lines.append("")
    lines.append("本 INDEX 由 `doc_governance_batch.py rebuild-index` 自动生成。")
    lines.append("分类基于 ADR 文件名关键词 + 内容扫描，如有误分类请手动调整。")
    lines.append("")

    # 统计表
    lines.append("## 统计")
    lines.append("")
    lines.append("| 域 | ADR 数量 |")
    lines.append("|----|----------|")
    total_counted = 0
    for domain_key in DOMAIN_PRIORITY + (["unclassified"] if "unclassified" in domains else []):
        if domain_key not in domains or not domains[domain_key]:
            continue
        label = DOMAIN_LABELS.get(domain_key, f"未分类 ({domain_key})")
        count = len(domains[domain_key])
        lines.append(f"| {label} | {count} |")
        total_counted += count
    if "unclassified" in domains and domains["unclassified"]:
        lines.append(f"| 未分类 | {len(domains['unclassified'])} |")
        total_counted += len(domains['unclassified'])
    lines.append(f"| **总计** | **{total_counted}** |")

    new_content = "\n".join(lines) + "\n"

    if DRY_RUN:
        print(f"\n[DRY-RUN] INDEX.md 将写入 {len(adr_files)} 篇 ADR，{len(domains)} 个域")
        return

    index_path = ADR_DIR / "INDEX.md"
    index_path.write_text(new_content, encoding="utf-8")
    print(f"✅ adr/INDEX.md 已重建: {len(adr_files)} 篇 ADR, {len(domains)} 个域")


def scan_missing_index():
    """扫描缺少 INDEX.md 的目录"""
    # 顶级目录 + 一级子目录（排除 _ 前缀系统目录和 node_modules）
    dirs_to_check = []
    for d in sorted(DOCS.iterdir()):
        if d.name.startswith("_") or d.name.startswith(".") or d.is_file():
            continue
        dirs_to_check.append(d)
        # 一级子目录
        for sub in sorted(d.iterdir()):
            if sub.is_dir() and not sub.name.startswith("_") and not sub.name.startswith(".") and "node_modules" not in sub.parts:
                dirs_to_check.append(sub)

    missing = []
    for d in dirs_to_check:
        has_index = (d / "INDEX.md").exists()
        has_readme = (d / "README.md").exists()
        md_files = list(d.glob("*.md"))
        actual_md = [f for f in md_files if f.name not in ("INDEX.md", "README.md")]
        if not has_index and has_readme and len(actual_md) > 0:
            missing.append((d, len(actual_md)))

    print(f"\n📂 缺少 INDEX.md 的目录:")
    print(f"   总计扫描: {len(dirs_to_check)} 个目录")
    print(f"   缺失 INDEX: {len(missing)} 个目录")
    for d, count in sorted(missing, key=lambda x: -x[1]):
        print(f"   📁 {d.relative_to(DOCS)} ({count} 篇文档)")
    return missing


def create_missing_index():
    """为缺失 INDEX.md 的目录创建基本 INDEX.md"""
    missing = scan_missing_index()

    if DRY_RUN:
        print(f"\n[DRY-RUN] 将创建 {len(missing)} 个 INDEX.md 文件")
        return

    created = 0
    for d, md_count in missing:
        rel = d.relative_to(DOCS)
        module_name = str(rel).replace("\\", "/")

        # 读取 README.md 获取简短描述
        readme_path = d / "README.md"
        description = ""
        if readme_path.exists():
            first_line = readme_path.read_text(encoding="utf-8").strip().split("\n")[0]
            if first_line.startswith("#"):
                description = first_line.lstrip("# ").strip()
            else:
                description = first_line[:100]

        content = f"""# {module_name} — 文档索引

> 模块: {module_name}
> 文档数: {md_count}

| 文档 | 说明 |
|------|------|
"""

        # 列举所有 .md 文件
        for f in sorted(d.glob("*.md")):
            fn = f.name
            if fn in ("INDEX.md", "README.md"):
                continue
            # 取第一行作为简要说明
            brief = ""
            try:
                fc = f.read_text(encoding="utf-8")
                for line in fc.split("\n")[:5]:
                    if line.startswith("#"):
                        brief = line.lstrip("# ").strip()
                        break
            except Exception:
                pass
            if not brief:
                brief = fn.replace(".md", "").replace("-", " ").replace("_", " ")
            content += f"| [{fn}](./{fn}) | {brief[:80]} |\n"

        index_path = d / "INDEX.md"
        index_path.write_text(content, encoding="utf-8")
        print(f"   ✅ 创建: {index_path.relative_to(ROOT)}")
        created += 1

    print(f"\n🎯 共创建 {created} 个 INDEX.md 文件")


def cmd_all():
    """全量执行 Phase A"""
    scan_adrs()
    print("\n" + "=" * 60)
    print("Phase A1: 修复 D-FORMAT 头部")
    print("=" * 60)
    cmd_fix_dformat()

    print("\n" + "=" * 60)
    print("Phase A2: 重建 ADR INDEX")
    print("=" * 60)
    rebuild_adr_index()

    print("\n" + "=" * 60)
    print("Phase A3: 补齐子目录 INDEX.md")
    print("=" * 60)
    create_missing_index()


def main():
    global DRY_RUN
    parser = argparse.ArgumentParser(description="文档全量治理批处理 (ADR-0341)")
    parser.add_argument("command", choices=["scan", "fix-dformat", "rebuild-index", "create-index", "all"])
    parser.add_argument("--dry-run", action="store_true", help="试运行，不实际修改文件")
    args = parser.parse_args()

    DRY_RUN = args.dry_run

    os.chdir(ROOT)

    if args.command == "scan":
        cmd_scan()
        scan_missing_index()
    elif args.command == "fix-dformat":
        cmd_fix_dformat()
    elif args.command == "rebuild-index":
        rebuild_adr_index()
    elif args.command == "create-index":
        create_missing_index()
    elif args.command == "all":
        if args.dry_run:
            print("🏁 试运行模式 — 不修改任何文件\n")
        cmd_all()


if __name__ == "__main__":
    main()
