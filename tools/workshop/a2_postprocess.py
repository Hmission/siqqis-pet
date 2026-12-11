import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

from petpack_index import upsert_pack

import numpy as np
from PIL import Image
from psd_tools import PSDImage
from scipy import ndimage

PSD2LIVE = Path(__file__).resolve().parents[2] / "psd2live" / "app" / "PSD2Live.exe"


def layer_rgba(layer):
    arr = np.asarray(layer.numpy(), dtype=np.float32)
    if arr.size and float(arr.max()) > 1.5:
        arr = arr / 255.0
    return np.clip(arr, 0, 1)


def full_canvas(layer, size):
    image = Image.new("RGBA", size, (0, 0, 0, 0))
    arr = (layer_rgba(layer) * 255).astype(np.uint8)
    image.paste(Image.fromarray(arr, "RGBA"), (layer.left, layer.top))
    return image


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
    image = Image.fromarray(arr, "RGBA")
    bbox = image.getbbox()
    return image.crop(bbox) if bbox else image


def make_full_layer(image, top, left, size):
    canvas = Image.new("RGBA", size, (0, 0, 0, 0))
    canvas.paste(image, (left, top), image)
    return canvas


def split_bottomwear(bottom, depth_path, size, front_high):
    canvas = full_canvas(bottom, size)
    rgba = np.asarray(canvas).astype(np.float32) / 255.0
    alpha = rgba[..., 3]
    depth = np.asarray(Image.open(depth_path).convert("L").resize(size, Image.Resampling.BILINEAR))
    values = depth[alpha > 0.05]
    if values.size == 0:
        raise RuntimeError("bottomwear alpha 为空")
    threshold = float(np.median(values))
    near = depth >= threshold if front_high else depth <= threshold
    soft = ndimage.gaussian_filter(near.astype(np.float32), sigma=3)
    front_alpha = alpha * soft
    back_alpha = alpha
    front = rgba.copy()
    back = rgba.copy()
    front[..., 3] = front_alpha
    back[..., 3] = back_alpha
    return (
        Image.fromarray((np.clip(front, 0, 1) * 255).astype(np.uint8), "RGBA"),
        Image.fromarray((np.clip(back, 0, 1) * 255).astype(np.uint8), "RGBA"),
        threshold,
    )


def merge_handwear(layers, size):
    hands = [layer for layer in layers if layer.name in ("handwear-l", "handwear-r")]
    if not hands:
        return None
    canvas = Image.new("RGBA", size, (0, 0, 0, 0))
    for layer in hands:
        canvas.alpha_composite(full_canvas(layer, size))
    return canvas


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--psd", required=True)
    parser.add_argument("--see", required=True)
    parser.add_argument("--hat", required=True)
    parser.add_argument("--pack", required=True)
    parser.add_argument("--name", required=True)
    parser.add_argument("--work", required=True)
    parser.add_argument("--front-high", dest="front_high", action="store_true", default=True)
    parser.add_argument("--front-low", dest="front_high", action="store_false")
    args = parser.parse_args()
    base = PSDImage.open(args.psd)
    size = base.size
    layers = list(base)
    head = next((layer for layer in layers if layer.name == "headwear"), None)
    bottom = next((layer for layer in layers if layer.name == "bottomwear"), None)
    if head is None or bottom is None:
        raise RuntimeError("PSD 缺少 headwear/bottomwear")
    hat = remove_white_background(args.hat)
    hb = head.bbox
    bw, bh = hb[2] - hb[0], hb[3] - hb[1]
    max_w = max(260, int(bw * 1.4))
    max_h = max(150, int(bh * 1.4))
    scale = min(max_w / hat.width, max_h / hat.height)
    hat = hat.resize((int(hat.width * scale), int(hat.height * scale)), Image.Resampling.LANCZOS)
    hat_left = int(hb[0] + (bw - hat.width) / 2)
    hat_top = int(hb[3] + 4 - hat.height)
    if hat_top < 0:
        hat_top = 0

    depth = Path(args.see) / "bottomwear_depth.png"
    front, back, threshold = split_bottomwear(bottom, depth, size, args.front_high)
    hand = merge_handwear(layers, size)
    remove = {id(bottom), *[id(layer) for layer in layers if layer.name in ("handwear-l", "handwear-r")]}
    ordered = [layer for layer in layers if id(layer) not in remove]
    leg_index = next((i for i, layer in enumerate(ordered) if layer.name == "legwear"), len(ordered) - 1)
    ordered.insert(leg_index, ("bottomwear", back))
    leg_index = next(i for i, layer in enumerate(ordered) if getattr(layer, "name", "") == "legwear")
    ordered.insert(leg_index + 1, ("bottomwear", front))
    if hand is not None:
        top_index = next((i for i, layer in enumerate(ordered) if getattr(layer, "name", "") == "topwear"), len(ordered))
        ordered.insert(top_index, ("handwear", hand))

    new = PSDImage.new(mode="RGBA", size=size, depth=8)
    for layer in ordered:
        if isinstance(layer, tuple):
            name, image = layer
            new.create_pixel_layer(image, name=name, top=0, left=0)
        elif layer is head:
            full = make_full_layer(hat, hat_top, hat_left, size)
            new.create_pixel_layer(full, name="headwear", top=0, left=0)
        else:
            new.create_pixel_layer(
                full_canvas(layer, size), name=layer.name, top=0, left=0
            )
    out_dir = Path(args.work)
    out_dir.mkdir(parents=True, exist_ok=True)
    psd_path = out_dir / "model.psd"
    new.save(psd_path)
    new.composite().save(out_dir / "preview.png")
    print("depth threshold", threshold, "hat", hat.size, "at", hat_left, hat_top)
    print("order", [layer[0] if isinstance(layer, tuple) else layer.name for layer in ordered])

    pack = Path(args.pack)
    if pack.exists():
        raise RuntimeError("pack 已存在")
    pack.mkdir(parents=True)
    model_dir = pack / "model"
    model_dir.mkdir()
    proc = subprocess.run(
        [
            str(PSD2LIVE),
            "--input",
            str(psd_path),
            "--output",
            str(model_dir),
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
    if proc.returncode != 0 or not (model_dir / "model.model3.json").is_file():
        raise RuntimeError(f"PSD2Live 失败：{proc.stdout[-800:]} {proc.stderr[-800:]}")
    preview = out_dir / "preview.png"
    shutil.copy2(preview, pack / "preview.png")
    with Image.open(preview) as image:
        image.thumbnail((320, 320))
        image.save(pack / "thumb.png")
    manifest = {
        "schema": "siqqis.petpack.v2",
        "id": pack.name,
        "name": args.name,
        "version": "0.1.0",
        "license": "UNLICENSED",
        "runtime": "moc3",
        "model": "model/model.model3.json",
        "canvas": [size[0], size[1]],
        "profile": "siqqis.rig.v1",
        "source": "A2",
        "engine": "a2-postprocess+psd2live",
        "note": "A2 样张",
        "preview": "preview.png",
        "thumb": "thumb.png",
        "accessory": "PartHeadAccessories",
    }
    (pack / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    index_path = pack.parent / "index.json"
    upsert_pack(
        index_path,
        {"id": pack.name, "name": args.name, "note": "A2 样张", "preview": "thumb.png"},
    )
    print("A2 sample installed", pack)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())