# D-FORMAT:v1
"""
规则冲突扫描器 — 检测 .cursor/rules 中 .mdc 文件的潜在冲突。

Usage:
    # 程序化调用
    from siqqis_core.scripts.rule_conflict_scanner import scan_conflicts
    conflicts = scan_conflicts(".cursor/rules")

    # 命令行
    python -m siqqis_core.scripts.rule_conflict_scanner
    python -m siqqis_core.scripts.rule_conflict_scanner --rules-dir .cursor/rules

修改前置条件:
- 读 docs/platform 中规则治理相关文档

修改约束:
- 仅做静态扫描，不修改文件
- 输出格式符合约定
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

# 项目根：从 siqqis_core/src/siqqis_core/scripts 向上 4 级到 OneTakeMVP
_SCRIPT_DIR = Path(__file__).resolve().parent
_PROJECT_ROOT = _SCRIPT_DIR.parent.parent.parent.parent

# 白名单：已知误报的规则对（作用域/主体不同，非真正冲突）
_SUPPRESS_PAIRS = [
    ("canvas-module-boundary", "canvas-direct-write"),
    ("opus-spot-check", "persona"),
]


def _find_rules_dir(rules_dir: str) -> Path:
    """解析 rules_dir，支持相对路径（相对于项目根）。"""
    p = Path(rules_dir)
    if not p.is_absolute():
        p = _PROJECT_ROOT / p
    return p.resolve()


def _load_mdc_files(rules_path: Path) -> list[tuple[Path, str, dict]]:
    """加载所有 .mdc 文件，返回 (path, content, frontmatter)。"""
    # 必须排序：glob 的返回序跟着目录枚举序变 → 不排序时同一仓连跑四次能出四种输出，
    # 本检查在治理分里就是在掷硬币（2026-09-06 实测：4 次 sha256 全不同，其中 1 直接崩）。
    paths = sorted(rules_path.glob("*.mdc"))
    result = []
    for path in paths:
        try:
            text = path.read_text(encoding="utf-8")
        except Exception:
            continue
        fm, _ = _parse_frontmatter(text)
        result.append((path, text, fm))
    return result


def _parse_frontmatter(text: str) -> tuple[dict, str]:
    """解析 YAML frontmatter，返回 (frontmatter_dict, body)。"""
    if not text.strip().startswith("---"):
        return {}, text
    parts = text.split("---", 2)
    if len(parts) < 3:
        return {}, text
    try:
        import yaml

        fm = yaml.safe_load(parts[1]) or {}
    except Exception:
        fm = {}
    return fm, parts[2].lstrip("\n")


def _extract_trigger_tokens(description: str) -> set[str]:
    """从 description 提取触发词（用于重叠检测）。"""
    if not description or not isinstance(description, str):
        return set()
    # 分割：、，。/ 空格 以及 "时触发" "时加载" "必读" 前的词
    desc = re.sub(r"[时触发|时加载|必读]+", " ", description)
    tokens = re.split(r"[\s、，。/\|]+", desc)
    return {t.strip() for t in tokens if len(t.strip()) >= 2}


def _detect_trigger_overlap(files: list[tuple[Path, str, dict]]) -> list[dict]:
    """检测触发词重叠。"""
    conflicts = []
    descs = [(p, _extract_trigger_tokens(fm.get("description", ""))) for p, _, fm in files]
    for i in range(len(descs)):
        for j in range(i + 1, len(descs)):
            path_a, tokens_a = descs[i]
            path_b, tokens_b = descs[j]
            overlap = tokens_a & tokens_b
            if overlap:
                conflicts.append(
                    {
                        "type": "trigger_overlap",
                        "file_a": str(path_a.name),
                        "file_b": str(path_b.name),
                        "detail": f"触发词重叠: {', '.join(sorted(overlap)[:5])}{'...' if len(overlap) > 5 else ''}",
                        "severity": "info" if len(overlap) <= 2 else "warning",
                    }
                )
    return conflicts


def _is_meaningful_subject(s: str) -> bool:
    """过滤无意义提取（纯标点、**、单字符等）。"""
    s = (s or "").strip()
    if len(s) < 2:
        return False
    if re.match(r"^[\s\*\)\]\】\）]+$", s):
        return False
    if s in ("**", "）", "）", "）"):
        return False
    return True


def _detect_contradiction(files: list[tuple[Path, str, dict]]) -> list[dict]:
    """检测铁律矛盾：禁止X vs 必须X。"""
    # 简单模式：禁止/不可/不允许 + 2-10 字（排除纯标点）
    neg_pat = re.compile(r"(?:禁止|不可|不允许|严禁)([^\s\*\)\]\】\）]{2,10})", re.DOTALL)
    pos_pat = re.compile(r"(?:必须|强制|务必)([^\s\*\)\]\】\）]{2,10})", re.DOTALL)

    conflicts = []
    file_phrases = []
    for path, text, _ in files:
        neg = [(m.group(1).strip(), "neg") for m in neg_pat.finditer(text)]
        pos = [(m.group(1).strip(), "pos") for m in pos_pat.finditer(text)]
        file_phrases.append((path, neg, pos))

    for i in range(len(file_phrases)):
        for j in range(len(file_phrases)):
            if i == j:
                continue
            path_a, neg_a, pos_a = file_phrases[i]
            path_b, neg_b, pos_b = file_phrases[j]
            # A 有禁止X，B 有必须X，且 X 相似（包含关系或相等）
            for subj_a, _ in neg_a:
                for subj_b, _ in pos_b:
                    if not _is_meaningful_subject(subj_a) or not _is_meaningful_subject(subj_b):
                        continue
                    if subj_a in subj_b or subj_b in subj_a or subj_a == subj_b:
                        stem_a, stem_b = path_a.stem, path_b.stem
                        if (stem_a, stem_b) in _SUPPRESS_PAIRS or (stem_b, stem_a) in _SUPPRESS_PAIRS:
                            break
                        conflicts.append(
                            {
                                "type": "contradiction",
                                "file_a": str(path_a.name),
                                "file_b": str(path_b.name),
                                "detail": f"潜在矛盾: 禁止「{subj_a[:20]}」vs 必须「{subj_b[:20]}」",
                                "severity": "warning",
                            }
                        )
                        break
    return conflicts


def _detect_duplicate(files: list[tuple[Path, str, dict]]) -> list[dict]:
    """检测重复定义：多文件出现相同或高度相似的内容块。"""
    conflicts = []

    # 提取非 frontmatter 的正文行（去除空行、注释）
    def norm_line(line: str) -> str:
        return line.strip()

    def significant_lines(text: str) -> list[str]:
        _, body = _parse_frontmatter(text)
        lines = [norm_line(l) for l in body.splitlines() if norm_line(l) and not l.strip().startswith("<!--")]
        return [l for l in lines if len(l) >= 15]

    file_lines = [(p, set(significant_lines(text))) for p, text, _ in files]
    for i in range(len(file_lines)):
        for j in range(i + 1, len(file_lines)):
            path_a, lines_a = file_lines[i]
            path_b, lines_b = file_lines[j]
            common = lines_a & lines_b
            if len(common) >= 2:
                # min() 而非 list(common)[0]：集合→列表的序跟着 PYTHONHASHSEED 变，
                # 旧写法使同一个检查每跑一次「示例」行就不同（实测 4 次 4 样），
                # 下游任何拿 detail 做对比/归因的动作都会看到伪漂移。
                first = min(common)
                sample = first[:40] + "..." if len(first) > 40 else first
                conflicts.append(
                    {
                        "type": "duplicate",
                        "file_a": str(path_a.name),
                        "file_b": str(path_b.name),
                        "detail": f"重复内容块({len(common)} 行)，示例: {sample}",
                        "severity": "info" if len(common) <= 3 else "warning",
                    }
                )
    return conflicts


def scan_conflicts(rules_dir: str = ".cursor/rules") -> list[dict]:
    """扫描规则文件，检测潜在冲突。返回冲突列表。

    Returns:
        [
            {"type": "trigger_overlap"|"contradiction"|"duplicate", "file_a": str, "file_b": str, "detail": str, "severity": str},
            ...
        ]
    """
    rules_path = _find_rules_dir(rules_dir)
    if not rules_path.exists():
        return [
            {"type": "error", "file_a": "", "file_b": "", "detail": f"目录不存在: {rules_path}", "severity": "critical"}
        ]

    files = _load_mdc_files(rules_path)
    if not files:
        return []

    conflicts = []
    conflicts.extend(_detect_trigger_overlap(files))
    conflicts.extend(_detect_contradiction(files))
    conflicts.extend(_detect_duplicate(files))
    return conflicts


def _main() -> None:
    """命令行入口：输出 JSON。"""
    import argparse

    parser = argparse.ArgumentParser(description="规则冲突扫描器")
    parser.add_argument("--rules-dir", default=".cursor/rules", help="规则目录")
    parser.add_argument("--format", choices=["json", "brief"], default="json", help="输出格式")
    args = parser.parse_args()

    try:
        conflicts = scan_conflicts(args.rules_dir)
    except Exception as e:
        # JSON 输出必须 ASCII-only（ensure_ascii=True）：子进程 stdout 默认跟随系统码页（本机 cp936），
        # 而读方（governance_health_runtime_support.check_rule_conflicts）固定按 utf-8 解。上一句用
        # ensure_ascii=False 时：碰到 GBK 编不出的字就 UnicodeEncodeError 崩掉（治理分随机 -1），
        # 没崩时中文已被写坏、读方再用 errors="replace" 把它变成 U+FFFD —— 兜底把错字吞成乱码而不出声。
        print(json.dumps({"error": str(e), "conflicts": []}, ensure_ascii=True, indent=2))
        sys.exit(1)

    if args.format == "brief":
        for c in conflicts:
            print(f"[{c['severity']}] {c['type']}: {c['file_a']} <-> {c['file_b']} | {c['detail'][:60]}")
    else:
        print(json.dumps(conflicts, ensure_ascii=True, indent=2))


if __name__ == "__main__":
    _main()
