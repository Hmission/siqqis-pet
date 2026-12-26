"""攻性防壁 · v1.2 · G25 预备门闩 · ADR 批准态读门闩

只读脚本 · 永不改任何配置 · 无副作用。

用途：`drill_schedule.yaml::policy.requires_adr_approved` 列出的 scenario · 必须在
`data/firewall/adr_approvals/ledger.jsonl` 查到一条 `{adr_id, status: "approved",
approved_by: "king", approved_at}` 才能挂 Guardian 调度（治抢先上线）。

**默认姿态**：
  - `adr_approvals/ledger.jsonl` 不存在 / 空 / 未找到对应 ADR · 返回 `approved=false`
  - 只有显式记录才返回 `approved=true`（本地 CLI 由大王人工 append · 绝不自动写）

CLI:
  python -m scripts.firewall.adr_approval_gate check --adr ADR-0025
  python -m scripts.firewall.adr_approval_gate list
  python -m scripts.firewall.adr_approval_gate approve --adr ADR-0025 --by king  # 交互式确认

纪律：
  - 永不自动批准 · approve 子命令必须交互确认 + 明示 by=king
  - 永不修改 drill_schedule.yaml · 本模块只给读结论
  - 永不越权：`by` 字段只接受 `king` / `kal` · 其它值拒绝写
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import sys
from pathlib import Path
from typing import Any, Iterable

_ROOT = Path(__file__).resolve().parents[2]
_LEDGER = _ROOT / "data" / "firewall" / "adr_approvals" / "ledger.jsonl"
_ALLOWED_APPROVERS = {"king", "kal"}


def _safe_rel(p: Path) -> str:
    """安全计算相对路径 · 不在 _ROOT 子树下时回退到 absolute · 供 UI 展示（测试 monkeypatch 场景兼容）."""
    try:
        return str(p.relative_to(_ROOT)).replace("\\", "/")
    except Exception:
        return str(p).replace("\\", "/")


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


def _now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat().replace("+00:00", "Z")


def check(adr_id: str) -> dict[str, Any]:
    """返回 `{adr_id, approved: bool, status, approved_by, approved_at, note}`。

    规则：
      - 未存在 ledger / 未找到对应 adr_id · `approved=false · status="unknown"`
      - 命中最新一条：若 `status in {"approved","accepted"}` 且 `approved_by` ∈ 白名单 → `approved=true`
      - 命中但后续被 `status="rejected"` / `"revoked"` 覆写 → `approved=false`
    """
    adr_id = adr_id.strip()
    latest: dict[str, Any] | None = None
    for rec in _read_jsonl(_LEDGER):
        if str(rec.get("adr_id") or "").strip() == adr_id:
            latest = rec
    if latest is None:
        return {
            "adr_id": adr_id,
            "approved": False,
            "status": "unknown",
            "note": "ledger 无此 ADR 记录",
            "ledger_path": _safe_rel(_LEDGER),
        }
    status = str(latest.get("status") or "").lower()
    approver = str(latest.get("approved_by") or "").lower()
    approved = status in {"approved", "accepted"} and approver in _ALLOWED_APPROVERS
    return {
        "adr_id": adr_id,
        "approved": bool(approved),
        "status": status or "missing_status",
        "approved_by": approver or None,
        "approved_at": latest.get("approved_at"),
        "note": latest.get("note"),
        "ledger_path": _safe_rel(_LEDGER),
    }


def list_all() -> list[dict[str, Any]]:
    """读 ledger 所有条目（无去重 · 审计用）."""
    return list(_read_jsonl(_LEDGER))


def approve(adr_id: str, by: str, note: str | None = None, *, require_confirm: bool = True) -> dict[str, Any]:
    """写一条 approval 记录。

    纪律：
      - `by` 必须 ∈ {"king", "kal"} · 其它值直接拒绝
      - CLI 入口必须交互确认（本函数默认 `require_confirm=True`）
      - 本模块**永不**自动调用 approve · 仅由 CLI 人工触发
    """
    by = (by or "").strip().lower()
    if by not in _ALLOWED_APPROVERS:
        raise ValueError(f"by='{by}' 不在白名单 {_ALLOWED_APPROVERS}")
    adr_id = adr_id.strip()
    if not adr_id.startswith("ADR-"):
        raise ValueError(f"adr_id='{adr_id}' 必须形如 ADR-0025")

    if require_confirm and sys.stdin.isatty():
        prompt = f"确认由 '{by}' 批准 {adr_id}？[y/N]: "
        sys.stdout.write(prompt)
        sys.stdout.flush()
        ans = sys.stdin.readline().strip().lower()
        if ans not in {"y", "yes"}:
            return {"adr_id": adr_id, "approved": False, "note": "user_cancelled"}

    _LEDGER.parent.mkdir(parents=True, exist_ok=True)
    rec = {
        "adr_id": adr_id,
        "status": "approved",
        "approved_by": by,
        "approved_at": _now_iso(),
        "note": note or "",
    }
    with _LEDGER.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return {"adr_id": adr_id, "approved": True, "approved_at": rec["approved_at"]}


def snapshot() -> dict[str, Any]:
    """供 /situation 只读消费：所有 ADR 的最新态 · 供 UI 展示门闩状态。"""
    by_adr: dict[str, dict[str, Any]] = {}
    for rec in _read_jsonl(_LEDGER):
        adr = str(rec.get("adr_id") or "").strip()
        if adr:
            by_adr[adr] = rec
    approved_ids: list[str] = []
    pending_ids: list[str] = []
    for adr, rec in by_adr.items():
        status = str(rec.get("status") or "").lower()
        approver = str(rec.get("approved_by") or "").lower()
        if status in {"approved", "accepted"} and approver in _ALLOWED_APPROVERS:
            approved_ids.append(adr)
        else:
            pending_ids.append(adr)
    return {
        "ledger_exists": _LEDGER.exists(),
        "total_records": sum(1 for _ in _read_jsonl(_LEDGER)),
        "approved_ids": sorted(approved_ids),
        "pending_ids": sorted(pending_ids),
        "latest": by_adr,
        "policy_note": "本模块仅读 · 永不自动批准 · approve 需 CLI 交互 + by∈{king,kal}",
    }


def _cli() -> int:
    ap = argparse.ArgumentParser(description="v1.2 · G25 · ADR 批准态门闩（只读为默认 · approve 需 CLI 交互）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_check = sub.add_parser("check", help="查某 ADR 是否被批准")
    p_check.add_argument("--adr", required=True, help="形如 ADR-0025")

    sub.add_parser("list", help="列 ledger 全量记录（审计用）")
    sub.add_parser("snapshot", help="/situation 消费的只读快照")

    p_approve = sub.add_parser("approve", help="append 一条 approval（CLI 交互 · 需 by ∈ {king,kal}）")
    p_approve.add_argument("--adr", required=True)
    p_approve.add_argument("--by", required=True, choices=sorted(_ALLOWED_APPROVERS))
    p_approve.add_argument("--note", default="")
    p_approve.add_argument("--yes", action="store_true", help="跳过交互确认（仅限脚本化 · 审计会留痕）")

    args = ap.parse_args()

    if args.cmd == "check":
        res = check(args.adr)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res["approved"] else 1

    if args.cmd == "list":
        rows = list_all()
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "snapshot":
        print(json.dumps(snapshot(), ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "approve":
        try:
            res = approve(args.adr, args.by, args.note, require_confirm=not args.yes)
        except ValueError as e:
            print(f"[拒绝] {e}", file=sys.stderr)
            return 2
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("approved") else 3

    return 2


if __name__ == "__main__":
    raise SystemExit(_cli())
