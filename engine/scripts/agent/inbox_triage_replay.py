"""Offline replay for inbox triage evidence (no outbox/model/production writes)."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

BASE_DIR = Path(__file__).resolve().parent.parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from scripts.agent import inbox_triage_policy as policy


def _read_jsonl(path: Path) -> List[Dict[str, Any]]:
    if not path.exists():
        return []
    rows: List[Dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


def _message_from_sample(sample: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": str(sample.get("id") or ""),
        "source": str(sample.get("source") or ""),
        "title": str(sample.get("title") or ""),
        "body": str(sample.get("body") or ""),
        "priority": str(sample.get("priority") or ""),
        "severity": str(sample.get("severity") or ""),
        "created_at": str(sample.get("created_at") or ""),
        "read_at": sample.get("read_at"),
        "action_url": str(sample.get("action_url") or ""),
        "dedup_key": str(sample.get("dedup_key") or ""),
    }


def classify_sample(sample: Dict[str, Any], config: Dict[str, Any]) -> Dict[str, Any]:
    message = _message_from_sample(sample)
    keep = policy.hard_keep(message, config)
    if keep["keep"]:
        return {"decision": "keep", "reason": keep["reason_code"], "rule_id": ""}
    rule = policy.match_archive_rule(message, config)
    if rule:
        return {
            "decision": "archive_candidate",
            "reason": "deterministic_rule",
            "rule_id": str(rule.get("rule_id") or ""),
        }
    return {"decision": "semantic_needed", "reason": "needs_semantic", "rule_id": ""}


def replay_evidence(
    evidence_dir: Path,
    config: Optional[Dict[str, Any]] = None,
    out_path: Optional[Path] = None,
) -> Dict[str, Any]:
    config = config or policy.load_config()
    samples = _read_jsonl(evidence_dir / "samples.jsonl")
    labels_path = evidence_dir / "labels.jsonl"
    if not labels_path.exists():
        labels_path = evidence_dir / "labels.template.jsonl"
    labels = _read_jsonl(labels_path)
    label_map = {
        str(row.get("id") or ""): str(row.get("label") or "").strip().lower()
        for row in labels
        if row.get("id")
    }
    results: List[Dict[str, Any]] = []
    for sample in samples:
        sid = str(sample.get("id") or "")
        decision = classify_sample(sample, config)
        label = label_map.get(sid, "")
        results.append(
            {
                "id": sid,
                "label": label or None,
                "label_status": "pending_human" if not label else "labeled",
                **decision,
            }
        )
    labeled = [row for row in results if row["label"] in ("actionable", "noise", "uncertain")]
    actionable = [row for row in labeled if row["label"] == "actionable"]
    noise = [row for row in labeled if row["label"] == "noise"]
    archive_candidates = [row for row in results if row["decision"] == "archive_candidate"]
    actionable_missed = [row for row in actionable if row["decision"] == "archive_candidate"]
    candidate_noise = [row for row in archive_candidates if row["label"] == "noise"]
    report = {
        "evidence_dir": str(evidence_dir),
        "labels_path": str(labels_path),
        "label_status": "labeled" if len(labeled) == len(results) and results else "pending_human",
        "sampled": len(results),
        "labeled": len(labeled),
        "unlabeled": len(results) - len(labeled),
        "actionable": len(actionable),
        "noise": len(noise),
        "archive_candidates": len(archive_candidates),
        "actionable_missed": len(actionable_missed),
        "metrics": {
            "available": bool(actionable),
            "actionable_recall": (
                round(1.0 - (len(actionable_missed) / len(actionable)), 4) if actionable else None
            ),
            "archive_candidate_precision": (
                round(len(candidate_noise) / len(archive_candidates), 4) if archive_candidates else None
            ),
        },
        "results": results,
        "note": (
            "samples are redacted/possibly truncated; labels must come from 大王/a human or an "
            "independent blind reviewer, never from the classifier under test."
        ),
    }
    if out_path is None:
        out_path = evidence_dir / "replay_report.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=out_path.name + ".", suffix=".tmp", dir=str(out_path.parent))
    tmp = Path(tmp_name)
    try:
        with open(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
        tmp.replace(out_path)
    finally:
        tmp.unlink(missing_ok=True)
    report["report_path"] = str(out_path)
    return report


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Offline inbox triage replay")
    parser.add_argument("--evidence-dir", required=True)
    parser.add_argument("--config", default="")
    parser.add_argument("--out", default="")
    args = parser.parse_args(argv)
    config = policy.load_config(Path(args.config)) if args.config else policy.load_config()
    report = replay_evidence(
        Path(args.evidence_dir),
        config=config,
        out_path=Path(args.out) if args.out else None,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())