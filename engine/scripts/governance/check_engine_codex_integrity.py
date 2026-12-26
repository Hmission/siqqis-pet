#!/usr/bin/env python3
"""ENGINE_CODEX 完整性：解析 ENGINE_CODEX_INDEX 机读块，校验主文档与 truth_sources 路径存在。

用法：
  python scripts/governance/check_engine_codex_integrity.py
  python scripts/governance/check_engine_codex_integrity.py --json
  python scripts/governance/check_engine_codex_integrity.py --strict   # 失败 exit 1

产出：data/governance/engine_codex_health.json
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Tuple

BASE_DIR = Path(__file__).resolve().parent.parent.parent
CODEX_PATH = BASE_DIR / "docs" / "platform" / "ENGINE_CODEX_INDEX.md"
PRODUCT_VALUE_MAP_PATH = BASE_DIR / "docs" / "platform" / "ENGINE_PRODUCT_VALUE_MAP.md"
HEALTH_OUT = BASE_DIR / "data" / "governance" / "engine_codex_health.json"

# §C 驳回：这些不得作为 engine_codex_id 出现在 Codex 主表（否定清单抽查）
_NEGATION_IDS = frozenset(
    {
        "api_gateway",
        "jimeng_ark_adapter",
        "unified_poller",
        "governance_patrol",
        "token_cost_chain",
        "moe_hybrid",
        "ccn_model_mirror_gate",
    }
)

# plane 白名单（与 SIQQIS_ENGINE_ATLAS_V1 §平面说明对齐）
_PLANE_WHITELIST = frozenset(
    {
        "execution",
        "governance",
        "cognition",
        "routing",
        "integration",
        "ops",
        "creative",
        "defense",
        "survival",
    }
)

EXPECTED_ENGINE_COUNT = 23

_MARK_START = "<!-- ENGINE-CODEX:START -->"
_MARK_END = "<!-- ENGINE-CODEX:END -->"
# v2.1（2026-09-17）：登记值支持显式跨仓前缀 limb:<repo_id>:<rel>（repo_id 取 repo_registry.json 的 limb id）
_LIMB_PREFIX = "limb:"
ACTIVE_PRIMARY_DOC_STATUSES = frozenset({"active", "accepted", "draft"})
RETIRED_PRIMARY_DOC_STATUSES = frozenset({"deprecated", "archived"})
ACTIVE_ENGINE_EVIDENCE_TIERS = frozenset({"E2", "E3"})
REQUIRED_STARMAP_REFLEX_TAGS = frozenset({"graph_modeling", "state_contract_mapping", "blast_radius_mapping"})


def _is_active_status(status: str) -> bool:
    """Accept exact match or draft-v* prefix (e.g. draft-v0.1)."""
    if status in ACTIVE_PRIMARY_DOC_STATUSES:
        return True
    return any(status.startswith(s + "-") for s in ACTIVE_PRIMARY_DOC_STATUSES)


def _parse_codex_table(text: str) -> List[Dict[str, str]]:
    if _MARK_START not in text or _MARK_END not in text:
        raise ValueError("ENGINE-CODEX markers missing in ENGINE_CODEX_INDEX.md")
    block = text.split(_MARK_START, 1)[1].split(_MARK_END, 1)[0]
    rows: List[Dict[str, str]] = []
    for line in block.splitlines():
        line = line.strip()
        if not line.startswith("|"):
            continue
        if re.match(r"^\|\s*[-:]+", line):  # separator
            continue
        cells = [c.strip() for c in line.split("|")]
        cells = [c for c in cells if c]
        if len(cells) < 7:
            continue
        if cells[0].lower() == "engine_codex_id":
            continue
        rows.append(
            {
                "engine_codex_id": cells[0],
                "name_zh": cells[1],
                "name_en": cells[2],
                "plane": cells[3],
                "primary_doc": cells[4],
                "truth_sources": cells[5],
                "health_ptr": cells[6],
            }
        )
    return rows


def _parse_markdown_table(text: str, start: str, end: str) -> List[Dict[str, str]]:
    if start not in text or end not in text:
        raise ValueError(f"markers missing: {start} / {end}")
    block = text.split(start, 1)[1].split(end, 1)[0]
    header: List[str] | None = None
    rows: List[Dict[str, str]] = []
    for line in block.splitlines():
        line = line.strip()
        if not line.startswith("|"):
            continue
        if re.match(r"^\|\s*[-:]+", line):
            continue
        cells = [c.strip() for c in line.split("|")]
        cells = [c for c in cells if c]
        if not cells:
            continue
        if header is None:
            header = cells
            continue
        if len(cells) < len(header):
            continue
        rows.append({header[i]: cells[i] for i in range(len(header))})
    return rows


def _parse_product_value_map() -> Dict[str, Dict[str, str]]:
    text = PRODUCT_VALUE_MAP_PATH.read_text(encoding="utf-8")
    rows = _parse_markdown_table(
        text,
        "<!-- ENGINE-PRODUCT-VALUE:START -->",
        "<!-- ENGINE-PRODUCT-VALUE:END -->",
    )
    return {row.get("engine_codex_id", ""): row for row in rows if row.get("engine_codex_id")}


def _codex_version(text: str) -> str:
    m = re.search(r'^version:\s*["\']?([^"\'\n]+)["\']?\s*$', text, re.MULTILINE)
    return m.group(1).strip() if m else "unknown"


def _git_tracked(rel: str) -> bool:
    if (rel or "").strip().startswith(_LIMB_PREFIX):
        return True  # 肢体仓 trackedness 非本仓契约；存在性已由 _path_exists 把关
    try:
        r = subprocess.run(
            ["git", "ls-files", "--error-unmatch", rel],
            cwd=str(BASE_DIR),
            capture_output=True,
            text=True,
            timeout=30,
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0, encoding="utf-8", errors="replace",
        )
        return r.returncode == 0
    except Exception:
        # governance_health_check quick mode forbids subprocess.run globally.
        # In that context path existence remains the hard contract; trackedness is advisory only.
        return True


def _limb_roots() -> Dict[str, Path]:
    """limb 仓 id → 仓根（源：config/repo_registry.json · role=limb）。"""
    try:
        data = json.loads((BASE_DIR / "config" / "repo_registry.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out: Dict[str, Path] = {}
    for repo in data.get("repos", []) or []:
        if not isinstance(repo, dict):
            continue
        if str(repo.get("role", "")) != "limb":
            continue
        rid, rpath = str(repo.get("id", "")).strip(), str(repo.get("path", "")).strip()
        if rid and rpath:
            out[rid] = Path(rpath)
    return out


def _resolve_path(rel: str) -> Path | None:
    """登记值 → 绝对路径。

    默认为母仓硬契约；`limb:<repo_id>:<rel>` 显式前缀到肢体仓解析（v2.1 口径）。
    未带前缀的路径**不回退**到肢体仓——避免把母仓缺件洗成假绿；
    未知 limb id / 越界相对路径一律 None（fail loud，不出兜底）。
    """
    rel = (rel or "").strip().replace("\\", "/")
    if not rel:
        return None
    if rel.startswith(_LIMB_PREFIX):
        parts = rel.split(":", 2)
        if len(parts) != 3 or not parts[1].strip() or not parts[2].strip():
            return None
        root = _limb_roots().get(parts[1].strip())
        if root is None:
            return None
        root = root.resolve()
        p = (root / parts[2].strip()).resolve()
        try:
            p.relative_to(root)
        except ValueError:
            return None
        return p
    p = (BASE_DIR / rel).resolve()
    try:
        p.relative_to(BASE_DIR.resolve())
    except ValueError:
        return None
    return p


def _path_exists(rel: str) -> bool:
    p = _resolve_path(rel)
    return bool(p and p.exists())


def _frontmatter_for(rel: str) -> Dict[str, str]:
    p = _resolve_path(rel)
    if p is None:
        return {}
    try:
        text = p.read_text(encoding="utf-8")
    except OSError:
        return {}
    if not text.startswith("---"):
        return {}
    parts = text.split("---", 2)
    if len(parts) < 3:
        return {}
    meta: Dict[str, str] = {}
    for line in parts[1].splitlines():
        if ":" not in line or line.startswith(" "):
            continue
        key, value = line.split(":", 1)
        value = value.strip().strip('"').strip("'")
        if key.strip():
            meta[key.strip()] = value
    return meta


def run_check() -> Tuple[bool, Dict[str, Any]]:
    errors: List[str] = []
    warnings: List[str] = []

    text = CODEX_PATH.read_text(encoding="utf-8")
    try:
        rows = _parse_codex_table(text)
    except ValueError as e:
        return False, {
            "ok": False,
            "ts": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "engine_count": 0,
            "errors": [str(e)],
            "warnings": [],
        }

    if len(rows) != EXPECTED_ENGINE_COUNT:
        errors.append(f"Codex 行数须为 {EXPECTED_ENGINE_COUNT}，当前 {len(rows)}")

    try:
        product_values = _parse_product_value_map()
    except (OSError, ValueError) as exc:
        product_values = {}
        errors.append(f"ENGINE_PRODUCT_VALUE_MAP 读取失败: {exc}")

    seen_ids = set()
    for row in rows:
        eid = row["engine_codex_id"]
        if eid in seen_ids:
            errors.append(f"重复 engine_codex_id: {eid}")
        seen_ids.add(eid)
        if eid.lower() in _NEGATION_IDS:
            errors.append(f"否定清单 id 不得入表: {eid}")
        product_value = product_values.get(eid)
        if not product_value:
            errors.append(f"[{eid}] ENGINE_PRODUCT_VALUE_MAP 缺少产品价值映射")
        else:
            for key in ("product_chain", "user_value", "health_pointer", "sop", "evidence_tier", "starmap_reflex"):
                if not str(product_value.get(key, "")).strip() or str(product_value.get(key, "")).strip() == "—":
                    errors.append(f"[{eid}] ENGINE_PRODUCT_VALUE_MAP.{key} 为空")
            tier = str(product_value.get("evidence_tier", "")).strip()
            if tier and tier not in ACTIVE_ENGINE_EVIDENCE_TIERS:
                errors.append(f"[{eid}] evidence_tier 必须为 {sorted(ACTIVE_ENGINE_EVIDENCE_TIERS)}，当前 {tier}")
            tags = {tag.strip() for tag in str(product_value.get("starmap_reflex", "")).split(";") if tag.strip()}
            missing_tags = sorted(REQUIRED_STARMAP_REFLEX_TAGS - tags)
            if missing_tags:
                errors.append(f"[{eid}] starmap_reflex 缺少标签: {missing_tags}")
            for key in ("health_pointer", "sop"):
                for part in str(product_value.get(key, "")).split(";"):
                    part = part.strip().replace("\\", "/")
                    if part and part != "—" and not _path_exists(part):
                        errors.append(f"[{eid}] product_value.{key} 不存在: {part}")

        plane = row.get("plane", "").strip()
        if plane and plane not in _PLANE_WHITELIST:
            errors.append(f"[{eid}] plane '{plane}' 不在白名单 (允许: {sorted(_PLANE_WHITELIST)})")

        pd = row["primary_doc"].replace("\\", "/")
        if not _path_exists(pd):
            errors.append(f"[{eid}] primary_doc 不存在: {pd}")
        elif not _git_tracked(pd):
            warnings.append(f"[{eid}] primary_doc 未 git 跟踪: {pd}")
        else:
            fm = _frontmatter_for(pd)
            doc_eid = fm.get("engine_codex_id")
            if doc_eid != eid:
                errors.append(f"[{eid}] primary_doc engine_codex_id 不一致: {pd} -> {doc_eid or '<missing>'}")
            doc_status = fm.get("status")
            if doc_status and not _is_active_status(doc_status):
                errors.append(f"[{eid}] primary_doc status 不应为 {doc_status}: {pd}")

        for part in row["truth_sources"].split(";"):
            part = part.strip()
            if not part or part == "—":
                continue
            part = part.replace("\\", "/")
            if not _path_exists(part):
                errors.append(f"[{eid}] truth_sources 不存在: {part}")

        hp = row["health_ptr"].strip()
        if hp and hp != "—":
            for part in hp.split(";"):
                part = part.strip()
                if not part:
                    continue
                part = part.replace("\\", "/")
                if not _path_exists(part):
                    errors.append(f"[{eid}] health_ptr 不存在: {part}")

    extra_product_ids = sorted(set(product_values) - {r["engine_codex_id"] for r in rows})
    for extra_id in extra_product_ids:
        errors.append(f"ENGINE_PRODUCT_VALUE_MAP 含非 Codex 现役引擎: {extra_id}")

    product_chain_counts: Dict[str, int] = {}
    for eid, product_value in product_values.items():
        if eid not in {r["engine_codex_id"] for r in rows}:
            continue
        chain = product_value.get("product_chain", "").strip()
        if chain:
            product_chain_counts[chain] = product_chain_counts.get(chain, 0) + 1

    ok = len(errors) == 0
    payload: Dict[str, Any] = {
        "ok": ok,
        "ts": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "source_version": _codex_version(text),
        "engine_count": len(rows),
        "engines": [r["engine_codex_id"] for r in rows],
        "by_plane": {
            plane: [r["engine_codex_id"] for r in rows if r["plane"] == plane]
            for plane in sorted({r["plane"] for r in rows})
        },
        "primary_docs": {r["engine_codex_id"]: r["primary_doc"] for r in rows},
        "product_value": {
            "source_doc": str(PRODUCT_VALUE_MAP_PATH.relative_to(BASE_DIR)).replace("\\", "/"),
            "coverage_count": len(set(product_values) & {r["engine_codex_id"] for r in rows}),
            "missing": sorted({r["engine_codex_id"] for r in rows} - set(product_values)),
            "extra": extra_product_ids,
            "by_product_chain": product_chain_counts,
            "evidence_allowed": sorted(ACTIVE_ENGINE_EVIDENCE_TIERS),
            "required_starmap_reflex": sorted(REQUIRED_STARMAP_REFLEX_TAGS),
        },
        "status_matrix": {
            "active_allowed": sorted(ACTIVE_PRIMARY_DOC_STATUSES),
            "retired_forbidden_in_codex": sorted(RETIRED_PRIMARY_DOC_STATUSES),
        },
        "errors": errors,
        "warnings": warnings,
    }
    return ok, payload


def _write_health(payload: Dict[str, Any]) -> None:
    HEALTH_OUT.parent.mkdir(parents=True, exist_ok=True)
    HEALTH_OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true", help="stdout JSON")
    ap.add_argument("--strict", action="store_true", help="有 error 时 exit 1")
    args = ap.parse_args()
    strict = args.strict or os.environ.get("SIQQIS_GIT_GOV_MODE") == "integrator"

    ok, payload = run_check()
    _write_health(payload)

    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))

    if not ok:
        print("[engine_codex] FAIL:", file=sys.stderr)
        for e in payload.get("errors", []):
            print(f"  - {e}", file=sys.stderr)
    else:
        print("[engine_codex] OK", len(payload.get("engines", [])), "engines")
    for w in payload.get("warnings", []):
        print("[engine_codex] WARN:", w, file=sys.stderr)

    if not ok and strict:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
