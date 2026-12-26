"""攻性防壁 · v1.4 · G31 · 反追踪「模拟→可投产」三签门闩（ADR-0038）

`reverse_trace_drill.py` 产出的 `simulated_actions` **永远**带 `simulated_only:true`。
任何要把其中一条动作变成**真实代码路径 / 配置变更 / 自动化执行**的 PR，
必须先在本门闩登记 **三签**（缺一不可）：

  1. `king`   — 大王战略批准
  2. `kal`    — 路由专工 / 实施复核
  3. `auditor` — 独立审计位（安全或第三方 reviewer；**不得**与 king 同一人代签）

Ledger：`data/firewall/reverse_trace_gate/signatures.jsonl`（append-only）

纪律：
  - 本模块**永不**自动签 · 只提供 check/sign CLI
  - 同一 `(action_id, signer)` 只允许一条成功签名 · 重复 append 会被 CLI 拒绝
  - `action_id` 必须由人工给出稳定 slug（建议 `sha256:<64hex>` 或 `promote-<topic>-YYYYMMDD`）

CLI:
  python -m scripts.firewall.reverse_trace_gate check --action-id promote-ua-20260423
  python -m scripts.firewall.reverse_trace_gate sign --action-id ... --by king --note "..." [--yes]
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import sys
from pathlib import Path
from typing import Any, Iterable

_ROOT = Path(__file__).resolve().parents[2]
_LEDGER_DIR = _ROOT / "data" / "firewall" / "reverse_trace_gate"
_LEDGER = _LEDGER_DIR / "signatures.jsonl"

_REQUIRED_SIGNERS = ("king", "kal", "auditor")


def _now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat().replace("+00:00", "Z")


def _read_jsonl(p: Path) -> Iterable[dict[str, Any]]:
    if not p.exists():
        return
    try:
        with p.open("r", encoding="utf-8-sig") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    yield json.loads(line)
                except Exception:
                    continue
    except Exception:
        return


def _normalize_action_id(action_id: str) -> str:
    s = (action_id or "").strip()
    if not s or len(s) > 200:
        raise ValueError("action_id 必须非空且长度 ≤ 200")
    return s


def list_signatures(action_id: str) -> list[dict[str, Any]]:
    aid = _normalize_action_id(action_id)
    out: list[dict[str, Any]] = []
    for rec in _read_jsonl(_LEDGER):
        if str(rec.get("action_id") or "").strip() != aid:
            continue
        if rec.get("kind") != "signature":
            continue
        out.append(rec)
    return out


def check(action_id: str) -> dict[str, Any]:
    """返回门闩是否已齐三签。"""
    aid = _normalize_action_id(action_id)
    sigs = list_signatures(aid)
    seen = {str(s.get("signed_by") or "").lower() for s in sigs}
    missing = [r for r in _REQUIRED_SIGNERS if r not in seen]
    return {
        "action_id": aid,
        "armed": len(missing) == 0,
        "missing_signers": missing,
        "required_signers": list(_REQUIRED_SIGNERS),
        "signatures": sigs,
        "ledger_path": (
            str(_LEDGER.relative_to(_ROOT)).replace("\\", "/") if _LEDGER.is_relative_to(_ROOT) else str(_LEDGER)
        ),
        "adr": "docs/adr/ADR-0038-offensive-firewall-reverse-trace-three-signature-gate.md",
    }


def sign(
    action_id: str,
    signed_by: str,
    note: str | None = None,
    *,
    require_confirm: bool = True,
    yes: bool = False,
) -> dict[str, Any]:
    signed_by = (signed_by or "").strip().lower()
    if signed_by not in _REQUIRED_SIGNERS:
        raise ValueError(f"signed_by 必须是 {_REQUIRED_SIGNERS} 之一 · 得 {signed_by!r}")
    aid = _normalize_action_id(action_id)
    existing = list_signatures(aid)
    if any(str(s.get("signed_by") or "").lower() == signed_by for s in existing):
        return {"ok": False, "error": "duplicate_signer", "signed_by": signed_by, "action_id": aid}

    if require_confirm and not yes:
        print(
            f"[reverse_trace_gate] 即将为 action_id={aid!r} 追加签名 signed_by={signed_by!r}\n"
            f"  note={note!r}\n"
            f"  输入 YES 继续（大小写敏感）:",
            end=" ",
            flush=True,
        )
        line = sys.stdin.readline()
        if (line or "").strip() != "YES":
            return {"ok": False, "error": "aborted", "action_id": aid}

    _LEDGER_DIR.mkdir(parents=True, exist_ok=True)
    rec = {
        "kind": "signature",
        "action_id": aid,
        "signed_by": signed_by,
        "signed_at": _now_iso(),
        "note": (note or "").strip()[:500] or None,
    }
    with _LEDGER.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return {"ok": True, "record": rec}


def _cli() -> int:
    ap = argparse.ArgumentParser(description="G31 · 反追踪 simulated→real 三签门闩")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_check = sub.add_parser("check", help="检查三签是否齐备")
    p_check.add_argument("--action-id", required=True)

    p_sign = sub.add_parser("sign", help="追加一条签名（append-only）")
    p_sign.add_argument("--action-id", required=True)
    p_sign.add_argument("--by", required=True, dest="signed_by", help="king | kal | auditor")
    p_sign.add_argument("--note", default=None)
    p_sign.add_argument("--yes", action="store_true", help="跳过交互确认（脚本化留痕）")

    args = ap.parse_args()
    if args.cmd == "check":
        out = check(args.action_id)
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0 if out["armed"] else 2
    if args.cmd == "sign":
        try:
            out = sign(
                args.action_id,
                args.signed_by,
                args.note,
                require_confirm=not args.yes,
                yes=bool(args.yes),
            )
        except ValueError as e:
            print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            return 3
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0 if out.get("ok") else 4
    return 1


if __name__ == "__main__":
    raise SystemExit(_cli())
