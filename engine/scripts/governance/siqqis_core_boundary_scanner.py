#!/usr/bin/env python3
"""
siqqis_core_boundary_scanner.py — 扫描主仓，按《SIQQIS_CORE 边界宪章》(docs/platform/SIQQIS_SIQQIS_V090_BOUNDARY_ROOT_CAUSE_PLAN.md §2)
生成五层分类草稿（core / shared / business / data / vendor / gray_zone）。

Usage:
  python scripts/governance/siqqis_core_boundary_scanner.py
  python scripts/governance/siqqis_core_boundary_scanner.py --out data/_governance/siqqis_core_boundary_raw.json

修改前置条件:
- 已读 §2.1 五层分类、§2.2 四面法、§2.3 七条边界红线
- 已读 scripts/governance/check_commercial_release_paths.py 的 classify_path 用法（本脚本复用其语义）

修改约束:
- 归类优先级固定：denylist > AUTO_CORE_MIN (种子反向追 import) > business_kw_hit > commercial_class 辅证 > GRAY
- 不在脚本里硬编码"这个目录是 core"；所有规则从种子入口 / glob / 关键词推出
- 本脚本只产出**草稿** JSON；人工 review → docs/platform/SIQQIS_BOUNDARY_INVENTORY.md → siqqis_core_manifest/*.txt
- 不产生副作用（只读 + 写输出 JSON）
"""

from __future__ import annotations

import argparse
import ast
import json
import subprocess
import sys
from collections import Counter, defaultdict, deque
from fnmatch import fnmatch
from pathlib import Path, PurePosixPath
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# ── 七条边界红线 glob（§2.3）──────────────────────────────
DENYLIST_VENDOR: Tuple[str, ...] = (
    "**/node_modules/**",
    "**/__pycache__/**",
    "**/.pytest_cache/**",
    "**/dist/**",
    "**/build/**",
    "**/.venv/**",
    "**/venv/**",
    "**/.mypy_cache/**",
    "**/.ruff_cache/**",
    "**/*.pyc",
    "**/.cache/**",
    "**/.worktrees/**",
    "**/.git/**",
)
DENYLIST_DATA_EXT: Tuple[str, ...] = (
    "*.mp4",
    "*.mov",
    "*.mkv",
    "*.webm",
    "*.flv",
    "*.avi",
    "*.wav",
    "*.mp3",
    "*.m4a",
    "*.exe",
    "*.dll",
    "*.so",
    "*.dylib",
    "*.tgz",
    "*.tar.gz",
    "*.zip",
)
DENYLIST_NOISE: Tuple[str, ...] = (
    # 根目录截图/调试杂物（顶级 * 只匹配 root 一层，不会误伤 assets/**/*.png）
    "*.jpg",
    "*.jpeg",
    "*.png",
    "*.gif",
    "*.webp",
    "*.log",
    "_tmp_*",
    "_debug_*",
    "_check_*",
    ".tmp_*",
    "tmp_*.txt",
    ".git-msg-*",
    ".git_commit_msg.*",
    ".commit_msg*.txt",
    ".ph.txt",
    ".recon_query*",
    ".trace_tmp.json",
    "acceptance_*.png",
    "screenshot_*.png",
    "verify-*.png",
    "canvas_modal_regression*",
    "dispatch_*.png",
    "debug-*.log",
    "mcp_stderr.log",
    "commit_msg.txt",
    "diagnose_*.py",
    "get_my_ip.bat",
    "node_menu*.jpg",
    "node_right_click.jpg",
    "right_click_menu.jpg",
    "menu_screenshot.jpg",
    "studio_screenshot.jpg",
    "test2_system_status.jpeg",
    "win2_screenshot.jpg",
    "zoomed.jpg",
    "temp_menu_check_screenshot.png",
    "tmp_node_timeline.txt",
    "tmp_r3_events_before.txt",
    "tmp_screenshot_*.png",
    # agent-tools / 调试探针（主仓杂物）
    "agent-tools/**",
    "data/.tmp/**",
    ".tmp_*/**",
    ".p02_server.*",
    ".llm_server.*",
    # 根目录的 Chinese 启动器 / 文案
    "一键*",
    "奴家在这里.bat",
    "幽灵进程杀手.bat",
    "开始测试.txt",
    "测试指南_*.md",
    "Cursor*.bat",
    "OneTake启动器.exe",
    "volcengine-tts-*.tgz",
)
DENYLIST_DATA_DIRS: Tuple[str, ...] = (
    "data/video_center_imports/**",
    "data/editing_projects/**",
    "data/narration_exports/**",
    "data/meiyu/**",
    "data/dazhi/**",
    "data/assets/**",
    "data/_trash/**",
    "data/pipeline_monitor/**",
    "data/e2e_screenshots/**",
    "data/maintenance/**",
    "data/biz_chain_trace.jsonl",
    "output/**",
    "logs/**",
    "tmp/**",
    "data/screenshots/.tmp/**",
    "temp_backup/**",
    "backups/**",
    "artifacts/**",
    "test_reports/**",
    "playwright-report/**",
    "reports/**",
    "_worktrees/**",
    "ab_tests/**",
    "lab/external/**",
    "lab/workflow_executions/**",
    "docs/_cursor_session/**",
    "review_data/**",
    "auth_data/**",
    "auth_data_prod/**",
    "events_data/**",
    "cost_data/**",
    "api_gateway_data/**",
    "metrics_data/**",
    "storage/**",
    "temp_browser_test_report.md",
    "data/screenshots/**",
)

# ── 业务关键词（§1.2 命中表）—— 路径匹配用 ─────────────
BUSINESS_KEYWORDS: Tuple[str, ...] = (
    "editing",
    "canvas",
    "dispatch",
    "meiyu",
    "dazhi",
    "plumber",
    "narration",
    "workflow_studio",
    "creative",
    "review",  # human_review / review_data 都含
    "kling",  # 业务集成
    "veo",  # 业务集成
    "video_center",
    "splitbook",  # 拆书
    "storybook",
)

# 业务关键词顶级包（import 扫描时判断外部业务依赖）
BUSINESS_TOP_PACKAGES: Tuple[str, ...] = (
    "human_review",
    "pipeline",
    "quality_control",
    "api_gateway",
    "creative_storage",
    "review_data",
)

# ── SIQQIS_CORE 核心种子入口（Phase C 反向追 import 的起点）─────
CORE_SEEDS: Tuple[str, ...] = (
    "scripts/agent/agent_router.py",
    "scripts/workspace_init.py",
    "scripts/governance/run_governance_pipeline.py",
    "scripts/governance/siqqis_core_kernel_freshness_scan.py",
    "king_agent_daemon.py",
)

# ── 必进 core 的目录（硬锚）──────────────────────────────
CORE_HARD_ANCHORS: Tuple[str, ...] = (
    "siqqis_core/**",
    "contracts/**",
    ".cursor/rules/**",
    ".cursor/skills/**",
    ".githooks/**",
    "agents/**",  # 专工框架本体 (内部可能混业务专工，Phase 1 先标 core 草稿)
    "scripts/agent/**",
    "scripts/governance/**",
    "scripts/hooks/**",
    "scripts/daemon/**",
    "scripts/model/**",
    "scripts/deploy/**",
    "daemon/**",
    "king_console/**",
    "king_agent_daemon.py",
    "run_launcher.py",
    "run_gateway_server.py",
    "start_health_monitor_worker.py",
    "start_startup_recovery_worker.py",
    "start_video_task_worker.py",
    "start_background_scheduler.py",
    "auth/**",
    "core/**",
    "build_launcher/**",
    "dist_launcher/**",
)

# ── shared 硬锚（基础设施共享层）────────────────────────
SHARED_HARD_ANCHORS: Tuple[str, ...] = (
    "utils/**",
    "database/bridges/**",
    "database/migrations/**",
    "config/**",
    "docs/platform/**",
    "docs/sop/**",
    "schemas/**",
    "contracts/**",
    "observability/**",
    "events/**",
    "deploy/**",
    "models/**",
    "sdk/**",
    "pyproject.toml",
    "requirements.txt",
    "requirements-code-facts.txt",
    "ruff.toml",
    "alembic.ini",
    "docker-compose.yaml",
    "AGENTS.md",
    "README.md",
    "README_QUICK_START.md",
    "RULE.md",
    "LICENSE",
    "NOTICE",
    "SECURITY.md",
    "PROJECT_STRUCTURE.md",
    "CODEBASE_INDEX.md",
    "TROUBLESHOOTING.md",
    "QUICK_FIX_LOGIN_401.md",
    ".gitignore",
    ".gitattributes",
    ".cursorignore",
)

# ── business 硬锚（纯业务域）────────────────────────
BUSINESS_HARD_ANCHORS: Tuple[str, ...] = (
    "human_review/**",
    "pipeline/**",
    "quality_control/**",
    "api_gateway/**",
    "creative_storage/**",
    "agents/business/**",
    "agents/auto_editing_agent/**",
    "agents/meiyu*/**",
    "agents/dazhi*/**",
    "agents/dispatch*/**",
    "agents/plumber*/**",
    "agents/director_*/**",
    "agents/narration*/**",
    "agents/canvas*/**",
    "agents/creative*/**",
    "agents/splitbook*/**",
    ".cursor/rules/business_*.mdc",
    ".cursor/rules/canvas-*.mdc",
    ".cursor/rules/business-*.mdc",
    ".cursor/rules/workflow-studio-*.mdc",
    ".cursor/skills/canvas-*/**",
    "scripts/workflow_studio/**",
    "scripts/creative/**",
    "scripts/canvas/**",
    "scripts/generation/**",
    "scripts/dispatch/**",
    "scripts/narration/**",
    "scripts/editing/**",
    "scripts/meiyu/**",
    "scripts/dazhi/**",
    "scripts/plumber/**",
    "scripts/pipeline/**",
    "scripts/splitbook/**",
    "scripts/review/**",
    "scripts/video/**",
    "scripts/test_scripts/**",
    "scripts/testing/**",
    "scripts/_archive/**",
    "services/**",
    "apps/**",
    "operations/**",
    "prompts/**",
    "prompt_templates/**",
    "assistants/**",
    "third_party/**",
    "tools/**",
    "start_review_server*.py",
    "start_production_server.py",
    "diagnose_login_401.py",
    "create_test_user.bat",
    "setup_test_user.bat",
    "start_all_services.bat",
    "quick_start_production.bat",
    "start_dev_and_test.bat",
    "start_production_one_click.bat",
    "start_production_with_vpn.bat",
    "test_login_and_register.bat",
    "governance_check.bat",
    "ensure-king-daemon-8099.bat",
    "plugin/**",
    "frp/**",
    "nginx/**",
    "optimization/**",
    "assets/**",
    "api_gateway_data/**",
    "api/**",  # api/ 路由多数是业务，v0.2 草稿先全标 business，Phase 1c 人工精修
    "tests/**",  # tests/ 下大量业务测试，先全 business；tests/platform/ 人工提升 shared
)

# ── historical_debt（已知 SIQQIS_CORE 包内的业务混入，留 Phase 4）
HISTORICAL_DEBT_ANCHORS: Tuple[str, ...] = (
    "siqqis_core/src/siqqis_core/human_review/**",
    "siqqis_core/cursor_defaults/skills/canvas-*/**",
    "siqqis_core/cursor_defaults/rules/business_*.mdc",
    "siqqis_core/cursor_defaults/rules/canvas-*.mdc",
)


def _norm(p: str) -> str:
    return (p or "").strip().replace("\\", "/")


def _repo_tracked_files() -> List[str]:
    """git ls-files --cached --others --exclude-standard —— 天然跳 .gitignore"""
    out = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if out.returncode != 0:
        raise RuntimeError(out.stderr.strip() or "git ls-files failed")
    return [_norm(ln) for ln in out.stdout.splitlines() if ln.strip()]


def _match_any(rel: str, patterns: Iterable[str]) -> Optional[str]:
    """命中第一条 glob pattern 即返回 pattern；否则 None。
    同时尝试 PurePosixPath.match 与 fnmatch（前者对 ** 支持更好，后者对 ext 简单情况更友好）。
    """
    p = PurePosixPath(rel)
    for pat in patterns:
        try:
            if p.match(pat):
                return pat
        except ValueError:
            pass
        if fnmatch(rel, pat):
            return pat
    return None


def _has_business_keyword(rel: str) -> Optional[str]:
    low = rel.lower()
    for kw in BUSINESS_KEYWORDS:
        if kw in low:
            return kw
    return None


# ── 商业密级辅证（复用 check_commercial_release_paths）───
def _load_commercial_classifier() -> Any:
    try:
        from scripts.governance.check_commercial_release_paths import (
            classify_path,
            load_manifest,
        )

        mp = ROOT / "scripts" / "governance" / "commercial_release_manifest.json"
        data = load_manifest(mp)
        entries = data.get("entries", [])

        def classify(rel: str) -> Optional[str]:
            cls, _pat, _note = classify_path(entries, rel)
            return cls

        return classify
    except Exception as exc:  # pragma: no cover
        sys.stderr.write(f"[warn] commercial classifier unavailable: {exc}\n")
        return lambda _rel: None


# ── AST import walk（核心最小运行集反向追踪）────────────
def _mod_to_candidate_rels(mod: str) -> List[str]:
    """将 Python 模块名转候选文件相对路径。例如 scripts.agent.agent_router →
    [scripts/agent/agent_router.py, scripts/agent/agent_router/__init__.py]
    """
    parts = mod.split(".")
    base = "/".join(parts)
    return [f"{base}.py", f"{base}/__init__.py"]


def _resolve_relative(rel_from: str, level: int, mod_tail: str) -> List[str]:
    """处理 `from .x.y import z` / `from ..a import b` 这种相对 import."""
    parts = rel_from.split("/")
    parts = parts[:-1]  # 去掉文件名本身 → 所在包目录
    if level > 0:
        if level > len(parts):
            return []
        parts = parts[: len(parts) - (level - 1)]
    tail_parts = [p for p in mod_tail.split(".") if p] if mod_tail else []
    base = "/".join(parts + tail_parts)
    if not base:
        return []
    return [f"{base}.py", f"{base}/__init__.py"]


def _walk_core_min(all_files: Set[str]) -> Tuple[Set[str], List[str]]:
    """BFS 从 CORE_SEEDS 出发走 AST import 边，得到最小运行集。
    返回 (可达文件集合, unresolved 列表)。
    """
    reached: Set[str] = set()
    unresolved: List[str] = []
    queue: deque[str] = deque()
    for seed in CORE_SEEDS:
        if seed in all_files:
            queue.append(seed)
            reached.add(seed)
        else:
            unresolved.append(f"seed_missing:{seed}")

    def _try_resolve(cands: List[str]) -> Optional[str]:
        for c in cands:
            if c in all_files:
                return c
        return None

    max_files = 20000
    while queue and len(reached) < max_files:
        cur = queue.popleft()
        if not cur.endswith(".py"):
            continue
        try:
            src = (ROOT / cur).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        try:
            tree = ast.parse(src)
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for n in node.names:
                    cands = _mod_to_candidate_rels(n.name)
                    hit = _try_resolve(cands)
                    if hit and hit not in reached:
                        reached.add(hit)
                        queue.append(hit)
            elif isinstance(node, ast.ImportFrom):
                level = node.level or 0
                mod = node.module or ""
                if level > 0:
                    rel_cands = _resolve_relative(cur, level, mod)
                else:
                    rel_cands = _mod_to_candidate_rels(mod) if mod else []
                hit = _try_resolve(rel_cands)
                if hit and hit not in reached:
                    reached.add(hit)
                    queue.append(hit)
                # 也追每个被 import 的名字 (from mod import A, B → mod.A / mod.B)
                if mod and level == 0:
                    for n in node.names:
                        sub = f"{mod}.{n.name}"
                        hit2 = _try_resolve(_mod_to_candidate_rels(sub))
                        if hit2 and hit2 not in reached:
                            reached.add(hit2)
                            queue.append(hit2)
    return reached, unresolved


def _scan_business_imports(rel: str) -> List[str]:
    """检查该 Python 文件是否 import 了业务顶级包，返回命中的包名列表。"""
    if not rel.endswith(".py"):
        return []
    try:
        src = (ROOT / rel).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return []
    hits: List[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for n in node.names:
                top = n.name.split(".")[0]
                if top in BUSINESS_TOP_PACKAGES and top not in hits:
                    hits.append(top)
        elif isinstance(node, ast.ImportFrom):
            if node.module and (node.level or 0) == 0:
                top = node.module.split(".")[0]
                if top in BUSINESS_TOP_PACKAGES and top not in hits:
                    hits.append(top)
    return hits


# ── 红线判定 ─────────────────────────────────────────
def _denylist_layer(rel: str) -> Optional[Tuple[str, str, str]]:
    """返回 (layer, matched_pattern, sub_kind) 或 None。vendor / data / noise."""
    m = _match_any(rel, DENYLIST_VENDOR)
    if m:
        return "vendor", m, "vendor_ext"
    m = _match_any(rel, DENYLIST_DATA_EXT)
    if m:
        # *.exe / *.dll 等二进制归 vendor；*.mp4 等媒体归 data
        if any(m.endswith(x) for x in (".exe", ".dll", ".so", ".dylib", ".tgz", ".tar.gz", ".zip")):
            return "vendor", m, "binary_ext"
        return "data", m, "media_ext"
    m = _match_any(rel, DENYLIST_DATA_DIRS)
    if m:
        return "data", m, "data_dir"
    m = _match_any(rel, DENYLIST_NOISE)
    if m:
        return "noise", m, "noise"
    return None


def _core_hard_anchor_hit(rel: str) -> Optional[str]:
    return _match_any(rel, CORE_HARD_ANCHORS)


def _shared_hard_anchor_hit(rel: str) -> Optional[str]:
    return _match_any(rel, SHARED_HARD_ANCHORS)


def _business_hard_anchor_hit(rel: str) -> Optional[str]:
    return _match_any(rel, BUSINESS_HARD_ANCHORS)


def _historical_debt_hit(rel: str) -> Optional[str]:
    return _match_any(rel, HISTORICAL_DEBT_ANCHORS)


# ── 主流程 ────────────────────────────────────────────
def scan(out_path: Path) -> Dict[str, Any]:
    all_files = _repo_tracked_files()
    files_set: Set[str] = set(all_files)
    sys.stderr.write(f"[scan] tracked files: {len(all_files)}\n")

    # Phase C · 最小运行集（核心种子反向追 import）
    core_min, unresolved = _walk_core_min(files_set)
    sys.stderr.write(f"[scan] AUTO_CORE_MIN reached: {len(core_min)}\n")

    commercial_class = _load_commercial_classifier()

    records: List[Dict[str, Any]] = []
    layer_counter: Counter = Counter()
    layer_size: Counter = Counter()
    byte_total = 0

    for rel in all_files:
        full = ROOT / rel
        try:
            size = full.stat().st_size if full.is_file() else 0
        except OSError:
            size = 0
        byte_total += size

        layer: str
        evidence: Dict[str, Any] = {}

        # 判定优先级：
        # 0. historical_debt（siqqis_core 包本体内的已知业务债）—— 最优先标红
        # 1. denylist（vendor / data / noise）—— 永不进包
        # 2. business 硬锚（含 .cursor/rules/business_* / agents/business/* / api/ 等）
        # 3. core 硬锚（SIQQIS_CORE 专有）
        # 4. shared 硬锚（基础设施共享）
        # 5. AUTO_CORE_MIN 反向追到的 python 文件 → core
        # 6. 业务关键词命中 → business
        # 7. 余下 gray_zone
        debt = _historical_debt_hit(rel)
        if debt:
            layer = "historical_debt"
            evidence["historical_debt_anchor"] = debt
        else:
            deny = _denylist_layer(rel)
            if deny:
                layer = deny[0]
                evidence["denylist_pattern"] = deny[1]
                evidence["denylist_kind"] = deny[2]
            elif (banchor := _business_hard_anchor_hit(rel)) is not None:
                layer = "business"
                evidence["business_anchor"] = banchor
            elif (anchor := _core_hard_anchor_hit(rel)) is not None:
                layer = "core"
                evidence["core_anchor"] = anchor
                kw = _has_business_keyword(rel)
                if kw:
                    evidence["conflict_business_kw"] = kw
                    layer = "gray_core_business_kw"
            elif (sanchor := _shared_hard_anchor_hit(rel)) is not None:
                layer = "shared"
                evidence["shared_anchor"] = sanchor
            elif rel in core_min:
                layer = "core"
                evidence["auto_core_min"] = True
                kw = _has_business_keyword(rel)
                if kw:
                    evidence["conflict_business_kw"] = kw
                    layer = "gray_core_business_kw"
            elif (kw := _has_business_keyword(rel)) is not None:
                layer = "business"
                evidence["business_keyword"] = kw
            else:
                layer = "gray_zone"

        # 补充：commercial_class 辅证
        cls = commercial_class(rel)
        if cls is not None:
            evidence["commercial_class"] = cls

        # 补充：Python 业务 import 命中
        if rel.endswith(".py") and layer in ("core", "shared", "gray_zone", "gray_core_business_kw"):
            biz_imports = _scan_business_imports(rel)
            if biz_imports:
                evidence["business_imports"] = biz_imports
                if layer == "core":
                    layer = "gray_core_imports_business"
                elif layer == "shared":
                    layer = "gray_shared_imports_business"

        layer_counter[layer] += 1
        layer_size[layer] += size
        records.append(
            {
                "path": rel,
                "size": size,
                "layer": layer,
                "evidence": evidence,
            }
        )

    summary = {
        "scan_version": "v0.1",
        "root": str(ROOT),
        "total_files": len(all_files),
        "total_bytes": byte_total,
        "total_mb": round(byte_total / (1024 * 1024), 2),
        "layer_histogram": dict(layer_counter),
        "layer_bytes_mb": {k: round(v / (1024 * 1024), 2) for k, v in layer_size.items()},
        "core_min_seeds": list(CORE_SEEDS),
        "core_min_reached": len(core_min),
        "unresolved_seeds": unresolved,
        "denylist_vendor_patterns": list(DENYLIST_VENDOR),
        "denylist_data_ext_patterns": list(DENYLIST_DATA_EXT),
        "denylist_data_dir_patterns": list(DENYLIST_DATA_DIRS),
        "denylist_noise_patterns": list(DENYLIST_NOISE),
        "business_keywords": list(BUSINESS_KEYWORDS),
        "business_top_packages": list(BUSINESS_TOP_PACKAGES),
        "core_hard_anchors": list(CORE_HARD_ANCHORS),
        "shared_hard_anchors": list(SHARED_HARD_ANCHORS),
        "business_hard_anchors": list(BUSINESS_HARD_ANCHORS),
        "historical_debt_anchors": list(HISTORICAL_DEBT_ANCHORS),
    }

    # 产出 JSON
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(
            {"summary": summary, "records": records},
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    return summary


def _print_summary(summary: Dict[str, Any]) -> None:
    print(f"# siqqis_core_boundary_scan {summary['scan_version']}")
    print(f"# total: {summary['total_files']} files / {summary['total_mb']} MB")
    print(f"# core_min reached: {summary['core_min_reached']}")
    print("# layer histogram:")
    for layer, cnt in sorted(summary["layer_histogram"].items(), key=lambda kv: -kv[1]):
        mb = summary["layer_bytes_mb"].get(layer, 0)
        print(f"    {layer:35s} {cnt:>6d} files   {mb:>9.2f} MB")


def main() -> int:
    ap = argparse.ArgumentParser(description="SIQQIS_CORE boundary scanner (v0.1)")
    ap.add_argument(
        "--out",
        type=Path,
        default=ROOT / "data" / "_governance" / "siqqis_core_boundary_raw.json",
        help="Output JSON path (default: data/_governance/siqqis_core_boundary_raw.json)",
    )
    args = ap.parse_args()

    summary = scan(args.out)
    _print_summary(summary)
    print(f"\nraw JSON → {args.out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
