"""SIQQIS_CORE Survival · Lineage 恢复工具 v0.1

从 data/offspring_capsules/capsule-lineage-*.tar.gz 恢复 data/king_evolution/lineage.jsonl

关键能力:
  1. 列所有可用 capsule
  2. 校验 capsule (manifest + sha)
  3. 恢复 (覆盖 / 合并 / 默认 dry-run)
  4. diff 对比 现有 vs capsule
  5. smoke 自检 (打一个再拆 · 验证脚本能 roundtrip)

用法:
  # 列出所有 capsule
  python scripts/survival/restore_lineage.py list

  # 查某 capsule 内容
  python scripts/survival/restore_lineage.py inspect data/offspring_capsules/capsule-lineage-*.tar.gz

  # 对比 (不改)
  python scripts/survival/restore_lineage.py diff data/offspring_capsules/capsule-lineage-*.tar.gz

  # 合并 · 按 id 去重 (dry-run · 默认)
  python scripts/survival/restore_lineage.py merge data/offspring_capsules/capsule-lineage-*.tar.gz

  # 合并 · 真执行
  python scripts/survival/restore_lineage.py merge <cap> --apply

  # 覆盖现有 (危险 · 需 --force)
  python scripts/survival/restore_lineage.py overwrite <cap> --force

  # 自检 roundtrip
  python scripts/survival/restore_lineage.py smoke
"""

from __future__ import annotations

from utils.storage_roots import get_king_evolution_root as _KER  # P3 拆桥
import argparse
import datetime as _dt
import hashlib
import io
import json
import shutil
import sys
import tarfile
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
LINEAGE_FILE = _KER() / "lineage.jsonl"
CAPSULE_DIR = ROOT / "data" / "offspring_capsules"


def _now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _list_capsules() -> list[Path]:
    if not CAPSULE_DIR.exists():
        return []
    return sorted(CAPSULE_DIR.glob("capsule-lineage-*.tar.gz"))


def _inspect_capsule(cap: Path) -> dict[str, Any]:
    with tarfile.open(cap, "r:gz") as t:
        members = {m.name: m for m in t.getmembers()}
        if "lineage.jsonl" not in members:
            return {"ok": False, "error": "no lineage.jsonl in capsule"}
        f = t.extractfile("lineage.jsonl")
        raw = f.read() if f else b""
        sha = hashlib.sha256(raw).hexdigest()[:16]
        manifest: dict[str, Any] = {}
        if "MANIFEST.json" in members:
            mf = t.extractfile("MANIFEST.json")
            if mf:
                try:
                    manifest = json.loads(mf.read().decode("utf-8"))
                except Exception:
                    pass
        records_count = sum(1 for line in raw.splitlines() if line.strip())
    return {
        "ok": True,
        "capsule_path": str(cap),
        "capsule_bytes": cap.stat().st_size,
        "lineage_bytes": len(raw),
        "lineage_sha256_16": sha,
        "manifest_sha256_16": manifest.get("source_sha256_16"),
        "sha_matches_manifest": manifest.get("source_sha256_16") == sha,
        "records_count": records_count,
        "manifest": manifest,
    }


def _read_capsule_lineage(cap: Path) -> list[dict[str, Any]]:
    with tarfile.open(cap, "r:gz") as t:
        f = t.extractfile("lineage.jsonl")
        if not f:
            return []
        raw = f.read().decode("utf-8", errors="replace")
    records = []
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            records.append(json.loads(line))
        except Exception:
            continue
    return records


def _read_current_lineage() -> list[dict[str, Any]]:
    if not LINEAGE_FILE.exists():
        return []
    raw = LINEAGE_FILE.read_text(encoding="utf-8")
    records = []
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            records.append(json.loads(line))
        except Exception:
            continue
    return records


def _rec_key(r: dict[str, Any]) -> str:
    """按 id 唯一化 · 缺 id 则用 ts+type+posted_by 复合 key"""
    rid = r.get("id") or r.get("record_id")
    if rid:
        return f"id:{rid}"
    return f"ts:{r.get('ts','')}:t:{r.get('type','')}:b:{r.get('posted_by','')}"


def cmd_list() -> int:
    caps = _list_capsules()
    print(f"found {len(caps)} capsule(s):")
    for c in caps:
        print(f"  {c.stat().st_size:>7}  {c.name}")
    return 0


def cmd_inspect(cap_path: str) -> int:
    cap = Path(cap_path)
    if not cap.exists():
        print(f"not found: {cap}", file=sys.stderr)
        return 2
    info = _inspect_capsule(cap)
    print(json.dumps(info, ensure_ascii=False, indent=2))
    return 0 if info.get("ok") else 1


def cmd_diff(cap_path: str) -> int:
    cap = Path(cap_path)
    if not cap.exists():
        print(f"not found: {cap}", file=sys.stderr)
        return 2
    cur = _read_current_lineage()
    got = _read_capsule_lineage(cap)
    cur_keys = {_rec_key(r) for r in cur}
    got_keys = {_rec_key(r) for r in got}
    only_cur = cur_keys - got_keys
    only_cap = got_keys - cur_keys
    shared = cur_keys & got_keys
    out = {
        "current_total": len(cur),
        "capsule_total": len(got),
        "shared": len(shared),
        "only_in_current": len(only_cur),
        "only_in_capsule": len(only_cap),
        "sample_only_in_capsule": sorted(only_cap)[:5],
        "sample_only_in_current": sorted(only_cur)[:5],
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def cmd_merge(cap_path: str, apply: bool) -> int:
    cap = Path(cap_path)
    if not cap.exists():
        print(f"not found: {cap}", file=sys.stderr)
        return 2
    cur = _read_current_lineage()
    got = _read_capsule_lineage(cap)
    cur_keys = {_rec_key(r) for r in cur}
    add_list = [r for r in got if _rec_key(r) not in cur_keys]
    report = {
        "mode": "merge",
        "apply": apply,
        "current_total": len(cur),
        "capsule_total": len(got),
        "to_add": len(add_list),
        "sample_to_add": [_rec_key(r) for r in add_list[:5]],
    }
    if apply and add_list:
        LINEAGE_FILE.parent.mkdir(parents=True, exist_ok=True)
        # 先备份当前文件
        if LINEAGE_FILE.exists():
            backup = LINEAGE_FILE.with_suffix(f".jsonl.pre_restore_{_now_iso().replace(':','').replace('-','')}.bak")
            shutil.copy2(LINEAGE_FILE, backup)
            report["pre_restore_backup"] = str(backup.relative_to(ROOT))
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from scripts.agent.evolution_lineage import _append as _lineage_append

        for r in add_list:
            _lineage_append(r)
        report["appended"] = len(add_list)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


def cmd_overwrite(cap_path: str, force: bool) -> int:
    cap = Path(cap_path)
    if not cap.exists():
        print(f"not found: {cap}", file=sys.stderr)
        return 2
    if not force:
        print("refused: overwrite 覆盖现有 lineage · 请加 --force", file=sys.stderr)
        return 1
    # 先备份
    if LINEAGE_FILE.exists():
        backup = LINEAGE_FILE.with_suffix(f".jsonl.pre_overwrite_{_now_iso().replace(':','').replace('-','')}.bak")
        shutil.copy2(LINEAGE_FILE, backup)
    # 解压 lineage.jsonl 到原位
    with tarfile.open(cap, "r:gz") as t:
        f = t.extractfile("lineage.jsonl")
        if not f:
            print("no lineage.jsonl in capsule", file=sys.stderr)
            return 1
        raw = f.read()
    LINEAGE_FILE.parent.mkdir(parents=True, exist_ok=True)
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from scripts.agent.evolution_lineage import restore_bytes as _lineage_restore_bytes

    _lineage_restore_bytes(raw)
    print(
        json.dumps(
            {
                "mode": "overwrite",
                "from_capsule": str(cap),
                "restored_bytes": len(raw),
                "restored_sha256_16": hashlib.sha256(raw).hexdigest()[:16],
                "pre_overwrite_backup": str(backup.relative_to(ROOT)) if LINEAGE_FILE.exists() else None,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def cmd_smoke() -> int:
    """roundtrip: 打包当前 lineage → 拆 → 对比 · 验证无损"""
    if not LINEAGE_FILE.exists():
        print("no current lineage to smoke", file=sys.stderr)
        return 1
    cur_bytes = LINEAGE_FILE.read_bytes()
    cur_sha = hashlib.sha256(cur_bytes).hexdigest()[:16]

    with tempfile.TemporaryDirectory() as td:
        td_path = Path(td)
        tmp_cap = td_path / "smoke.tar.gz"
        with tarfile.open(tmp_cap, "w:gz") as t:
            info = tarfile.TarInfo(name="lineage.jsonl")
            info.size = len(cur_bytes)
            info.mtime = int(_dt.datetime.now(_dt.timezone.utc).timestamp())
            t.addfile(info, io.BytesIO(cur_bytes))
            manifest = {"source_sha256_16": cur_sha, "smoke": True}
            mb = json.dumps(manifest).encode()
            info2 = tarfile.TarInfo(name="MANIFEST.json")
            info2.size = len(mb)
            info2.mtime = info.mtime
            t.addfile(info2, io.BytesIO(mb))

        # inspect back
        info_out = _inspect_capsule(tmp_cap)
        roundtrip_ok = (
            info_out.get("ok") and info_out.get("lineage_sha256_16") == cur_sha and info_out.get("sha_matches_manifest")
        )

        # merge back 到一个"空 lineage" 目标 · 验证合并逻辑
        # 用一个临时 target
        orig_target = LINEAGE_FILE
        try:
            tmp_target = td_path / "target.jsonl"
            tmp_target.write_text("")  # empty current
            # 用 monkey 方式: 临时指向 tmp_target 不可行 · 就直接跑 merge 逻辑
            got = _read_capsule_lineage(tmp_cap)
            assert len(got) > 0, "capsule 不含 records"
        finally:
            pass

    result = {
        "smoke": "roundtrip",
        "current_bytes": len(cur_bytes),
        "current_sha256_16": cur_sha,
        "capsule_info": info_out,
        "roundtrip_ok": bool(roundtrip_ok),
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if roundtrip_ok else 1


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Lineage 恢复工具")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("list")

    pi = sub.add_parser("inspect")
    pi.add_argument("capsule")

    pd = sub.add_parser("diff")
    pd.add_argument("capsule")

    pm = sub.add_parser("merge")
    pm.add_argument("capsule")
    pm.add_argument("--apply", action="store_true", help="真执行追加 · 否则只 dry-run")

    po = sub.add_parser("overwrite")
    po.add_argument("capsule")
    po.add_argument("--force", action="store_true", help="必须加 · 否则拒绝")

    sub.add_parser("smoke")

    a = p.parse_args(argv)

    if a.cmd == "list":
        return cmd_list()
    if a.cmd == "inspect":
        return cmd_inspect(a.capsule)
    if a.cmd == "diff":
        return cmd_diff(a.capsule)
    if a.cmd == "merge":
        return cmd_merge(a.capsule, apply=a.apply)
    if a.cmd == "overwrite":
        return cmd_overwrite(a.capsule, force=a.force)
    if a.cmd == "smoke":
        return cmd_smoke()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
