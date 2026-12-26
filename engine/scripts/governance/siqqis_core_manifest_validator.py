#!/usr/bin/env python3
"""
siqqis_core_manifest_validator.py — 验证主仓每个 tracked file 都被 siqqis_core_manifest 归类

三个检查模式:
  1. coverage: 遍历 git ls-files，每个文件必须被 core/shared/business_exclusions/denylist/historical_debt 之一 claim；未 claim 红灯
  2. profile:  按 profile 模拟组 bundle 计数（不产出，只打印文件数 + 预估 MB），供 bundle 组装前 dry-run
  3. conflict: 检测 core 与 denylist 是否同时命中（除 business_exclusions 的显式 override）

Usage:
  python scripts/governance/siqqis_core_manifest_validator.py                     # 默认 coverage
  python scripts/governance/siqqis_core_manifest_validator.py --mode profile --profile lite
  python scripts/governance/siqqis_core_manifest_validator.py --mode profile --profile full-control-plane
  python scripts/governance/siqqis_core_manifest_validator.py --mode conflict

修改前置条件:
- 已读 siqqis_core_manifest/README.md（语义 + 优先级算法）
- 清单文件路径: siqqis_core_manifest/{core,shared,business_exclusions,denylist,historical_debt}.txt

修改约束:
- 命中判定用 PurePosixPath.match（跟 check_commercial_release_paths 保持一致）
- 对于单名文件（无 /），如 "README.md"，*.txt pattern 不匹配；需要显式列出
- 优先级（高到低）: denylist > historical_debt > business_exclusions > core > shared
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from functools import lru_cache
from pathlib import Path, PurePosixPath
from typing import Any, Dict, Iterable, List, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent.parent
MANIFEST_DIR = ROOT / "siqqis_core_manifest"

# Windows 控制台默认 GBK 代码页无法输出 ❌/✅ 等非 ASCII 字符（UnicodeEncodeError 崩溃），
# 统一 UTF-8 输出 + errors=replace，保证治理脚本在 GBK 控制台下可跑（先例: scripts/hooks/hook_health.py）
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")


def _norm(p: str) -> str:
    return (p or "").strip().replace("\\", "/")


def _load_patterns(txt_path: Path) -> List[str]:
    if not txt_path.is_file():
        return []
    patterns: List[str] = []
    for line in txt_path.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        # 去掉行内注释（# 前空格必须存在以避免误杀路径中的 # ）
        if "  #" in s:
            s = s.split("  #", 1)[0].strip()
        elif " #" in s:
            s = s.split(" #", 1)[0].strip()
        if s:
            patterns.append(s)
    return patterns


@lru_cache(maxsize=4096)
def _glob_to_regex(pat: str) -> re.Pattern:
    """将 glob 模式转为「根锚定」regex，语义：

    - `**/x`      → 任意层前缀 + x      （等价 `(?:.*/)?x`）
    - `x/**`      → x 下任意深度        （等价 `x(?:/.*)?`）
    - `**` 独立   → 任意路径            （`.*`）
    - `*`         → 当前段任意字符      （`[^/]*`）
    - `?`         → 单字符不含 /        （`[^/]`）
    - 其他字面量  → re.escape

    全部从根锚定（`^…$`），杜绝 `events/**` 误伤 `data/_trash/.../events/xx`。
    """
    i = 0
    n = len(pat)
    out: List[str] = ["^"]
    while i < n:
        c = pat[i]
        if c == "*":
            if i + 1 < n and pat[i + 1] == "*":
                # `**`
                if i + 2 < n and pat[i + 2] == "/":
                    # `**/` → 匹配「0 或多段路径 + /」
                    out.append(r"(?:.*/)?")
                    i += 3
                    continue
                if i == 0 or pat[i - 1] == "/":
                    if i + 2 == n:
                        out.append(r".*")
                        i += 2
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
            out.append(pat[i : j + 1])  # 字符类原样透传（glob 与 regex 兼容）
            i = j + 1
            continue
        out.append(re.escape(c))
        i += 1
    out.append("$")
    return re.compile("".join(out))


def _match_any(rel: str, patterns: Iterable[str]) -> Optional[str]:
    """命中首个 pattern 即返回；None 表示未命中。

    根锚定 glob 语义（同 .gitignore / Bazel）：
      - 不带 `**/` 前缀的 pattern 必须从工作区根对齐
      - `events/**` 只匹配根下 events/ 树，不匹配 `data/_trash/.../events/xx`
      - `*.png` 只匹配根级文件（下层 png 需 `**/*.png`）
    """
    for pat in patterns:
        rx = _glob_to_regex(pat)
        if rx.match(rel):
            return pat
    return None


def _git_tracked_files() -> List[str]:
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


def _load_manifests() -> Dict[str, List[str]]:
    return {
        "core": _load_patterns(MANIFEST_DIR / "core.txt"),
        "shared": _load_patterns(MANIFEST_DIR / "shared.txt"),
        "business_exclusions": _load_patterns(MANIFEST_DIR / "business_exclusions.txt"),
        "denylist": _load_patterns(MANIFEST_DIR / "denylist.txt"),
        "historical_debt": _load_patterns(MANIFEST_DIR / "historical_debt.txt"),
    }


def _is_literal(pat: str) -> bool:
    """pattern 是否为具名路径（不含 glob 元字符）"""
    return not any(c in pat for c in ("*", "?", "["))


# ADR-0365 §1.4: 发行包外壳资产 —— bundle 根 13 个 launcher，SSOT 在母仓
# siqqis_core/release_scripts/（denylist 归类），由 installer 注入 bundle 根。
# coverage 检查豁免（同 siqqis_core_release_gate _INSTALLER_INJECTED_WHITELIST 先例），
# 否则在 bundle 内跑 coverage 时会误报 unclaimed。
_BUNDLE_SHELL_ALLOWLIST = frozenset({
    "run.bat", "run.ps1", "run.sh", "stop.bat", "stop.sh",
    "run-siqqis_core-admin.bat", "run-siqqis_core-admin.sh",
    "run-king-console.bat", "run-king-console.sh",
    "run-king-daemon.bat", "run-king-daemon.sh",
    "smoke-king-console.bat", "smoke-king-console.sh",
})


def _frontmatter_status(rel: str) -> Optional[str]:
    """读文档 frontmatter status（ADR-0365 Wave 3 · 生命周期感知）。

    仅对 docs/*.md 生效；非文档返回 None。读失败宽容处理（不阻断分类）。
    """
    if not rel.startswith("docs/") or not rel.endswith(".md"):
        return None
    p = ROOT / rel
    try:
        if not p.is_file():
            return None
        head = p.read_text(encoding="utf-8", errors="replace")[:500]
        m = re.search(r"^status:\s*(\S+)", head, re.M)
        return m.group(1) if m else None
    except OSError:
        return None


# 生命周期 DROP 集：开发态历史文档不进发行包（铁律 4 硬隔离的代码化）
_LIFECYCLE_DROP = frozenset({"superseded", "archived", "deprecated"})


def classify_for_bundle(rel: str, manifests: Dict[str, List[str]]) -> Tuple[str, Optional[str]]:
    """按优先级算出"进包决策 + 命中 pattern"：

    0. core/shared 具名路径（literal · 无 glob 元字符）最高优先级 — 绕开 denylist 吞
    1. denylist → DROP
    2. historical_debt → DROP
    3. business_exclusions → DROP
    4. 文档生命周期（ADR-0365 Wave 3）：docs/*.md status 在 DROP 集 → DROP
    5. core glob → KEEP
    6. shared glob → KEEP
    7. 其他 → UNCLAIMED
    """
    # Priority 0: core/shared 的具名路径 literal 匹配 — 最高（因为要压过 glob denylist）
    for pat in manifests["core"]:
        if _is_literal(pat) and rel == pat:
            return "core", pat
    for pat in manifests["shared"]:
        if _is_literal(pat) and rel == pat:
            return "shared", pat

    hit = _match_any(rel, manifests["denylist"])
    if hit:
        return "denylist", hit
    hit = _match_any(rel, manifests["historical_debt"])
    if hit:
        return "historical_debt", hit
    hit = _match_any(rel, manifests["business_exclusions"])
    if hit:
        return "business_exclusions", hit
    st = _frontmatter_status(rel)
    if st in _LIFECYCLE_DROP:  # ADR-0365 Wave 3: 历史文档不进发行包
        return "lifecycle_drop", st
    hit = _match_any(rel, manifests["core"])
    if hit:
        return "core", hit
    hit = _match_any(rel, manifests["shared"])
    if hit:
        return "shared", hit
    return "unclaimed", None


def mode_coverage(manifests: Dict[str, List[str]]) -> int:
    files = _git_tracked_files()
    counts: Dict[str, int] = {
        k: 0 for k in ("core", "shared", "denylist", "historical_debt", "business_exclusions", "lifecycle_drop", "unclaimed")
    }
    unclaimed: List[str] = []
    size_mb: Dict[str, float] = {k: 0.0 for k in counts}

    for rel in files:
        if rel in _BUNDLE_SHELL_ALLOWLIST:  # ADR-0365 §1.4 发行包外壳豁免
            continue
        layer, _pat = classify_for_bundle(rel, manifests)
        counts[layer] += 1
        try:
            sz = (ROOT / rel).stat().st_size if (ROOT / rel).is_file() else 0
        except OSError:
            sz = 0
        size_mb[layer] += sz / (1024 * 1024)
        if layer == "unclaimed":
            unclaimed.append(rel)

    total = len(files)
    print(f"# siqqis_core_manifest coverage report")
    print(f"# tracked files: {total}")
    print(f"# {'layer':<25s}{'files':>8s}{'MB':>10s}")
    for layer in ("core", "shared", "denylist", "historical_debt", "business_exclusions", "lifecycle_drop", "unclaimed"):
        print(f"  {layer:<25s}{counts[layer]:>8d}{size_mb[layer]:>10.2f}")

    if unclaimed:
        print(
            f"\n❌ UNCLAIMED: {len(unclaimed)} file(s) — each must be claimed by core / shared / business_exclusions / denylist / historical_debt"
        )
        for rel in unclaimed[:50]:
            print(f"   {rel}")
        if len(unclaimed) > 50:
            print(f"   ... and {len(unclaimed) - 50} more")
        return 1

    print("\n✅ all tracked files claimed")
    return 0


def _load_profile(name: str) -> Dict[str, Any]:
    profiles_path = MANIFEST_DIR / "profiles.json"
    data = json.loads(profiles_path.read_text(encoding="utf-8"))
    profiles = data.get("profiles") or {}
    if name not in profiles:
        raise ValueError(f"profile not found: {name}; available: {list(profiles.keys())}")
    return profiles[name]


def mode_profile(manifests: Dict[str, List[str]], profile_name: str) -> int:
    profile = _load_profile(profile_name)
    files = _git_tracked_files()

    include_layers = set(profile.get("include", []))  # 例如 ["core.txt", "shared.txt"]
    include_layers_norm = {p.replace(".txt", "") for p in include_layers}
    subset_patterns = profile.get("include_shared_subset") or []
    use_subset = bool(subset_patterns) and "shared" not in include_layers_norm and "shared.txt" not in include_layers

    kept: List[Tuple[str, str]] = []
    total_size = 0
    for rel in files:
        layer, pat = classify_for_bundle(rel, manifests)
        if layer in ("denylist", "historical_debt", "business_exclusions", "lifecycle_drop"):
            continue
        if layer == "core" and "core" in include_layers_norm:
            kept.append((rel, "core"))
        elif layer == "shared":
            if "shared" in include_layers_norm:
                kept.append((rel, "shared"))
            elif use_subset and _match_any(rel, subset_patterns):
                kept.append((rel, "shared-subset"))

    for rel, _lay in kept:
        try:
            total_size += (ROOT / rel).stat().st_size if (ROOT / rel).is_file() else 0
        except OSError:
            pass

    budget = (json.loads((MANIFEST_DIR / "profiles.json").read_text(encoding="utf-8")).get("size_budget_mb") or {}).get(
        profile_name
    )

    total_mb = total_size / (1024 * 1024)
    print(f"# profile = {profile_name}  (dry-run)")
    print(f"# kept files: {len(kept)}")
    # 2026-09-19 定调：全量部署包不瘦身——未声明预算时只报测量值，不做判定
    budget_note = f"budget: {budget} MB" if budget is not None else "no budget（不判定 · 2026-09-19 定调）"
    print(f"# total size: {total_mb:.2f} MB  ({budget_note})")

    counts: Dict[str, int] = {"core": 0, "shared": 0, "shared-subset": 0}
    for _rel, lay in kept:
        counts[lay] = counts.get(lay, 0) + 1
    for lay, c in counts.items():
        print(f"    {lay:<15s}: {c}")

    if budget is not None and total_mb > budget:
        print(f"\n❌ size OVER budget: {total_mb:.2f} > {budget} MB")
        return 1

    if budget is None:
        print("\n✅ no budget（全量部署包不瘦身 · 2026-09-19 定调 · 不判定）")
    else:
        print("\n✅ within budget")
    return 0


def mode_conflict(manifests: Dict[str, List[str]]) -> int:
    """检测: 文件同时命中 core/shared 和 denylist，且未被 business_exclusions 或 priority-0 literal override
    —— 这种情况说明 business_exclusions 漏列，红灯"""
    files = _git_tracked_files()
    conflicts: List[Tuple[str, str, str]] = []

    core_literals = {p for p in manifests["core"] if _is_literal(p)}
    shared_literals = {p for p in manifests["shared"] if _is_literal(p)}

    for rel in files:
        deny = _match_any(rel, manifests["denylist"])
        core = _match_any(rel, manifests["core"])
        shared = _match_any(rel, manifests["shared"])
        if not deny:
            continue
        if not (core or shared):
            continue
        exc = _match_any(rel, manifests["business_exclusions"])
        if exc:
            continue  # 已被显式 override
        # priority-0 literal override: 文件被 core/shared 的具名路径精确命中 → 合法（压 glob denylist）
        if rel in core_literals or rel in shared_literals:
            continue
        hit_pos = core or shared
        conflicts.append((rel, str(hit_pos), deny))

    if conflicts:
        print(
            f"❌ CONFLICT: {len(conflicts)} file(s) matched by BOTH positive anchor AND denylist without business_exclusions override"
        )
        for rel, pos, deny in conflicts[:40]:
            print(f"   {rel}")
            print(f"     positive: {pos}")
            print(f"     denylist: {deny}")
        if len(conflicts) > 40:
            print(f"   ... and {len(conflicts) - 40} more")
        return 1

    print("✅ no conflicts between positive anchors and denylist")
    return 0


def _release_facing_docs() -> List[str]:
    """发行面产品文档清单（v0.9.10 宿主中立化）：孪生醒来第一眼会读的产品面文档。
    这些文档中第三方 IDE 品牌词只允许出现在宿主投影/适配语境。"""
    globs = [
        r"^README\.md$",
        r"^README_QUICK_START\.md$",
        r"^START_HERE\.md$",
        r"^ONBOARDING_.+",
        r"^SIQQIS_SIQQIS_ATLAS\.md$",
        r"^SIQQIS_LINEAGE\.md$",
        r"^UPGRADE_V1_ABILITY_MANIFEST\.md$",
        r"^docs/00-overview/.+",
        r"^bundle/docs/00-overview/.+",
    ]
    pats = [re.compile(g) for g in globs]
    return [f for f in _git_tracked_files() if any(p.match(f) for p in pats)]


_BRAND_RE = re.compile(r"\b(Cursor|Qoder|Windsurf|VS\s?Code)\b")
_CONTEXT_ALLOW = ("宿主", "投影", "适配", "adapter", "host")


def mode_brand_neutrality() -> int:
    """lint（v0.9.10）：发行面产品文档中出现裸第三方 IDE 品牌词且不在宿主投影语境 → 告警。
    锋利一刀：只做发行面清单内文档，不做全仓正则天网；告警级（exit 0）供治理巡检消费。"""
    hits: List[Tuple[str, int, str]] = []
    for rel in _release_facing_docs():
        path = Path(rel)
        if not path.exists():
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for i, line in enumerate(text.splitlines(), 1):
            if not _BRAND_RE.search(line):
                continue
            low = line.lower()
            if any(k in low for k in _CONTEXT_ALLOW):
                continue  # 宿主投影语境，允许
            hits.append((rel, i, line.strip()[:120]))

    if hits:
        print(f"⚠️ BRAND-NEUTRALITY: {len(hits)} bare IDE-brand mention(s) outside host-projection context:")
        for rel, i, snip in hits[:40]:
            print(f"   {rel}:{i}: {snip}")
        if len(hits) > 40:
            print(f"   ... and {len(hits) - 40} more")
        print("   处置：改写为“宿主 IDE / 投影层”语境，或确认属于宿主适配说明后补语境词")
    else:
        print("✅ release-facing docs are host-brand neutral")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="SIQQIS_CORE manifest validator · siqqis_core_manifest/*.txt + profiles.json")
    ap.add_argument("--mode", choices=["coverage", "profile", "conflict", "brand-neutrality"], default="coverage")
    ap.add_argument("--profile", default="full-control-plane", help="profile name (when --mode profile)")
    args = ap.parse_args()

    manifests = _load_manifests()

    if args.mode == "coverage":
        return mode_coverage(manifests)
    if args.mode == "profile":
        return mode_profile(manifests, args.profile)
    if args.mode == "conflict":
        return mode_conflict(manifests)
    if args.mode == "brand-neutrality":
        return mode_brand_neutrality()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
