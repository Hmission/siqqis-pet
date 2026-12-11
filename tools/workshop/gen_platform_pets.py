#!/usr/bin/env python3
"""平台小宠形象生成（本地 H3 图像队列 → 抠底 → _platforms 素材库）。

规格：docs/superpowers/specs/2026-12-09-platform-pets.md
用法：
    python workshop/gen_platform_pets.py --all
    python workshop/gen_platform_pets.py --only qoder
    python workshop/gen_platform_pets.py --all --keep-assets   # 保留白底原图

设计要点：
- 只做原创化形象（形似不似），不复刻官方 IP —— 许可判定见规格 §2；
- 出图走本地队列（`/api/jobs`），白天排队、夜间窗口执行；
- 白底抠透明用「与边缘连通的近白 → 透明」洪水填充（同皮肤素材），白毛/白肚子不会被抠掉。
"""

import argparse
import json
import os
import sys
import time
import urllib.request
from collections import deque
from datetime import datetime
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

MONITOR = os.environ.get("LLM_MONITOR", "http://127.0.0.1:3400")
ROOT = Path(__file__).resolve().parents[1]
PACKS = ROOT / "public" / "petpacks"
OUT_ROOT = PACKS / "_platforms"
ASSET_KEEP = ROOT / "workshop" / "platform_assets"

STYLE = (
    "chibi sticker style, bold clean outline, flat colors with one soft highlight, "
    "centered, isolated on pure white background, no text, no watermark"
)

PLATFORMS = {
    "qoder": {
        "label": "Qoder",
        "hint": "小黄鸭·工牌版",
        "prompt": (
            "cute baby yellow duck mascot, round body, tiny orange beak, one tuft of feathers on head, "
            "wearing a small blank ID badge on a lanyard, confident smile"
        ),
    },
    "workbuddy": {
        "label": "WorkBuddy",
        "hint": "橘猫·便签版",
        "prompt": (
            "cute chibi orange tabby cat mascot, white muzzle and chest, "
            "a small sticky note tucked behind one ear, friendly half-closed eyes"
        ),
    },
    "deepseek": {
        "label": "DeepSeek",
        "hint": "蓝鲸·小尾版",
        "prompt": (
            "cute round blue whale mascot, deep navy blue body, small upturned tail fin, "
            "tiny white belly, gentle smile, soft water spout"
        ),
    },
    "doubao": {
        "label": "豆包",
        "hint": "豆包精",
        "prompt": (
            "cute chibi steamed bun mascot, soft rounded shape, sleepy smiling eyes, "
            "two tiny arms, small steam cloud above, warm cream color"
        ),
    },
}

NEAR_WHITE = 246


def http_json(url, payload=None, method=None, timeout=30):
    data = None
    headers = {"User-Agent": "siqqis-platform-pets"}
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
    return json.loads(raw.decode("utf-8")) if raw else {}


def submit(prompt):
    job = http_json(
        f"{MONITOR}/api/jobs",
        {
            "repo_id": "pet",
            "task_type": "image",
            "priority": "interactive",
            "prompt": prompt,
            "params": {"size": "1:1", "n": 1},
        },
        method="POST",
    )
    job_id = str(job.get("id") or "")
    if not job_id:
        raise RuntimeError(f"队列没给 job id：{job}")
    return job_id


def wait(job_id, timeout_s=600):
    deadline = time.time() + timeout_s
    last = ""
    errors = 0
    while time.time() < deadline:
        try:
            data = http_json(f"{MONITOR}/api/jobs/{job_id}", timeout=15)
            errors = 0
        except Exception as exc:  # 队列重启/网关抖动不该让整个生成中断
            errors += 1
            print(f"    queue[{job_id[:8]}] 轮询异常（第 {errors} 次）：{type(exc).__name__}", flush=True)
            if errors > 30:
                raise
            time.sleep(3)
            continue
        status = str(data.get("status") or "")
        if status != last:
            print(f"    queue[{job_id[:8]}] status={status}", flush=True)
            last = status
        if status == "done":
            return data
        if status in ("failed", "cancelled", "canceled"):
            raise RuntimeError(f"队列任务 {status}：{data.get('error')}")
        time.sleep(2)
    raise RuntimeError(f"队列等待超时：{job_id}")


def cutout(asset: Path, out_png: Path, max_side: int = 320) -> dict:
    from PIL import Image

    with Image.open(asset) as raw:
        img = raw.convert("RGBA")
    px = img.load()
    w, h = img.size
    seen = bytearray(w * h)
    queue = deque()

    def white(x: int, y: int) -> bool:
        r, g, b, _ = px[x, y]
        return r >= NEAR_WHITE and g >= NEAR_WHITE and b >= NEAR_WHITE

    for x in range(w):
        for y in (0, h - 1):
            if not seen[y * w + x] and white(x, y):
                seen[y * w + x] = 1
                queue.append((x, y))
    for y in range(h):
        for x in (0, w - 1):
            if not seen[y * w + x] and white(x, y):
                seen[y * w + x] = 1
                queue.append((x, y))
    while queue:
        x, y = queue.popleft()
        r, g, b, _ = px[x, y]
        px[x, y] = (r, g, b, 0)
        for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if 0 <= nx < w and 0 <= ny < h and not seen[ny * w + nx] and white(nx, ny):
                seen[ny * w + nx] = 1
                queue.append((nx, ny))

    bbox = img.getbbox()
    if bbox:
        img = img.crop(bbox)
    if max(img.size) > max_side:
        scale = max_side / float(max(img.size))
        img = img.resize((max(1, int(img.size[0] * scale)), max(1, int(img.size[1] * scale))), Image.LANCZOS)
    out_png.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_png, "PNG", optimize=True)

    alpha = img.getchannel("A")
    total = img.size[0] * img.size[1]
    opaque = sum(1 for v in alpha.getdata() if v > 8)
    return {
        "size": list(img.size),
        "opaque_pct": round(opaque * 100.0 / total, 2),
        "bytes": out_png.stat().st_size,
    }


def upsert_index(platform: str, meta: dict) -> None:
    index_path = OUT_ROOT / "index.json"
    try:
        data = json.loads(index_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            data = {}
    except Exception:
        data = {}
    pets = [p for p in (data.get("pets") or []) if isinstance(p, dict) and p.get("id") != platform]
    pets.insert(0, meta)
    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    index_path.write_text(
        json.dumps({"schema": "siqqis.platform_pets.v1", "pets": pets}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def main() -> int:
    ap = argparse.ArgumentParser(description="平台小宠形象生成")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--only", default="")
    ap.add_argument("--keep-assets", action="store_true")
    ap.add_argument("--job-id", default="", help="复用已提交的队列任务（配合 --only 使用，不重复提交）")
    ap.add_argument("--timeout", type=float, default=600.0)
    args = ap.parse_args()

    targets = list(PLATFORMS) if args.all or not args.only else [args.only]
    unknown = [t for t in targets if t not in PLATFORMS]
    if unknown:
        print(json.dumps({"ok": False, "error": f"未知平台：{unknown}"}, ensure_ascii=False))
        return 2

    results = []
    for platform in targets:
        spec = PLATFORMS[platform]
        prompt = f"{spec['prompt']}, {STYLE}"
        if args.job_id:
            job_id = args.job_id
            print(f"[{platform}] 复用队列任务 {job_id}", flush=True)
        else:
            print(f"[{platform}] 提交队列…", flush=True)
            job_id = submit(prompt)
        done = wait(job_id, args.timeout)
        asset = Path(str(done.get("asset_path") or ""))
        if not asset.is_file() or asset.stat().st_size < 5000:
            raise RuntimeError(f"{platform}: 产物不可用 {asset}")
        if args.keep_assets:
            ASSET_KEEP.mkdir(parents=True, exist_ok=True)
            (ASSET_KEEP / f"{platform}.png").write_bytes(asset.read_bytes())
        out_png = OUT_ROOT / platform / "pet.png"
        stats = cutout(asset, out_png)
        meta = {
            "id": platform,
            "label": spec["label"],
            "hint": spec["hint"],
            "file": f"_platforms/{platform}/pet.png",
            "queue_job_id": job_id,
            "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "prompt": prompt[:400],
            **stats,
        }
        upsert_index(platform, meta)
        results.append(meta)
        print(f"[{platform}] 入库 {out_png.relative_to(ROOT).as_posix()} {stats}", flush=True)

    print(json.dumps({"ok": True, "results": results}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())