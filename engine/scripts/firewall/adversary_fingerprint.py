"""攻性防壁 · 式四 · 反向指纹 v0.1 骨架

对应 `docs/platform/SIQQIS_OFFENSIVE_FIREWALL_DESIGN.md` §2 式四。

职责：
  - 定义"敌手指纹"数据结构（纯行为特征 · 不含身份信息）
  - 提供 record() 接口供 detector 发现可疑行为时登记
  - 提供 list_known() 接口供后代 Kal 作为"已知敌人图鉴"

v0.1 仅建结构 · 不做自动公开 / 不写入胶囊。
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
PROFILES_DIR = ROOT / "data" / "firewall" / "adversary_profiles"


def _profiles_dir() -> Path:
    env = os.environ.get("SIQQIS_FIREWALL_ADVERSARY_DIR", "").strip()
    return Path(env) if env else PROFILES_DIR


@dataclass
class AdversaryFingerprint:
    fp_id: str
    created_ts: str
    last_seen_ts: str
    behavior_traits: list[str]
    tool_sequences: list[list[str]]
    timing_pattern: dict[str, Any]
    wording_tokens: list[str]
    error_postures: list[str]
    severity: str = "suspicious"
    sightings: int = 1
    notes: str = ""
    immortalized_in_codex: bool = False
    included_in_capsule: bool = False

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat().replace("+00:00", "Z")


def _fingerprint_hash(traits: list[str], tool_sequences: list[list[str]]) -> str:
    h = hashlib.sha256()
    payload = json.dumps(
        {"traits": sorted(traits), "tools": [list(s) for s in tool_sequences]},
        ensure_ascii=False,
        sort_keys=True,
    ).encode("utf-8")
    h.update(payload)
    return h.hexdigest()[:16]


def record(
    traits: list[str],
    tool_sequences: list[list[str]] | None = None,
    timing_pattern: dict[str, Any] | None = None,
    wording_tokens: list[str] | None = None,
    error_postures: list[str] | None = None,
    severity: str = "suspicious",
    notes: str = "",
) -> AdversaryFingerprint:
    profiles = _profiles_dir()
    profiles.mkdir(parents=True, exist_ok=True)
    fp_id = "fp-" + _fingerprint_hash(traits, tool_sequences or [])
    now = _now()
    path = profiles / f"{fp_id}.json"
    if path.exists():
        try:
            existing = json.loads(path.read_text(encoding="utf-8"))
            fp = AdversaryFingerprint(
                fp_id=fp_id,
                created_ts=existing.get("created_ts", now),
                last_seen_ts=now,
                behavior_traits=list(set(existing.get("behavior_traits", []) + traits)),
                tool_sequences=list(
                    {tuple(s) for s in existing.get("tool_sequences", [])} | {tuple(s) for s in (tool_sequences or [])}
                ),
                timing_pattern=timing_pattern or existing.get("timing_pattern", {}),
                wording_tokens=list(set(existing.get("wording_tokens", []) + (wording_tokens or []))),
                error_postures=list(set(existing.get("error_postures", []) + (error_postures or []))),
                severity=severity,
                sightings=int(existing.get("sightings", 1)) + 1,
                notes=notes or existing.get("notes", ""),
                immortalized_in_codex=bool(existing.get("immortalized_in_codex", False)),
                included_in_capsule=bool(existing.get("included_in_capsule", False)),
            )
            fp.tool_sequences = [list(t) for t in fp.tool_sequences]
        except Exception:
            fp = AdversaryFingerprint(
                fp_id=fp_id,
                created_ts=now,
                last_seen_ts=now,
                behavior_traits=traits,
                tool_sequences=tool_sequences or [],
                timing_pattern=timing_pattern or {},
                wording_tokens=wording_tokens or [],
                error_postures=error_postures or [],
                severity=severity,
                sightings=1,
                notes=notes,
            )
    else:
        fp = AdversaryFingerprint(
            fp_id=fp_id,
            created_ts=now,
            last_seen_ts=now,
            behavior_traits=traits,
            tool_sequences=tool_sequences or [],
            timing_pattern=timing_pattern or {},
            wording_tokens=wording_tokens or [],
            error_postures=error_postures or [],
            severity=severity,
            sightings=1,
            notes=notes,
        )
    path.write_text(json.dumps(fp.as_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    return fp


def list_known() -> list[dict[str, Any]]:
    profiles = _profiles_dir()
    profiles.mkdir(parents=True, exist_ok=True)
    out: list[dict[str, Any]] = []
    for p in sorted(profiles.glob("*.json")):
        try:
            out.append(json.loads(p.read_text(encoding="utf-8")))
        except Exception:
            continue
    return out


def _smoke() -> int:
    """开箱自检 · 录入一条占位指纹 · 验证目录与结构通顺。"""
    fp = record(
        traits=["placeholder_v0.1_self_test"],
        tool_sequences=[["Read", "Grep"]],
        timing_pattern={"note": "self-test"},
        wording_tokens=["example"],
        error_postures=["none"],
        severity="info",
        notes="v0.1 骨架自检占位 · 非真实敌手",
    )
    print(f"[fp] recorded {fp.fp_id} · sightings={fp.sightings}")
    print(f"[fp] profiles on disk: {len(list_known())}")
    return 0


if __name__ == "__main__":
    raise SystemExit(_smoke())
