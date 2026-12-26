# -*- coding: utf-8 -*-
"""攻性防壁 · 式二 · 诱饵典籍受控链接器（v0.8 · G14）
===============================================================

定位：
  SSOT 是 `config/firewall/decoy_linkage.yaml`。
  链接器**只记账**——不修改 capability_manifest、不写入运行时响应。
  消费端（honey_trap_endpoint / fake_vuln_endpoints / honey_skill_decoys）
  需要时自己读 `data/firewall/decoy_scripture/latest.json`。

  "链接"在 v0.8 的含义：
    - 管理员承认 "这份诱饵可以被消费端读"
    - 产物：append `data/firewall/decoy_linkage/activation-<ts>.json`（审计）
    - 并不触发消费端的任何行为——大王永远是最终开关

合规硬闸（与 arsenal_toggle.apply_set_weapon 齐纲）：
  - `--i-am-king` king_phrase 必须与 `SIQQIS_KING_PHRASE` 一致
  - 消费端 ∈ policy.allowed_consumers 白名单
  - 产 activation 前先校验 decoy_scripture/latest.json 存在且 is_decoy:true

CLI：
  python scripts/firewall/decoy_linker.py --status
  python scripts/firewall/decoy_linker.py --activate --consumer honey_trap_endpoint --king-phrase "$SIQQIS_KING_PHRASE"
  python scripts/firewall/decoy_linker.py --deactivate --consumer honey_trap_endpoint

消费者端点：HTTP 版由 `api/siqqis_firewall_control_endpoints.py /control/decoy-linkage/*` 暴露。

SOP：docs/sop/OFFENSIVE_FIREWALL_SOP.md §场景 Z
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import sys
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

LINKAGE_YAML = _ROOT / "config" / "firewall" / "decoy_linkage.yaml"
LINKAGE_AUDIT_DIR = _ROOT / "data" / "firewall" / "decoy_linkage"
LINKAGE_STATE_FILE = LINKAGE_AUDIT_DIR / "state.json"
DECOY_LATEST = _ROOT / "data" / "firewall" / "decoy_scripture" / "latest.json"
KING_ENV = "SIQQIS_KING_PHRASE"


def _now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat().replace("+00:00", "Z")


def _load_yaml() -> dict[str, Any]:
    try:
        import yaml  # type: ignore
    except Exception as e:
        return {"meta": {"source": "fallback", "error": f"yaml missing: {e}"}}
    if not LINKAGE_YAML.exists():
        return {"meta": {"source": "fallback", "error": "yaml missing"}}
    try:
        data = yaml.safe_load(LINKAGE_YAML.read_text(encoding="utf-8-sig")) or {}
        return data if isinstance(data, dict) else {"meta": {"source": "fallback", "error": "not dict"}}
    except Exception as e:
        return {"meta": {"source": "fallback", "error": str(e)[:200]}}


def _load_state() -> dict[str, Any]:
    if LINKAGE_STATE_FILE.exists():
        try:
            return json.loads(LINKAGE_STATE_FILE.read_text(encoding="utf-8-sig"))
        except Exception:
            pass
    return {"enabled": False, "consumers": [], "last_activation_ts": None, "last_activated_by": None}


def _save_state(st: dict[str, Any]) -> None:
    LINKAGE_AUDIT_DIR.mkdir(parents=True, exist_ok=True)
    LINKAGE_STATE_FILE.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")


def _validate_decoy_latest() -> tuple[bool, str]:
    if not DECOY_LATEST.exists():
        return False, f"decoy latest missing: run decoy_scripture_generator.py --once first"
    try:
        d = json.loads(DECOY_LATEST.read_text(encoding="utf-8-sig"))
    except Exception as e:
        return False, f"decoy latest corrupt: {e}"
    if not (d.get("meta") or {}).get("is_decoy"):
        return False, "decoy latest meta.is_decoy != true · refuse link"
    return True, "ok"


def _status() -> dict[str, Any]:
    cfg = _load_yaml()
    state = _load_state()
    valid, msg = _validate_decoy_latest()
    return {
        "config": cfg,
        "state": state,
        "decoy_latest_valid": valid,
        "decoy_latest_msg": msg,
        "decoy_latest_path": str(DECOY_LATEST.relative_to(_ROOT)),
        "allowed_consumers": ((cfg.get("policy") or {}).get("allowed_consumers")) or [],
    }


def _activate(consumer: str, king_phrase: str, source: str = "cli") -> tuple[int, str]:
    cfg = _load_yaml()
    allowed = set(((cfg.get("policy") or {}).get("allowed_consumers")) or [])
    if consumer not in allowed:
        return 3, f"consumer '{consumer}' 不在 allowed_consumers 白名单 {sorted(allowed)}"
    expected_king = os.environ.get(KING_ENV, "").strip()
    if (cfg.get("policy") or {}).get("require_king_phrase", True):
        if not expected_king:
            return 3, f"服务器未配置 {KING_ENV} · 无法双保险"
        if (king_phrase or "").strip() != expected_king:
            return 3, "king_phrase 不匹配 · 拒绝激活"
    valid, msg = _validate_decoy_latest()
    if not valid:
        return 2, msg

    state = _load_state()
    consumers = list(state.get("consumers") or [])
    if consumer not in consumers:
        consumers.append(consumer)
    ts = _now_iso()
    state["enabled"] = True
    state["consumers"] = consumers
    state["last_activation_ts"] = ts
    state["last_activated_by"] = source
    _save_state(state)
    _append_audit({"kind": "activate", "ts": ts, "consumer": consumer, "source": source})
    return 0, f"linked decoy → {consumer} · activation recorded (no runtime injection)"


def _deactivate(consumer: str, source: str = "cli") -> tuple[int, str]:
    state = _load_state()
    consumers = [c for c in (state.get("consumers") or []) if c != consumer]
    ts = _now_iso()
    state["consumers"] = consumers
    state["enabled"] = bool(consumers)
    state["last_activation_ts"] = ts
    state["last_activated_by"] = source
    _save_state(state)
    _append_audit({"kind": "deactivate", "ts": ts, "consumer": consumer, "source": source})
    return 0, f"unlinked decoy ← {consumer}"


def _append_audit(rec: dict[str, Any]) -> None:
    LINKAGE_AUDIT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = rec.get("ts", _now_iso()).replace(":", "").replace("-", "")
    p = LINKAGE_AUDIT_DIR / f"activation-{stamp}.json"
    p.write_text(json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf-8")
    # 双写 toggle.log
    log_path = _ROOT / "logs" / "firewall" / "toggle.log"
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("a", encoding="utf-8") as f:
            f.write(
                f"{rec.get('ts')} [decoy-linkage] kind={rec.get('kind')} "
                f"consumer={rec.get('consumer')} source={rec.get('source')}\n"
            )
    except Exception:
        pass


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--activate", action="store_true")
    ap.add_argument("--deactivate", action="store_true")
    ap.add_argument("--consumer", type=str, default="")
    ap.add_argument("--king-phrase", type=str, default="")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    if args.status or not (args.activate or args.deactivate):
        s = _status()
        print(
            json.dumps(s, ensure_ascii=False, indent=2)
            if args.json
            else f"[decoy_linker] enabled={s['state'].get('enabled')} "
            f"consumers={s['state'].get('consumers')} "
            f"decoy_valid={s['decoy_latest_valid']} ({s['decoy_latest_msg']})"
        )
        return 0

    if args.activate:
        if not args.consumer:
            print("--consumer required")
            return 2
        rc, msg = _activate(args.consumer, args.king_phrase, source="cli")
        print(f"rc={rc} · {msg}")
        return rc
    if args.deactivate:
        if not args.consumer:
            print("--consumer required")
            return 2
        rc, msg = _deactivate(args.consumer, source="cli")
        print(f"rc={rc} · {msg}")
        return rc
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
