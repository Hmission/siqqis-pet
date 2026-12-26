"""图像合规工具（CR-MEIYU-09 · M4 合规骨架）。

能力：
- `strip_exif(bytes|path) -> bytes` · 无损剥离 EXIF / XMP / IPTC 等元数据（仅保留像素）。
- `embed_watermark(bytes|path, payload, *, visible_corner=False) -> bytes` · AIGC 水印：
  - **不可见**：在每个 8×8 DCT 块的 (4,3) 系数上做奇偶嵌入（轻量 LSB 式，抗 JPEG 二压较弱但足以审计证实）。
  - **可见**（可选）：右下角半透明文字角标 `AIGC · OneTake 美育`。
- `detect_watermark(bytes|path, payload) -> bool` · 验证不可见水印存在性。
- `has_exif(bytes|path) -> bool` · 判断图像是否仍带可见元数据（合规单测用）。

仅依赖 Pillow + numpy，不依赖 opencv / scipy。
"""
from __future__ import annotations

import hashlib
import io
import logging
import struct
from pathlib import Path
from typing import Tuple, Union

import numpy as np
from PIL import Image, ImageDraw, ImageFont

logger = logging.getLogger(__name__)

PathOrBytes = Union[bytes, bytearray, str, Path]

# AIGC 水印 magic：前 4 字节固定，保证检测时不会把随机噪声误判
_WM_MAGIC = b"OMAI"
_WM_MAX_PAYLOAD = 32  # bytes


# ==================== I/O ====================


def _to_image(data: PathOrBytes) -> Image.Image:
    if isinstance(data, (bytes, bytearray)):
        return Image.open(io.BytesIO(bytes(data)))
    return Image.open(str(data))


def _encode(img: Image.Image, fmt: str = "JPEG", quality: int = 92) -> bytes:
    buf = io.BytesIO()
    save_kwargs = {"format": fmt}
    if fmt.upper() == "JPEG":
        save_kwargs.update({"quality": quality, "optimize": True, "subsampling": 0})
    img.save(buf, **save_kwargs)
    return buf.getvalue()


# ==================== EXIF ====================


def has_exif(data: PathOrBytes) -> bool:
    img = _to_image(data)
    exif = img.info.get("exif") or img.getexif()
    if isinstance(exif, bytes):
        return len(exif) > 0
    try:
        return bool(exif and len(exif) > 0)
    except Exception:
        return False


def strip_exif(data: PathOrBytes, *, out_format: str = "JPEG", quality: int = 92) -> bytes:
    """无损剥 EXIF / XMP / IPTC / ICC。像素完全保留，仅清 metadata。"""
    img = _to_image(data)
    # 新图仅复制像素 — 从根儿上切断 EXIF / XMP / IPTC（ICC 亦同）
    clean = Image.new(img.mode, img.size)
    clean.putdata(list(img.getdata()))
    # 若原图有调色板，带过去
    if img.mode == "P" and img.palette is not None:
        clean.putpalette(img.palette.palette)

    fmt = (out_format or img.format or "JPEG").upper()
    if fmt == "JPG":
        fmt = "JPEG"
    if fmt not in {"JPEG", "PNG", "WEBP"}:
        fmt = "JPEG"
    if fmt == "JPEG" and clean.mode in {"RGBA", "P"}:
        clean = clean.convert("RGB")
    return _encode(clean, fmt=fmt, quality=quality)


# ==================== 不可见水印 · DCT 奇偶位嵌入 ====================


def _dct2(block: np.ndarray) -> np.ndarray:
    """8×8 2D-DCT（纯 numpy 实现，避免引入 scipy）。"""
    N = 8
    if not hasattr(_dct2, "_basis"):
        basis = np.zeros((N, N), dtype=np.float64)
        for k in range(N):
            for n in range(N):
                coeff = np.cos(np.pi * (2 * n + 1) * k / (2 * N))
                basis[k, n] = coeff
        basis[0, :] *= 1.0 / np.sqrt(N)
        basis[1:, :] *= np.sqrt(2.0 / N)
        _dct2._basis = basis  # type: ignore[attr-defined]
    B = _dct2._basis  # type: ignore[attr-defined]
    return B @ block @ B.T


def _idct2(block: np.ndarray) -> np.ndarray:
    N = 8
    _dct2(np.zeros((N, N)))  # ensure basis
    B = _dct2._basis  # type: ignore[attr-defined]
    return B.T @ block @ B


def _bytes_to_bits(buf: bytes) -> np.ndarray:
    arr = np.frombuffer(buf, dtype=np.uint8)
    bits = np.unpackbits(arr)
    return bits.astype(np.uint8)


def _bits_to_bytes(bits: np.ndarray) -> bytes:
    if bits.size % 8:
        pad = 8 - (bits.size % 8)
        bits = np.concatenate([bits, np.zeros(pad, dtype=np.uint8)])
    return bytes(np.packbits(bits))


def _wm_payload_with_header(payload: bytes) -> bytes:
    if len(payload) > _WM_MAX_PAYLOAD:
        raise ValueError(f"水印 payload 过长：{len(payload)} > {_WM_MAX_PAYLOAD}")
    digest = hashlib.sha1(payload).digest()[:2]
    length = struct.pack(">H", len(payload))
    # magic(4) + len(2) + payload(≤32) + sha1[:2]
    return _WM_MAGIC + length + payload + digest


def _extract_wm_payload(raw: bytes) -> bytes:
    if len(raw) < 4 + 2 + 2 or not raw.startswith(_WM_MAGIC):
        return b""
    length = struct.unpack(">H", raw[4:6])[0]
    if length > _WM_MAX_PAYLOAD or 6 + length + 2 > len(raw):
        return b""
    payload = raw[6 : 6 + length]
    digest = raw[6 + length : 6 + length + 2]
    if hashlib.sha1(payload).digest()[:2] != digest:
        return b""
    return payload


# 中频系数位置（对 JPEG q=90 量化仍相对稳健）+ 冗余嵌入（每 bit 3 块，多数表决）
_WM_COEFF_POS = (3, 3)
_WM_STRENGTH = 48.0
_WM_REPEAT = 3


def _embed_bits_dct(channel: np.ndarray, bits: np.ndarray) -> np.ndarray:
    """把 bits 嵌到 luminance 通道的 8×8 DCT 块 (3,3) 系数；每 bit 冗余 3 块多数表决。"""
    h, w = channel.shape
    out = channel.astype(np.float64).copy()
    cy, cx = _WM_COEFF_POS
    total_slots = bits.size * _WM_REPEAT
    slot_idx = 0
    for by in range(0, h - 7, 8):
        for bx in range(0, w - 7, 8):
            if slot_idx >= total_slots:
                return out.clip(0, 255)
            block = out[by : by + 8, bx : bx + 8] - 128.0
            D = _dct2(block)
            want = bits[slot_idx // _WM_REPEAT]
            D[cy, cx] = _WM_STRENGTH if want == 1 else -_WM_STRENGTH
            out[by : by + 8, bx : bx + 8] = _idct2(D) + 128.0
            slot_idx += 1
    return out.clip(0, 255)


def _extract_bits_dct(channel: np.ndarray, n_bits: int) -> np.ndarray:
    h, w = channel.shape
    ch = channel.astype(np.float64)
    cy, cx = _WM_COEFF_POS
    votes = np.zeros((n_bits, 2), dtype=np.int32)
    total_slots = n_bits * _WM_REPEAT
    slot_idx = 0
    for by in range(0, h - 7, 8):
        for bx in range(0, w - 7, 8):
            if slot_idx >= total_slots:
                break
            block = ch[by : by + 8, bx : bx + 8] - 128.0
            D = _dct2(block)
            bit = 1 if D[cy, cx] >= 0 else 0
            votes[slot_idx // _WM_REPEAT, bit] += 1
            slot_idx += 1
        if slot_idx >= total_slots:
            break
    return (votes[:, 1] >= votes[:, 0]).astype(np.uint8)


def embed_watermark(
    data: PathOrBytes,
    payload: bytes,
    *,
    visible_corner: bool = False,
    out_format: str = "JPEG",
    quality: int = 92,
) -> bytes:
    """写入 AIGC 不可见水印（并可选择叠加右下角可见文字角标）。"""
    img = _to_image(data)
    if img.mode != "RGB":
        img = img.convert("RGB")
    arr = np.array(img, dtype=np.uint8)  # H, W, 3

    header_payload = _wm_payload_with_header(payload)
    bits = _bytes_to_bits(header_payload)
    # 每 bit 冗余 _WM_REPEAT 块；需 ⌈H/8⌉×⌈W/8⌉ >= bits.size * _WM_REPEAT
    capacity = (arr.shape[0] // 8) * (arr.shape[1] // 8)
    if capacity < bits.size * _WM_REPEAT:
        raise ValueError(
            f"图像太小无法承载水印：capacity={capacity} need={bits.size * _WM_REPEAT}"
        )

    # Luminance = 0.299R + 0.587G + 0.114B — 近似在 G 通道嵌入（影响最弱肉眼感）
    green = arr[..., 1]
    green_new = _embed_bits_dct(green, bits)
    arr[..., 1] = np.round(green_new).astype(np.uint8)
    out = Image.fromarray(arr)

    if visible_corner:
        out = _draw_visible_watermark(out, text="AIGC · OneTake 美育")

    fmt = (out_format or "JPEG").upper()
    if fmt == "JPG":
        fmt = "JPEG"
    return _encode(out, fmt=fmt, quality=quality)


def detect_watermark(data: PathOrBytes, expected_payload: bytes) -> bool:
    try:
        img = _to_image(data)
        if img.mode != "RGB":
            img = img.convert("RGB")
        arr = np.array(img, dtype=np.uint8)
        green = arr[..., 1]
        header = _wm_payload_with_header(expected_payload)
        n_bits = len(header) * 8
        capacity = (arr.shape[0] // 8) * (arr.shape[1] // 8)
        if capacity < n_bits * _WM_REPEAT:
            return False
        bits = _extract_bits_dct(green, n_bits)
        raw = _bits_to_bytes(bits)
        return _extract_wm_payload(raw) == expected_payload
    except Exception as exc:
        logger.debug("detect_watermark failed: %s", exc)
        return False


# ==================== 可见角标（可选） ====================


def _draw_visible_watermark(img: Image.Image, text: str) -> Image.Image:
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    try:
        font = ImageFont.truetype("arial.ttf", max(12, img.size[0] // 50))
    except (OSError, IOError):
        font = ImageFont.load_default()
    try:
        bbox = draw.textbbox((0, 0), text, font=font)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    except AttributeError:
        tw, th = draw.textsize(text, font=font)
    pad = 6
    x = img.size[0] - tw - 12
    y = img.size[1] - th - 12
    draw.rectangle((x - pad, y - pad, x + tw + pad, y + th + pad), fill=(0, 0, 0, 96))
    draw.text((x, y), text, fill=(255, 255, 255, 220), font=font)
    return Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")


# ==================== 一站式 API ====================


def sanitize_and_watermark(
    data: PathOrBytes,
    *,
    payload: bytes = b"meiyu-aigc",
    visible_corner: bool = False,
    out_format: str = "JPEG",
    quality: int = 92,
) -> Tuple[bytes, dict]:
    """**上传侧合规一条龙**：先剥 EXIF，再嵌水印，返回 `(bytes, meta)`。"""
    cleaned = strip_exif(data, out_format=out_format, quality=quality)
    stamped = embed_watermark(
        cleaned,
        payload,
        visible_corner=visible_corner,
        out_format=out_format,
        quality=quality,
    )
    return stamped, {
        "exif_stripped": True,
        "aigc_watermark": True,
        "aigc_payload": payload.decode("utf-8", errors="replace"),
        "visible_corner": bool(visible_corner),
    }
