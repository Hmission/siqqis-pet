"""文档 frontmatter 自动修复器 — 歼灭 `test_doc_frontmatter.py` 191 条失败存量。

---

## 设计原则

1. **保守补齐**：只补缺失字段，不覆盖已存在的值（除非 `--force-module`）。
2. **基于证据推断**：
   - `doc_id` ← 文件 stem（保留原大小写/连字符，符合现仓既有约定）。
   - `module`  ← 文档**直接父目录名**（`docs/<module>/...`；嵌套如 `docs/platform/schemas/X.md` → `schemas`）。
   - `type`    ← 文件名关键字启发式（SSOT / RETRO / PLAN / REPORT / DESIGN / SOP / …）。
   - `status`  ← 默认 `active`（允许后续人工改 `archived`/`deprecated`）。
   - `created` ← `git log --diff-filter=A --format=%ad --date=short -1 <path>`，拿不到回退到 `today`。
   - `updated` ← `git log --format=%ad --date=short -1 <path>`，回退 `today`。
3. **可灰度**：`--dry-run`（默认）先出报告，`--apply` 才落盘。
4. **对齐 `test_doc_frontmatter.py`**：复用其 `parse_frontmatter` 语义（`---` 块 / `key: value` 简析）。
5. **与 `build_all_indexes.build_doc_index()` 协同**：修完后提示调用方 rebuild，让 KG / INDEX 当场纳入。

## Usage

```
python scripts/governance/doc_frontmatter_repair.py                    # dry-run
python scripts/governance/doc_frontmatter_repair.py --apply            # 真正落盘
python scripts/governance/doc_frontmatter_repair.py --only required    # 只补必填字段
python scripts/governance/doc_frontmatter_repair.py --only exists --apply
```

## 归属

- 关联治理债：`SESSION_TECH_DEBT_LEDGER_WIN_0AED8CDE §1.2`
- 关联 SSOT：`PSEUDO_STABILITY_GOVERNANCE_SSOT`（文档元信息缺失属 C5 manifest-missing-files 近邻类）
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

_DOCS_DIR = _ROOT / "docs"

_REQUIRED_FIELDS = ("doc_id", "module", "type", "status")

# 排除与 test_doc_frontmatter.py 对齐
_SKIP_NAMES = {"README.md", "INDEX.md"}
_SKIP_DIR_PARTS = {"_cursor_session"}


# =====================================================================
# 类型启发式
# =====================================================================

_TYPE_RULES = [
    # 顺序敏感：先特定，后通用
    (re.compile(r"\bSSOT\b"), "ssot"),
    (re.compile(r"RETRO|POSTMORTEM|AFTER_ACTION"), "retro"),
    (re.compile(r"ROADMAP|PLAN(?!A)|EXECUTION_PLAN|BATTLEPLAN"), "plan"),
    (re.compile(r"REPORT|EVIDENCE|VERIFICATION|AUDIT|DIAGNOSIS"), "evidence"),
    (re.compile(r"DESIGN|ARCHITECTURE|SPEC\b|BLUEPRINT"), "design"),
    (re.compile(r"SOP|RUNBOOK|PLAYBOOK|CHECKLIST"), "sop"),
    (re.compile(r"PROTOCOL|CONTRACT"), "protocol"),
    (re.compile(r"MATRIX|INDEX\b"), "reference"),
    (re.compile(r"DEPLOY|MIGRATION"), "ops"),
]


def infer_type(stem: str) -> str:
    s = stem.upper()
    for pat, kind in _TYPE_RULES:
        if pat.search(s):
            return kind
    return "doc"


def infer_module(path: Path) -> str:
    return path.parent.name


# =====================================================================
# frontmatter 解析 / 序列化
# =====================================================================

_FRONTMATTER_RE = re.compile(r"^(---\s*\n)(.*?)(\n---\s*\n?)", re.DOTALL)


def _looks_like_real_frontmatter(block: str) -> bool:
    """判定是不是真的 YAML frontmatter，而非"正文段落被两条 `---` 误夹"。

    若发现以下任一信号，视为坏/非 frontmatter（拒绝解析，交给人工/--force）：
      - 块长超过 40 行（真实 frontmatter 极少超 40 行）
      - 块内出现围栏代码（```）
      - 块内超过 30% 的行既不匹配 `key: value` 也不匹配子列表 `  - item`
      - **Markdown 标题**占比过高（> 20%）且 key:value 不占主导（< 60%）
        —— 允许 YAML 注释形式的 `# ...` 少量出现（night_backlog TEMPLATE.md 这类合法用法）。
    """
    lines = block.splitlines()
    if len(lines) > 40:
        return False
    if any("```" in ln for ln in lines):
        return False
    meaningful = sum(1 for ln in lines if ln.strip())
    hash_lines = sum(1 for ln in lines if re.match(r"^#{1,6}\s", ln))
    kv_lines = sum(1 for ln in lines if re.match(r"^\s*[A-Za-z_][A-Za-z0-9_]*\s*:", ln))
    if hash_lines > 0:
        # 允许 YAML 注释少量出现；过多则判假
        if not (hash_lines <= max(1, int(meaningful * 0.2)) and kv_lines >= int(meaningful * 0.5)):
            return False
    bad = 0
    for ln in lines:
        if not ln.strip():
            continue
        if re.match(r"^\s*[A-Za-z_][A-Za-z0-9_]*\s*:", ln):
            continue
        if re.match(r"^\s+-\s", ln):
            continue
        if re.match(r"^\s*#", ln):  # YAML 注释
            continue
        bad += 1
    return meaningful == 0 or bad / max(meaningful, 1) < 0.3


def _reboundary_unclosed_frontmatter(text: str) -> Optional[tuple[str, str, str]]:
    # 试图为"开头 --- 但无正确闭合"的文档重新定位 frontmatter 边界。
    # 场景（win-0aed8cde 战四活体证据）：某些文档 frontmatter 只写了开头 --- ，没写结尾
    # 的 ---；正则非贪婪会误把文档正文深处的某条 markdown 分隔线当作结尾，block 膨胀
    # 到几百行，启发式再拒解析 → 永久 malformed 假稳。
    #
    # 做法：扫前 50 行，找**首个纯 Markdown 标题**（# / ## 开头但不含 `key:` 形态的行，
    # 即明确是正文而非 frontmatter 字段），把其前一个空行前视为真实的 frontmatter 结束
    # 位置，在此手动插入 --- 再尝试 parse。
    #
    # 返回 (normalized_text, block_content, trailing_text) 或 None（不适合重边界）。
    lines = text.splitlines(keepends=True)
    if not lines or not lines[0].strip().startswith("---"):
        return None

    # 在 [1, min(50, len(lines))) 内找"首个无冒号的纯 markdown 标题"
    scan_end = min(len(lines), 50)
    header_idx = None
    for i in range(1, scan_end):
        ln = lines[i]
        s = ln.strip()
        if s.startswith("```"):
            header_idx = i
            break
        m_hdr = re.match(r"^#{1,6}\s+(.*)$", s)
        if m_hdr:
            content = m_hdr.group(1)
            if re.match(r"^[A-Za-z_][A-Za-z0-9_]*\s*:", content):
                continue
            header_idx = i
            break

    if header_idx is None:
        return None

    boundary = header_idx
    while boundary > 1 and lines[boundary - 1].strip() == "":
        boundary -= 1

    block = "".join(lines[1:boundary]).rstrip("\n")
    trailing = "".join(lines[boundary:])
    if not block.strip():
        return None

    normalized = "---\n" + block + "\n---\n" + trailing
    return normalized, block, trailing


def _normalize_malformed_block(block: str) -> str:
    """对 frontmatter 块做点对点正规化，专治 win-0aed8cde 战四发现的三种 malformed 模式：

    A) 前导空格：`  key: v` → `key: v`（仅对非列表、非注释行；列表项 `  - x` 保留缩进）
    B) `## doc_id: X` → `doc_id: X`（把误写的 markdown 标题降回 YAML 字段）
    C) 同名 flow-style + block-style `relates:` 合并（去重，保留首个出现位置）

    幂等：对已经 normalized 的块再次调用返回相同结果。
    """
    lines = block.splitlines()
    normalized: list[str] = []
    for raw in lines:
        s = raw
        m = re.match(r"^(#{1,6})\s+([A-Za-z_][A-Za-z0-9_]*\s*:.*)", s)
        if m:
            s = m.group(2)
        stripped = s.lstrip()
        if stripped and not stripped.startswith("-") and not stripped.startswith("#"):
            if re.match(r"^[A-Za-z_][A-Za-z0-9_]*\s*:", stripped):
                s = stripped
        normalized.append(s)

    # C) 合并同名 relates（flow + block 同时出现时）
    out: list[str] = []
    i = 0
    seen_relates = False
    relates_items: list[str] = []
    while i < len(normalized):
        ln = normalized[i]
        m_relates_inline = re.match(r"^relates:\s*\[([^\]]*)\]\s*$", ln)
        m_relates_block = re.match(r"^relates:\s*$", ln)
        if m_relates_inline:
            items = [x.strip() for x in m_relates_inline.group(1).split(",") if x.strip()]
            relates_items.extend(items)
            seen_relates = True
            i += 1
            continue
        if m_relates_block:
            j = i + 1
            seen_item = False
            while j < len(normalized):
                nxt = normalized[j]
                mm = re.match(r"^\s*-\s+(.+?)\s*$", nxt)
                if mm:
                    relates_items.append(mm.group(1).strip())
                    seen_item = True
                    j += 1
                    continue
                if not nxt.strip():
                    j += 1
                    if not seen_item:
                        continue
                    else:
                        continue
                break
            seen_relates = True
            i = j
            continue
        out.append(ln)
        i += 1

    if seen_relates:
        seen_set: set[str] = set()
        deduped: list[str] = []
        for it in relates_items:
            if it not in seen_set:
                seen_set.add(it)
                deduped.append(it)
        out.append("relates:")
        for it in deduped:
            out.append(f"  - {it}")

    return "\n".join(out)


def _has_complex_yaml_structures(block: str) -> bool:
    """检测 frontmatter 块内是否含 `parse_frontmatter` 无法忠实保留的复杂结构。

    naive `split(":", 1)` 式 parser 会把以下结构解析成空字符串，后续
    `serialize_fields` 再写出时丢数据——**此类文件必须拒修复**，否则工具本身
    成为破坏源（C10-projection-as-truth-source 的镜像：工具把复杂真相折叠成
    贫化声明）。

    命中信号：
      - key 后仅空白 + 紧邻 `  key2:` 形态（block-style dict 子字段）
      - `items:` 这种已知复合字段（保险清单）
      - 任一行同时含 `  -` 且紧跟下一行 `    key: value`（list of dict）
    """
    lines = block.splitlines()
    for i, ln in enumerate(lines):
        m_empty_key = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\s*:\s*$", ln)
        if m_empty_key and i + 1 < len(lines):
            nxt = lines[i + 1]
            if re.match(r"^  [A-Za-z_]", nxt):
                return True
            if re.match(r"^  -\s+[A-Za-z_][A-Za-z0-9_]*\s*:", nxt):
                return True
        if re.match(r"^\s+-\s+[A-Za-z_][A-Za-z0-9_]*\s*:", ln):
            return True
    return False


def parse_frontmatter(text: str) -> Optional[dict[str, str]]:
    """返回字段 dict；保留插入顺序。不存在或疑似坏结构则 None。"""
    m = _FRONTMATTER_RE.match(text)
    if not m:
        return None
    block = m.group(2)
    if not _looks_like_real_frontmatter(block):
        return None  # 防误伤：这不像真 frontmatter（可能是两条 `---` 段落分隔误夹）
    fm: dict[str, str] = {}
    current_key: Optional[str] = None
    for raw in block.splitlines():
        if not raw.strip():
            current_key = None
            continue
        if raw.lstrip().startswith("-"):
            continue
        kv = raw.split(":", 1)
        if len(kv) != 2:
            continue
        key = kv[0].strip()
        val = kv[1].strip().strip('"').strip("'")
        fm[key] = val
        current_key = key
    return fm


def replace_frontmatter(text: str, new_block: str) -> str:
    """将文件顶部 --- ... --- 替换为新块。若没有则前插。"""
    if _FRONTMATTER_RE.match(text):
        return _FRONTMATTER_RE.sub(f"---\n{new_block}\n---\n", text, count=1)
    return f"---\n{new_block}\n---\n\n{text}"


def serialize_fields(fields: dict[str, str]) -> str:
    """标准字段序列化；字符串值用引号包裹避免解析歧义。"""
    lines: list[str] = []
    for k, v in fields.items():
        v_str = str(v)
        if re.search(r"^\s*$", v_str) or re.search(r"[:#]", v_str):
            lines.append(f'{k}: "{v_str}"')
        elif k in ("version", "created", "updated"):
            lines.append(f'{k}: "{v_str}"')
        else:
            lines.append(f"{k}: {v_str}")
    return "\n".join(lines)


# =====================================================================
# git 时间戳
# =====================================================================


def _relative_to_root(path: Path) -> str:
    """强制返回相对 `_ROOT` 的 POSIX 风格路径（CLI 外部调用传相对路径时也能兜底）。"""
    try:
        return str(path.resolve().relative_to(_ROOT)).replace("\\", "/")
    except ValueError:
        return str(path).replace("\\", "/")


def _git_date(path: Path, *, added: bool) -> Optional[str]:
    """返回 YYYY-MM-DD，或 None。"""
    args = ["git", "log", "--format=%ad", "--date=short"]
    if added:
        args += ["--diff-filter=A"]
    args += ["-1", "--", _relative_to_root(path)]
    try:
        out = subprocess.check_output(args, cwd=_ROOT, text=True, stderr=subprocess.DEVNULL, encoding="utf-8", errors="replace").strip()
        return out or None
    except Exception:
        return None


_TODAY = datetime.now(timezone.utc).strftime("%Y-%m-%d")


def date_created(path: Path) -> str:
    return _git_date(path, added=True) or _TODAY


def date_updated(path: Path) -> str:
    return _git_date(path, added=False) or _TODAY


# =====================================================================
# 修复核心
# =====================================================================


def iter_doc_files() -> list[Path]:
    files = []
    for f in _DOCS_DIR.rglob("*.md"):
        if f.name in _SKIP_NAMES:
            continue
        if any(p in _SKIP_DIR_PARTS for p in f.parts):
            continue
        if f.parent == _DOCS_DIR:
            continue
        files.append(f)
    return sorted(files)


def ensure_fields(path: Path, fm: Optional[dict[str, str]]) -> tuple[dict[str, str], list[str]]:
    """返回 (新字段 dict, 被修改的字段名列表)。"""
    fm = dict(fm or {})
    changes: list[str] = []

    stem = path.stem
    dir_module = infer_module(path)

    # doc_id
    if not fm.get("doc_id"):
        fm["doc_id"] = stem
        changes.append("doc_id")

    # module
    if not fm.get("module"):
        fm["module"] = dir_module
        changes.append("module")

    # type
    if not fm.get("type"):
        fm["type"] = infer_type(stem)
        changes.append("type")

    # status
    if not fm.get("status"):
        fm["status"] = "active"
        changes.append("status")

    # version（非必填，但若缺则补默认，避免后续检查器扩展时再漏）
    if not fm.get("version"):
        fm.setdefault("version", "0.1")

    # created/updated
    if not fm.get("created"):
        fm["created"] = date_created(path)
        changes.append("created")
    if not fm.get("updated"):
        fm["updated"] = date_updated(path)
        changes.append("updated")

    # 合规顺序（test 不强制顺序，但人读更清爽）
    preferred = ["doc_id", "module", "type", "status", "version", "created", "updated"]
    ordered: dict[str, str] = {}
    for k in preferred:
        if k in fm:
            ordered[k] = fm[k]
    for k, v in fm.items():
        if k not in ordered:
            ordered[k] = v
    return ordered, changes


def repair_module_mismatch(path: Path, fm: dict[str, str]) -> tuple[dict[str, str], list[str]]:
    """专治 `test_module_matches_directory` 失败：将 module 纠正为父目录名。"""
    dir_module = infer_module(path)
    if fm.get("module") == dir_module:
        return fm, []
    new_fm = dict(fm)
    new_fm["module"] = dir_module
    return new_fm, ["module"]


def process(path: Path, *, only: str, fix_malformed: bool = False) -> Optional[dict]:
    """
    only ∈ {exists, required, module, all}
    返回 None 表示无需修改；否则返回一个 record dict 供报告与 --apply 使用。
    reason=`malformed_frontmatter` 的记录不带 `new_text`，交人工处理。

    fix_malformed=True 时：先尝试 `_normalize_malformed_block()` 规整再重 parse，
    若规整后 parse 成功则走正常 missing_fields 补齐逻辑并**记录 normalize diff**。
    """
    text = path.read_text(encoding="utf-8", errors="replace")
    fm = parse_frontmatter(text)

    m_fence = _FRONTMATTER_RE.match(text)
    if m_fence is not None and _has_complex_yaml_structures(m_fence.group(2)):
        return {
            "path": path,
            "reason": "complex_yaml_skipped",
            "changes": [],
            "new_text": None,
        }

    has_opening_fence = m_fence is not None
    malformed_normalized: Optional[str] = None
    has_opening_dash = text.startswith("---")
    if fm is None and fix_malformed and (has_opening_fence or has_opening_dash):
        if has_opening_fence:
            m = _FRONTMATTER_RE.match(text)
            assert m is not None
            raw_block = m.group(2)
            block_line_count = raw_block.count("\n") + 1
        else:
            raw_block = ""
            block_line_count = 0

        reboundary = _reboundary_unclosed_frontmatter(text)
        if reboundary is not None:
            _, new_block, _trailing = reboundary
            normalized = _normalize_malformed_block(new_block)
            tentative_text = "---\n" + normalized + "\n---\n" + _trailing
            fm2 = parse_frontmatter(tentative_text)
            if fm2 is not None:
                text = tentative_text
                fm = fm2
                malformed_normalized = normalized

        if fm is None and has_opening_fence:
            normalized = _normalize_malformed_block(raw_block)
            if normalized != raw_block:
                tentative_text = _FRONTMATTER_RE.sub(f"---\n{normalized}\n---\n", text, count=1)
                fm2 = parse_frontmatter(tentative_text)
                if fm2 is not None:
                    text = tentative_text
                    fm = fm2
                    malformed_normalized = normalized

    if fm is None and (has_opening_fence or has_opening_dash):
        return {
            "path": path,
            "reason": "malformed_frontmatter",
            "changes": [],
            "new_text": None,
        }

    if fm is None:
        if only not in ("exists", "all"):
            return None
        new_fm, changes = ensure_fields(path, None)
        new_block = serialize_fields(new_fm)
        return {
            "path": path,
            "reason": "missing_frontmatter",
            "changes": changes,
            "new_text": replace_frontmatter(text, new_block),
        }

    def _normalized_only_record() -> Optional[dict]:
        """normalize 已生效但无其他字段改动 → 仍需持久化 normalize 结果。"""
        if malformed_normalized is None:
            return None
        return {
            "path": path,
            "reason": "malformed_normalized",
            "changes": ["normalize"],
            "new_text": text,
        }

    if only == "exists":
        return _normalized_only_record()

    missing = [f for f in _REQUIRED_FIELDS if not fm.get(f)]
    mismatch = fm.get("module") not in (None, infer_module(path))

    if only == "required" and not missing:
        return _normalized_only_record()
    if only == "module" and not mismatch:
        return _normalized_only_record()
    if only == "all" and not (missing or mismatch):
        return _normalized_only_record()

    new_fm = dict(fm)
    changes: list[str] = []
    if missing or only in ("required", "all"):
        new_fm, ch = ensure_fields(path, new_fm)
        changes.extend(ch)
    if mismatch and only in ("module", "all"):
        new_fm, ch = repair_module_mismatch(path, new_fm)
        changes.extend(ch)

    if not changes and malformed_normalized is None:
        return None

    reason = "missing_fields" if missing else ("module_mismatch" if mismatch else "malformed_normalized")
    if malformed_normalized is not None and not changes:
        reason = "malformed_normalized"
        changes = ["normalize"]

    new_block = serialize_fields(new_fm)
    return {
        "path": path,
        "reason": reason,
        "changes": sorted(set(changes)),
        "new_text": replace_frontmatter(text, new_block),
    }


# =====================================================================
# CLI
# =====================================================================


def main() -> int:
    parser = argparse.ArgumentParser(description="Doc frontmatter auto-repair (GOV-18 support)")
    parser.add_argument("--apply", action="store_true", help="实际写入文件；默认 dry-run 只报告")
    parser.add_argument(
        "--only",
        choices=["exists", "required", "module", "all"],
        default="all",
        help="限定修复范围",
    )
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument(
        "--fix-malformed",
        action="store_true",
        help="对 malformed_frontmatter 尝试点对点规整（leading whitespace / `## key:` / "
        "重复 relates 合并），规整后能 parse 的将继续补齐；仍坏的保留 malformed 报告",
    )
    args = parser.parse_args()

    files = iter_doc_files()
    plan = []
    for f in files:
        rec = process(f, only=args.only, fix_malformed=args.fix_malformed)
        if rec:
            plan.append(rec)

    # 报告
    print(f"scan: {len(files)} docs / plan: {len(plan)} changes / apply={args.apply} / only={args.only}")
    by_reason: dict[str, int] = {}
    for r in plan:
        by_reason[r["reason"]] = by_reason.get(r["reason"], 0) + 1
    for reason, n in sorted(by_reason.items()):
        print(f"  {reason}: {n}")

    if args.verbose or not args.apply:
        for r in plan[:30]:
            rel = r["path"].relative_to(_ROOT)
            print(f"  - {rel}  [{r['reason']}] +fields: {r['changes']}")
        if len(plan) > 30:
            print(f"  ... (+{len(plan)-30} more)")

    if not args.apply:
        print("\ndry-run done. add --apply to actually write.")
        return 0

    # 写入（malformed 记录拒写）
    written = 0
    skipped = 0
    for r in plan:
        if r.get("new_text") is None:
            skipped += 1
            continue
        r["path"].write_text(r["new_text"], encoding="utf-8")
        written += 1
    print(f"\napplied: {written} files written. skipped(malformed): {skipped}")
    print("next: python scripts/search/build_all_indexes.py  # let KG/INDEX ingest the new frontmatter")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
