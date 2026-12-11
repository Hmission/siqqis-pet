import shutil
import sys

import numpy as np
from PIL import Image
from psd_tools import PSDImage

EYE_ORDER = ["eyewhite-l", "eyewhite-r", "eyelash-r", "eyelash-l", "irides-l", "irides-r"]


def move_after(layers, name, anchors):
    target = next((layer for layer in layers if layer.name == name), None)
    if target is None:
        return layers
    rest = [layer for layer in layers if layer is not target]
    positions = [i for i, layer in enumerate(rest) if layer.name in anchors]
    if not positions:
        return layers
    rest.insert(max(positions) + 1, target)
    return rest


def save_preview(psd, path):
    try:
        image = psd.composite()
        if image is not None:
            image.save(path)
    except Exception as exc:
        print(f"preview skipped: {exc}")


def main():
    src, dst, preview = sys.argv[1], sys.argv[2], sys.argv[3]
    psd = PSDImage.open(src)
    layers = list(psd)
    by_name = {layer.name: layer for layer in layers}
    missing = [name for name in EYE_ORDER if name not in by_name]
    if missing:
        print(f"eye order skipped, missing layers: {missing}")
        shutil.copy2(src, dst)
        save_preview(psd, preview)
        return 0

    others = [layer for layer in layers if layer.name not in EYE_ORDER]
    others = move_after(others, "legwear", {"back hair"})
    others = move_after(others, "footwear", {"legwear"})
    others = move_after(others, "bottomwear", {"legwear", "footwear"})
    anchor_names = ("mouth", "face", "front hair")
    anchor = next(
        (i for name in anchor_names for i, layer in enumerate(others) if layer.name == name),
        len(others) - 1,
    )
    ordered = others[: anchor + 1] + [by_name[name] for name in EYE_ORDER] + others[anchor + 1 :]

    new = PSDImage.new(mode="RGBA", size=psd.size, depth=8)
    for layer in ordered:
        arr = np.asarray(layer.numpy(), dtype=np.float32)
        if arr.size and float(arr.max()) > 1.5:
            arr = arr / 255.0
        image = Image.fromarray((np.clip(arr, 0, 1) * 255).astype(np.uint8), "RGBA")
        new.create_pixel_layer(image, name=layer.name, top=layer.top, left=layer.left)
    new.save(dst)
    save_preview(new, preview)
    print("order", [layer.name for layer in ordered])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())