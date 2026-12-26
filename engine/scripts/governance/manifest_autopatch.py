"""
Capability Manifest 自动补档 (SYSTEM_SELF_HEAL_SOP §I.4.1 · v0.8.1)

背景
====
`undeclared_capabilities_ledger.py` 揭露 639 条已注册路由未登记 manifest。本脚本
按 **source file 前缀规则表**（§分类规则）把每个未登记 file 归到合适 dimension，
生成/合并 capability entry（按 file 粒度 · routes 塞进 `downstream`）。

双阶段执行模式（SOP v0.8.1 新增铁律）
=====================================
- **阶段 1（医师诊断）**: `--dry-run`（默认）
  打印 patch summary（每 dim +N 条、unknown dim 几条落点异议、同文件已登记冲突），
  不碰 `config/capability_manifest.json`。
- **阶段 2（补档执行）**: `--apply`（需大王明令）
  把 patch 真合并到 `config/capability_manifest.json` · 保留结构 · 自动备份
  `config/capability_manifest.json.bak.<ts>` · 每 dim 单独可 commit。

禁飞条款
========
- 落到 `unknown` dim 的条目**不自动 apply** · 必须 `--include-unknown-dim` 明确开关。
- `--apply` 前会自动先跑一次 `--dry-run` 摘要；若 `unknown_count > 0` 且未开
  `--include-unknown-dim`，拒绝继续。

Usage
=====
    python scripts/governance/manifest_autopatch.py                      # dry-run 摘要
    python scripts/governance/manifest_autopatch.py --verbose            # dry-run 细节
    python scripts/governance/manifest_autopatch.py --apply              # 真合并 · 不含 unknown
    python scripts/governance/manifest_autopatch.py --apply --include-unknown-dim  # 含 unknown
    python scripts/governance/manifest_autopatch.py --ledger path.json   # 指定 ledger
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from utils.env_bootstrap import bootstrap as _bootstrap  # noqa: E402

_bootstrap(verbose=False)

from utils.storage_roots import get_data_root  # noqa: E402

# 能力清单唯一落盘口 + 守卫异常元组（ADR-0377 §11 D20：四个写者必须走同一个口）
from scripts.agent.capability_scanner import (  # noqa: E402
    MANIFEST_GUARD_ERRORS,
    write_manifest_file,
)

_MANIFEST_PATH = _ROOT / "config" / "capability_manifest.json"


# --- §分类规则表 v0.1 ---------------------------------------------------
# 按 source file 前缀匹配 · **顺序敏感** · 上面的规则优先
# 新规则应加在对应细分块里 · 尽量避免动兜底
DIMENSION_RULES: list[tuple[str, str, str]] = [
    # (regex, dimension, reason)
    # ----- api/ 细分 -----
    (r"^api/dispatch(_|/)", "execution", "dispatch 执行派发"),
    (r"^api/pipeline(_|/)|^api/workflow(_|/)", "execution", "流水线 / 工作流主干"),
    (r"^api/workflow_execution", "execution", "流水线执行端点"),
    (r"^api/node(_|/)", "execution", "节点执行"),
    (r"^api/kal_", "execution", "Kal 内省/内生"),
    (r"^api/system_management", "governance", "系统治理"),
    (r"^api/governance_", "governance", "治理端点"),
    (r"^api/siqqis_core_", "governance", "SIQQIS_CORE 元层"),
    (r"^api/agent_(|\w)", "governance", "智能体治理"),
    (r"^api/siqqis", "governance", "硅炁治理"),
    (r"^api/edu(_|/)", "capability_enablement", "教育能力"),
    (r"^api/meiyu", "capability_enablement", "美育能力"),
    (r"^api/image(_|/)|^api/video(_|/)|^api/media", "capability_enablement", "多模态能力"),
    (r"^api/capability_", "capability", "能力声明"),
    (r"^api/memory_|^api/knowledge_|^api/lineage", "memory_bus", "记忆/知识/血统"),
    (r"^api/emotion", "emotion_engine", "情绪"),
    (r"^api/love_|^api/drive_", "love_engine", "Love / Drive"),
    (r"^api/auth_|^api/login_|^api/iam|^api/user_", "compliance", "合规/身份"),
    (r"^api/groups_|^api/tenant_", "compliance", "组/租户"),
    (r"^api/evolution|^api/self_", "evolution", "演化/自修"),
    (r"^api/firewall|^api/security_", "compliance", "安全/防火墙"),
    (r"^api/review", "execution", "审查"),
    (r"^api/cost|^api/funnel|^api/budget", "observability", "成本/预算"),
    (r"^api/health|^api/probe|^api/vitals", "observability", "健康/探针/体检"),
    (r"^api/", "api_surface", "api/* 兜底 · 路由门面"),
    # ----- api_gateway/ -----
    (r"^api_gateway/adapters/image|^api_gateway/adapters/video", "capability_enablement", "多模态 adapter"),
    (r"^api_gateway/adapters/", "capability_enablement", "外接适配器"),
    (r"^api_gateway/config", "dual_brain", "网关路由表"),
    (r"^api_gateway/", "dual_brain", "网关兜底"),
    # ----- siqqis_core/ 子树 -----
    (r"^siqqis_core/collectors/", "governance", "指标采集"),
    (r"^siqqis_core/src/siqqis_core/api/siqqis", "governance", "siqqis api router"),
    (r"^siqqis_core/src/siqqis_core/mcp/", "execution", "MCP 服务"),
    (r"^siqqis_core/src/siqqis_core/scripts/", "self_programming", "自编程脚本"),
    (r"^siqqis_core/src/siqqis_core/services/capability_", "capability_enablement", "能力编译/导出"),
    (r"^siqqis_core/src/siqqis_core/services/", "execution", "SIQQIS_CORE 内核服务"),
    (r"^siqqis_core/", "execution", "siqqis_core/* 兜底"),
    # ----- human_review/ -----
    (r"^human_review/api/", "execution", "审查 API"),
    (r"^human_review/", "execution", "审查兜底"),
    # ----- king_console/ -----
    (r"^king_console/prompt_builder", "memory_bus", "提示词装填"),
    (r"^king_console/server_llm", "dual_brain", "LLM 调度"),
    (r"^king_console/", "dual_brain", "控制台兜底"),
    # ----- 其他系统模块 -----
    (r"^daemon/llm", "dual_brain", "daemon LLM"),
    (r"^daemon/", "execution", "daemon 兜底"),
    (r"^services/", "execution", "services 兜底"),
    (r"^scripts/governance/", "governance", "治理脚本"),
    (r"^scripts/guardian/", "governance", "守护脚本"),
    (r"^scripts/agent/", "governance", "agent 治理"),
    (r"^scripts/", "self_programming", "脚本兜底"),
    # ----- 其他杂项 -----
    (r"^events/", "observability", "事件总线端点"),
]


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _resolve_dim(file_path: str) -> tuple[str, str]:
    for pattern, dim, reason in DIMENSION_RULES:
        if re.search(pattern, file_path):
            return dim, reason
    return "unknown", "无前缀规则匹配 · 落 unknown · 需人工裁"


def _gen_cap_id(file_path: str) -> str:
    """
    把 source file 转 snake_case id · 稳定可预测。
    e.g. api/pipeline_endpoints_impl/_pipeline_ep_body.py
         → api_pipeline_endpoints_impl_pipeline_ep_body
    """
    stem = file_path.removesuffix(".py")
    ident = re.sub(r"[^a-zA-Z0-9]+", "_", stem).strip("_").lower()
    ident = re.sub(r"_+", "_", ident)
    return ident


def _latest_ledger() -> Path | None:
    # 【路径已纠】与 undeclared_capabilities_ledger._default_out_path 同口径：
    # 两边一起从 `get_data_root().parent` 改成 `get_data_root()`，只改一边会找不到台账。
    root = get_data_root() / "_governance"
    if not root.exists():
        return None
    cands = sorted(root.glob("undeclared_capabilities_*.json"))
    return cands[-1] if cands else None


def build_patch(ledger_path: Path) -> dict:
    """Read ledger; group by file; classify by dim; return patch dict."""
    ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
    by_file: dict[str, list[str]] = defaultdict(list)
    for item in ledger.get("undeclared", []):
        by_file[item["source"]].append(item["route"])

    patch_by_dim: dict[str, list[dict]] = defaultdict(list)
    reasons: Counter = Counter()
    unknown_files: list[str] = []

    for file_path, routes in sorted(by_file.items()):
        dim, reason = _resolve_dim(file_path)
        if dim == "unknown":
            unknown_files.append(file_path)
        cap = {
            "id": _gen_cap_id(file_path),
            "file": file_path,
            "type": "router",
            "tier": "auxiliary",
            "health_probe": {"method": "file_exists", "target": file_path},
            "upstream": [],
            "downstream": sorted(set(routes)),
            "declared_by": "manifest_autopatch.py",
            "declared_at_utc": _now_iso(),
            "classification_reason": reason,
        }
        patch_by_dim[dim].append(cap)
        reasons[reason] += 1

    return {
        "ts": _now_iso(),
        "ledger_path": str(ledger_path),
        "ledger_ts": ledger.get("ts"),
        "undeclared_file_count": len(by_file),
        "undeclared_route_count": sum(len(v) for v in by_file.values()),
        "per_dim_count": {d: len(v) for d, v in sorted(patch_by_dim.items())},
        "reasons_top": dict(reasons.most_common()),
        "unknown_files": unknown_files,
        "patch_by_dim": patch_by_dim,
    }


def _print_summary(patch: dict, verbose: bool = False) -> None:
    print(f"[autopatch] ledger: {patch['ledger_path']}")
    print(f"[autopatch] ledger ts: {patch.get('ledger_ts')}")
    print(f"[autopatch] 未声明 {patch['undeclared_route_count']} 路由 / {patch['undeclared_file_count']} 文件")
    print()
    print("[autopatch] === 每 dim 补档条数 (按 file 聚合) ===")
    for d, n in sorted(patch["per_dim_count"].items(), key=lambda x: -x[1]):
        flag = " ⚠" if d == "unknown" else ""
        print(f"  {d:24s}  +{n:3d}{flag}")
    print()
    print("[autopatch] === 分类理由 top 12 ===")
    for r, n in list(patch["reasons_top"].items())[:12]:
        print(f"  {n:3d}  · {r}")
    if patch["unknown_files"]:
        print()
        print(f"[autopatch] ⚠ unknown 落点（{len(patch['unknown_files'])} 条 · 需人工裁或加规则）:")
        for f in patch["unknown_files"][:20]:
            print(f"  - {f}")
        if len(patch["unknown_files"]) > 20:
            print(f"  ... and {len(patch['unknown_files']) - 20} more")
    if verbose:
        print()
        print("[autopatch] === 每 dim 前 3 条 capability 预览 ===")
        for d, caps in sorted(patch["patch_by_dim"].items()):
            print(f"  [{d}]")
            for c in caps[:3]:
                print(f"    id={c['id'][:60]}")
                print(f"       file={c['file']}  routes={len(c['downstream'])}")


def apply_patch(patch: dict, include_unknown: bool) -> dict:
    manifest = json.loads(_MANIFEST_PATH.read_text(encoding="utf-8"))
    manifest.setdefault("dimensions", {})

    backup = _MANIFEST_PATH.with_suffix(f".json.bak.{datetime.now().strftime('%Y%m%d_%H%M%S')}")
    shutil.copy2(_MANIFEST_PATH, backup)

    added_by_dim: dict[str, int] = {}
    skipped_unknown = 0

    for dim, caps in patch["patch_by_dim"].items():
        if dim == "unknown" and not include_unknown:
            skipped_unknown += len(caps)
            continue
        if dim not in manifest["dimensions"]:
            manifest["dimensions"][dim] = {"capabilities": []}
        existing_files = {c.get("file", "") for c in manifest["dimensions"][dim].get("capabilities", [])}
        existing_ids = {c.get("id", "") for c in manifest["dimensions"][dim].get("capabilities", [])}
        added = 0
        for cap in caps:
            if cap["file"] in existing_files or cap["id"] in existing_ids:
                continue
            manifest["dimensions"][dim].setdefault("capabilities", []).append(cap)
            added += 1
        added_by_dim[dim] = added

    manifest["last_scan"] = _now_iso()
    manifest["scan_stats"] = manifest.get("scan_stats", {})
    manifest["scan_stats"]["last_autopatch_ts"] = _now_iso()
    manifest["scan_stats"]["last_autopatch_added"] = added_by_dim

    # 【必须走统一落盘口】旧写法自己 write_text，C2/C9 守卫对这本写者形同不存在。
    write_manifest_file(manifest)

    return {
        "backup": str(backup),
        "added_by_dim": added_by_dim,
        "added_total": sum(added_by_dim.values()),
        "skipped_unknown": skipped_unknown,
    }


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="Capability Manifest 自动补档 (SOP §I.4.1)")
    ap.add_argument(
        "--ledger",
        type=str,
        default=None,
        help="台账路径 (默认取 data/_governance/undeclared_capabilities_*.json 最新)",
    )
    ap.add_argument("--dry-run", action="store_true", help="仅打印摘要 · 不改 manifest (默认)")
    ap.add_argument("--apply", action="store_true", help="真合并 · 需自动备份")
    ap.add_argument("--include-unknown-dim", action="store_true", help="含 unknown 落点 (apply 默认拒)")
    ap.add_argument("--verbose", "-v", action="store_true", help="显示每 dim 前 3 条预览")
    args = ap.parse_args(argv)

    # 【GBK 坑已堵】2026-09-07 实跑 `--apply`：条目已写盘、备份已落，却在打 ✅ 那行
    # UnicodeEncodeError → rc=1，把成功报成失败（medic 依 SOP 双阶段跑会误判重试）。
    # 同理 ⛔ 那行会在「拒绝 apply」时把 rc=3 变成 traceback。先固定输出编码。
    for _s in (sys.stdout, sys.stderr):
        try:
            _s.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError):
            pass

    ledger_path = Path(args.ledger) if args.ledger else _latest_ledger()
    if not ledger_path or not ledger_path.exists():
        print("[autopatch] 未找到台账 · 先跑 scripts/governance/undeclared_capabilities_ledger.py")
        return 2

    patch = build_patch(ledger_path)
    _print_summary(patch, verbose=args.verbose)

    if not args.apply:
        print()
        print("[autopatch] dry-run 完 · 未改 manifest · 加 --apply 真合并 (unknown 条目需 --include-unknown-dim)")
        return 0

    unknown_n = len(patch["unknown_files"])
    if unknown_n > 0 and not args.include_unknown_dim:
        print()
        print(f"[autopatch] ⛔ 拒绝 apply · unknown 落点 {unknown_n} 条 · 请先加规则 或 --include-unknown-dim")
        return 3

    try:
        res = apply_patch(patch, include_unknown=args.include_unknown_dim)
    except MANIFEST_GUARD_ERRORS as exc:
        print()
        print(f"[autopatch] [GUARD-REJECT {type(exc).__name__}] {exc}", file=sys.stderr)
        return 4
    print()
    print(f"[autopatch] ✅ apply 完成")
    print(f"[autopatch] 备份: {res['backup']}")
    print(f"[autopatch] 新增: {res['added_total']} 条 (分 dim: {res['added_by_dim']})")
    print(f"[autopatch] 跳过 unknown: {res['skipped_unknown']} 条")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
