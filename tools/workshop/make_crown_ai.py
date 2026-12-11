import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image
from psd_tools import PSDImage
from scipy import ndimage

PSD2LIVE = Path(__file__).resolve().parents[2] / "psd2live" / "app" / "PSD2Live.exe"


def remove_white_background(path):
    image = Image.open(path).convert("RGBA")
    arr = np.asarray(image).astype(np.uint8)
    rgb = arr[..., :3].astype(np.int16)
    near_white = rgb.min(axis=2) >= 235
    labels, _ = ndimage.label(near_white)
    border = set(labels[0, :].tolist()) | set(labels[-1, :].tolist())
    border |= set(labels[:, 0].tolist()) | set(labels[:, -1].tolist())
    border.discard(0)
    if border:
        arr[..., 3][np.isin(labels, list(border))] = 0
    cut = Image.fromarray(arr, "RGBA")
    bbox = cut.getbbox()
    return cut.crop(bbox) if bbox else cut


def layer_rgba(layer):
    arr = np.asarray(layer.numpy(), dtype=np.float32)
    if arr.size and float(arr.max()) > 1.5:
        arr = arr / 255.0
    return np.clip(arr, 0, 1)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--psd", required=True)
    parser.add_argument("--crown", required=True)
    parser.add_argument("--pack", required=True)
    parser.add_argument("--work", required=True)
    args = parser.parse_args()
    base_psd = Path(args.psd)
    crown = remove_white_background(args.crown)
    work = Path(args.work)
    work.mkdir(parents=True, exist_ok=True)

    psd = PSDImage.open(base_psd)
    layers = list(psd)
    head = next((layer for layer in layers if layer.name == "headwear"), None)
    if head is None:
        raise RuntimeError("PSD 没有 headwear 图层")
    bbox = head.bbox
    bw, bh = bbox[2] - bbox[0], bbox[3] - bbox[1]

    max_w = max(300, int(bw * 1.5))
    max_h = max(150, int(bh * 1.2))
    scale = min(max_w / crown.width, max_h / crown.height)
    target_w = max(1, int(crown.width * scale))
    target_h = max(1, int(crown.height * scale))
    crown = crown.resize((target_w, target_h), Image.Resampling.LANCZOS)
    left = int(bbox[0] + (bw - target_w) / 2)
    bottom = int(bbox[3] + 5)
    top = bottom - target_h
    if top < 0:
        top = 0
        bottom = target_h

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
    out_dir = work / "crown"
    out_dir.mkdir(parents=True, exist_ok=True)
    psd_path = out_dir / "model.psd"
    new.save(psd_path)
    new.composite().save(out_dir / "preview.png")
    print("bbox", bbox, "crown", target_w, target_h, "at", left, top)

    rig = out_dir / "rig"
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
    dest = Path(args.pack) / "variants" / "crown"
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(rig, dest)
    shutil.copy2(out_dir / "preview.png", dest / "preview.png")
    print("AI crown variant installed")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())