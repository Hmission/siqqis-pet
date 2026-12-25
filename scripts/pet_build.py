#!/usr/bin/env python3
"""桌宠构建器：把「形象包 + 动作库 + 能力声明」在**构建期**合成单一产物。

构建期合成（运行时零注入）：本构建器的输出是可指纹校验的静态产物
`dist/<pack>/model.model3.json`，服务端只发它，不做任何改写。

三个子命令
----------
    pet_build.py rig    --pack <pack>          # 从 cdi3 提取 params，生成/更新 rig.json
    pet_build.py build  --pack <pack> [--all]  # 合成 model3 → dist/<pack>/
    pet_build.py verify --pack <pack>          # 校验 dist 指纹与 dropped 列表

能力规则（R2 能力显式）
--------------------
`motion-lib` 每组声明 requires；`rig.json` 声明 params/capabilities。
合成时 **requires ⊄ params 或 capability 不在声明里 → 该组不写入产物**，
并在 build.lock.json 的 dropped 里记名（不是静默丢弃，也不是运行时兜底）。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PET_ROOT = Path(os.environ.get("SIQQIS_PET_ROOT", ROOT))
PUBLIC = PET_ROOT / "apps" / "pet" / "public"
PETPACKS = PUBLIC / "petpacks"
DIST = PET_ROOT / "apps" / "pet" / "dist"
MOTION_LIB = PETPACKS / "_motions" / "motion-lib.json"


def utf8_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def read_json(path: Path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    h.update(path.read_bytes())
    return h.hexdigest()


def find_model3(pack_dir: Path) -> Path | None:
    """形象包的主模型描述文件（manifest 的 model 字段，或 model.model3.json）。

    老包把模型放在 `model/` 子目录，所以这里必须递归找（原来只 glob 顶层，
    导致老包找不到 model3 → rig 生成时退到 Groups 的 3 个参数）。
    """
    manifest = read_json(pack_dir / "manifest.json", {}) or {}
    rel = manifest.get("model")
    if rel and (pack_dir / rel).is_file():
        return pack_dir / rel
    for candidate in sorted(pack_dir.rglob("*.model3.json")):
        return candidate
    return None


def cdi_params(pack_dir: Path) -> list[str]:
    """参数清单来源优先级：moc3 参数表（唯一真值）→ cdi3（DisplayInfo）→ model3 的 Groups。

    历史坑（2026-12-10）：这里原来只 `glob("*.cdi3.json")`，而老形象包的模型文件在
    `model/` 子目录下 → glob 落空 → 退到 model3 的 Groups（只有眨眼/口型两个组）
    → 生成 3 个参数的 rig.json → 动作库 32 组全被判"参数不全"丢弃。
    实测：4 个老包因此各自白丢 16~27 组动作。

    现在以 moc3 参数表为准（`moc3_mesh.py`，与运行时逐位一致），cdi3/Group 只在前者不可用时兜底。
    """
    moc = None
    for cand in sorted(pack_dir.rglob("*.moc3")):
        moc = cand
        break
    if moc is not None:
        try:
            import importlib.util as _ilu  # noqa: PLC0415

            spec = _ilu.spec_from_file_location("moc3_mesh", Path(__file__).parent / "moc3_mesh.py")
            mod = _ilu.module_from_spec(spec)
            sys.modules.setdefault("moc3_mesh", mod)
            spec.loader.exec_module(mod)
            ids = mod.read_moc3(moc)["parameters"]
            if ids:
                return ids
            print(f"⚠ {pack_dir.name}: {moc.name} 参数表为空，退回 cdi3", file=sys.stderr)
        except Exception as exc:  # 不静默：说清哪个文件读不出、为什么
            print(f"⚠ {pack_dir.name}: moc3 读不出（{moc.name}）：{exc}；退回 cdi3", file=sys.stderr)
    for path in sorted(pack_dir.rglob("*.cdi3.json")):
        doc = read_json(path, {}) or {}
        ids = [p.get("Id") for p in doc.get("Parameters", []) if p.get("Id")]
        if ids:
            return ids
    model3 = find_model3(pack_dir)
    if model3:
        doc = read_json(model3, {}) or {}
        seen: list[str] = []
        for group in doc.get("Groups", []) or []:
            for pid in group.get("Ids", []) or []:
                if pid and pid not in seen:
                    seen.append(pid)
        if seen:
            return seen
    return []


def cmd_rig(args) -> int:
    pack_dir = PETPACKS / args.pack
    if not pack_dir.is_dir():
        print(f"包不存在：{pack_dir}", file=sys.stderr)
        return 2
    params = cdi_params(pack_dir)
    if not params and getattr(args, "params_file", ""):
        dump = read_json(Path(args.params_file), {}) or {}
        params = [row.get("id") for row in dump.get("params", []) if row.get("id")]
    if not params:
        print(f"{args.pack}: 没有参数来源（cdi3 缺 Parameters，且未给 --params-file）", file=sys.stderr)
        return 2
    # 骨骼：psd2live 工程快照里若有 skeleton 就取，否则空（形象没有骨骼）
    bones: list[str] = []
    snap = read_json(pack_dir / "model.psd2live.json", {}) or {}
    for key in ("skeleton", "bones"):
        node = snap.get(key)
        if isinstance(node, dict) and isinstance(node.get("bones"), list):
            bones = [b.get("id") for b in node["bones"] if b.get("id")]
            break
        if isinstance(node, list):
            bones = [b.get("id") for b in node if isinstance(b, dict) and b.get("id")]
            break
    # 能力：由参数推导（有骨骼手臂参数才可能跳舞/走）
    caps = ["idle", "emote"]
    if any(p.startswith("ParamArmL") or p.startswith("ParamArmR") for p in params):
        caps.append("dance")
    if any(p.startswith("ParamLeg") for p in params):
        caps.append("walk")
    rig = {
        "schema": "siqqis.pet.rig.v1",
        "pack": args.pack,
        "params": params,
        "bones": bones,
        "capabilities": caps,
    }
    out = pack_dir / "rig.json"
    write_json(out, rig)
    print(json.dumps({"ok": True, "rig": str(out), "params": len(params), "bones": len(bones), "capabilities": caps}, ensure_ascii=False))
    return 0



def force_loop(motion_file: Path, enabled: bool) -> bool:
    """把 motion3 的 Meta.Loop 置为指定值。返回是否真的改了（幂等）。"""
    doc = read_json(motion_file, None)
    if not isinstance(doc, dict):
        return False
    meta = doc.setdefault("Meta", {})
    if bool(meta.get("Loop")) is bool(enabled):
        return False
    meta["Loop"] = bool(enabled)
    motion_file.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return True


def load_motion_lib() -> dict:
    doc = read_json(MOTION_LIB, {})
    if not doc:
        return {"version": "0", "groups": []}
    return doc


def cmd_build(args) -> int:
    packs = sorted(d.name for d in PETPACKS.iterdir() if d.is_dir() and not d.name.startswith("_")) if args.all else [args.pack]
    lib = load_motion_lib()
    lib_groups = {g["name"]: g for g in lib.get("groups", []) if g.get("name")}
    results = []
    for name in packs:
        pack_dir = PETPACKS / name
        model3_path = find_model3(pack_dir)
        if not model3_path:
            results.append({"pack": name, "ok": False, "error": "找不到 model3.json"})
            continue
        rig = read_json(pack_dir / "rig.json", {}) or {}
        if not rig.get("params"):
            # 没有能力声明就不许构建：否则等于"把所有动作塞进去"，正是要废掉的隐式兜底
            results.append({"pack": name, "ok": False,
                            "error": "缺 rig.json（先跑 pet_build.py rig --pack " + name + "）"})
            continue
        params = set(rig.get("params") or [])
        caps = set(rig.get("capabilities") or [])
        doc = read_json(model3_path, {}) or {}
        refs = doc.setdefault("FileReferences", {})
        motions = refs.get("Motions") or {}
        own = set(motions.keys())
        # 该包 model3 在包内的深度决定 _motions 的相对前缀（见下面 File 处的说明）
        model3_rel_dir = model3_path.parent.relative_to(pack_dir)
        in_pack_prefix = "../" * len(model3_rel_dir.parts)
        # 所有可能作为 model3 基址的目录（包根 / model/ / variants/*/）
        motion_dirs = sorted({p.parent for p in pack_dir.rglob("*.model3.json")} | {model3_path.parent})

        added, dropped, looped = [], [], []
        for gname, group in lib_groups.items():
            # loop 定型要在「自带优先」之前做：自带动作同样需要按库声明定型，
            # 否则连播到它就会站着（运行时已删掉重启定时器）。
            for e in group.get("entries", []):
                if e.get("file") and e.get("loop"):
                    if force_loop(MOTION_LIB.parent / e["file"], True):
                        looped.append(e["file"])
            if gname in own and motions.get(gname):
                continue                      # 形象自带优先
            requires = set(group.get("requires") or [])
            capability = group.get("capability", "")
            if params and not requires.issubset(params):
                dropped.append({"group": gname, "reason": "missing_params",
                                "missing": sorted(requires - params)[:6]})
                continue
            if capability and caps and capability not in caps:
                dropped.append({"group": gname, "reason": "capability_not_declared", "capability": capability})
                continue
            entries = []
            for e in group.get("entries", []):
                if not e.get("file"):
                    continue
                # 动作文件必须落在**包内**：mochi2d 的 HTTP source 会拒绝穿出 source root 的
                # `..`（实测报 "Path escapes the source root"），而且它不认 /petpacks 绝对路径
                # （会拼成 <pack>/model/petpacks/... -> 404）。所以构建期把库里的动作复制进包，
                # File 用包内相对路径：model3 在包根 -> _motions/x；在 model/ 子目录 -> ../_motions/x
                src_motion = MOTION_LIB.parent / e["file"]
                if src_motion.is_file():
                    # 动作文件要落到「所有可能作为 model3 基址的目录」下：
                    # 运行时把 dist/<pack>/model.model3.json 顶到包内任一 *.model3.json 的 URL 上，
                    # 而 mochi2d 的 HTTP source 拒绝 .. 穿过 source root，也拒绝 /petpacks 绝对路径。
                    # 多形态包（如 7772 有 5 个 variants）因此必须每处都有一份，File 才能统一写 _motions/x。
                    for base_dir in motion_dirs:
                        dst_motion = base_dir / "_motions" / e["file"]
                        dst_motion.parent.mkdir(parents=True, exist_ok=True)
                        if not dst_motion.is_file() or dst_motion.read_bytes() != src_motion.read_bytes():
                            dst_motion.write_bytes(src_motion.read_bytes())
                item = {"File": f"_motions/{e['file']}"}
                if e.get("fadeIn") is not None:
                    item["FadeInTime"] = e["fadeIn"]
                if e.get("fadeOut") is not None:
                    item["FadeOutTime"] = e["fadeOut"]
                entries.append(item)
            if not entries:
                continue
            motions[gname] = entries
            added.append(gname)

        refs["Motions"] = motions
        out_dir = DIST / name
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path = out_dir / "model.model3.json"
        out_path.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        lock = {
            "schema": "siqqis.pet.build.lock.v1",
            "pack": name,
            "lib_version": lib.get("version", "0"),
            "fingerprint": sha256_of(out_path),
            "groups": len(motions),
            "inherited": sorted(own & set(motions)),
            "added": added,
            "dropped": dropped,
            "looped": looped,
        }
        write_json(out_dir / "build.lock.json", lock)
        results.append({"pack": name, "ok": True, "groups": len(motions), "added": len(added),
                        "dropped": len(dropped), "looped": len(looped)})
    print(json.dumps({"ok": all(r.get("ok") for r in results), "dist": str(DIST), "results": results}, ensure_ascii=False, indent=1))
    return 0 if all(r.get("ok") for r in results) else 1


def cmd_verify(args) -> int:
    pack_dir = PETPACKS / args.pack
    model3_path = find_model3(pack_dir)
    dist_path = DIST / args.pack / "model.model3.json"
    lock_path = DIST / args.pack / "build.lock.json"
    problems = []
    if not model3_path:
        problems.append("源 model3.json 缺失")
    if not dist_path.is_file():
        problems.append(f"产物缺失：{dist_path}（先跑 build）")
    lock = read_json(lock_path, {}) or {}
    if dist_path.is_file() and lock:
        actual = sha256_of(dist_path)
        if actual != lock.get("fingerprint"):
            problems.append(f"指纹不符：lock={lock.get('fingerprint')[:12]} 实际={actual[:12]}")
        doc = read_json(dist_path, {}) or {}
        groups = set((doc.get("FileReferences") or {}).get("Motions", {}).keys())
        if len(groups) != int(lock.get("groups", -1)):
            problems.append(f"组数不符：lock={lock.get('groups')} 产物={len(groups)}")
    print(json.dumps({"ok": not problems, "pack": args.pack, "problems": problems,
                      "dropped": (lock or {}).get("dropped", [])}, ensure_ascii=False, indent=1))
    return 0 if not problems else 1


def main() -> int:
    utf8_stdio()
    ap = argparse.ArgumentParser(description="桌宠构建器（rig/build/verify）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("rig", help="从 cdi3 或真机 dump 生成 rig.json")
    r.add_argument("--pack", required=True)
    r.add_argument("--params-file", default="", help="p6g_params_probe.mjs 导出的参数 JSON")
    b = sub.add_parser("build", help="合成 model3 → dist/")
    b.add_argument("--pack", default="")
    b.add_argument("--all", action="store_true")
    v = sub.add_parser("verify", help="校验 dist 指纹")
    v.add_argument("--pack", required=True)
    args = ap.parse_args()
    if args.cmd == "rig":
        return cmd_rig(args)
    if args.cmd == "build":
        if not args.all and not args.pack:
            print("--pack 或 --all 二选一", file=sys.stderr)
            return 2
        return cmd_build(args)
    if args.cmd == "verify":
        return cmd_verify(args)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())