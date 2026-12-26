"""线上路由 ⊆ 能力清单 校验器（W9-C，2026-09-15）— 补 W8-I 的机制性缺口。

病根（W8-I 原登记）：52 项全检里**没有一项**校验「线上在服务的路由/面板 ⊆ 能力清单」，
于是"表面在跑、星图不认"可以长期存在而无人发现（ADR-0377 D4 实读：8888 有
`/api/siqqis/subrepos` 两条路由在服务，而 starmap/manifest 对相关关键词 0 命中）。

判据（两把真源对账，不猜）：
  A 面：线上 `openapi.json` 的 `/api/**` 路由（HTTP GET，只读）；
  B 面：`config/capability_manifest.json` 里各能力的 `observability_surface.api_endpoint`
       与 `related_routes`（如有）。
匹配：声明端点是线上路由的前缀或其反向（容忍段尾通配/参数化差异）。
输出：未声明的路由清单（rc=1）；A 面不可达则 **skip（rc=2）**并说明——不谎报"零缺口"。
用法：
  python scripts/governance/check_routes_subset_of_capabilities.py [--url http://127.0.0.1:8888] [--json]
"""
from __future__ import annotations

import argparse
import json
import sys

# 棘轮基线（唯一真源）：101（首测）→ 68（W9-E）→ 8（W34）→ **0**
# （2026-11-24 W15/ADR-0407 收编 17 条：chat 3 + life-chain 8 + king outbox 6，
#  能力声明落在三模块 __siqqis_core_manifest__ 里）。**只准降不准升**：新增表面必须入册，不得抬基线。
UNDECLARED_BASELINE = 0
import urllib.request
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
DEFAULT_URLS = ("http://127.0.0.1:8888", "http://127.0.0.1:8099")


def _declared_endpoints() -> set[str]:
    man = json.loads((ROOT / "config" / "capability_manifest.json").read_text(encoding="utf-8"))
    out: set[str] = set()
    for dv in (man.get("dimensions") or {}).values():
        caps = (dv.get("capabilities") or dv.get("items") or []) if isinstance(dv, dict) else (dv or [])
        for cap in caps:
            if not isinstance(cap, dict):
                continue
            surf = cap.get("observability_surface") or {}
            for key in ("api_endpoint", "siqqis_panel"):
                v = surf.get(key)
                if isinstance(v, str) and v.startswith("/"):
                    out.add(v.rstrip("/"))
            for v in (cap.get("related_routes") or []):
                if isinstance(v, str) and v.startswith("/"):
                    out.add(v.rstrip("/"))
    return out


def _live_routes(base: str) -> list[str] | None:
    try:
        with urllib.request.urlopen(base.rstrip("/") + "/openapi.json", timeout=5) as r:
            doc = json.loads(r.read().decode("utf-8"))
    except Exception:
        return None
    routes = []
    for p in (doc.get("paths") or {}):
        if p.startswith("/api/") or p.startswith("/__admin"):
            routes.append(p.rstrip("/"))
    return sorted(set(routes))


def _norm(p: str) -> str:
    """把路径参数（FastAPI 的 {id} / {path:path}）归一为 *，便于比较。"""
    out = []
    for seg in p.split("/"):
        out.append("*" if seg.startswith("{") and seg.endswith("}") else seg)
    return "/".join(out)


def _is_declared(route: str, declared: set[str]) -> bool:
    r = _norm(route).rstrip("/")
    for d in declared:
        if not d:
            continue
        dn = _norm(d).rstrip("/")
        if r == dn or r.startswith(dn + "/") or dn.startswith(r + "/"):
            return True
    return False


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="", help="优先探测的 base url")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    declared = _declared_endpoints()
    urls = ([args.url] if args.url else []) + [u for u in DEFAULT_URLS if u != args.url]
    live, used = None, ""
    for u in urls:
        live = _live_routes(u)
        if live is not None:
            used = u
            break

    if live is None:
        msg = {"check": "routes_subset_of_capabilities", "status": "skip",
               "reason": "线上 openapi 不可达（服务未跑或在别处）", "tried": urls,
               "declared_endpoints": len(declared)}
        print(json.dumps(msg, ensure_ascii=False, indent=2) if args.json else
              f"[skip] 线上 openapi 不可达（试过 {urls}）；声明端点数={len(declared)}")
        return 2

    undeclared = [r for r in live if not _is_declared(r, declared)]
    result = {"check": "routes_subset_of_capabilities", "status": "pass" if not undeclared else "fail",
              "source": used, "live_routes": len(live), "declared_endpoints": len(declared),
              "undeclared_count": len(undeclared), "undeclared_sample": undeclared[:15]}
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"[{result['status']}] 线上路由 {len(live)} 条（{used}）；声明端点 {len(declared)} 个；"
              f"**未声明 {len(undeclared)} 条**")
        for r in undeclared[:15]:
            print("   ✗", r)
        if len(undeclared) > 15:
            print(f"   …… 另 {len(undeclared)-15} 条")
    return 0 if not undeclared else 1


if __name__ == "__main__":
    raise SystemExit(main())