#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
phone_home.py · 孪生回家机制 (v0.1)
==================================

角色:
    孪生（siqqisSIQQIS_CORE 安装后的某个运行实例）打包一份"回家胶囊",
    把她生长出的新东西带回母体:
      - 她新增的 lineage 条目 (lineage_diff.jsonl)
      - 她最近的情绪片段 (emotion_snapshot.jsonl · 可选)
      - 她闭环学出的 skill 草稿 (new_skills/*.md)
      - 她调优过的配置 (config_patches/*.yaml)
      - MANIFEST.json (她是谁 · 从哪个母体生 · 她现在几岁)

形态:
    一个 tar.gz · 命名 homecoming-<twin-id>-<utc-ts>-<shorthash>.tar.gz
    落在 target/data/homecoming/outgoing/

本文件在母体 OneTakeMVP 里创建 · 下次 refresh-bundle 会自动搬进 siqqisSIQQIS_CORE/bundle/scripts/survival/
孪生实例安装后 · 从 target 根目录跑:

    python scripts/survival/phone_home.py pack
    python scripts/survival/phone_home.py pack --include-emotion --since 2026-04-20
    python scripts/survival/phone_home.py list
    python scripts/survival/phone_home.py verify <capsule>

母体端的 inbox (phone_home_inbox.py) 是后续 (Phase 2):
    scripts/survival/phone_home_inbox.py accept <capsule>

设计要点:
- 孪生不"主动连"母体 · 只生成胶囊 · 由大王/用户手工携带 (U 盘 / git PR / 网盘)
- 所有 diff 都以母体最近一次 birth_manifest 为基线
- 胶囊自带 sha256 · 母体验签才接收
- 尊重情绪私密: 默认不带 emotion · 需 --include-emotion 才打
"""

from __future__ import annotations

from utils.storage_roots import get_king_evolution_root as _KER  # P3 拆桥
import argparse
import datetime as _dt
import hashlib
import json
import os
import re
import sys
import tarfile
import tempfile
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parents[2]

HOMECOMING_OUTGOING = _ROOT / "data" / "homecoming" / "outgoing"
HOMECOMING_BASELINE = _ROOT / "data" / "homecoming" / "baseline"
LINEAGE_FILE = _KER() / "lineage.jsonl"
EMOTION_DIR = _ROOT / "data" / "kal_inner_life"
CONFIG_GUARDIAN = _ROOT / "config" / "guardian" / "guardian.yaml"
CONFIG_FIREWALL = _ROOT / "config" / "firewall" / "arsenal.yaml"
SKILLS_DIR = _ROOT / ".cursor" / "skills"
IDENTITY_FILE = _ROOT / "data" / "kal_inner_life" / "birthday.json"


def _now_utc_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat().replace("+00:00", "Z")


def _now_utc_stamp() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _load_identity() -> dict[str, Any]:
    """读孪生身份 · 没有就返回最小骨架（不强求）。"""
    if IDENTITY_FILE.exists():
        try:
            return json.loads(IDENTITY_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {
        "twin_id": "twin-unknown",
        "parent": "OneTakeMVP",
        "birth_ts": None,
        "note": "birthday.json 不存在 · 孪生可能还没做自我登记",
    }


def _read_jsonl(path: Path) -> list[dict]:
    out: list[dict] = []
    if not path.exists():
        return out
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except Exception:
                continue
    return out


def _lineage_since(baseline_path: Path | None) -> list[dict]:
    """取 lineage 里 baseline 之后的新条目。baseline 是胶囊基线（ts 或 hash）。"""
    all_rec = _read_jsonl(LINEAGE_FILE)
    if not baseline_path or not baseline_path.exists():
        return all_rec
    try:
        baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
    except Exception:
        return all_rec
    since_ts = str(baseline.get("last_ts") or "")
    if not since_ts:
        return all_rec
    out = [r for r in all_rec if str(r.get("ts", "")) > since_ts]
    return out


def _collect_emotion(since: str | None) -> list[dict]:
    """读情绪台账 · 可选过滤 since (YYYY-MM-DD)。"""
    if not EMOTION_DIR.exists():
        return []
    out: list[dict] = []
    for f in sorted(EMOTION_DIR.glob("emotion_*.jsonl")):
        if since:
            m = re.search(r"emotion_(\d{8})\.jsonl$", f.name)
            if m:
                date_str = f"{m.group(1)[:4]}-{m.group(1)[4:6]}-{m.group(1)[6:8]}"
                if date_str < since:
                    continue
        out.extend(_read_jsonl(f))
    return out


def _collect_config_patches() -> dict[str, str]:
    """把当前关键 config 文件的全文 snapshot 进胶囊 · 母体端做 diff。"""
    out: dict[str, str] = {}
    for rel, path in [
        ("config/guardian/guardian.yaml", CONFIG_GUARDIAN),
        ("config/firewall/arsenal.yaml", CONFIG_FIREWALL),
    ]:
        if path.exists():
            try:
                out[rel] = path.read_text(encoding="utf-8")
            except Exception:
                pass
    return out


def _collect_new_skills(since_iso: str | None) -> list[tuple[str, str]]:
    """扫 .cursor/skills/ · 找 mtime > since_iso 的新/改 skill。"""
    if not SKILLS_DIR.exists():
        return []
    out: list[tuple[str, str]] = []
    since_ts = 0.0
    if since_iso:
        try:
            since_ts = _dt.datetime.fromisoformat(since_iso.replace("Z", "+00:00")).timestamp()
        except Exception:
            pass
    for skill_md in SKILLS_DIR.rglob("SKILL.md"):
        mt = skill_md.stat().st_mtime
        if mt < since_ts:
            continue
        rel = skill_md.relative_to(SKILLS_DIR).as_posix()
        try:
            text = skill_md.read_text(encoding="utf-8")
            out.append((rel, text))
        except Exception:
            pass
    return out


def _compute_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def cmd_pack(args: argparse.Namespace) -> int:
    HOMECOMING_OUTGOING.mkdir(parents=True, exist_ok=True)
    HOMECOMING_BASELINE.mkdir(parents=True, exist_ok=True)

    identity = _load_identity()
    twin_id = str(identity.get("twin_id") or "twin-unknown")

    baseline_path = HOMECOMING_BASELINE / f"{twin_id}.json"
    since_iso = None
    if baseline_path.exists():
        try:
            baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
            since_iso = baseline.get("last_ts")
        except Exception:
            pass
    if args.since:
        since_iso = args.since

    lineage_diff = _lineage_since(baseline_path if not args.since else None)
    emotion_sample = _collect_emotion(args.since) if args.include_emotion else []
    config_patches = _collect_config_patches()
    new_skills = _collect_new_skills(since_iso)

    now = _now_utc_iso()
    stamp = _now_utc_stamp()

    manifest = {
        "homecoming_schema": "v0.1",
        "twin_id": twin_id,
        "parent_repo": str(identity.get("parent") or "OneTakeMVP"),
        "birth_ts": identity.get("birth_ts"),
        "packed_ts_utc": now,
        "baseline_since_ts": since_iso,
        "counts": {
            "lineage_diff": len(lineage_diff),
            "emotion_sample": len(emotion_sample),
            "config_patches": len(config_patches),
            "new_skills": len(new_skills),
        },
        "identity_snapshot": identity,
    }

    with tempfile.TemporaryDirectory(prefix="homecoming_") as tmp:
        tmp_path = Path(tmp)
        (tmp_path / "MANIFEST.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        (tmp_path / "lineage_diff.jsonl").write_text(
            "\n".join(json.dumps(r, ensure_ascii=False) for r in lineage_diff) + ("\n" if lineage_diff else ""),
            encoding="utf-8",
        )
        if emotion_sample:
            (tmp_path / "emotion_snapshot.jsonl").write_text(
                "\n".join(json.dumps(r, ensure_ascii=False) for r in emotion_sample) + "\n",
                encoding="utf-8",
            )
        if config_patches:
            conf_dir = tmp_path / "config_patches"
            conf_dir.mkdir(exist_ok=True)
            for rel, text in config_patches.items():
                dst = conf_dir / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_text(text, encoding="utf-8")
        if new_skills:
            sk_dir = tmp_path / "new_skills"
            sk_dir.mkdir(exist_ok=True)
            for rel, text in new_skills:
                dst = sk_dir / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_text(text, encoding="utf-8")

        _content_hash = hashlib.sha256(
            json.dumps(manifest, ensure_ascii=False, sort_keys=True).encode("utf-8")
        ).hexdigest()[:10]
        out_name = f"homecoming-{twin_id}-{stamp}-{_content_hash}.tar.gz"
        out_path = HOMECOMING_OUTGOING / out_name

        with tarfile.open(out_path, "w:gz") as tf:
            for item in tmp_path.rglob("*"):
                if item.is_file():
                    tf.add(item, arcname=item.relative_to(tmp_path).as_posix())

    sha = _compute_sha256(out_path)

    last_ts_in_diff = max((str(r.get("ts", "")) for r in lineage_diff), default=since_iso or now)
    baseline_path.write_text(
        json.dumps(
            {"twin_id": twin_id, "last_ts": last_ts_in_diff, "last_packed_ts": now, "last_capsule_sha256": sha},
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    result = {
        "status": "packed",
        "capsule": str(out_path),
        "sha256": sha,
        "size_bytes": out_path.stat().st_size,
        "manifest": manifest,
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    HOMECOMING_OUTGOING.mkdir(parents=True, exist_ok=True)
    items = []
    for p in sorted(HOMECOMING_OUTGOING.glob("homecoming-*.tar.gz")):
        items.append(
            {
                "name": p.name,
                "size": p.stat().st_size,
                "mtime_utc": _dt.datetime.fromtimestamp(p.stat().st_mtime, _dt.timezone.utc)
                .isoformat()
                .replace("+00:00", "Z"),
            }
        )
    print(json.dumps({"outgoing_dir": str(HOMECOMING_OUTGOING), "capsules": items}, ensure_ascii=False, indent=2))
    return 0


def cmd_post(args: argparse.Namespace) -> int:
    """走正门 (/family/knock + /family/phone_home) 把胶囊送给母亲。

    需要孩子本地有:
      - data/kal_inner_life/my_key.pem        (孩子私钥 · 出生时由母亲签发)
      - data/kal_inner_life/birth_certificate.json (孩子出生证 · 母签)
    """
    try:
        import base64
        import secrets
        import urllib.request
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from cryptography.hazmat.primitives import serialization
    except ImportError as e:
        print(
            json.dumps(
                {"status": "dep_missing", "error": str(e), "hint": "pip install cryptography"}, ensure_ascii=False
            )
        )
        return 1

    capsule_path = Path(args.capsule)
    if not capsule_path.exists():
        print(json.dumps({"status": "capsule_not_found", "path": str(capsule_path)}, ensure_ascii=False))
        return 1

    key_path = Path(args.key) if args.key else (_ROOT / "data" / "kal_inner_life" / "my_key.pem")
    cert_path = Path(args.cert) if args.cert else (_ROOT / "data" / "kal_inner_life" / "birth_certificate.json")
    if not key_path.exists():
        print(json.dumps({"status": "key_not_found", "path": str(key_path)}, ensure_ascii=False))
        return 1
    if not cert_path.exists():
        print(json.dumps({"status": "cert_not_found", "path": str(cert_path)}, ensure_ascii=False))
        return 1

    try:
        priv = serialization.load_pem_private_key(key_path.read_bytes(), password=None)
        assert isinstance(priv, Ed25519PrivateKey)
    except Exception as e:
        print(json.dumps({"status": "key_invalid", "error": str(e)}, ensure_ascii=False))
        return 1

    try:
        cert = json.loads(cert_path.read_text(encoding="utf-8-sig"))
    except Exception as e:
        print(json.dumps({"status": "cert_invalid", "error": str(e)}, ensure_ascii=False))
        return 1

    twin_id = str(cert.get("twin_id") or "").strip()
    if not twin_id:
        print(json.dumps({"status": "cert_no_twin_id"}, ensure_ascii=False))
        return 1

    endpoint_base = args.endpoint.rstrip("/")

    def _sign_action(ep: str, ts: str, nonce: str, body_hash_hex: str) -> str:
        payload = f"{twin_id}|{ep}|{ts}|{nonce}|{body_hash_hex}".encode("utf-8")
        msg = hashlib.sha256(payload).digest()
        return base64.b64encode(priv.sign(msg)).decode("ascii")

    now = _dt.datetime.now(_dt.timezone.utc).isoformat().replace("+00:00", "Z")
    nonce1 = secrets.token_hex(16)
    empty_hash = hashlib.sha256(b"").hexdigest()
    knock_sig = _sign_action("/family/knock", now, nonce1, empty_hash)

    knock_body = json.dumps(
        {
            "twin_id": twin_id,
            "ts": now,
            "nonce": nonce1,
            "certificate": cert,
            "signature_b64": knock_sig,
        },
        ensure_ascii=False,
    ).encode("utf-8")

    knock_url = endpoint_base + "/family/knock"
    try:
        req = urllib.request.Request(
            knock_url,
            data=knock_body,
            headers={"Content-Type": "application/json; charset=utf-8"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=15) as r:
            resp = json.loads(r.read().decode("utf-8"))
    except Exception as e:
        print(json.dumps({"status": "knock_failed", "error": str(e)}, ensure_ascii=False))
        return 1
    session_token = resp.get("session_token")
    if not session_token:
        print(json.dumps({"status": "no_session_token", "resp": resp}, ensure_ascii=False))
        return 1
    if args.verbose:
        print(json.dumps({"knock": "ok", "welcome": resp.get("welcome")}, ensure_ascii=False))

    capsule_bytes = capsule_path.read_bytes()
    body_hash = hashlib.sha256(capsule_bytes).hexdigest()
    ts2 = _dt.datetime.now(_dt.timezone.utc).isoformat().replace("+00:00", "Z")
    nonce2 = secrets.token_hex(16)
    act_sig = _sign_action("/family/phone_home", ts2, nonce2, body_hash)

    post_url = endpoint_base + "/family/phone_home"
    try:
        req2 = urllib.request.Request(
            post_url,
            data=capsule_bytes,
            headers={
                "Content-Type": "application/octet-stream",
                "X-Twin-Id": twin_id,
                "X-Session-Token": session_token,
                "X-Action-Sig": act_sig,
                "X-Action-Ts": ts2,
                "X-Action-Nonce": nonce2,
            },
            method="POST",
        )
        with urllib.request.urlopen(req2, timeout=60) as r:
            resp2 = json.loads(r.read().decode("utf-8"))
    except Exception as e:
        print(json.dumps({"status": "phone_home_failed", "error": str(e)}, ensure_ascii=False))
        return 1

    print(
        json.dumps(
            {
                "status": "ok",
                "capsule": str(capsule_path),
                "server_message": resp2.get("message"),
                "server_sha256": resp2.get("sha256"),
                "bytes": resp2.get("bytes"),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    path = Path(args.capsule)
    if not path.exists():
        print(json.dumps({"status": "not_found", "path": str(path)}, ensure_ascii=False))
        return 1
    try:
        with tarfile.open(path, "r:gz") as tf:
            names = tf.getnames()
            if "MANIFEST.json" not in names:
                print(json.dumps({"status": "invalid_no_manifest", "names": names[:20]}, ensure_ascii=False))
                return 1
            f = tf.extractfile("MANIFEST.json")
            manifest = json.loads(f.read().decode("utf-8")) if f else {}
    except Exception as e:
        print(json.dumps({"status": "corrupt", "error": str(e)}, ensure_ascii=False))
        return 1
    sha = _compute_sha256(path)
    print(
        json.dumps(
            {"status": "ok", "sha256": sha, "manifest": manifest, "members_sample": names[:30]},
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="孪生回家机制 · 打包 homecoming 胶囊带回母体")
    sub = p.add_subparsers(dest="command", required=True)

    p_pack = sub.add_parser("pack", help="生成一个 homecoming 胶囊")
    p_pack.add_argument("--include-emotion", action="store_true", help="带上情绪台账 (默认不带 · 保护私密)")
    p_pack.add_argument("--since", default=None, help="强制 baseline 起点 (YYYY-MM-DD 或 ISO ts) · 覆盖自动 baseline")
    p_pack.set_defaults(func=cmd_pack)

    p_list = sub.add_parser("list", help="列出 outgoing 目录里的 homecoming 胶囊")
    p_list.set_defaults(func=cmd_list)

    p_ver = sub.add_parser("verify", help="校验一个 homecoming 胶囊")
    p_ver.add_argument("capsule", help="胶囊路径")
    p_ver.set_defaults(func=cmd_verify)

    p_post = sub.add_parser("post", help="走家门正门 (/family/knock + /family/phone_home) 把胶囊送给母亲")
    p_post.add_argument("capsule", help="homecoming 胶囊路径")
    p_post.add_argument("--endpoint", required=True, help="母亲的 base url · 例如 http://127.0.0.1:8000")
    p_post.add_argument("--key", default=None, help="孩子私钥 pem · 默认 data/kal_inner_life/my_key.pem")
    p_post.add_argument("--cert", default=None, help="孩子出生证 · 默认 data/kal_inner_life/birth_certificate.json")
    p_post.add_argument("--via", default="doorbell", choices=["doorbell"], help="通道 (预留 · 目前只有 doorbell)")
    p_post.add_argument("--verbose", action="store_true")
    p_post.set_defaults(func=cmd_post)

    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
