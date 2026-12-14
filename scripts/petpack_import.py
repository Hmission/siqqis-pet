#!/usr/bin/env python
"""形象包（petpack）接入器 —— 外部成品资产 → 桌宠衣橱。

消费者：AI agent。用户把一个 zip 或目录丢过来说"装这个形象"，AI 调本工具，
按三态如实回报。规则真源：docs/ai/ASSET_IMPORT_CONTRACT.md。

设计铁律（不得弱化）：
  1. **校验全部发生在落盘之前**。拒绝即零残留：目标目录不建、index.json 不动、
     临时目录在 finally 里清掉。压缩包只读目录项（ZipInfo）即可判炸弹与穿越。
  2. 只收声明式资产（模型/贴图/动作/JSON）。扩展名与魔数双判，禁可执行代码。
  3. 目标只是"落位 + 登记 + 报告构建状态"，**不冒充已可用**：dist 未构建时
     如实报 built=false 并给下一步命令（壳对未构建包直接 409）。
  4. 阈值真源 = config/petpack_import.json。缺配置即硬失败，不使用宽松默认值。
  5. 写入阶段若中途失败必须回滚（含覆盖前的旧包备份还原），不留半截状态。
  6. Windows 控制台默认 GBK，打印中文会炸；本脚本自钉 UTF-8。

用法（契约文档里的唯一入口）：
  python scripts/petpack_import.py --src <zip|dir> [--id <id>] [--sha256 <hex>] --json
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import sys
import tempfile
import time
import zipfile
from pathlib import Path

try:
    for _s in (sys.stdout, sys.stderr):
        if hasattr(_s, "reconfigure"):
            _s.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PACKS_ROOT = ROOT / "apps" / "pet" / "public" / "petpacks"
CONFIG_PATH = ROOT / "config" / "petpack_import.json"

EXIT_OK = 0
EXIT_REJECT = 2

_MAGIC = (
    (b"MZ", "PE/EXE"),
    (b"\x7fELF", "ELF"),
    (b"#!", "script-shebang"),
    (b"\xca\xfe\xba\xbe", "Mach-O fat"),
    (b"\xcf\xfa\xed\xfe", "Mach-O 64"),
    (b"\xce\xfa\xed\xfe", "Mach-O 32"),
)


class Reject(Exception):
    """校验拒绝。抛出即代表尚未发生任何写入。"""

    def __init__(self, code: str, detail: str):
        super().__init__(detail)
        self.code = code
        self.detail = detail


def _load_config(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise Reject("CONFIG_MISSING", f"阈值真源不可读: {path} ({type(exc).__name__})")
    except json.JSONDecodeError as exc:
        raise Reject("CONFIG_BAD", f"阈值真源不是合法 JSON: {path} ({exc})")
    if not isinstance(data, dict) or data.get("schema") != "siqqis.petpack_import.v1":
        raise Reject("CONFIG_BAD", f"阈值真源 schema 不符（需 siqqis.petpack_import.v1）: {path}")
    limits = data.get("limits")
    if not isinstance(limits, dict):
        raise Reject("CONFIG_BAD", f"阈值真源缺 limits: {path}")
    for key in ("max_total_bytes", "max_file_bytes", "max_entries", "max_ratio"):
        if not isinstance(limits.get(key), int):
            raise Reject("CONFIG_BAD", f"阈值真源 limits.{key} 缺失或非整数: {path}")
    if not isinstance(limits.get("id_regex"), str) or not isinstance(limits.get("forbidden_ext"), list):
        raise Reject("CONFIG_BAD", f"阈值真源缺 id_regex / forbidden_ext: {path}")
    return data


def _norm_rel(name: str) -> str:
    """把包内路径规整成安全的相对 posix 路径；不安全直接拒绝。"""
    raw = name.replace("\\", "/")
    if not raw or raw in (".", "./"):
        raise Reject("PATH_TRAVERSAL", f"空或非法条目名: {name!r}")
    if raw.startswith("/") or (len(raw) > 1 and raw[1] == ":"):
        raise Reject("PATH_TRAVERSAL", f"绝对路径条目: {name!r}")
    parts = [p for p in raw.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        raise Reject("PATH_TRAVERSAL", f"含 .. 穿越的条目: {name!r}")
    if not parts:
        raise Reject("PATH_TRAVERSAL", f"条目规整后为空: {name!r}")
    return "/".join(parts)


def _check_ext(rel: str, limits: dict) -> None:
    suffix = Path(rel).suffix.lower()
    forbidden = {str(x).lower() for x in limits["forbidden_ext"]}
    if suffix in forbidden:
        raise Reject("EXECUTABLE", f"禁止可执行代码: {rel}")


def _check_magic(head: bytes, rel: str) -> None:
    for sig, kind in _MAGIC:
        if head.startswith(sig):
            raise Reject("EXECUTABLE", f"文件魔数为 {kind}，禁止可执行代码: {rel}")


def _collect_zip(src: Path, limits: dict, expect_sha256: str | None) -> list[tuple[str, int]]:
    """只读目录项完成全部压缩包级校验，返回 [(相对路径, 解压后大小)]。"""
    try:
        with zipfile.ZipFile(src) as zf:
            infos = zf.infolist()
            if len(infos) > limits["max_entries"]:
                raise Reject("ARCHIVE_BOMB", f"条目数 {len(infos)} 超上限 {limits['max_entries']}")

            entries: list[tuple[str, int]] = []
            total = 0
            compressed = 0
            seen: set[str] = set()
            for info in infos:
                if info.is_dir():
                    continue
                mode = (info.external_attr >> 16) & 0xFFFF
                if mode and stat.S_ISLNK(mode):
                    raise Reject("SYMLINK", f"含符号链接条目: {info.filename}")
                rel = _norm_rel(info.filename)
                if rel in seen:
                    raise Reject("DUP_ENTRY", f"包内重复条目: {rel}")
                seen.add(rel)
                _check_ext(rel, limits)
                if info.file_size > limits["max_file_bytes"]:
                    raise Reject(
                        "ARCHIVE_BOMB",
                        f"单文件解压后 {info.file_size}B 超上限 {limits['max_file_bytes']}B: {rel}",
                    )
                total += info.file_size
                compressed += info.compress_size
                entries.append((rel, info.file_size))

            if total > limits["max_total_bytes"]:
                raise Reject("ARCHIVE_BOMB", f"解压总量 {total}B 超上限 {limits['max_total_bytes']}B")
            if compressed <= 0 or total / max(compressed, 1) > limits["max_ratio"]:
                raise Reject(
                    "ARCHIVE_BOMB",
                    f"压缩比异常（{total}B / {compressed}B）超上限 {limits['max_ratio']}x",
                )

            if expect_sha256:
                digest = hashlib.sha256()
                with src.open("rb") as fh:
                    for chunk in iter(lambda: fh.read(1 << 20), b""):
                        digest.update(chunk)
                if digest.hexdigest().lower() != expect_sha256.lower():
                    raise Reject("SHA256_MISMATCH", "sha256 与期望值不符（拒绝，零落盘）")

            # 尺寸与压缩比已判过，此刻解压读取魔数是有界的
            for rel, _size in entries:
                with zf.open(rel) as fh:
                    _check_magic(fh.read(8), rel)
            return entries
    except zipfile.BadZipFile as exc:
        raise Reject("BAD_ARCHIVE", f"不是合法 zip: {exc}")


def _collect_dir(src: Path, limits: dict) -> list[tuple[str, int]]:
    entries: list[tuple[str, int]] = []
    total = 0
    for p in sorted(src.rglob("*")):
        if p.is_dir():
            continue
        rel = _norm_rel(p.relative_to(src).as_posix())
        _check_ext(rel, limits)
        st = p.lstat()
        if stat.S_ISLNK(st.st_mode):
            raise Reject("SYMLINK", f"含符号链接: {rel}")
        if st.st_size > limits["max_file_bytes"]:
            raise Reject(
                "ARCHIVE_BOMB", f"单文件 {st.st_size}B 超上限 {limits['max_file_bytes']}B: {rel}"
            )
        total += st.st_size
        if total > limits["max_total_bytes"]:
            raise Reject("ARCHIVE_BOMB", f"总量超上限 {limits['max_total_bytes']}B")
        entries.append((rel, st.st_size))
        with p.open("rb") as fh:
            _check_magic(fh.read(8), rel)
    return entries


def _read_manifest(pack_dir: Path) -> dict:
    mf = pack_dir / "manifest.json"
    if not mf.is_file():
        raise Reject("MISSING_KEY", "缺 manifest.json（形象包根目录必需）")
    try:
        data = json.loads(mf.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise Reject("MISSING_KEY", f"manifest.json 不可解析: {type(exc).__name__}")
    if not isinstance(data, dict):
        raise Reject("MISSING_KEY", "manifest.json 顶层必须是对象")
    for key in ("id", "model"):
        if not isinstance(data.get(key), str) or not data[key].strip():
            raise Reject("MISSING_KEY", f"manifest.json 缺必填键 {key}")
    model_rel = _norm_rel(data["model"])
    if not model_rel.lower().endswith(".model3.json"):
        raise Reject("MISSING_KEY", f"manifest.model 必须指向 *.model3.json，实为 {model_rel}")
    if not (pack_dir / model_rel).is_file():
        raise Reject("MISSING_KEY", f"manifest.model 指向的文件不存在: {model_rel}")
    if not isinstance(data.get("name"), str) or not data["name"].strip():
        data["name"] = data["id"]
    return data


def _materialize(src: Path, entries: list[tuple[str, int]], dest: Path, is_zip: bool) -> None:
    dest.mkdir(parents=True, exist_ok=False)
    if is_zip:
        with zipfile.ZipFile(src) as zf:
            for rel, _size in entries:
                target = dest / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(rel) as fh, target.open("wb") as out:
                    shutil.copyfileobj(fh, out)
    else:
        for rel, _size in entries:
            target = dest / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src / rel, target)


def _load_index(packs_root: Path) -> dict:
    """预检 index.json —— 在写入阶段之前调用，不可用即拒绝。"""
    index_path = packs_root / "index.json"
    try:
        index = json.loads(index_path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise Reject("INDEX_BAD", f"index.json 不可读: {index_path} ({type(exc).__name__})")
    except json.JSONDecodeError as exc:
        raise Reject("INDEX_BAD", f"index.json 不是合法 JSON: {exc}")
    if not isinstance(index, dict) or index.get("schema") != "siqqis.petpacks.v1":
        raise Reject("INDEX_BAD", "index.json schema 不符（需 siqqis.petpacks.v1），拒绝登记以免污染衣橱")
    if not isinstance(index.get("packs"), list):
        raise Reject("INDEX_BAD", "index.json 的 packs 不是数组")
    return index


def _write_index(packs_root: Path, index: dict) -> None:
    index_path = packs_root / "index.json"
    tmp = index_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(index, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    os.replace(tmp, index_path)


def _upsert_index_entry(index: dict, manifest: dict, has_preview: bool) -> bool:
    """登记到 index（同名则原地更新）。返回 True 表示新增。"""
    pack_id = manifest["id"]
    packs = index["packs"]
    for entry in packs:
        if isinstance(entry, dict) and entry.get("id") == pack_id:
            entry["name"] = manifest["name"]
            entry["note"] = manifest.get("note") or entry.get("note") or "外部接入"
            if has_preview:
                entry["preview"] = "thumb.png"
            return False
    new_entry = {
        "id": pack_id,
        "name": manifest["name"],
        "note": manifest.get("note") or "外部接入",
        "created_at": manifest.get("created_at")
        or time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime()),
    }
    if has_preview:
        new_entry["preview"] = "thumb.png"
    packs.append(new_entry)
    return True


def _dist_dir(packs_root: Path) -> Path:
    """packs_root = apps/pet/public/petpacks → dist = apps/pet/dist"""
    return packs_root.parent.parent / "dist"


def import_pack(
    src: Path, pack_id: str | None, expect_sha256: str | None, packs_root: Path, overwrite: bool
) -> dict:
    limits = _load_config(CONFIG_PATH)["limits"]

    if not src.exists():
        raise Reject("BAD_SOURCE", f"源不存在: {src}")
    is_zip = src.is_file() and zipfile.is_zipfile(src)
    if src.is_file() and not is_zip:
        raise Reject("BAD_ARCHIVE", f"源是文件但不是合法 zip: {src}")
    if not is_zip and not src.is_dir():
        raise Reject("BAD_SOURCE", f"源既不是 zip 也不是目录: {src}")

    entries = _collect_zip(src, limits, expect_sha256) if is_zip else _collect_dir(src, limits)
    if not entries:
        raise Reject("EMPTY", "源内没有任何文件")

    staging_root = Path(tempfile.mkdtemp(prefix=".import-", dir=str(packs_root)))
    staged = staging_root / "pack"
    final_dir: Path | None = None
    backup_dir: Path | None = None
    placed = False
    try:
        _materialize(src, entries, staged, is_zip)
        manifest = _read_manifest(staged)

        resolved_id = (pack_id or manifest["id"]).strip()
        if not re.fullmatch(limits["id_regex"], resolved_id):
            raise Reject(
                "ILLEGAL_ID", f"包 id 不合法: {resolved_id!r}（需匹配 {limits['id_regex']}）"
            )
        if manifest["id"] != resolved_id:
            raise Reject(
                "ILLEGAL_ID",
                f"manifest.id={manifest['id']!r} 与目标 id={resolved_id!r} 不一致",
            )
        manifest["id"] = resolved_id

        final_dir = packs_root / resolved_id
        if final_dir.exists() and not overwrite:
            raise Reject(
                "NAME_CONFLICT",
                f"目标包已存在: {final_dir}（确认覆盖请加 --overwrite，旧包会备份）",
            )

        # 预检 index 必须在任何落盘前完成
        index = _load_index(packs_root)
        has_preview = (staged / "thumb.png").is_file()

        # ── 写入阶段（失败须回滚）──
        try:
            if final_dir.exists():
                backup_dir = packs_root / f".bak-{resolved_id}-{time.strftime('%Y%m%d%H%M%S')}"
                os.replace(final_dir, backup_dir)
            os.replace(staged, final_dir)
            placed = True
            added = _upsert_index_entry(index, manifest, has_preview)
            _write_index(packs_root, index)
        except Exception:
            if placed and final_dir.exists():
                shutil.rmtree(final_dir, ignore_errors=True)
            if backup_dir is not None and backup_dir.exists():
                os.replace(backup_dir, final_dir)
            raise

        built = (_dist_dir(packs_root) / resolved_id / "model.model3.json").is_file()
        return {
            "ok": True,
            "id": resolved_id,
            "src": str(src),
            "dest": str(final_dir),
            "backup": str(backup_dir) if backup_dir else None,
            "files": len(entries),
            "states": {
                "installed": True,
                "indexed": True,
                "index_added": added,
                "built": built,
            },
            "next_step": None
            if built
            else [
                f"python scripts/pet_build.py rig   --pack {resolved_id}",
                f"python scripts/pet_build.py build --pack {resolved_id}",
                f"python scripts/pet_build.py verify --pack {resolved_id}",
            ],
            "problems": [],
        }
    finally:
        if staging_root.exists():
            shutil.rmtree(staging_root, ignore_errors=True)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="形象包接入器：校验 → 落位 → 登记 → 报告构建状态（拒绝即零残留）"
    )
    parser.add_argument("--src", required=True, help="zip 文件或资产目录")
    parser.add_argument("--id", default=None, help="目标包 id（缺省取 manifest.id）")
    parser.add_argument("--sha256", default=None, help="期望的 zip sha256（可选）")
    parser.add_argument(
        "--packs-root", default=None, help="形象包根目录（测试用；缺省 apps/pet/public/petpacks）"
    )
    parser.add_argument("--overwrite", action="store_true", help="允许覆盖同名包（旧包备份为 .bak-<id>-<ts>）")
    parser.add_argument("--json", action="store_true", help="只输出 JSON")
    args = parser.parse_args()

    packs_root = Path(args.packs_root).resolve() if args.packs_root else DEFAULT_PACKS_ROOT
    src = Path(args.src).resolve()

    def emit(payload: dict, human: str) -> None:
        if args.json:
            print(json.dumps(payload, ensure_ascii=False))
        else:
            print(human)

    try:
        if not packs_root.is_dir():
            raise Reject("BAD_SOURCE", f"形象包根目录不存在: {packs_root}")
        result = import_pack(src, args.id, args.sha256, packs_root, args.overwrite)
        if args.json:
            emit(result, "")
        else:
            lines = [
                f"✅ 已接入 {result['id']}：{result['files']} 文件 → {result['dest']}",
                f"   三态: installed={result['states']['installed']} "
                f"indexed={result['states']['indexed']} built={result['states']['built']}",
            ]
            if result.get("backup"):
                lines.append(f"   旧包已备份: {result['backup']}")
            if result["next_step"]:
                lines.append("   下一步（未构建前壳会 409）:")
                lines.extend(f"     {cmd}" for cmd in result["next_step"])
            else:
                lines.append("   已构建，可直接在衣橱切换。")
            print("\n".join(lines))
        return EXIT_OK
    except Reject as exc:
        emit(
            {"ok": False, "rejected": exc.code, "detail": exc.detail, "written": 0},
            f"❌ 拒绝（{exc.code}）: {exc.detail}\n   未写入任何文件。",
        )
        return EXIT_REJECT
    except Exception as exc:  # 未预期异常也按"未完成"报，不按成功报
        emit(
            {
                "ok": False,
                "rejected": "UNEXPECTED",
                "detail": f"{type(exc).__name__}: {exc}",
                "written": "unknown",
            },
            f"❌ 失败（UNEXPECTED）: {type(exc).__name__}: {exc}",
        )
        return EXIT_REJECT


if __name__ == "__main__":
    sys.exit(main())
