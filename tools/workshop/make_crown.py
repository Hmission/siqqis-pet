import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from psd_tools import PSDImage

PSD2LIVE = Path(__file__).resolve().parents[2] / "psd2live" / "app" / "PSD2Live.exe"


def draw_crown():
    scale = 1
    width, height = 2048, 1400
    image = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    gold = (220, 170, 50, 255)
    gold_light = (255, 225, 130, 255)
    gold_dark = (120, 75, 15, 255)
    line = (70, 45, 8, 255)
    gem_red = (175, 25, 45, 255)
    gem_blue = (40, 80, 175, 255)

    def pts(values):
        return [(x * scale, y * scale) for x, y in values]

    band = pts([(280, 940), (1768, 940), (1768, 1160), (280, 1160)])
    points = pts(
        [
            (280, 940),
            (400, 380),
            (760, 700),
            (1024, 250),
            (1288, 700),
            (1648, 380),
            (1768, 940),
        ]
    )
    draw.polygon(points, fill=gold, outline=line, width=18 * scale)
    draw.polygon(band, fill=gold, outline=line, width=18 * scale)
    inner = pts(
        [
            (360, 900),
            (460, 500),
            (780, 770),
            (1024, 360),
            (1268, 770),
            (1588, 500),
            (1688, 900),
        ]
    )
    draw.polygon(inner, fill=gold_light, outline=None)
    draw.rectangle(
        [320 * scale, 1000 * scale, 1728 * scale, 1040 * scale],
        fill=gold_light,
    )
    for cx, cy in [(400, 380), (1024, 250), (1648, 380)]:
        r = 95
        draw.ellipse(
            [
                (cx - r) * scale,
                (cy - r) * scale,
                (cx + r) * scale,
                (cy + r) * scale,
            ],
            fill=gem_red,
            outline=line,
            width=14 * scale,
        )
        draw.ellipse(
            [
                (cx - r * 0.35) * scale,
                (cy - r * 0.6) * scale,
                (cx + r * 0.1) * scale,
                (cy - r * 0.15) * scale,
            ],
            fill=(255, 170, 170, 255),
        )
    for cx, color in [(600, gem_blue), (1024, gem_red), (1448, gem_blue)]:
        cy = 1080
        r = 55
        draw.ellipse(
            [
                (cx - r) * scale,
                (cy - r) * scale,
                (cx + r) * scale,
                (cy + r) * scale,
            ],
            fill=color,
            outline=line,
            width=10 * scale,
        )
        draw.ellipse(
            [
                (cx - r * 0.35) * scale,
                (cy - r * 0.65) * scale,
                (cx + r * 0.15) * scale,
                (cy - r * 0.15) * scale,
            ],
            fill=(255, 220, 220, 255),
        )
    draw.line(
        [(300 * scale, 1150 * scale), (1748 * scale, 1150 * scale)],
        fill=gold_dark,
        width=16 * scale,
    )
    return image.resize((1024, 700), Image.Resampling.LANCZOS)


def layer_rgba(layer):
    arr = np.asarray(layer.numpy(), dtype=np.float32)
    if arr.size and float(arr.max()) > 1.5:
        arr = arr / 255.0
    return np.clip(arr, 0, 1)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--psd", required=True)
    parser.add_argument("--pack", required=True)
    parser.add_argument("--work", required=True)
    args = parser.parse_args()
    base_psd = Path(args.psd)
    pack = Path(args.pack)
    work = Path(args.work)
    work.mkdir(parents=True, exist_ok=True)

    psd = PSDImage.open(base_psd)
    layers = list(psd)
    head = next((layer for layer in layers if layer.name == "headwear"), None)
    if head is None:
        raise RuntimeError("PSD 没有 headwear 图层")
    bbox = head.bbox
    bw, bh = bbox[2] - bbox[0], bbox[3] - bbox[1]
    crown = draw_crown()
    target_w = max(320, int(bw * 1.6))
    target_h = max(150, int(bh * 1.6))
    crown = crown.resize((target_w, target_h), Image.Resampling.LANCZOS)
    left = int(bbox[0] + (bw - target_w) / 2)
    top = int(bbox[1] - bh * 0.45)

    ordered = [layer for layer in layers if layer is not head] + [head]
    new = PSDImage.new(mode="RGBA", size=psd.size, depth=8)
    for layer in ordered:
        if layer is head:
            arr = np.asarray(crown, dtype=np.float32) / 255.0
            layer_image = Image.fromarray((arr * 255).astype(np.uint8), "RGBA")
            new.create_pixel_layer(layer_image, name="headwear", top=top, left=left)
            continue
        arr = layer_rgba(layer)
        layer_image = Image.fromarray((arr * 255).astype(np.uint8), "RGBA")
        new.create_pixel_layer(
            layer_image, name=layer.name, top=layer.top, left=layer.left
        )
    psd_dir = work / "crown"
    psd_dir.mkdir(parents=True, exist_ok=True)
    psd_path = psd_dir / "model.psd"
    new.save(psd_path)
    new.composite().save(psd_dir / "preview.png")
    print("bbox", bbox, "crown", target_w, target_h, "at", left, top)

    rig = psd_dir / "rig"
    rig.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        [
            str(PSD2LIVE),
            "--input",
            str(psd_path),
            "--output",
            str(rig),
            "--lang",
            "zh",
            "--mesh-spacing",
            "8",
            "--atlas",
            "4096",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=900,
    )
    if proc.returncode != 0 or not (rig / "model.model3.json").is_file():
        raise RuntimeError(f"PSD2Live 失败：{proc.stdout[-800:]} {proc.stderr[-800:]}")
    dest = pack / "variants" / "crown"
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(rig, dest)
    shutil.copy2(psd_dir / "preview.png", dest / "preview.png")

    manifest_path = pack / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    variants = manifest.setdefault("variants", [])
    variants[:] = [entry for entry in variants if entry.get("id") != "crown"]
    variants.append(
        {
            "id": "crown",
            "name": "金冠",
            "model": "variants/crown/model.model3.json",
            "accessory": "PartHeadAccessories",
        }
    )
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("crown variant installed")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())