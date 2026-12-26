#!/usr/bin/env python3
"""siqqis_core_release_gate.py — SIQQIS_CORE 发行包 CI 守卫（v0.9.0 · Phase 5a）

四轴校验（任一红灯即 returncode=1）：
  1. size:       bundle/ 体积测量（观测轴）——2026-09-19 大王定调「全量部署包不瘦身」后
                 不再做大小判定：manifest 未声明 size_budget_mb 即恒绿（budget=None → ok）；
                 预算机制保留为柔性预留，重新声明即恢复判定
  2. redline:    bundle 里不得命中 siqqis_core_manifest/denylist.txt 任意 glob
                 （priority-0 literal 允许 override）
  3. business:   bundle 里不得含业务关键词（human_review / pipeline / api_gateway /
                 creative_storage / dispatch / dazhi / meiyu / plumber）
  4. init:       bundle_manifest.json schema_version ≥ 2.0 且指向 siqqis_core_manifest/profiles.json

Usage:
  python scripts/governance/siqqis_core_release_gate.py \\
      --bundle-root <发行包旧址>/bundle \\
      --bundle-manifest <发行包旧址>/bundle_manifest.json \\
      --profile full-control-plane

  # 或在 OneTakeMVP 主仓 CI 中：
  python scripts/governance/siqqis_core_release_gate.py --bundle-root ../siqqisSIQQIS_CORE/bundle \\
      --bundle-manifest ../siqqisSIQQIS_CORE/bundle_manifest.json --profile full-control-plane

Exit codes:
  0 — 全绿 · 可发行
  1 — 任一红灯
  2 — 参数或路径错误
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

ROOT = Path(__file__).resolve().parent.parent.parent

# Windows 控制台默认 GBK 代码页无法输出 ✅/❌ 等非 ASCII 字符（UnicodeEncodeError 崩溃，
# pre_commit_gate subprocess 调用无 -X utf8 时必现），统一 UTF-8 输出 + errors=replace
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")


def _fatal(msg: str) -> int:
    print(f"[siqqis_core_release_gate] FATAL · {msg}", file=sys.stderr)
    return 2


def _load_patterns(txt: Path) -> List[str]:
    if not txt.is_file():
        return []
    out: List[str] = []
    for line in txt.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        if "  #" in s:
            s = s.split("  #", 1)[0].strip()
        elif " #" in s:
            s = s.split(" #", 1)[0].strip()
        if s:
            out.append(s)
    return out


# 与 siqqis_core_manifest_validator 同源的根锚定 glob → regex
import re
from functools import lru_cache


@lru_cache(maxsize=4096)
def _glob_to_regex(pat: str) -> "re.Pattern[str]":
    i = 0
    n = len(pat)
    out: List[str] = ["^"]
    while i < n:
        c = pat[i]
        if c == "*":
            if i + 1 < n and pat[i + 1] == "*":
                if i + 2 < n and pat[i + 2] == "/":
                    out.append(r"(?:.*/)?")
                    i += 3
                    continue
                out.append(r".*")
                i += 2
                continue
            out.append(r"[^/]*")
            i += 1
            continue
        if c == "?":
            out.append(r"[^/]")
            i += 1
            continue
        if c == "[":
            j = pat.find("]", i + 1)
            if j == -1:
                out.append(re.escape(c))
                i += 1
                continue
            out.append(pat[i : j + 1])
            i = j + 1
            continue
        out.append(re.escape(c))
        i += 1
    out.append("$")
    return re.compile("".join(out))


def _is_literal(pat: str) -> bool:
    return not any(c in pat for c in ("*", "?", "["))


def _match_any(rel: str, patterns: List[str]) -> str | None:
    for pat in patterns:
        if _glob_to_regex(pat).match(rel):
            return pat
    return None


# =========================================================================
# 三轴检查
# =========================================================================


def check_size(bundle_root: Path, profile: str, bundle_manifest: Dict[str, Any]) -> Tuple[bool, Dict[str, Any]]:
    total = 0
    count = 0
    for p in bundle_root.rglob("*"):
        if p.is_file():
            try:
                total += p.stat().st_size
                count += 1
            except OSError:
                pass
    size_mb = total / (1024 * 1024)
    # 2026-09-19 大王定调「全量部署包不瘦身」：正常态 manifest 未声明 size_budget_mb
    # → budget=None → 恒 ok（纯观测轴，不做大小判定）。机制保留为柔性预留：
    # 若某 profile 重新声明 size_budget_mb 则自动恢复判定（无需改代码）。
    budgets = bundle_manifest.get("size_budget_mb") or {}
    budget = budgets.get(profile)
    ok = budget is None or size_mb <= float(budget)
    return ok, {
        "bundle_root": str(bundle_root),
        "files": count,
        "size_mb": round(size_mb, 2),
        "budget_mb": budget,
        "profile": profile,
    }


# v0.9.1 · installer.refresh_bundle 末尾注入的发行包专属文件（SSOT 在
# siqqis_core_manifest/siqqis_core_env_default.example；被重命名为 bundle/.env.development.example）。
# 它们的模式恰好命中业务 denylist（.env.development.example），但它们是发行包合法 SSOT
# 成员，不走 core/shared literal override 路径，所以这里白名单明确豁免。
_INSTALLER_INJECTED_WHITELIST = frozenset(
    {
        ".env.development.example",
    }
)


def check_redline(bundle_root: Path, siqqis_core_manifest_dir: Path) -> Tuple[bool, Dict[str, Any]]:
    """扫 bundle 下所有文件 · 命中 denylist 即红灯（literal core/shared 可 override）"""
    deny = _load_patterns(siqqis_core_manifest_dir / "denylist.txt")
    core = _load_patterns(siqqis_core_manifest_dir / "core.txt")
    shared = _load_patterns(siqqis_core_manifest_dir / "shared.txt")
    literal_overrides = {p for p in (core + shared) if _is_literal(p)}

    hits: List[Dict[str, str]] = []
    for p in bundle_root.rglob("*"):
        if not p.is_file():
            continue
        rel = p.relative_to(bundle_root).as_posix()
        if rel in literal_overrides or rel in _INSTALLER_INJECTED_WHITELIST:
            continue
        if Path(rel).name == ".gitkeep":  # 空目录占位非内容 · 不触发红线（runtime_state_roots 预创建契约）
            continue
        if "__pycache__" in Path(rel).parts:  # Python 编译缓存 · 运行产物非发行内容（gate 自身 import 也会生成）
            continue
        hit = _match_any(rel, deny)
        if hit:
            hits.append({"rel": rel, "denylist_pattern": hit})

    return (not hits), {
        "hits": len(hits),
        "samples": hits[:20],
    }


# 业务关键词守卫 · 根锚 glob（不匹配 SIQQIS_CORE 内部命名重用 · 如 siqqis_core/src/siqqis_core/api_gateway/）
_BUSINESS_PATH_GLOBS = [
    "human_review/**",
    "pipeline/**",
    "api_gateway/**",
    "creative_storage/**",
    "dispatch/**",
    "services/dazhi/**",
    "services/meiyu/**",
    "services/plumber/**",
    "narration/**",
    "editing/**",
    "video_center/**",
    "workflow_studio/**",
    "splitbook/**",
    # 注: frp/ nginx/ 作为配置蓝图在 config/ 下可能合法 · 只拦根级独立目录
    "frp/**",
    "nginx/**",
]


def check_business_keywords(bundle_root: Path) -> Tuple[bool, Dict[str, Any]]:
    """bundle 里命中业务根级目录的 glob → 红灯。
    精细规则: 只匹配「业务名作为根目录」的路径，不匹配 siqqis_core/src/siqqis_core/api_gateway/
    （SIQQIS_CORE 核心自带 pipeline/api_gateway 命名，属合法载荷）。
    """
    hits: List[Dict[str, str]] = []
    for p in bundle_root.rglob("*"):
        if not p.is_file():
            continue
        rel = p.relative_to(bundle_root).as_posix()
        hit = _match_any(rel, _BUSINESS_PATH_GLOBS)
        if hit:
            hits.append({"rel": rel, "pattern": hit})

    return (not hits), {
        "hits": len(hits),
        "patterns_checked": _BUSINESS_PATH_GLOBS,
        "samples": hits[:20],
    }


def check_init_contract(bundle_manifest: Dict[str, Any]) -> Tuple[bool, Dict[str, Any]]:
    """bundle_manifest.json 必须是 v2 且正确引用主仓 siqqis_core_manifest/profiles.json"""
    errors: List[str] = []
    schema = bundle_manifest.get("schema_version")
    if not schema or str(schema).split(".")[0] != "2":
        errors.append(f"schema_version must be 2.x, got: {schema}")

    mrm = bundle_manifest.get("main_repo_manifest") or {}
    for k in ("source_repo", "profiles_json", "core_txt", "shared_txt", "denylist_txt"):
        if not mrm.get(k):
            errors.append(f"main_repo_manifest missing key: {k}")

    profiles = bundle_manifest.get("bundle_profiles") or {}
    if not profiles:
        errors.append("bundle_profiles empty")
    for name, spec in profiles.items():
        if "siqqis_core_manifest_profile" not in spec:
            errors.append(f"bundle_profiles.{name} missing siqqis_core_manifest_profile")

    return (not errors), {
        "schema_version": schema,
        "errors": errors,
        "profiles_count": len(profiles),
    }


# =========================================================================
# Main
# =========================================================================


def main() -> int:
    ap = argparse.ArgumentParser(description="SIQQIS_CORE release gate · v0.9.0 Phase 5a")
    ap.add_argument("--bundle-root", required=True, help="siqqisSIQQIS_CORE/bundle 目录")
    ap.add_argument("--bundle-manifest", required=True, help="siqqisSIQQIS_CORE/bundle_manifest.json")
    ap.add_argument(
        "--siqqis_core-manifest-dir",
        default=str(ROOT / "siqqis_core_manifest"),
        help="OneTakeMVP/siqqis_core_manifest/ 目录（含 core.txt / shared.txt / denylist.txt）",
    )
    ap.add_argument("--profile", default="full-control-plane", help="bundle profile 名字")
    ap.add_argument("--json", action="store_true", help="输出 JSON 报告（人读/CI 两用）")
    args = ap.parse_args()

    bundle_root = Path(args.bundle_root).resolve()
    if not bundle_root.is_dir():
        return _fatal(f"bundle_root not a dir: {bundle_root}")

    bm_path = Path(args.bundle_manifest).resolve()
    if not bm_path.is_file():
        return _fatal(f"bundle_manifest not found: {bm_path}")
    try:
        bm = json.loads(bm_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        return _fatal(f"bundle_manifest not valid JSON: {e}")

    siqqis_core_dir = Path(args.siqqis_core_manifest_dir).resolve()
    if not siqqis_core_dir.is_dir():
        return _fatal(f"siqqis_core_manifest dir not found: {siqqis_core_dir}")

    results: Dict[str, Any] = {"profile": args.profile, "bundle_root": str(bundle_root)}

    ok_s, det_s = check_size(bundle_root, args.profile, bm)
    results["size"] = {"ok": ok_s, **det_s}
    ok_r, det_r = check_redline(bundle_root, siqqis_core_dir)
    results["redline"] = {"ok": ok_r, **det_r}
    ok_b, det_b = check_business_keywords(bundle_root)
    results["business"] = {"ok": ok_b, **det_b}
    ok_i, det_i = check_init_contract(bm)
    results["init"] = {"ok": ok_i, **det_i}

    all_ok = ok_s and ok_r and ok_b and ok_i
    results["all_ok"] = all_ok

    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=2))
    else:
        print("=" * 72)
        print(f"[siqqis_core_release_gate] profile={args.profile}  bundle={bundle_root}")
        print("=" * 72)
        for axis in ("size", "redline", "business", "init"):
            r = results[axis]
            badge = "✅" if r["ok"] else "❌"
            print(
                f"{badge} {axis:<10} {json.dumps({k: v for k, v in r.items() if k != 'samples'}, ensure_ascii=False)}"
            )
            samples = r.get("samples") or []
            if samples:
                for s in samples[:5]:
                    print(f"    - {s}")
                if len(samples) > 5:
                    print(f"    ... and {len(samples) - 5} more")
        print("=" * 72)
        print(f"{'✅ PASS' if all_ok else '❌ FAIL'} overall")

    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
