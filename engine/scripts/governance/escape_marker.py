#!/usr/bin/env python
"""W3a 逃生标记人类通道 + 审计。

create/delete 需要人工令牌环境变量（默认 SIQQIS_HUMAN_ESCAPE_TOKEN）；
audit 只读，分类 managed / expired / legacy / untrusted。
同权限 AI 仍可直接写文件（信任边界），控制点是人工令牌 + 审计可见。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_POLICY = ROOT / "config" / "escape_marker_policy.json"

try:
    for _stream in (sys.stdout, sys.stderr):
        if hasattr(_stream, "reconfigure"):
            _stream.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


def _load_policy(path: Path | str | None = None) -> dict:
    target = Path(path) if path is not None else Path(
        os.environ.get("SIQQIS_ESCAPE_MARKER_POLICY") or DEFAULT_POLICY)
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _marker_dir(policy: dict, override: str | None = None) -> Path:
    raw = override or policy.get("marker_dir") or ".qoder/hooks"
    path = Path(raw)
    return path if path.is_absolute() else ROOT / path


def _marker_path(guard: str, policy: dict, marker_dir: str | None = None) -> Path:
    prefix = str(policy.get("marker_prefix") or ".skip-")
    return _marker_dir(policy, marker_dir) / f"{prefix}{guard}"


def _token(policy: dict) -> str:
    env_name = str(policy.get("token_env") or "SIQQIS_HUMAN_ESCAPE_TOKEN")
    return os.environ.get(env_name, "").strip()


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()[:16]


def _audit(action: str, guard: str, path: Path, reason: str) -> None:
    try:
        log = ROOT / "logs" / "escape_marker_audit.jsonl"
        log.parent.mkdir(parents=True, exist_ok=True)
        row = {
            "ts": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "action": action,
            "guard": guard,
            "path": str(path),
            "reason": reason,
        }
        with log.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _expiry(value) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except Exception:
        return None


def audit_markers(marker_dir: str | None = None, policy: dict | None = None) -> dict:
    policy = policy or _load_policy()
    base = _marker_dir(policy, marker_dir)
    prefix = str(policy.get("marker_prefix") or ".skip-")
    empty = {"total": 0, "managed": 0, "expired": 0, "legacy": 0,
             "untrusted": 0, "items": []}
    if not base.is_dir():
        return empty
    now = datetime.now(timezone.utc)
    items = []
    for path in sorted(base.glob(f"{prefix}*")):
        if not path.is_file():
            continue
        guard = path.name[len(prefix):]
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except Exception:
            text = ""
        if not text.strip():
            status = "legacy"
            meta = {}
        else:
            try:
                meta = json.loads(text)
                if not isinstance(meta, dict):
                    raise ValueError("not object")
            except Exception:
                status = "untrusted"
                meta = {}
            else:
                token_hash = str(meta.get("token_hash") or "").strip()
                expires = _expiry(meta.get("expires_at"))
                if not token_hash or expires is None:
                    status = "untrusted"
                elif expires < now:
                    status = "expired"
                else:
                    status = "managed"
        items.append({"guard": guard, "path": str(path), "status": status,
                      "expires_at": meta.get("expires_at"),
                      "reason": meta.get("reason")})
    out = dict(empty)
    out["total"] = len(items)
    for item in items:
        out[item["status"]] = out.get(item["status"], 0) + 1
    out["items"] = items
    return out


def cmd_create(args) -> int:
    policy = _load_policy(args.policy)
    token = _token(policy)
    if not token:
        print("[escape-marker] 拒绝：未设置人工令牌环境变量", file=sys.stderr)
        return 2
    allowed = policy.get("allowed_guards") or []
    if allowed and args.guard not in allowed:
        print(f"[escape-marker] 拒绝：guard 不在 allowed_guards: {args.guard}", file=sys.stderr)
        return 2
    max_ttl = int(policy.get("max_ttl_minutes") or 1440)
    ttl = max(1, min(int(args.ttl_minutes), max_ttl))
    path = _marker_path(args.guard, policy, args.marker_dir)
    if path.exists():
        print(f"[escape-marker] 已存在：{path}（先 delete 再创建）", file=sys.stderr)
        return 1
    now = datetime.now(timezone.utc)
    rec = {
        "guard": args.guard,
        "created_at": now.isoformat().replace("+00:00", "Z"),
        "expires_at": (now + timedelta(minutes=ttl)).isoformat().replace("+00:00", "Z"),
        "token_hash": _token_hash(token),
        "reason": args.reason,
        "created_by": "escape_marker_cli",
    }
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)
    except Exception as exc:
        print(f"[escape-marker] 写入失败：{exc}", file=sys.stderr)
        return 1
    _audit("create", args.guard, path, args.reason)
    print(f"[escape-marker] created {path} ttl={ttl}m")
    return 0


def cmd_delete(args) -> int:
    policy = _load_policy(args.policy)
    token = _token(policy)
    if not token:
        print("[escape-marker] 拒绝：未设置人工令牌环境变量", file=sys.stderr)
        return 2
    path = _marker_path(args.guard, policy, args.marker_dir)
    if not path.exists():
        print(f"[escape-marker] 不存在：{path}", file=sys.stderr)
        return 1
    try:
        path.unlink()
    except Exception as exc:
        print(f"[escape-marker] 删除失败：{exc}", file=sys.stderr)
        return 1
    _audit("delete", args.guard, path, args.reason)
    print(f"[escape-marker] deleted {path}")
    return 0


def cmd_audit(args) -> int:
    report = audit_markers(args.marker_dir, _load_policy(args.policy))
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(
            f"[escape-marker] total={report['total']} managed={report['managed']} "
            f"expired={report['expired']} legacy={report['legacy']} "
            f"untrusted={report['untrusted']}"
        )
        for item in report["items"]:
            print(f"  {item['status']:9s} {item['guard']} -> {item['path']}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="逃生标记人类通道")
    ap.add_argument("--policy", default="")
    ap.add_argument("--marker-dir", default="")
    sub = ap.add_subparsers(dest="command", required=True)
    create = sub.add_parser("create")
    create.add_argument("--guard", required=True)
    create.add_argument("--ttl-minutes", type=int, default=60)
    create.add_argument("--reason", default="manual escape")
    delete = sub.add_parser("delete")
    delete.add_argument("--guard", required=True)
    delete.add_argument("--reason", default="manual restore")
    audit = sub.add_parser("audit")
    audit.add_argument("--json", action="store_true")
    args = ap.parse_args()
    if args.command == "create":
        return cmd_create(args)
    if args.command == "delete":
        return cmd_delete(args)
    return cmd_audit(args)


if __name__ == "__main__":
    raise SystemExit(main())