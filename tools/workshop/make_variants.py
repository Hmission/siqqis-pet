import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image
from psd_tools import PSDImage

PSD2LIVE = Path(__file__).resolve().parents[2] / "psd2live" / "app" / "PSD2Live.exe"

VARIANTS = {
    "crimson": {"name": "红帽", "color": (0.82, 0.06, 0.09), "ambient": 0.30},
    "ivory": {"name": "米白帽", "color": (0.97, 0.94, 0.86), "ambient": 0.60},
    "gold": {"name": "金帽", "color": (0.95, 0.72, 0.20), "ambient": 0.35},
}


def tint_rgba(arr, color, ambient):
    rgb = np.clip(arr[..., :3], 0, 1)
    alpha = np.clip(arr[..., 3:4], 0, 1)
    lum = rgb @ np.array([0.299, 0.587, 0.114], dtype=np.float32)
    tinted = np.array(color, dtype=np.float32) * (
        ambient + (1.0 - ambient) * lum[..., None]
    )
    return np.concatenate([np.clip(tinted, 0, 1), alpha], axis=2)


def layer_rgba(layer):
    arr = np.asarray(layer.numpy(), dtype=np.float32)
    if arr.size and float(arr.max()) > 1.5:
        arr = arr / 255.0
    return np.clip(arr, 0, 1)


def build_psd(src, dst, color, ambient):
    psd = PSDImage.open(src)
    layers = list(psd)
    head = next((layer for layer in layers if layer.name == "headwear"), None)
    if head is None:
        raise RuntimeError("PSD 没有 headwear 图层")
    new = PSDImage.new(mode="RGBA", size=psd.size, depth=8)
    for layer in layers:
        arr = layer_rgba(layer)
        if layer.name == "headwear":
            arr = tint_rgba(arr, color, ambient)
        image = Image.fromarray((arr * 255).astype(np.uint8), "RGBA")
        new.create_pixel_layer(image, name=layer.name, top=layer.top, left=layer.left)
    new.save(dst)
    return new


def run_psd2live(psd, out):
    out.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        [
            str(PSD2LIVE),
            "--input",
            str(psd),
            "--output",
            str(out),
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
    if proc.returncode != 0:
        raise RuntimeError(f"PSD2Live 失败：{proc.stdout[-800:]} {proc.stderr[-800:]}")
    if not (out / "model.model3.json").is_file():
        raise RuntimeError("PSD2Live 没有产出 model.model3.json")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--psd", required=True)
    parser.add_argument("--pack", required=True)
    parser.add_argument("--work", required=True)
    args = parser.parse_args()
    base_psd = Path(args.psd)
    pack = Path(args.pack)
    work = Path(args.work)

    variants = [
        {
            "id": "black",
            "name": "黑帽",
            "model": "model/model.model3.json",
            "accessory": "PartHeadAccessories",
        }
    ]
    for variant_id, spec in VARIANTS.items():
        variant_work = work / variant_id
        variant_work.mkdir(parents=True, exist_ok=True)
        psd_path = variant_work / "model.psd"
        preview = build_psd(base_psd, psd_path, spec["color"], spec["ambient"])
        preview.composite().save(variant_work / "preview.png")
        rig = variant_work / "rig"
        run_psd2live(psd_path, rig)
        dest = pack / "variants" / variant_id
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(rig, dest)
        shutil.copy2(variant_work / "preview.png", dest / "preview.png")
        variants.append(
            {
                "id": variant_id,
                "name": spec["name"],
                "model": f"variants/{variant_id}/model.model3.json",
                "accessory": "PartHeadAccessories",
            }
        )

    manifest_path = pack / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["variants"] = variants
    manifest["default_variant"] = "black"
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps({"variants": variants}, ensure_ascii=False))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())