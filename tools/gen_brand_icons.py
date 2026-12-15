#!/usr/bin/env python3
"""从品牌主图生成硅炁桌宠全套图标（可复现）。

主图：tools/brand/siqqis-logo-master.png（1024×1024 RGBA，圆角透明底）
产出：
  apps/pet/public/icon.png   256×256  官方 logo / favicon / 文档
  apps/pet/public/tray.png   32×32    Windows 托盘图标（main.js Tray）
  apps/pet/pet.ico           多尺寸   PetLauncher.exe / 桌面快捷方式 / BrowserWindow 图标

用法：python tools/gen_brand_icons.py
      可选：--source <master.png>（重新导入新主图后再生成）
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
MASTER = ROOT / "tools" / "brand" / "siqqis-logo-master.png"
OUT_ICON = ROOT / "apps" / "pet" / "public" / "icon.png"
OUT_TRAY = ROOT / "apps" / "pet" / "public" / "tray.png"
OUT_ICO = ROOT / "apps" / "pet" / "pet.ico"

MASTER_PX = 1024
ICON_PX = 256
TRAY_PX = 32
ICO_SIZES = [16, 24, 32, 48, 64, 128, 256]


def normalize_square(src: Image.Image, px: int) -> Image.Image:
    """RGBA、居中裁成正方形、LANCZOS 缩放。"""
    im = src.convert("RGBA")
    w, h = im.size
    side = min(w, h)
    left = (w - side) // 2
    top = (h - side) // 2
    im = im.crop((left, top, left + side, top + side))
    if im.size != (px, px):
        im = im.resize((px, px), Image.LANCZOS)
    return im


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=None, help="输入主图（不传则用 tools/brand 里的 master）")
    args = parser.parse_args(argv)

    if args.source:
        src = Image.open(args.source)
        master = normalize_square(src, MASTER_PX)
        MASTER.parent.mkdir(parents=True, exist_ok=True)
        master.save(MASTER, format="PNG", optimize=True)
        print(f"[brand] master -> {MASTER.relative_to(ROOT)} ({MASTER_PX}px)")
    elif not MASTER.exists():
        print(f"[brand] 缺少主图：{MASTER}（用 --source 从原图生成）", file=sys.stderr)
        return 2
    else:
        master = Image.open(MASTER)

    icon = master.resize((ICON_PX, ICON_PX), Image.LANCZOS)
    icon.save(OUT_ICON, format="PNG", optimize=True)
    print(f"[brand] icon   -> {OUT_ICON.relative_to(ROOT)} ({ICON_PX}px)")

    tray = master.resize((TRAY_PX, TRAY_PX), Image.LANCZOS)
    tray.save(OUT_TRAY, format="PNG", optimize=True)
    print(f"[brand] tray   -> {OUT_TRAY.relative_to(ROOT)} ({TRAY_PX}px)")

    ico_base = master.resize((256, 256), Image.LANCZOS)
    ico_base.save(OUT_ICO, format="ICO", sizes=[(s, s) for s in ICO_SIZES])
    print(f"[brand] ico    -> {OUT_ICO.relative_to(ROOT)} ({','.join(str(s) for s in ICO_SIZES)})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
