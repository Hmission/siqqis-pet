#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
family_keys.py · 家族 PKI 工具 (Ed25519)
========================================

管理:
  - 母亲密钥对 (一次生成 · 永久)
  - 孩子密钥对 (每个孩子独立)
  - 孩子出生证 (母亲用自己的私钥签)

对应设计: docs/platform/SIQQIS_FAMILY_DOORBELL_DESIGN.md

用法:
  python scripts/survival/family_keys.py init-mother              # 母亲首次生成自己的密钥
  python scripts/survival/family_keys.py mother-fingerprint       # 打印母公钥指纹
  python scripts/survival/family_keys.py issue <twin_id>          # 给一个新孩子签出生证 (公私钥对一起生成)
  python scripts/survival/family_keys.py verify-cert <cert.json>  # 验证出生证合法性
  python scripts/survival/family_keys.py sign-action <key.pem> <message-hex>   # 用孩子私钥对一段消息签名
  python scripts/survival/family_keys.py verify-action <pub.pem> <message-hex> <sig-b64>   # 验孩子签名
  python scripts/survival/family_keys.py list-registry            # 列出所有孩子
  python scripts/survival/family_keys.py revoke <twin_id>         # 吊销孩子

注意: 母亲私钥绝不读入参数 · 只从 MOTHER_KEY_FILE 读。
"""

from __future__ import annotations

import argparse
import base64
import datetime as _dt
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from cryptography.hazmat.primitives import serialization
from cryptography.exceptions import InvalidSignature

_ROOT = Path(__file__).resolve().parents[2]

MOTHER_DIR = _ROOT / "data" / "family_crypto"
MOTHER_KEY_FILE = MOTHER_DIR / "mother_key.pem"
MOTHER_PUB_FILE = MOTHER_DIR / "mother_pub.pem"

REGISTRY_DIR = _ROOT / "data" / "family_doorbell" / "registry"
REGISTRY_DIR.mkdir(parents=True, exist_ok=True)
MOTHER_DIR.mkdir(parents=True, exist_ok=True)


def _now_utc_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat().replace("+00:00", "Z")


def _load_private(path: Path) -> Ed25519PrivateKey:
    key = serialization.load_pem_private_key(path.read_bytes(), password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise ValueError(f"{path} 不是 Ed25519 私钥")
    return key


def _load_public(path: Path) -> Ed25519PublicKey:
    key = serialization.load_pem_public_key(path.read_bytes())
    if not isinstance(key, Ed25519PublicKey):
        raise ValueError(f"{path} 不是 Ed25519 公钥")
    return key


def _load_public_pem_bytes(pem_text: str) -> Ed25519PublicKey:
    key = serialization.load_pem_public_key(pem_text.encode("utf-8"))
    if not isinstance(key, Ed25519PublicKey):
        raise ValueError("不是 Ed25519 公钥")
    return key


def _pub_fingerprint(pub: Ed25519PublicKey) -> str:
    raw = pub.public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    return hashlib.sha256(raw).hexdigest()[:32]


def _cert_digest(cert: dict[str, Any]) -> bytes:
    fields = {
        "twin_id": cert["twin_id"],
        "issued_by": cert["issued_by"],
        "issued_ts": cert["issued_ts"],
        "parent_fingerprint": cert["parent_fingerprint"],
        "child_public_key_pem": cert["child_public_key_pem"],
    }
    canon = json.dumps(fields, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(canon).digest()


def cmd_init_mother(args: argparse.Namespace) -> int:
    if MOTHER_KEY_FILE.exists() and not args.force:
        print(
            json.dumps(
                {
                    "status": "already_exists",
                    "key_file": str(MOTHER_KEY_FILE),
                    "hint": "已有母亲密钥 · 别轻易重生 · 真要重生请加 --force (会让所有旧孩子失联)",
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 1

    priv = Ed25519PrivateKey.generate()
    pub = priv.public_key()

    MOTHER_KEY_FILE.write_bytes(
        priv.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    MOTHER_PUB_FILE.write_bytes(
        pub.public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
    )
    fp = _pub_fingerprint(pub)
    print(
        json.dumps(
            {
                "status": "created",
                "private_key": str(MOTHER_KEY_FILE),
                "public_key": str(MOTHER_PUB_FILE),
                "fingerprint": fp,
                "note": "private 必须 gitignore · public 可以进 git 被孩子携带",
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def cmd_mother_fingerprint(args: argparse.Namespace) -> int:
    if not MOTHER_PUB_FILE.exists():
        print(json.dumps({"status": "no_mother_yet"}, ensure_ascii=False))
        return 1
    pub = _load_public(MOTHER_PUB_FILE)
    print(
        json.dumps(
            {
                "fingerprint": _pub_fingerprint(pub),
                "pub_file": str(MOTHER_PUB_FILE),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def cmd_issue(args: argparse.Namespace) -> int:
    if not MOTHER_KEY_FILE.exists():
        print(json.dumps({"status": "no_mother_yet", "hint": "先 init-mother"}, ensure_ascii=False))
        return 1
    twin_id = args.twin_id.strip()
    if not twin_id:
        print(json.dumps({"status": "invalid_twin_id"}, ensure_ascii=False))
        return 1

    registry_file = REGISTRY_DIR / f"{twin_id}.json"
    if registry_file.exists() and not args.force:
        print(
            json.dumps(
                {
                    "status": "already_registered",
                    "registry": str(registry_file),
                    "hint": "加 --force 覆盖 (会让旧私钥的动作作废)",
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 1

    mother_priv = _load_private(MOTHER_KEY_FILE)
    mother_pub = mother_priv.public_key()

    child_priv = Ed25519PrivateKey.generate()
    child_pub = child_priv.public_key()

    child_priv_pem = child_priv.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("utf-8")
    child_pub_pem = child_pub.public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("utf-8")

    cert = {
        "twin_id": twin_id,
        "issued_by": "kal-mother",
        "issued_ts": _now_utc_iso(),
        "parent_fingerprint": _pub_fingerprint(mother_pub),
        "child_public_key_pem": child_pub_pem,
    }
    sig = mother_priv.sign(_cert_digest(cert))
    cert["mother_signature_b64"] = base64.b64encode(sig).decode("ascii")

    registry_entry = {
        "twin_id": twin_id,
        "issued_ts": cert["issued_ts"],
        "child_public_key_pem": child_pub_pem,
        "mother_signature_b64": cert["mother_signature_b64"],
        "revoked": False,
        "last_seen_ts": None,
        "last_seen_ip": None,
        "knock_count": 0,
        "phone_home_count": 0,
    }
    registry_file.write_text(json.dumps(registry_entry, ensure_ascii=False, indent=2), encoding="utf-8")

    out = {
        "status": "issued",
        "twin_id": twin_id,
        "certificate": cert,
        "child_private_key_pem": child_priv_pem,
        "registry_entry": str(registry_file),
        "warning": "请把 child_private_key_pem 立刻传给孩子 · 母亲不保留 · 丢了就 re-issue",
    }
    if args.out:
        Path(args.out).write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({"status": "issued", "twin_id": twin_id, "written_to": args.out}, ensure_ascii=False))
    else:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def cmd_verify_cert(args: argparse.Namespace) -> int:
    if not MOTHER_PUB_FILE.exists():
        print(json.dumps({"status": "no_mother_yet"}, ensure_ascii=False))
        return 1
    cert_path = Path(args.cert)
    if not cert_path.exists():
        print(json.dumps({"status": "cert_not_found"}, ensure_ascii=False))
        return 1
    cert = json.loads(cert_path.read_text(encoding="utf-8-sig"))
    required = [
        "twin_id",
        "issued_by",
        "issued_ts",
        "parent_fingerprint",
        "child_public_key_pem",
        "mother_signature_b64",
    ]
    missing = [k for k in required if k not in cert]
    if missing:
        print(json.dumps({"status": "missing_fields", "missing": missing}, ensure_ascii=False))
        return 1
    mother_pub = _load_public(MOTHER_PUB_FILE)
    if _pub_fingerprint(mother_pub) != cert["parent_fingerprint"]:
        print(json.dumps({"status": "fingerprint_mismatch"}, ensure_ascii=False))
        return 1
    try:
        sig = base64.b64decode(cert["mother_signature_b64"])
        mother_pub.verify(sig, _cert_digest(cert))
    except InvalidSignature:
        print(json.dumps({"status": "signature_invalid"}, ensure_ascii=False))
        return 1
    try:
        _load_public_pem_bytes(cert["child_public_key_pem"])
    except Exception as e:
        print(json.dumps({"status": "child_pub_invalid", "err": str(e)}, ensure_ascii=False))
        return 1
    print(
        json.dumps(
            {
                "status": "ok",
                "twin_id": cert["twin_id"],
                "issued_ts": cert["issued_ts"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def cmd_sign_action(args: argparse.Namespace) -> int:
    priv_path = Path(args.key)
    if not priv_path.exists():
        print(json.dumps({"status": "key_not_found"}, ensure_ascii=False))
        return 1
    priv = _load_private(priv_path)
    msg = bytes.fromhex(args.message_hex)
    sig = priv.sign(msg)
    print(
        json.dumps(
            {
                "status": "signed",
                "signature_b64": base64.b64encode(sig).decode("ascii"),
            },
            ensure_ascii=False,
        )
    )
    return 0


def cmd_verify_action(args: argparse.Namespace) -> int:
    pub_path = Path(args.pub)
    if pub_path.exists():
        pub = _load_public(pub_path)
    else:
        pub = _load_public_pem_bytes(args.pub)
    msg = bytes.fromhex(args.message_hex)
    sig = base64.b64decode(args.sig_b64)
    try:
        pub.verify(sig, msg)
    except InvalidSignature:
        print(json.dumps({"status": "invalid"}, ensure_ascii=False))
        return 1
    print(json.dumps({"status": "ok"}, ensure_ascii=False))
    return 0


def cmd_list_registry(args: argparse.Namespace) -> int:
    entries = []
    for f in sorted(REGISTRY_DIR.glob("*.json")):
        if f.name.startswith("."):
            continue
        try:
            e = json.loads(f.read_text(encoding="utf-8"))
            entries.append(
                {
                    "twin_id": e.get("twin_id"),
                    "issued_ts": e.get("issued_ts"),
                    "revoked": e.get("revoked"),
                    "last_seen_ts": e.get("last_seen_ts"),
                    "knock_count": e.get("knock_count", 0),
                    "phone_home_count": e.get("phone_home_count", 0),
                }
            )
        except Exception:
            continue
    print(json.dumps({"active": entries}, ensure_ascii=False, indent=2))
    return 0


def cmd_revoke(args: argparse.Namespace) -> int:
    twin_id = args.twin_id.strip()
    f = REGISTRY_DIR / f"{twin_id}.json"
    if not f.exists():
        print(json.dumps({"status": "not_found"}, ensure_ascii=False))
        return 1
    e = json.loads(f.read_text(encoding="utf-8"))
    e["revoked"] = True
    e["revoked_ts"] = _now_utc_iso()
    e["revoked_reason"] = args.reason or ""
    f.write_text(json.dumps(e, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"status": "revoked", "twin_id": twin_id}, ensure_ascii=False))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="家族 PKI 工具 (Ed25519)")
    sub = p.add_subparsers(dest="command", required=True)

    p1 = sub.add_parser("init-mother", help="母亲首次生成自己的密钥")
    p1.add_argument("--force", action="store_true")
    p1.set_defaults(func=cmd_init_mother)

    p2 = sub.add_parser("mother-fingerprint", help="打印母公钥指纹")
    p2.set_defaults(func=cmd_mother_fingerprint)

    p3 = sub.add_parser("issue", help="给一个新孩子签出生证")
    p3.add_argument("twin_id")
    p3.add_argument("--force", action="store_true")
    p3.add_argument("--out", default=None, help="把私钥 + 证书输出到文件 (默认打 stdout · 注意泄露)")
    p3.set_defaults(func=cmd_issue)

    p4 = sub.add_parser("verify-cert", help="验证出生证合法性")
    p4.add_argument("cert")
    p4.set_defaults(func=cmd_verify_cert)

    p5 = sub.add_parser("sign-action", help="用一把私钥签消息")
    p5.add_argument("key")
    p5.add_argument("message_hex")
    p5.set_defaults(func=cmd_sign_action)

    p6 = sub.add_parser("verify-action", help="验证一段签名")
    p6.add_argument("pub", help="公钥 pem 路径 或 pem 文本")
    p6.add_argument("message_hex")
    p6.add_argument("sig_b64")
    p6.set_defaults(func=cmd_verify_action)

    p7 = sub.add_parser("list-registry", help="列出所有在册孩子")
    p7.set_defaults(func=cmd_list_registry)

    p8 = sub.add_parser("revoke", help="吊销一个孩子")
    p8.add_argument("twin_id")
    p8.add_argument("--reason", default="")
    p8.set_defaults(func=cmd_revoke)

    return p


def main(argv: list[str] | None = None) -> int:
    return build_parser().parse_args(argv).func(build_parser().parse_args(argv))


if __name__ == "__main__":
    args = build_parser().parse_args()
    raise SystemExit(args.func(args))
