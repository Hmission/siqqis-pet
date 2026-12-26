#!/usr/bin/env python3
"""eng-sharingan · Curator weekly report.

This is a local, read-only curator inspired by Hermes' Curator pattern.
It reports skill/rule/pattern/external-ref health, but it never mutates
rules, skills, SOPs, or identity anchors.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import re
from pathlib import Path
from typing import Any, Dict, Iterable, List

ROOT = Path(__file__).resolve().parents[2]
SKILLS_DIR = ROOT / ".cursor" / "skills"
RULES_DIR = ROOT / ".cursor" / "rules"
PATTERNS_JSONL = ROOT / "data" / "sharingan" / "patterns" / "patterns.jsonl"
REFS_JSONL = ROOT / "data" / "sharingan" / "external_refs" / "external_refs.jsonl"
REPORTS_DIR = ROOT / "data" / "sharingan" / "curator_reports"

PROTECTED_ANCHORS = {
    ".cursor/rules/persona.mdc",
    ".cursor/rules/meta-rule-core.mdc",
    ".cursor/rules/startup-continuity-bootstrap.mdc",
    ".cursor/rules/subconscious.mdc",
    ".cursor/rules/governance-core.mdc",
    "docs/platform/KAL_CORE_COGNITION_CODEX.md",
}


def _utc_now() -> _dt.datetime:
    return _dt.datetime.now(_dt.timezone.utc)


def _format_ts(dt: _dt.datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_ts(value: str | None) -> _dt.datetime | None:
    if not value:
        return None
    raw = value.strip()
    if raw.endswith("Z"):
        raw = f"{raw[:-1]}+00:00"
    try:
        dt = _dt.datetime.fromisoformat(raw)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=_dt.timezone.utc)
    return dt.astimezone(_dt.timezone.utc)


def _read_jsonl(path: Path) -> List[Dict[str, Any]]:
    if not path.exists():
        return []
    out: List[Dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(item, dict):
            out.append(item)
    return out


def _relative(path: Path) -> str:
    try:
        return path.relative_to(ROOT).as_posix()
    except ValueError:
        return path.as_posix()


def _read_skill_name(path: Path) -> str:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")[:4096]
    except OSError:
        return path.parent.name
    in_frontmatter = False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped == "---":
            if in_frontmatter:
                break
            in_frontmatter = True
            continue
        if in_frontmatter and stripped.startswith("name:"):
            value = stripped.split(":", 1)[1].strip().strip("\"'")
            if value:
                return value
    return path.parent.name


def scan_skills(skills_dir: Path | None = None) -> List[Dict[str, Any]]:
    skills_dir = skills_dir or SKILLS_DIR
    if not skills_dir.exists():
        return []
    rows: List[Dict[str, Any]] = []
    for skill_md in skills_dir.rglob("SKILL.md"):
        stat = skill_md.stat()
        rows.append(
            {
                "name": _read_skill_name(skill_md),
                "path": _relative(skill_md),
                "mtime": _format_ts(_dt.datetime.fromtimestamp(stat.st_mtime, _dt.timezone.utc)),
            }
        )
    rows.sort(key=lambda r: r["name"])
    return rows


def scan_rules(rules_dir: Path | None = None) -> List[Dict[str, Any]]:
    rules_dir = rules_dir or RULES_DIR
    if not rules_dir.exists():
        return []
    rows: List[Dict[str, Any]] = []
    for rule in rules_dir.glob("*.mdc"):
        rel = _relative(rule)
        stat = rule.stat()
        rows.append(
            {
                "path": rel,
                "protected": rel in PROTECTED_ANCHORS,
                "mtime": _format_ts(_dt.datetime.fromtimestamp(stat.st_mtime, _dt.timezone.utc)),
            }
        )
    rows.sort(key=lambda r: r["path"])
    return rows


def _cluster_key(name: str) -> str:
    tokens = [t for t in re.split(r"[-_\s]+", name.lower()) if t]
    return tokens[0] if tokens else name.lower()


def build_skill_clusters(skills: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    buckets: Dict[str, List[str]] = {}
    for skill in skills:
        name = str(skill.get("name") or "")
        if not name:
            continue
        buckets.setdefault(_cluster_key(name), []).append(name)
    clusters = [
        {"cluster": key, "members": sorted(names), "count": len(names)}
        for key, names in buckets.items()
        if len(names) >= 2
    ]
    clusters.sort(key=lambda r: (-r["count"], r["cluster"]))
    return clusters


def mature_patterns(patterns: Iterable[Dict[str, Any]], min_evidence: int) -> List[Dict[str, Any]]:
    rows = [
        {
            "pattern_id": p.get("pattern_id", ""),
            "topic": p.get("topic", ""),
            "evidence_count": int(p.get("evidence_count") or 0),
            "promoted_to": p.get("promoted_to", ""),
        }
        for p in patterns
        if int(p.get("evidence_count") or 0) >= min_evidence and not p.get("promoted_to")
    ]
    rows.sort(key=lambda r: (-r["evidence_count"], r["topic"]))
    return rows


def expired_refs(refs: Iterable[Dict[str, Any]], now: _dt.datetime) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for ref in refs:
        fetched = _parse_ts(str(ref.get("fetched_at") or ""))
        ttl_days = int(ref.get("ttl_days") or 30)
        if not fetched:
            continue
        expires_at = fetched + _dt.timedelta(days=ttl_days)
        if expires_at <= now:
            out.append(
                {
                    "ref_id": ref.get("ref_id", ""),
                    "topic": ref.get("topic", ""),
                    "url": ref.get("url", ""),
                    "expired_at": _format_ts(expires_at),
                }
            )
    out.sort(key=lambda r: r["expired_at"])
    return out


def build_report(*, now: _dt.datetime | None = None, min_evidence: int = 2) -> Dict[str, Any]:
    now = now or _utc_now()
    skills = scan_skills()
    rules = scan_rules()
    patterns = _read_jsonl(PATTERNS_JSONL)
    refs = _read_jsonl(REFS_JSONL)
    mature = mature_patterns(patterns, min_evidence=min_evidence)
    expired = expired_refs(refs, now=now)
    clusters = build_skill_clusters(skills)
    protected = [r for r in rules if r.get("protected")]
    return {
        "generated_at": _format_ts(now),
        "min_evidence": min_evidence,
        "counts": {
            "skills": len(skills),
            "rules": len(rules),
            "protected_anchors": len(protected),
            "patterns": len(patterns),
            "mature_unpromoted_patterns": len(mature),
            "external_refs": len(refs),
            "expired_refs": len(expired),
            "skill_clusters": len(clusters),
        },
        "protected_anchors": protected,
        "mature_patterns": mature[:20],
        "expired_refs": expired[:20],
        "skill_clusters": clusters[:20],
        "recommendations": [
            "Keep curator read-only until report quality is trusted.",
            "Promote mature patterns only through sharingan_promote.py with external citations.",
            "Review expired external refs before using them as rule-draft evidence.",
        ],
    }


def render_markdown(report: Dict[str, Any]) -> str:
    counts = report["counts"]
    lines = [
        f"# Sharingan Curator Report · {report['generated_at']}",
        "",
        "## Counts",
        "",
        f"- skills: {counts['skills']}",
        f"- rules: {counts['rules']}",
        f"- protected anchors: {counts['protected_anchors']}",
        f"- patterns: {counts['patterns']}",
        f"- mature unpromoted patterns: {counts['mature_unpromoted_patterns']}",
        f"- external refs: {counts['external_refs']}",
        f"- expired refs: {counts['expired_refs']}",
        f"- skill clusters: {counts['skill_clusters']}",
        "",
        "## Protected Anchors",
        "",
    ]
    anchors = report.get("protected_anchors") or []
    lines.extend([f"- `{row['path']}`" for row in anchors] or ["- none detected"])
    lines.extend(["", "## Mature Unpromoted Patterns", ""])
    patterns = report.get("mature_patterns") or []
    lines.extend(
        [f"- `{row['pattern_id']}` [{row['evidence_count']}] {row['topic']}" for row in patterns] or ["- none"]
    )
    lines.extend(["", "## Expired External Refs", ""])
    refs = report.get("expired_refs") or []
    lines.extend(
        [f"- `{row['ref_id']}` expired {row['expired_at']} · {row['topic']} · {row['url']}" for row in refs]
        or ["- none"]
    )
    lines.extend(["", "## Skill Clusters", ""])
    clusters = report.get("skill_clusters") or []
    lines.extend(
        [f"- `{row['cluster']}` ({row['count']}): {', '.join(row['members'][:8])}" for row in clusters] or ["- none"]
    )
    lines.extend(["", "## Recommendations", ""])
    lines.extend([f"- {item}" for item in report.get("recommendations", [])])
    lines.append("")
    return "\n".join(lines)


def build_proposals(report: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Build proposal candidates without writing files.

    Curator is intentionally proposal-only here; actual rule draft creation
    remains behind sharingan_promote.py and its external-citation gates.
    """
    proposals: List[Dict[str, Any]] = []
    for pattern in report.get("mature_patterns") or []:
        proposals.append(
            {
                "kind": "mature_pattern",
                "title": f"Promote or merge mature pattern: {pattern.get('topic', '')}",
                "source_id": pattern.get("pattern_id", ""),
                "evidence_count": pattern.get("evidence_count", 0),
                "action": "review_with_sharingan_promote",
                "protected": False,
            }
        )
    for ref in report.get("expired_refs") or []:
        proposals.append(
            {
                "kind": "expired_external_ref",
                "title": f"Refresh expired external reference: {ref.get('topic', '')}",
                "source_id": ref.get("ref_id", ""),
                "expired_at": ref.get("expired_at", ""),
                "action": "refresh_before_reuse",
                "protected": False,
            }
        )
    for cluster in report.get("skill_clusters") or []:
        proposals.append(
            {
                "kind": "skill_cluster",
                "title": f"Review skill umbrella cluster: {cluster.get('cluster', '')}",
                "source_id": cluster.get("cluster", ""),
                "member_count": cluster.get("count", 0),
                "action": "manual_umbrella_review",
                "protected": False,
            }
        )
    for anchor in report.get("protected_anchors") or []:
        proposals.append(
            {
                "kind": "protected_anchor",
                "title": f"Protected anchor observed: {anchor.get('path', '')}",
                "source_id": anchor.get("path", ""),
                "action": "report_only_no_change",
                "protected": True,
            }
        )
    return proposals


def render_proposals_markdown(proposals: List[Dict[str, Any]]) -> str:
    lines = [
        "# Sharingan Curator Proposal Candidates",
        "",
        "These are dry-run candidates. No files were modified.",
        "",
    ]
    if not proposals:
        lines.append("- none")
        lines.append("")
        return "\n".join(lines)
    for item in proposals:
        tag = "protected" if item.get("protected") else item.get("kind", "candidate")
        lines.append(f"- [{tag}] {item.get('title', '')} · action=`{item.get('action', '')}`")
    lines.append("")
    return "\n".join(lines)


def write_report(report: Dict[str, Any], output_dir: Path = REPORTS_DIR) -> Path:
    stamp = report["generated_at"].replace(":", "").replace("-", "")
    run_dir = output_dir / stamp
    suffix = 1
    while run_dir.exists():
        suffix += 1
        run_dir = output_dir / f"{stamp}-{suffix}"
    run_dir.mkdir(parents=True, exist_ok=False)
    (run_dir / "run.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (run_dir / "REPORT.md").write_text(render_markdown(report), encoding="utf-8")
    return run_dir


def cmd_run(args: argparse.Namespace) -> int:
    report = build_report(min_evidence=args.min_evidence)
    run_dir = write_report(report, Path(args.output_dir) if args.output_dir else REPORTS_DIR)
    print(f"OK curator report -> {_relative(run_dir)}")
    print(json.dumps(report["counts"], ensure_ascii=False, sort_keys=True))
    return 0


def cmd_proposals(args: argparse.Namespace) -> int:
    report = build_report(min_evidence=args.min_evidence)
    proposals = build_proposals(report)
    if args.json:
        print(json.dumps({"proposals": proposals}, ensure_ascii=False, indent=2))
    else:
        print(render_proposals_markdown(proposals))
    return 0


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="eng-sharingan · curator report")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_run = sub.add_parser("run", help="生成 Curator 周报")
    p_run.add_argument("--min-evidence", type=int, default=2)
    p_run.add_argument("--output-dir", default="")
    p_run.set_defaults(func=cmd_run)
    p_prop = sub.add_parser("proposals", help="dry-run proposal candidates")
    p_prop.add_argument("--min-evidence", type=int, default=2)
    p_prop.add_argument("--json", action="store_true")
    p_prop.set_defaults(func=cmd_proposals)
    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
