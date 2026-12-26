#!/usr/bin/env python3
"""eng-sharingan · rule_draft 铁律校验 · pre-commit / CI 共用

SSOT: docs/platform/SHARINGAN_ENGINE_SSOT.md
铁律：
  ① source=eng-sharingan 的 draft 必须有非空 external_citations（不闭门造车）
  ② 任何 draft 的 frontmatter touches_core_identity: true → 拒（VIGIL v2 core-identity immutability）

用法：
  python scripts/governance/check_rule_draft_iron_rules.py             # 全量扫描
  python scripts/governance/check_rule_draft_iron_rules.py --staged-only  # 仅查 git 暂存区
  python scripts/governance/check_rule_draft_iron_rules.py --path <file>  # 单文件

退码：
  0 · 全部合规
  1 · 发现铁律违规
  2 · 参数错误 / IO 异常
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple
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
DRAFT_DIR = ROOT / "docs" / "proposals" / "rule_drafts"

_FRONTMATTER_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*\n", re.DOTALL)
_VALID_STATUSES = frozenset({"draft", "merged", "dismissed", "superseded"})
_SUPERSEDED_EVIDENCE_RE = re.compile(r"(已由|覆盖|替代|superseded|replaced)", re.IGNORECASE)
_DISMISSED_REASON_RE = re.compile(r"(不值得|一次性|dismissed|关闭|无需|N/A)", re.IGNORECASE)


def _parse_frontmatter(text: str) -> Dict[str, Any]:
    """极简 YAML frontmatter 解析器（避免 pyyaml 依赖）。

    支持：
      - key: value
      - key:               （下面跟 - item 列表）
          - url: ...
            source_type: ...
      - bool/int/string 自动识别
    """
    m = _FRONTMATTER_RE.search(text)
    if not m:
        return {}
    fm_text = m.group(1)
    data: Dict[str, Any] = {}
    lines = fm_text.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        if not line.strip() or line.lstrip().startswith("#"):
            i += 1
            continue
        # 顶层 key: value 或 key:
        m_kv = re.match(r"^([A-Za-z0-9_]+)\s*:\s*(.*)$", line)
        if m_kv:
            key, val = m_kv.group(1), m_kv.group(2).strip()
            if val == "":
                # 可能是列表或嵌套对象
                items: List[Any] = []
                i += 1
                while i < len(lines):
                    nxt = lines[i]
                    if not nxt.startswith(" ") and not nxt.startswith("\t") and not nxt.startswith("-"):
                        break
                    if nxt.lstrip().startswith("- "):
                        item_content = nxt.lstrip()[2:]
                        sub: Dict[str, Any] = {}
                        m_sub = re.match(r"^([A-Za-z0-9_]+)\s*:\s*(.*)$", item_content)
                        if m_sub:
                            sub[m_sub.group(1)] = _coerce(m_sub.group(2).strip())
                        else:
                            items.append(_coerce(item_content.strip()))
                            i += 1
                            continue
                        i += 1
                        while i < len(lines):
                            cont = lines[i]
                            if not cont.startswith("  ") or cont.lstrip().startswith("- "):
                                break
                            m_cont = re.match(r"^\s+([A-Za-z0-9_]+)\s*:\s*(.*)$", cont)
                            if m_cont:
                                sub[m_cont.group(1)] = _coerce(m_cont.group(2).strip())
                            i += 1
                        items.append(sub)
                    else:
                        i += 1
                data[key] = items
            else:
                data[key] = _coerce(val)
                i += 1
        else:
            i += 1
    return data


def _coerce(v: str) -> Any:
    if v.lower() in ("true", "yes"):
        return True
    if v.lower() in ("false", "no"):
        return False
    if v.isdigit():
        return int(v)
    # 去掉引号
    if (v.startswith('"') and v.endswith('"')) or (v.startswith("'") and v.endswith("'")):
        return v[1:-1]
    return v


def check_draft(path: Path) -> List[str]:
    """返回违规原因列表 · 空列表 = 合规。"""
    violations: List[str] = []
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except Exception as exc:
        return [f"read_error: {exc}"]

    fm = _parse_frontmatter(text)
    if not fm:
        return []  # 无 frontmatter 的 README 等不校验

    source = str(fm.get("source", "")).strip()
    touches = fm.get("touches_core_identity")
    citations = fm.get("external_citations") or []

    # 铁律 ① · sharingan 源 draft 必须有外部引用
    if source == "eng-sharingan":
        if not citations or not isinstance(citations, list) or len(citations) == 0:
            violations.append(
                "iron_rule_1_external_citations_empty · source=eng-sharingan 必须有非空 external_citations"
            )
        else:
            for idx, c in enumerate(citations):
                if isinstance(c, dict):
                    url = c.get("url") or ""
                    if not str(url).startswith(("http://", "https://")):
                        violations.append(f"iron_rule_1_citation_{idx}_invalid_url · url={url!r}")

    # 铁律 ② · 任何 draft 若 touches_core_identity=true → 拒
    if touches is True:
        violations.append("iron_rule_2_touches_core_identity · VIGIL v2 核心身份不可改")

    return violations


def check_status_hygiene(path: Path) -> List[str]:
    """检查 rule draft 生命周期状态是否带有足够解释。

    该检查用于 CI / focused tests；pre-commit 默认仍只执行铁律，避免历史草案一次性阻塞。
    """
    violations: List[str] = []
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except Exception as exc:
        return [f"read_error: {exc}"]

    fm = _parse_frontmatter(text)
    if not fm:
        return []
    m = _FRONTMATTER_RE.search(text)
    body = text[m.end() :] if m else text
    status = str(fm.get("status", "")).strip()
    if status not in _VALID_STATUSES:
        violations.append(f"status_invalid · status={status!r} allowed={sorted(_VALID_STATUSES)}")
        return violations
    if status == "superseded" and not _SUPERSEDED_EVIDENCE_RE.search(body):
        violations.append("status_superseded_missing_evidence · superseded 必须写明替代/覆盖证据")
    if status == "dismissed" and not _DISMISSED_REASON_RE.search(body):
        violations.append("status_dismissed_missing_reason · dismissed 必须写明不沉淀原因")
    return violations


def _git_staged_drafts() -> List[Path]:
    try:
        proc = subprocess.run(
            ["git", "diff", "--cached", "--name-only", "--diff-filter=ACMR"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            timeout=15, encoding="utf-8", errors="replace",
        )
        files = [
            f for f in proc.stdout.splitlines() if f.startswith("docs/proposals/rule_drafts/") and f.endswith(".md")
        ]
        return [ROOT / f for f in files if (ROOT / f).exists()]
    except Exception:
        return []


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="rule_draft 铁律校验")
    ap.add_argument("--staged-only", action="store_true", help="仅查 git 暂存区的 draft")
    ap.add_argument("--path", help="单文件校验")
    ap.add_argument("--status-hygiene", action="store_true", help="同时检查 draft/superseded/dismissed 生命周期说明")
    ap.add_argument("--quiet", action="store_true", help="仅打错误")
    args = ap.parse_args(argv)

    if args.path:
        p_in = Path(args.path)
        paths = [p_in if p_in.is_absolute() else (ROOT / p_in).resolve()]
    elif args.staged_only:
        paths = _git_staged_drafts()
    else:
        paths = sorted(DRAFT_DIR.glob("draft_*.md"))

    if not paths:
        if not args.quiet:
            print("[rule_draft_iron_rules] 无 draft 待查 · OK")
        return 0

    any_violation = False
    checked = 0
    for p in paths:
        # 跳过 quarantined 标记
        if ".quarantined" in p.name:
            continue
        checked += 1
        vios = check_draft(p)
        if args.status_hygiene:
            vios.extend(check_status_hygiene(p))
        if vios:
            any_violation = True
            try:
                rel = p.relative_to(ROOT)
            except ValueError:
                rel = p
            print(f"❌ {rel}", file=sys.stderr)
            for v in vios:
                print(f"    · {v}", file=sys.stderr)

    if any_violation:
        print(f"\n[rule_draft_iron_rules] {checked} checked · 有违规 · 拒绝提交", file=sys.stderr)
        print(
            "  → 修复方式：补 external_citations / status 说明；或把 touches_core_identity 改回 false", file=sys.stderr
        )
        return 1

    if not args.quiet:
        print(f"[rule_draft_iron_rules] {checked} checked · 全部合规 ✅")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
