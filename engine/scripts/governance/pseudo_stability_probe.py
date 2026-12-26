"""
声明漂移 / 假稳识别探针 — declaration vs reality drift detection.

输出: data/governance/pseudo_stability_report.json
用法:
    python scripts/governance/pseudo_stability_probe.py
    python scripts/governance/pseudo_stability_probe.py --json
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

REPORT_PATH = _ROOT / "data" / "governance" / "pseudo_stability_report.json"
MANIFEST_PATH = _ROOT / "config" / "capability_manifest.json"

__siqqis_core_manifest__ = {
    "dimension": "verification",
    "domain": "declaration_drift",
    "capabilities": [
        {
            "id": "pseudo_stability_probe",
            "type": "script",
            "tier": "core",
            "health_probe": {"method": "file_exists", "target": "scripts/governance/pseudo_stability_probe.py"},
            "upstream": [
                "config/capability_manifest.json",
                "scripts/agent/capability_scanner.py",
                "data/governance/latest_check.json",
                ".cursor/rules/",
            ],
            "downstream": [
                "data/governance/pseudo_stability_report.json",
                "scripts/governance/governance_health_check.py",
            ],
            "sop_ref": "docs/sop/SYSTEM_SELF_HEAL_SOP.md#g6",
            "adr_trace": "ORDER-STARMAP-OPS-001",
            "notes": "读 scanner 产物 + 运行态快照 · 输出伪稳检测报告 · 喂给 governance_health_check",
        }
    ],
}

# C1: 仅白名单内的「运行态」快照（避免把大量历史/分析类 json 标成假稳）
C1_WHITELIST_RELPATHS: tuple[str, ...] = (
    "data/governance/cerebellum_health.json",
    "data/governance/latest_check.json",
    "data/governance/kernel_judgment.json",
    "data/king_evolution/heartbeat.json",
    "data/king_evolution/subconscious_runtime.json",
    "data/context_cache/cognitive_brief.json",
    # Phase 4.2 · session_mind L0 导航层（R1: 不造评估中枢，纳入已有探针即可）
    "data/session_context/active_snapshot.json",
)

# 文件名 -> 建议 TTL（分钟）
TTL_MINUTES_BY_BASENAME: dict[str, int] = {
    "heartbeat.json": 20,
    # ADR-0380 W2：退役 main_service_heartbeat.json 的 TTL 登记 —— 一个「查伪稳定」的探针自己登记一个永不存在的对象，
    # 就是本工具要消灭的那类病。
    "subconscious_runtime.json": 35,
    "cognitive_brief.json": 15,
    "cerebellum_health.json": 120,
    "latest_check.json": 240,
    "kernel_judgment.json": 120,
    # Phase 4.2 · session_mind 节流刷新周期 5min；TTL 按 "3× 周期" 经验值给 15min，
    # 与 snapshot 的 fresh(≤ 180s) / aging(≤ 900s) / stale(> 900s) 对齐
    "active_snapshot.json": 15,
}
DEFAULT_TTL_MIN = 60

_TIME_FIELDS = ("generated_at", "updated_at", "timestamp", "ts", "last_scan", "last_check")

_LINK_RE = re.compile(r"\[([^\]]*)\]\(([^)]+)\)")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _parse_iso(s: str | None) -> datetime | None:
    if not s or not isinstance(s, str):
        return None
    t = s.strip()
    if t.endswith("Z"):
        t = t[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(t)
    except Exception:
        return None


def _minutes_since(dt: datetime) -> float:
    now = datetime.now(timezone.utc)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return (now - dt).total_seconds() / 60.0


def _best_time_from_json(data: Any) -> datetime | None:
    if not isinstance(data, dict):
        return None
    for k in _TIME_FIELDS:
        if k in data:
            p = _parse_iso(str(data[k])) if data[k] is not None else None
            if p:
                return p
    # nested e.g. checks[0].timestamp
    if "checks" in data and isinstance(data["checks"], list) and data["checks"]:
        first = data["checks"][0]
        if isinstance(first, dict):
            for k in _TIME_FIELDS:
                if k in first:
                    p = _parse_iso(str(first[k]))
                    if p:
                        return p
    return None


def _drift(
    drift_id: str,
    category: str,
    declaration: dict[str, Any],
    reality: dict[str, Any],
    gap: dict[str, Any],
    severity: str,
    remediation_hint: str = "",
) -> dict[str, Any]:
    ts = _now_iso()
    return {
        "drift_id": drift_id,
        "category": category,
        "declaration": declaration,
        "reality": reality,
        "gap": gap,
        "severity": severity,
        "first_seen": ts,
        "last_seen": ts,
        "hits": 1,
        "remediation_hint": remediation_hint,
    }


def check_c1_snapshot_freshness() -> list[dict[str, Any]]:
    """C1: 白名单内运行态 JSON 相对 TTL 过期（以文件内容为优先，否则 mtime）。"""
    out: list[dict[str, Any]] = []
    for rel in C1_WHITELIST_RELPATHS:
        path = _ROOT / rel.replace("/", os.sep)
        if not path.is_file():
            continue
        try:
            raw = path.read_text(encoding="utf-8", errors="replace")
            data = json.loads(raw)
        except Exception:
            continue
        # 2026-09-19：跳过冷根 seed 占位（_hot_root_pointer 协议）——真实快照在热根
        # 由 daemon 持续写，占位文件设计内不更新；不跳则每轮制造假 high（冷热双根陷阱家族）。
        if isinstance(data, dict) and data.get("_hot_root_pointer"):
            continue
        decl_dt = _best_time_from_json(data)
        if decl_dt is None:
            try:
                mtime = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)
                decl_dt = mtime
            except Exception:
                continue
        ttl = TTL_MINUTES_BY_BASENAME.get(path.name, DEFAULT_TTL_MIN)
        age_min = _minutes_since(decl_dt)
        if age_min > ttl:
            out.append(
                _drift(
                    drift_id=f"C1_stale::{rel}",
                    category="C1_snapshot_freshness",
                    declaration={"source": rel, "field": "embedded_or_mtime"},
                    reality={"source": "age_minutes", "value": round(age_min, 1)},
                    gap={"type": "ttl_exceeded", "threshold_min": ttl, "actual_min": round(age_min, 1)},
                    severity="warn" if age_min < ttl * 3 else "high",
                    remediation_hint="刷新生成该快照的管线或降低 TTL 阈值（见 SSOT）",
                )
            )
    return out


def check_c2_checker_ast_gap() -> list[dict[str, Any]]:
    """C2: *_checker.py 使用 AST 查函数但未处理 importlib 门面（启发式）。"""
    out: list[dict[str, Any]] = []
    for path in (_ROOT / "scripts").rglob("*_checker.py"):
        rel = path.relative_to(_ROOT).as_posix()
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if "importlib.import_module" in text or "importlib.import_module" in text:
            continue
        if "FunctionDef" not in text and "functiondef" not in text.lower():
            continue
        if "ast.walk" not in text and "ast.parse" not in text:
            continue
        # 已处理 ImportFrom / facade 的 checker 跳过
        if "ImportFrom" in text and "importlib" in text:
            continue
        out.append(
            _drift(
                drift_id=f"C2_checker_pattern::{rel}",
                category="C2_checker_ast_gap",
                declaration={"source": rel, "field": "static_analysis_scope"},
                reality={"source": "heuristic", "value": "no_importlib_facade_handling"},
                gap={"type": "semantic_gap", "detail": "AST 函数扫描可能误报门面 re-export"},
                severity="info",
                remediation_hint="为 facade 增加 importlib 穿透或文档声明 scan_pattern（见规则 pseudo-stability）",
            )
        )
    return out


def _windows_python_commandlines() -> list[str]:
    if os.name != "nt":
        try:
            out = subprocess.run(
                ["ps", "-eo", "args="],
                capture_output=True,
                text=True,
                timeout=30,
                encoding="utf-8",
                errors="replace",
            )
            if out.returncode != 0:
                return []
            return [ln for ln in out.stdout.splitlines() if "python" in ln.lower()]
        except Exception:
            return []
    ps_cmd = "(Get-CimInstance Win32_Process -Filter \"Name='python.exe'\").CommandLine"
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_cmd],
            capture_output=True,
            text=True,
            timeout=45,
            encoding="utf-8",
            errors="replace",
        )
        if proc.returncode != 0:
            return []
        return [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]
    except Exception:
        return []


def check_c3_worker_duplicate() -> list[dict[str, Any]]:
    """C3: 同一 worker 入口在 OS 层面多实例。"""
    out: list[dict[str, Any]] = []
    lines = _windows_python_commandlines()
    # 指纹：模块路径中含 start_ 且含 worker / 常见入口
    key_counts: dict[str, int] = {}
    key_lines: dict[str, str] = {}
    for ln in lines:
        low = ln.lower()
        if "start_" not in low:
            continue
        # 归一：取 scripts/... 或 -m 模块段
        m = re.search(r"([\w/\\]+\.py)", ln.replace("\\", "/"))
        key = m.group(1) if m else ln[:200]
        if "worker" not in low and "scheduler" not in low and "recovery" not in low:
            continue
        key_counts[key] = key_counts.get(key, 0) + 1
        key_lines.setdefault(key, ln[:300])

    for key, cnt in key_counts.items():
        if cnt > 1:
            out.append(
                _drift(
                    drift_id=f"C3_dup_worker::{key[:80]}",
                    category="C3_process_dedup",
                    declaration={"source": "worker_manager", "field": "expected_single_instance"},
                    reality={"source": "os_process", "value": cnt},
                    gap={"type": "duplicate_instances", "count": cnt},
                    severity="high",
                    remediation_hint="检查启动脚本是否重复拉起；保留单实例或显式多实例策略",
                )
            )
    return out


def check_c4_routes_not_in_manifest() -> list[dict[str, Any]]:
    """C4: 代码注册路由未出现在 manifest（复用 blind_spot 路由抽取）。"""
    from scripts.governance.blind_spot_probe import _extract_registered_routes

    out: list[dict[str, Any]] = []
    code_routes = _extract_registered_routes()
    manifest_ids: set[str] = set()
    manifest_files: set[str] = set()
    manifest_text = ""
    if MANIFEST_PATH.exists():
        try:
            manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
            for dim in manifest.get("dimensions", {}).values():
                for cap in dim.get("capabilities", []):
                    cid = cap.get("id", "")
                    if cid:
                        manifest_ids.add(cid)
                    cf = cap.get("file", "")
                    if cf:
                        manifest_files.add(cf)
            manifest_text = MANIFEST_PATH.read_text(encoding="utf-8", errors="replace")
        except Exception:
            pass

    # 按 source_file 聚合：每个文件一条 drift，避免把 N 条兄弟路由算成 N 条 drift
    by_file: dict[str, list[str]] = {}
    for route, source_file in code_routes.items():
        route_stem = route.strip("/").replace("/", "_").replace("-", "_")
        if source_file in manifest_files or route_stem in manifest_ids:
            continue
        if source_file in manifest_text:
            continue
        by_file.setdefault(source_file, []).append(route)

    for source_file, routes in by_file.items():
        routes_sorted = sorted(routes)
        sample = routes_sorted[:3]
        out.append(
            _drift(
                drift_id=f"C4_file::{source_file}",
                category="C4_code_not_in_manifest",
                declaration={"source": source_file, "field": "registered_routes"},
                reality={"source": "capability_manifest.json", "value": "unlisted"},
                gap={
                    "type": "manifest_gap",
                    "route_count": len(routes_sorted),
                    "route_sample": sample,
                },
                severity="warn" if len(routes_sorted) >= 5 else "info",
                remediation_hint="在 config/capability_manifest.json 将该文件登记为 capability（一个 file 一条即可）",
            )
        )
    return out


def check_c5_manifest_missing_files() -> list[dict[str, Any]]:
    """C5: manifest 声明 file 但仓库内不存在。"""
    out: list[dict[str, Any]] = []
    if not MANIFEST_PATH.exists():
        return out
    try:
        manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    except Exception:
        return out
    for dim_name, dim in (manifest.get("dimensions") or {}).items():
        for cap in dim.get("capabilities", []) or []:
            fp = cap.get("file") or ""
            cid = cap.get("id") or ""
            if not fp:
                continue
            p = _ROOT / fp.replace("\\", "/")
            if not p.is_file():
                out.append(
                    _drift(
                        drift_id=f"C5_missing_file::{cid or fp}",
                        category="C5_manifest_missing_impl",
                        declaration={"source": "config/capability_manifest.json", "capability_id": cid},
                        reality={"source": "filesystem", "value": "missing"},
                        gap={"type": "missing_file", "expected": fp, "dimension": dim_name},
                        severity="high",
                        remediation_hint="补齐文件或从 manifest 移除条目",
                    )
                )
    return out


def _rule_always_apply_false(path: Path) -> bool | None:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    m = re.search(r"alwaysApply:\s*(\S+)", text)
    if not m:
        return None
    return m.group(1).strip().lower() == "false"


def check_c6_rules_unreferenced() -> list[dict[str, Any]]:
    """C6: alwaysApply:false 规则在 skills/agent 中无引用（启发式，带白名单）。"""
    out: list[dict[str, Any]] = []
    rules_dir = _ROOT / ".cursor" / "rules"
    if not rules_dir.exists():
        return out

    # 白名单：语义上「待命」或被 hook/gate/skill 隐式消费的规则族
    whitelist_substrings = (
        "auto-distilled",
        "opus-spot-check",
        "night-governance",
        "subconscious",
        "workspace-anchor",
        "canvas-",
        "debug-",
        "dev-",
        "daemon-",
        "git-",
        "governance-",
        "conflict-",
        "pipeline-",
        "party-building",
        "pin-",
        "state-sovereignty",
        "session-context",
        "cursor-session",
        "meta-rule",
        "persona",
        "self-description",
        "task-acceptance",
        "execution-mode",
        "feature-fullstack",
        "deploy-",
        "doc-read",
        "database-",
        "browser-debug",
        "ui-design",
        "windows-shell",
        "siqqis_core-boundary",
        "code-hygiene",
        "global-retro",
    )

    # 2026-09-21 P0-2 蜕皮清淤：已命名级核实的「待命教义规则」——alwaysApply:false 的
    # 纪律/契约/协议族教义由 rule 引擎触发条件消费，不依赖 corpus 引用存活；
    # C6 的「名字未被语料引用」判据对这族是假阳性。新教义规则加入本清单，勿改判据；
    # 真正的活性裁决归 Molt Gate（SIQQIS_CYBER_MOLT_PLAN_20260921 P1-1）的 decay 评审。
    standby_doctrine_rules = {
        "browser-mcp-specialist-discipline",
        "d-format-v3-spec",
        "data-contract-smoke",
        "siqqis-performance-discipline",
        "dispatch-paused-input-data-contract",
        "editing-board-static-hygiene",
        "effect-disposer-discipline",
        "engine-definition",
        "execution-engine-standalone",
        "fanout-identity-ssot",
        "first-principle-before-design",
        "half-price-window-strategy",
        "kg-wenpu-protocol",
        "parallel-vs-serial-tool-calls",
        "paused-recovery-decision-tree",
        "perf-web-frontend",
        "product-philosophy",
        "restart-domain-discipline",
        "runtime-smoke-over-import-check",
        "server-pulse-discipline",
        "smoke-data-isolation",
        "starmap-projection-multinode",
        "taichi-arbitrary-node-restart",
        "tdd-discipline",
        "thinking-framework-index",
        "tune-params-preserve",
        "vite-base-url-discipline",
    }

    # 聚合可搜索语料（截断防过大），覆盖：skills + scripts/agent + scripts/governance
    # + docs/platform（SOP/SSOT 可能仅在文档中引用规则）+ 其它规则自身的 description/relates
    corpus_roots = [
        _ROOT / ".cursor" / "skills",
        _ROOT / "scripts" / "agent",
        _ROOT / "scripts" / "governance",
        _ROOT / "docs" / "platform",
    ]
    corpus = ""
    for root in corpus_roots:
        if root.exists():
            for py in list(root.rglob("*.py"))[:400]:
                try:
                    corpus += py.read_text(encoding="utf-8", errors="replace")[:8000]
                except OSError:
                    continue
            for md in list(root.rglob("*.md"))[:300]:
                try:
                    corpus += md.read_text(encoding="utf-8", errors="replace")[:4000]
                except OSError:
                    continue
    # 规则自引用（其它 .mdc 的 description / relates 段）
    for other_mdc in rules_dir.glob("*.mdc"):
        try:
            corpus += other_mdc.read_text(encoding="utf-8", errors="replace")[:3000]
        except OSError:
            continue

    for mdc in sorted(rules_dir.glob("*.mdc")):
        stem = mdc.stem
        if any(w in stem.lower() for w in whitelist_substrings):
            continue
        if stem in standby_doctrine_rules:
            continue
        aa = _rule_always_apply_false(mdc)
        if aa is not True:
            continue
        if stem in corpus or stem.replace("-", "_") in corpus:
            continue
        out.append(
            _drift(
                drift_id=f"C6_rule_idle::{stem}",
                category="C6_rule_unreferenced",
                declaration={"source": mdc.relative_to(_ROOT).as_posix(), "field": "alwaysApply"},
                reality={"source": "repo_corpus_sample", "value": "no_token_match"},
                gap={"type": "possible_idle_rule", "rule_stem": stem},
                severity="info",
                remediation_hint="若规则为待命态可忽略；否则在 skill 或 hook 中显式引用",
            )
        )
    return out


def check_c7_ssot_broken_links() -> list[dict[str, Any]]:
    """C7: docs/platform 与 .cursor/rules 内相对 markdown 链接断裂。"""
    out: list[dict[str, Any]] = []
    roots = [_ROOT / "docs" / "platform", _ROOT / ".cursor" / "rules"]
    for base in roots:
        if not base.exists():
            continue
        for md_path in base.rglob("*.md"):
            _scan_md_links(md_path, out)
        for mdc_path in base.rglob("*.mdc"):
            _scan_md_links(mdc_path, out)
    return out[:80]


_C7_SKIP_SUBSTR = ("/drafts/", "/legacy/", "/archive/", "/retro/")


def _scan_md_links(path: Path, out: list[dict[str, Any]]) -> None:
    rel_src = path.relative_to(_ROOT).as_posix()
    if any(s in rel_src for s in _C7_SKIP_SUBSTR):
        return
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return
    rel_base = path.parent
    seen_in_file: set[str] = set()
    for m in _LINK_RE.finditer(text):
        target = m.group(2).strip()
        if not target or target.startswith("#"):
            continue
        if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", target):
            continue
        target = target.split("#", 1)[0].strip()
        # 行号锚（path.py:77）不属于路径：剥后再判存在性（文件在=链活，行号失效≠断链）。
        # 2026-09-21 P0-2 实测：带行号的代码引用曾被整串当路径判 → 全量假阳性断链。
        target = re.sub(r":\d+$", "", target).strip()
        if not target:
            continue
        # 排除畸形 target：含空白/管道/换行（表格里链接被截断）
        if any(ch in target for ch in (" ", "\t", "\n", "|")):
            continue
        # 排除纯 UUID / 非路径样（transcript id 等）
        if re.fullmatch(r"[0-9a-fA-F-]{32,}", target):
            continue
        if "/" not in target and "." not in target:
            continue
        # 候选解析：先尝试相对 md 父目录；若不存在再尝试仓库根（大量 brief/SOP 用根相对）
        candidate_rel = (rel_base / target).resolve()
        candidate_root = (_ROOT / target).resolve()
        exists = candidate_rel.is_file() or candidate_root.is_file()
        if exists:
            continue
        # 两种候选都必须在仓库内才视为漂移
        in_repo = False
        for cand in (candidate_rel, candidate_root):
            try:
                cand.relative_to(_ROOT)
                in_repo = True
                break
            except ValueError:
                continue
        if not in_repo:
            continue
        if target in seen_in_file:
            continue
        seen_in_file.add(target)
        out.append(
            _drift(
                drift_id=f"C7_link::{rel_src}->{target[:80]}",
                category="C7_ssot_broken_link",
                declaration={"source": rel_src, "markdown_link": target},
                reality={"source": "filesystem", "value": "missing"},
                gap={"type": "broken_relative_link"},
                severity="info",
                remediation_hint="修正链接或补全目标文件（已同时按 md 相对与仓库根解析）",
            )
        )


def check_c8_score_layer_mismatch() -> list[dict[str, Any]]:
    """C8: governance 总分高但小脑层成功率低。"""
    out: list[dict[str, Any]] = []
    latest_path = _ROOT / "data" / "governance" / "latest_check.json"
    ch_path = _ROOT / "data" / "governance" / "cerebellum_health.json"
    if not latest_path.exists() or not ch_path.exists():
        return out
    try:
        latest = json.loads(latest_path.read_text(encoding="utf-8"))
        ch = json.loads(ch_path.read_text(encoding="utf-8"))
    except Exception:
        return out
    score = int(latest.get("governance_score") or 0)
    if score < 85:
        return out
    for layer, data in (ch.get("layers") or {}).items():
        if not isinstance(data, dict):
            continue
        n = int(data.get("n") or 0)
        sr = data.get("success_rate")
        if n <= 0 or sr is None:
            continue
        if float(sr) < 0.5:
            out.append(
                _drift(
                    drift_id=f"C8_layer_low::{layer}",
                    category="C8_score_layer_mismatch",
                    declaration={"source": "data/governance/latest_check.json", "governance_score": score},
                    reality={"source": "data/governance/cerebellum_health.json", "layer": layer, "success_rate": sr},
                    gap={"type": "top_score_bottom_layer_fail", "threshold_sr": 0.5},
                    severity="high",
                    remediation_hint="排查该层模型/密钥/网络；勿仅依赖 governance 总分",
                )
            )
    return out


def _normalize_path(raw: str) -> str:
    """归一化路径：UNC / 本地绝对 / 相对 → 统一小写 basename 或相对路径。"""
    p = raw.replace("\\", "/")
    # UNC: <NAS>/<业务仓>/data/... → data/...
    if "//" in p:
        parts = p.split("/")
        # 找 OneTakeMVP 之后的部分
        for i, seg in enumerate(parts):
            if seg.lower() == "onetakemvp" and i + 1 < len(parts):
                p = "/".join(parts[i + 1:])
                break
    # 本地绝对: <业务仓>/data/... → data/...
    elif ":/" in p:
        m = re.search(r"OneTakeMVP/(.+)", p, re.IGNORECASE)
        if m:
            p = m.group(1)
    return p.lower()


# C9 降级白名单：这些文件在多窗口开发下天然被并发写入，
# 只报 1 条 info 级汇总，不做 O(n²) PID 配对爆炸。
C9_SNAPSHOT_ALLOWLIST: set[str] = {
    "latest_check.json",
    "pseudo_stability_report.json",
    # 2026-09-19：09-06 ADR-0376 把 quick 拆为独立产物时漏登记此白名单——
    # latest_quick_check.json 同属「最新检查公报」语义（last-writer-wins 即设计，
    # 且 _health_main 已有互斥锁保护写+读回周期）。112 条形式 high 假警报根治。
    "latest_quick_check.json",
}


def check_c9_concurrent_writer() -> list[dict[str, Any]]:
    """C9: NAS 共享快照的无锁并发覆写（C1 子类）。

    扫 logs/governance/latest_check_writers.jsonl（战三装置输出），
    检出同一 path 在 window_sec 内被多个 pid/writer_id 以不同 sha1 覆盖。

    注：本探针受"装置覆盖率"限制——长驻 daemon 不 hot-reload trace 装置，
    因此低命中并非阴性证明；见 SSOT v1.1 §3.2 C9 注脚。

    2026-05-26 修根因：
    - 路径归一化（UNC/本地/相对合并）
    - 快照文件白名单降级（latest_check.json 等只报 1 条 info）
    - 只扫最近 7 天，避免历史累积组合爆炸
    """
    out: list[dict[str, Any]] = []
    trace_path = _ROOT / "logs" / "governance" / "latest_check_writers.jsonl"
    if not trace_path.exists():
        return out

    entries: list[dict[str, Any]] = []
    try:
        for raw in trace_path.read_text(encoding="utf-8", errors="replace").splitlines():
            raw = raw.strip()
            if not raw:
                continue
            try:
                obj = json.loads(raw)
            except json.JSONDecodeError:
                continue
            at = _parse_iso(obj.get("at"))
            if at is None:
                continue
            obj["_at_dt"] = at
            entries.append(obj)
    except Exception:
        return out

    if len(entries) < 2:
        return out

    entries.sort(key=lambda x: x["_at_dt"])

    # 只扫最近 7 天
    cutoff = entries[-1]["_at_dt"] - timedelta(days=7)
    entries = [e for e in entries if e["_at_dt"] >= cutoff]

    window_sec = 60

    from collections import defaultdict

    by_path: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for e in entries:
        norm = _normalize_path(str(e.get("path", "<unknown>")))
        by_path[norm].append(e)

    seen_drift_ids: set[str] = set()
    for path, arr in by_path.items():
        basename = Path(path).name

        # 快照白名单：汇总 1 条 info，不做 O(n²) 配对
        if basename in C9_SNAPSHOT_ALLOWLIST:
            unique_pids = set(e.get("pid") for e in arr)
            if len(unique_pids) > 1:
                out.append(
                    _drift(
                        drift_id=f"C9_concurrent::{basename}::multi_writer_summary",
                        category="C9_concurrent_writer",
                        declaration={"source": "latest_check_writers.jsonl", "path": path},
                        reality={
                            "unique_pids": len(unique_pids),
                            "entry_count": len(arr),
                            "note": "snapshot file — expected multi-window writes",
                        },
                        gap={
                            "type": "last_writer_wins",
                            "info_only": True,
                        },
                        severity="info",
                        remediation_hint="known multi-window snapshot; no action needed",
                    )
                )
            continue

        n = len(arr)
        for i in range(n):
            e1 = arr[i]
            t1 = e1["_at_dt"]
            for j in range(i + 1, n):
                e2 = arr[j]
                t2 = e2["_at_dt"]
                delta = (t2 - t1).total_seconds()
                if delta > window_sec:
                    break
                same_writer = e1.get("writer_id") == e2.get("writer_id")
                same_pid = e1.get("pid") == e2.get("pid")
                same_sha = e1.get("sha1") == e2.get("sha1")
                if same_writer and same_pid and same_sha:
                    continue
                drift_key = f"C9_concurrent::{basename}::{e1.get('pid')}-{e2.get('pid')}"
                if drift_key in seen_drift_ids:
                    continue
                seen_drift_ids.add(drift_key)
                out.append(
                    _drift(
                        drift_id=drift_key,
                        category="C9_concurrent_writer",
                        declaration={"source": "latest_check_writers.jsonl", "path": path},
                        reality={
                            "first": {
                                "at": e1.get("at"),
                                "pid": e1.get("pid"),
                                "writer_id": e1.get("writer_id"),
                                "sha1": (e1.get("sha1") or "")[:10],
                            },
                            "second": {
                                "at": e2.get("at"),
                                "pid": e2.get("pid"),
                                "writer_id": e2.get("writer_id"),
                                "sha1": (e2.get("sha1") or "")[:10],
                            },
                        },
                        gap={
                            "type": "last_writer_wins",
                            "window_seconds": round(delta, 2),
                            "threshold_sec": window_sec,
                        },
                        severity="high",
                        remediation_hint="C9 根治三选一：single-writer / filelock / append-only + read-latest",
                    )
                )
    return out


# C10: 已知"投影即真相源"候选清单——key 是投影文件，value 是它的真相 SSOT
# 这类文件被 .gitignore 拦截（永远不入库），一旦 rebuild hook 没跑就 stale
C10_KNOWN_PROJECTIONS: dict[str, str] = {
    "docs/INDEX.md": "data/doc_index.json",
    "knowledge_graph.json": "data/knowledge_graph.json",
}


# C10 探针辅助：字面量/豁免/真读判定正则（v1.2 精度升级，2026-04-17 第四班）
_C10_SKIP_VAR_KEYWORDS = (
    "SKIP",
    "EXCLUDE",
    "IGNORE",
    "skip_",
    "exclude_",
    "ignore_",
    "_NAMES",
    "_PATTERNS",
    "exclude_patterns",
    "SKIP_NAMES",
    "EXCLUDES",
)
_C10_READ_SIGNALS = (
    "read_text(",
    "open(",
    ".read()",
    "json.load(",
    "json.loads(",
)
_C10_MTIME_ONLY_SIGNALS = (".stat(", ".st_mtime", "getmtime(")


def _c10_context_is_literal_list(lines: list[str], hit_line_idx: int) -> bool:
    """判断命中行是否属于一个明显的 skip/exclude 字面量列表/集合。

    启发：向上扫 ≤ 10 行，若遇到 `VAR_NAME = {` 或 `VAR_NAME = [` 或 `VAR_NAME = (`
    且 VAR_NAME 含 _C10_SKIP_VAR_KEYWORDS 中任一关键词 → 属于字面量豁免。
    或命中行本身是 default 参数形如 `rule.get("targets", [...])` 内纯字符串。
    """
    # 上溯扫赋值起点
    for j in range(hit_line_idx, max(-1, hit_line_idx - 12), -1):
        s = lines[j].strip()
        m = re.match(r"^([A-Z_][A-Z0-9_]*|[a-z_][a-z0-9_]*)\s*[:=]\s*[\{\[\(]", s)
        if m:
            var_name = m.group(1)
            if any(kw in var_name for kw in _C10_SKIP_VAR_KEYWORDS):
                return True
            # 命中行远于赋值起点的右括号关闭，视为结构外 → 不豁免
            break
        # 遇到函数定义 / 空行段落切断，停止上溯
        if s.startswith("def ") or s.startswith("class ") or (not s and j < hit_line_idx - 2):
            break
    # default 参数形式（内联字面量）
    ln = lines[hit_line_idx]
    if re.search(r"\.get\([^)]*,\s*\[[^\]]*\]\s*\)", ln) or re.search(r"policy\.get\(", ln):
        return True
    return False


def _c10_context_is_markdown_link(line: str, proj_name: str) -> bool:
    """命中行是 markdown 链接的一部分（`](proj_name)` 或 `](./proj_name)`）→ 豁免。"""
    return bool(re.search(r"\]\([^)]*" + re.escape(proj_name), line))


_C10_NOQA_RE = re.compile(r"#\s*noqa\s*:\s*C10\b", re.IGNORECASE)


def _c10_context_has_noqa(lines: list[str], hit_line_idx: int) -> bool:
    """命中行或紧邻 ±5 行内出现 `# noqa: C10` 注释 → 豁免。

    用法示例（给治理 fallback 读投影文件但本意 backward-compat，不属于真漂移）：
        # noqa: C10 (intentional fallback block to INDEX.md for backward compat)
        if not registered_paths:
            index_path = BASE_DIR / "docs" / "INDEX.md"
            index_text = index_path.read_text(encoding="utf-8")
            ...多行读写 INDEX.md...

    窗口 ±5 足以覆盖一段 fallback 块顶部的块级注释到块内任一命中行。
    第七班新增（第六班 SSOT Roadmap 登记的任务）。
    """
    start = max(0, hit_line_idx - 5)
    end = min(len(lines), hit_line_idx + 2)
    for i in range(start, end):
        if _C10_NOQA_RE.search(lines[i]):
            return True
    return False


def _c10_has_real_read_nearby(lines: list[str], hit_line_idx: int) -> bool:
    """命中位置的 ±5 行内是否有 open/read_text/read() 等读内容信号。
    只读 mtime（_C10_MTIME_ONLY_SIGNALS）不算真读。"""
    start = max(0, hit_line_idx - 2)
    end = min(len(lines), hit_line_idx + 6)
    window = "\n".join(lines[start:end])
    if any(sig in window for sig in _C10_READ_SIGNALS):
        return True
    return False


def _c10_find_true_read_hits(content: str, proj_name: str) -> list[dict[str, Any]]:
    """返回对 proj_name 的真 C10 读取命中列表，每个元素含 line_no 和 snippet。

    过滤链：
      (a) 词边界保护 — 前一字符不能是 alnum/_（防 CANVAS_NODE_PIN_INDEX.md 子串误杀）
      (b) 字面量豁免 — skip/exclude/ignore 变量列表
      (c) markdown 链接豁免 — `](...)` 内
      (d) # noqa: C10 注释豁免（v1.3 第七班）
      (e) 真读要求 — ±5 行内有 read_text/open/.read()/json.load(s)
    """
    lines = content.splitlines()
    hits: list[dict[str, Any]] = []
    for i, ln in enumerate(lines):
        if proj_name not in ln:
            continue
        # 精确定位每处匹配并做边界检查
        accepted = False
        for m in re.finditer(re.escape(proj_name), ln):
            start = m.start()
            prev = ln[start - 1] if start > 0 else ""
            if prev.isalnum() or prev == "_":
                continue
            accepted = True
            break
        if not accepted:
            continue
        if _c10_context_is_markdown_link(ln, proj_name):
            continue
        if _c10_context_is_literal_list(lines, i):
            continue
        if _c10_context_has_noqa(lines, i):
            continue
        if not _c10_has_real_read_nearby(lines, i):
            continue
        hits.append(
            {
                "line_no": i + 1,
                "snippet": ln.strip()[:120],
            }
        )
    return hits


def check_c10_projection_as_truth_source() -> list[dict[str, Any]]:
    """C10: 治理检查读取一个"被 gitignore 的自动生成投影文件"作为真相判据。

    v1.2（第四班）精度升级 — 过滤：子串误匹配 / 字面量列表 / markdown 链接 / 只读 mtime。
    目标：precision 从 22% 提升到 >80%。
    """
    out: list[dict[str, Any]] = []
    gi_path = _ROOT / ".gitignore"
    if not gi_path.exists():
        return out
    try:
        gi_text = gi_path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return out

    gi_patterns = set()
    for line in gi_text.splitlines():
        s = line.strip()
        if not s or s.startswith("#") or s.startswith("!"):
            continue
        gi_patterns.add(s.rstrip("/"))

    gov_dir = _ROOT / "scripts" / "governance"
    if not gov_dir.exists():
        return out

    _self_exempt = {"pseudo_stability_probe.py"}

    for py in sorted(gov_dir.glob("*.py")):
        if py.name in _self_exempt:
            continue
        try:
            content = py.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
        rel_py = str(py.relative_to(_ROOT)).replace("\\", "/")
        for proj_rel, truth_rel in C10_KNOWN_PROJECTIONS.items():
            proj_name = Path(proj_rel).name
            if proj_name not in content:
                continue
            is_ignored = False
            for pat in gi_patterns:
                if pat == proj_rel or pat == proj_name or proj_rel.endswith("/" + pat):
                    is_ignored = True
                    break
            if not is_ignored:
                continue
            hits = _c10_find_true_read_hits(content, proj_name)
            if not hits:
                continue
            truth_exists = (_ROOT / truth_rel).exists()
            out.append(
                _drift(
                    drift_id=f"C10_projection::{rel_py}::{proj_name}",
                    category="C10_projection_as_truth_source",
                    declaration={
                        "source": rel_py,
                        "reads_projection": proj_rel,
                        "hit_lines": [h["line_no"] for h in hits],
                        "evidence": hits[:3],
                    },
                    reality={
                        "gitignored": True,
                        "underlying_truth_source": truth_rel,
                        "truth_exists": truth_exists,
                    },
                    gap={"type": "reads_gitignored_projection_as_authority"},
                    severity="warn",
                    remediation_hint=f"改 {rel_py} 读 {truth_rel}（真相源），而非 {proj_rel}（投影）",
                )
            )
    return out


def check_c11_bootstrap_asymmetry() -> list[dict[str, Any]]:
    """C11: 脚本 import `get_data_root` 但未 import `bootstrap`，导致 SIQQIS_DATA_PATH 未注入
    时 get_data_root() 回退到本地 stale 路径。

    扫描范围：scripts/**/*.py + 其它关键入口；跳过 utils/ 自身和 tests/。
    """
    out: list[dict[str, Any]] = []
    scan_dirs = (
        _ROOT / "scripts",
        _ROOT / "daemon",
    )
    # "_archive"：归档目录里的死代码不要求 bootstrap 头（如 _product_ops_archive/，
    # 2026-09-21 P0-2 实测曾误报 C11 warn）——归档件已退出运行时，不再承担 DATA_ROOT 义务。
    exclude_subs = ("__pycache__", "tests", "_cursor_session", "_archive")

    for base in scan_dirs:
        if not base.exists():
            continue
        for py in base.rglob("*.py"):
            # 子串级匹配（目录名含 "_archive" 如 _product_ops_archive 也要命中，
            # 精确成员匹配会漏）
            if any(ex in str(part) for part in py.parts for ex in exclude_subs):
                continue
            try:
                content = py.read_text(encoding="utf-8", errors="replace")
            except Exception:
                continue
            if "storage_roots" not in content:
                continue
            has_get_data_root = "from utils.storage_roots import" in content and "get_data_root" in content
            if not has_get_data_root:
                continue
            has_bootstrap = (
                "from utils.env_bootstrap import bootstrap" in content or "env_bootstrap.bootstrap" in content
            )
            if has_bootstrap:
                continue
            rel = str(py.relative_to(_ROOT)).replace("\\", "/")
            out.append(
                _drift(
                    drift_id=f"C11_bootstrap::{rel}",
                    category="C11_bootstrap_asymmetry",
                    declaration={"source": rel, "imports": "utils.storage_roots.get_data_root"},
                    reality={"missing_import": "utils.env_bootstrap.bootstrap"},
                    gap={
                        "type": "data_root_may_fallback_to_local_stale",
                        "consequence": "若 SIQQIS_DATA_PATH 环境变量未注入，get_data_root() 回退本地路径，与 NAS 真相源分叉",
                    },
                    severity="warn",
                    remediation_hint=(
                        "脚本头加：from utils.env_bootstrap import bootstrap; bootstrap(verbose=False)；"
                        "然后再 import/调用 get_data_root()"
                    ),
                )
            )
    return out


# C12 神经节肥大阈值（SIQQIS_CYBER_MOLT_PLAN_20260921 P1-2 · ZCode 课二「神经节防肥大」）
HUB_INDEGREE_WARN = 150
HUB_INDEGREE_HIGH = 300
# 2026-09-21 判据修正（governance.py 385 假象案·GOVERNANCE_ENTRY_DIAGNOSIS_20260921）：
# KG lite in_degree 在「同名文件/目录族聚合」场景会失真（实测：385 入度但全仓 0 import、
# 明文引用仅 4 文件）。双门槛 = KG 圈候选 + git grep 实测引用确认；实测低于此值 = 聚合假象不报。
# 实测口径含 import 语句（import X / from .X import / 全路径）——import 不含文件全路径，
# 只 grep 路径会漏（intercept_registry 实测 6 import vs KG 159 的二次佐证）。
# 语义定位（同日二次校准：storage_roots 158 import / env_bootstrap 121 import 均为单一职责
# 根真源、设计使然非病）：C12 是「集中度提名」不是缺陷判定——默认 info 进周报供人评审，
# 仅极端超级枢纽（KG≥HIGH 且实测≥80）才 warn；职责杂不杂程序判不了，归 decay 人工评审。
HUB_EVIDENCE_MIN_REFS = 20
HUB_EVIDENCE_HIGH_REFS = 80


def _kg_hotspots() -> dict:
    """Wenpu hotspots 的可 patch 包装（KG 不可用返回空）。"""
    try:
        import sys as _sys

        if str(_ROOT) not in _sys.path:
            _sys.path.insert(0, str(_ROOT))
        from scripts.search.kg_wenpu import Wenpu

        return Wenpu.hotspots() or {}
    except Exception:
        return {}


def _git_reference_count(rel_path: str) -> int:
    """git grep 实测：引用该文件的 tracked 文件数（含 import 语句与明文路径）。

    import 语句不含文件全路径（`from scripts.governance.intercept_registry import X`），
    仅按路径 grep 会漏真依赖——故同时匹配 `import <stem>\b` 与 `from ...<stem> import`。
    """
    try:
        stem = Path(rel_path).stem
        pattern = f"{rel_path}|import {stem}\\b|from [\\w.]*{stem} import"
        out = subprocess.run(
            ["git", "grep", "-l", "-E", pattern, "--", "*.py", "*.md", "*.json", "*.yml", "*.yaml"],
            cwd=_ROOT, capture_output=True, text=True, encoding="utf-8",
        )
        return len([l for l in (out.stdout or "").splitlines() if l.strip()])
    except Exception:
        return 0


def check_c12_neural_hub_overload() -> list[dict[str, Any]]:
    """C12: 神经节肥大。单文件被广量依赖 = 承载过宽治理面，须入拆束评审队列。

    双门槛（2026-09-21 修正）：① KG lite in_degree ≥ WARN 圈候选；
    ② git grep 实测明文引用 ≥ HUB_EVIDENCE_MIN_REFS 确认真依赖。
    ①高②低 = KG 同名/目录族聚合假象，不报（governance.py 385 案例固化）。
    """
    out: list[dict[str, Any]] = []
    hs = _kg_hotspots()
    items = (hs or {}).get("hotspots") or [] if isinstance(hs, dict) else []
    for node in items:
        if str(node.get("type") or "") != "code_unit":
            continue
        ind = int(node.get("in_degree") or 0)
        if ind < HUB_INDEGREE_WARN:
            continue
        rel = str(node.get("path") or node.get("id") or "")
        if not rel:
            continue
        ref_count = _git_reference_count(rel)
        if ref_count < HUB_EVIDENCE_MIN_REFS:
            continue  # KG 高入度但实测低引用 = 聚合假象（同名/目录族），不报
        out.append(
            _drift(
                drift_id=f"C12_hub_indegree::{rel}",
                category="C12_neural_hub_overload",
                declaration={"source": rel, "field": "kg_in_degree"},
                reality={"source": "kg_lite_hotspots+git_grep", "value": ind, "git_refs": ref_count},
                gap={
                    "type": "hub_overload",
                    "in_degree": ind,
                    "git_reference_files": ref_count,
                    "warn_threshold": HUB_INDEGREE_WARN,
                    "high_threshold": HUB_INDEGREE_HIGH,
                },
                severity="warn" if (ind >= HUB_INDEGREE_HIGH and ref_count >= HUB_EVIDENCE_HIGH_REFS) else "info",
                remediation_hint="枢纽提名（集中度非缺陷判定）：进 decay 人工评审职责单一性；storage_roots 类单一职责真源属健康形态",
            )
        )
        if len(out) >= 20:
            break
    return out


def run_probe() -> dict[str, Any]:
    drift_items: list[dict[str, Any]] = []
    for fn in (
        check_c1_snapshot_freshness,
        check_c2_checker_ast_gap,
        check_c3_worker_duplicate,
        check_c4_routes_not_in_manifest,
        check_c5_manifest_missing_files,
        check_c6_rules_unreferenced,
        check_c7_ssot_broken_links,
        check_c8_score_layer_mismatch,
        check_c9_concurrent_writer,
        check_c10_projection_as_truth_source,
        check_c11_bootstrap_asymmetry,
        check_c12_neural_hub_overload,
    ):
        try:
            drift_items.extend(fn())
        except Exception as e:
            drift_items.append(
                _drift(
                    drift_id=f"probe_error::{fn.__name__}",
                    category="probe_error",
                    declaration={"source": fn.__name__},
                    reality={"source": "exception", "value": str(e)[:200]},
                    gap={"type": "internal_error"},
                    severity="warn",
                )
            )

    by_cat: dict[str, int] = {}
    by_sev: dict[str, int] = {}
    for it in drift_items:
        c = str(it.get("category", "unknown"))
        by_cat[c] = by_cat.get(c, 0) + 1
        s = str(it.get("severity", "info"))
        by_sev[s] = by_sev.get(s, 0) + 1

    report = {
        "type": "pseudo_stability_report",
        "generated_at": _now_iso(),
        "drift_items": drift_items,
        "summary": {
            "total": len(drift_items),
            "by_category": by_cat,
            "by_severity": by_sev,
        },
        "notes": "与 blind_spot_report.json 互补；详见 docs/platform/PSEUDO_STABILITY_GOVERNANCE_SSOT.md",
    }
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="声明漂移 / 假稳识别探针")
    parser.add_argument("--json", action="store_true", help="stdout 打印 JSON")
    args = parser.parse_args()
    report = run_probe()
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(
            f"pseudo_stability_probe: total={report['summary']['total']} "
            f"written -> {REPORT_PATH.relative_to(_ROOT)}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
