"""
未声明能力台账生成器 (SYSTEM_SELF_HEAL_SOP §I · v0.8)

背景
====
`blind_spot_probe.check_undeclared_capabilities` 的公开返回里 `undeclared` 字段
被截断到 `[:30]`（见同文件 line 121），下游消费者看不到完整 639 条盲区主体。

本脚本直接复用 `_extract_registered_routes()` + manifest 解析逻辑，**不截断**
地产出完整未声明能力清单到 `data/_governance/undeclared_capabilities_<date>.json`，
供 §I.v0.2 manifest 批量补丁草案消费。

产物结构
========
    {
      "ts": "2026-04-22T...",
      "code_route_count": 761,
      "manifest_capability_count": 82,
      "undeclared_count": 639,
      "by_router_file_top": { "api/some.py": 87, ... },   # 路由分布 top 20
      "undeclared": [ {"route": "/api/...", "source": "api/some.py"}, ... ]   # 完整清单 · 不截断
    }

Usage
=====
    python scripts/governance/undeclared_capabilities_ledger.py
    python scripts/governance/undeclared_capabilities_ledger.py --json    # stdout 完整 json
    python scripts/governance/undeclared_capabilities_ledger.py --out path.json
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from utils.env_bootstrap import bootstrap as _bootstrap  # noqa: E402

_bootstrap(verbose=False)

from utils.storage_roots import get_data_root  # noqa: E402

from scripts.governance.blind_spot_probe import (  # noqa: E402
    _extract_registered_routes,
    _MANIFEST_PATH,
)

_DATA_ROOT = get_data_root()


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def build_ledger() -> dict:
    code_routes = _extract_registered_routes()

    manifest_ids: set[str] = set()
    manifest_files: set[str] = set()
    manifest_text = ""
    if _MANIFEST_PATH.exists():
        try:
            manifest_text = _MANIFEST_PATH.read_text(encoding="utf-8", errors="replace")
            manifest = json.loads(manifest_text)
            for dim in manifest.get("dimensions", {}).values():
                for cap in dim.get("capabilities", []):
                    cid = cap.get("id", "")
                    if cid:
                        manifest_ids.add(cid)
                    cf = cap.get("file", "")
                    if cf:
                        manifest_files.add(cf)
        except Exception:  # pragma: no cover
            pass

    undeclared: list[dict[str, str]] = []
    for route, source_file in code_routes.items():
        route_stem = route.strip("/").replace("/", "_").replace("-", "_")
        if source_file not in manifest_files and route_stem not in manifest_ids:
            if source_file not in manifest_text:
                undeclared.append({"route": route, "source": source_file})

    by_router_file = Counter(item["source"] for item in undeclared)

    # 2026-09-16 口径对照（防误读）：本台账是**文件级**口径——判据里有一条宽松兜底
    # （`source_file not in manifest_text` 即算已声明：文件路径只要在清单文本任何位置出现，
    # 如其被当作 upstream / health_probe.target / notes 引用，它名下所有路由都豁免）。
    # 实测同一时刻：本台账口径 **0** 条未声明，而**路由级**口径（线上 openapi ⊆ 能力清单）
    # 为 68 条。两个数不是矛盾，是**粒度不同**——故在此把路由级口径一并挂上并标清作用域。
    route_level: dict | None = None
    try:
        from scripts.governance import check_routes_subset_of_capabilities as _rchk

        declared_eps = _rchk._declared_endpoints()
        live = None
        for u in _rchk.DEFAULT_URLS:
            live = _rchk._live_routes(u)
            if live:
                break
        if live is not None:
            route_level = {
                "live_routes": len(live),
                "declared_endpoints": len(declared_eps),
                "undeclared": len([r for r in live if not _rchk._is_declared(r, declared_eps)]),
            }
    except Exception:  # noqa: BLE001 - 对照口径拿不到不影响主台账
        route_level = None

    return {
        "ts": _now_iso(),
        "engine": "undeclared_capabilities_ledger",
        "scope": "file_level（文件是否在清单有归属；含宽松兜底：路径在清单文本出现过即豁免）",
        "route_level_scope": "线上 openapi 路由是否被某能力的 related_routes/api_endpoint 声明",
        "route_level": route_level,
        "code_route_count": len(code_routes),
        "manifest_capability_count": len(manifest_ids),
        "undeclared_count": len(undeclared),
        "by_router_file_top": dict(by_router_file.most_common(20)),
        "undeclared": undeclared,
    }


def _default_out_path() -> Path:
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    # 【路径已纠】旧写法 `_DATA_ROOT.parent` 算到仓根 `_governance/`，与本文件 docstring
    # 和 --help 里写的 `data/_governance/` 互相矛盾，且仓根那个目录不在 .gitignore 里
    # ——跑一次台账就把仓根弄出一个脏目录、污染 git status（ADR-0377 §11 D12）。
    return _DATA_ROOT / "_governance" / f"undeclared_capabilities_{today}.json"


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="未声明能力台账 · 完整清单 (不截断)")
    ap.add_argument("--json", action="store_true", help="stdout 输出 JSON 而非落盘")
    ap.add_argument(
        "--out", type=str, default=None, help="落盘路径 (默认 data/_governance/undeclared_capabilities_YYYY-MM-DD.json)"
    )
    args = ap.parse_args(argv)

    ledger = build_ledger()

    if args.json:
        json.dump(ledger, sys.stdout, ensure_ascii=False, indent=2)
        sys.stdout.write("\n")
        return 0

    out_path = Path(args.out) if args.out else _default_out_path()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(ledger, ensure_ascii=False, indent=2), encoding="utf-8")

    top5 = list(ledger["by_router_file_top"].items())[:5]
    rl = ledger.get("route_level")
    rl_line = (
        f" · 路由级对照: 线上{ rl['live_routes'] }条/声明{rl['declared_endpoints']}端点/未声明{rl['undeclared']}条"
        if rl else " · 路由级对照: 线上 openapi 不可达（skip）"
    )
    print(
        f"[ok] 生成完成 · 文件级未声明能力 {ledger['undeclared_count']} 条 / 代码注册 {ledger['code_route_count']} / manifest 已声明 {ledger['manifest_capability_count']}"
        + rl_line
    )
    print(f"[ok] 落盘: {out_path} ({out_path.stat().st_size} bytes)")
    print(f"[top] 未声明热点路由文件:")
    for f, n in top5:
        print(f"  {n:>4}  {f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
