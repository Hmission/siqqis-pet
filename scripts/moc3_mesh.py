#!/usr/bin/env python3
"""moc3 离线读取器：直接解 moc3 二进制，取画布(PPU)/参数表/每个 ArtMesh 的绑定姿态顶点 bbox。

为什么要有它
------------
之前判断「腿网格坏了」靠的是浏览器里 mochi2d 已解析的数组（p10_mesh_bboxes.mjs），
每次都要起 Playwright、要跑一个活的服务器，而且读数没有第二来源可交叉验证。
本模块把同一份数据从 moc3 字节里直接算出来，构建/流水线阶段就能断言，不必起浏览器。

格式来源（与 `public/mochi2d.js` 的解析表逐字段对齐，见 docs/superpowers/notes/
2026-12-10-psd2live-legwear-forensics.md）：
  header 64B：magic "MOC3" + version(u8) + bigEndian(u8) + …
  offset 表：HEADER_SIZE 起，v<6 → 480 槽，v>=6 → 1440 槽（u32，每槽一节的起始字节）
  count 表：slot[0] 起，v>=5 → 64 项，否则 32 项（i32）
  canvas 块：slot[1]，f32 ppu / originX / originY / width / height + u8 flags（共 64B）

用法
----
    python scripts/pet/moc3_mesh.py <model.moc3>          # 打印全部网格 bbox 表
    python scripts/pet/moc3_mesh.py <model.moc3> --json   # 机器可读
"""

from __future__ import annotations

import json
import struct
import sys
from pathlib import Path

HEADER_SIZE = 64
CANVAS_BLOCK_SIZE = 64
MAGIC = b"MOC3"

# 槽位（与 mochi2d.js FIELD_TABLE 一致）
SLOT_COUNT_TABLE = 0
SLOT_CANVAS = 1
SLOT_MESH_ID = 33
SLOT_MESH_FIRST_KEYFORM = 35
SLOT_MESH_VERTEX_COUNT = 43
SLOT_PARAMETER_ID = 50
SLOT_PARAMETER_MAX = 51
SLOT_PARAMETER_MIN = 52
SLOT_PARAMETER_DEFAULT = 53
SLOT_MESH_KEYFORM_FIRST_POSITION = 70
SLOT_POSITIONS = 71


def _slot_table_length(version: int) -> int:
    return 1440 if version >= 6 else 480


def _count_table_length(version: int) -> int:
    return 64 if version >= 5 else 32


def _u32_array(buf: bytes, off: int, n: int, endian: str) -> list[int]:
    if off + 4 * n > len(buf):
        raise ValueError(f"u32 数组越界：off={off} n={n} len={len(buf)}")
    return list(struct.unpack_from(endian + f"{n}I", buf, off))


def _i32_array(buf: bytes, off: int, n: int, endian: str) -> list[int]:
    if off + 4 * n > len(buf):
        raise ValueError(f"i32 数组越界：off={off} n={n} len={len(buf)}")
    return list(struct.unpack_from(endian + f"{n}i", buf, off))


def _f32_array(buf: bytes, off: int, n: int, endian: str) -> list[float]:
    if off + 4 * n > len(buf):
        raise ValueError(f"f32 数组越界：off={off} n={n} len={len(buf)}")
    return list(struct.unpack_from(endian + f"{n}f", buf, off))


def _names(buf: bytes, off: int, n: int) -> list[str]:
    out = []
    for i in range(n):
        raw = buf[off + i * 64: off + i * 64 + 64]
        if len(raw) < 64:
            raise ValueError(f"name[{i}] 越界")
        out.append(raw.split(b"\x00", 1)[0].decode("utf-8", "replace"))
    return out


def read_moc3(path: str | Path) -> dict:
    buf = Path(path).read_bytes()
    if len(buf) < HEADER_SIZE:
        raise ValueError(f"文件只有 {len(buf)} 字节，短于 64 字节头")
    if buf[:4] != MAGIC:
        raise ValueError(f"magic 不是 MOC3：{buf[:4]!r}")
    version = buf[4]
    endian = ">" if buf[5] else "<"
    slots = _u32_array(buf, HEADER_SIZE, _slot_table_length(version), endian)
    counts = _i32_array(buf, slots[SLOT_COUNT_TABLE], _count_table_length(version), endian)
    canvas_off = slots[SLOT_CANVAS]
    ppu, ox, oy, w, h = struct.unpack_from(endian + "5f", buf, canvas_off)

    n_mesh = counts[4]
    n_param = counts[5]
    n_keyform = counts[9]
    mesh_ids = _names(buf, slots[SLOT_MESH_ID], n_mesh) if n_mesh else []
    param_ids = _names(buf, slots[SLOT_PARAMETER_ID], n_param) if n_param else []
    param_max = _f32_array(buf, slots[SLOT_PARAMETER_MAX], n_param, endian) if n_param else []
    param_min = _f32_array(buf, slots[SLOT_PARAMETER_MIN], n_param, endian) if n_param else []
    param_default = _f32_array(buf, slots[SLOT_PARAMETER_DEFAULT], n_param, endian) if n_param else []
    first_keyform = _i32_array(buf, slots[SLOT_MESH_FIRST_KEYFORM], n_mesh, endian) if n_mesh else []
    vertex_count = _i32_array(buf, slots[SLOT_MESH_VERTEX_COUNT], n_mesh, endian) if n_mesh else []
    n_pos_floats = counts[10]
    positions = _f32_array(buf, slots[SLOT_POSITIONS], n_pos_floats, endian) if n_pos_floats else []
    kf_first_pos = (
        _i32_array(buf, slots[SLOT_MESH_KEYFORM_FIRST_POSITION], n_keyform, endian) if n_keyform else []
    )

    meshes = []
    for i, mid in enumerate(mesh_ids):
        vc = int(vertex_count[i])
        kf = int(first_keyform[i])
        entry = {
            "id": mid,
            "vertex_count": vc,
            "first_keyform": kf,
            "bbox": None,
            "span": None,
            "unit": False,
        }
        if 0 <= kf < len(kf_first_pos) and vc > 0:
            off = int(kf_first_pos[kf])
            if off >= 0 and off + 2 * vc <= len(positions):
                xs = positions[off: off + 2 * vc: 2]
                ys = positions[off + 1: off + 2 * vc: 2]
                x0, x1 = min(xs), max(xs)
                y0, y1 = min(ys), max(ys)
                entry["bbox"] = {
                    "x": [round(x0, 3), round(x1, 3)],
                    "y": [round(y0, 3), round(y1, 3)],
                }
                entry["span"] = [round(x1 - x0, 3), round(y1 - y0, 3)]
                # 「单位框」判定：两个方向的跨度都不超过 1.01（量化到 1 像素量级）
                entry["unit"] = (x1 - x0) <= 1.01 and (y1 - y0) <= 1.01
        meshes.append(entry)

    return {
        "path": str(path),
        "version": version,
        "big_endian": endian == ">",
        "canvas": {
            "pixels_per_unit": round(ppu, 4),
            "origin_x": round(ox, 4),
            "origin_y": round(oy, 4),
            "width": round(w, 4),
            "height": round(h, 4),
        },
        "counts": {
            "art_meshes": n_mesh,
            "parameters": n_param,
            "art_mesh_keyforms": n_keyform,
            "position_floats": n_pos_floats,
        },
        "parameters": param_ids,
        "parameter_ranges": {
            pid: {
                "min": round(param_min[i], 4),
                "max": round(param_max[i], 4),
                "default": round(param_default[i], 4),
            }
            for i, pid in enumerate(param_ids)
        },
        "meshes": meshes,
    }


def summarize(doc: dict) -> dict:
    """给流水线断言用的摘要：单位框网格、像素空间网格、参数集合。"""
    unit = [m["id"] for m in doc["meshes"] if m["unit"]]
    non_unit = [m["id"] for m in doc["meshes"] if not m["unit"] and m["bbox"]]
    return {
        "version": doc["version"],
        "pixels_per_unit": doc["canvas"]["pixels_per_unit"],
        "canvas": [doc["canvas"]["width"], doc["canvas"]["height"]],
        "mesh_count": len(doc["meshes"]),
        "parameter_count": len(doc["parameters"]),
        "unit_frame_meshes": unit,
        "canvas_space_meshes": non_unit,
    }


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    doc = read_moc3(sys.argv[1])
    if "--json" in sys.argv:
        print(json.dumps(doc, ensure_ascii=False, indent=1))
        return 0
    c = doc["canvas"]
    print(f"{doc['path']}  v{doc['version']}  canvas={c['width']}x{c['height']} "
          f"ppu={c['pixels_per_unit']} origin=({c['origin_x']},{c['origin_y']})")
    print(f"参数 {len(doc['parameters'])} 网格 {len(doc['meshes'])}")
    for m in doc["meshes"]:
        b = m["bbox"]
        if not b:
            print(f"  {m['id'][:40]:42s} v={m['vertex_count']:5d}  (无顶点数据)")
            continue
        flag = "  <== 单位框" if m["unit"] else ""
        print(f"  {m['id'][:40]:42s} v={m['vertex_count']:5d} "
              f"x[{b['x'][0]},{b['x'][1]}] y[{b['y'][0]},{b['y'][1]}] "
              f"span={m['span'][0]}x{m['span'][1]}{flag}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())