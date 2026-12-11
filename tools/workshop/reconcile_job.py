#!/usr/bin/env python3
"""工坊作业对账：把 job.json 的「我以为」跟队列的「实际」对齐。

为什么需要
----------
桌宠退出时会 `taskkill` 掉 runner 子进程（main.js `before-quit` → `stopActiveJob`），
于是作业永远停在 `running`；而图像队列在后台照样跑完并产出素材。结果就是：
工坊显示「运行中」，队列其实早已 done——**状态撒谎**。本脚本按 `queue_job_id` 回查，
能收尾的就收尾（皮肤素材直接入 `_skins`），收不了尾的如实标注，不写成 done。

用法（由 main.js 在 /api/workshop/status 里按需拉起）：
    python workshop/reconcile_job.py <job_dir>
    python workshop/reconcile_job.py --all

退出码：0 已对齐（或本来就终态）；2 无从对账（没有 queue_job_id）；3 队列还在跑。
"""

import json
import os
import sys
import urllib.request
from datetime import datetime
from pathlib import Path

MONITOR = os.environ.get("LLM_MONITOR", "http://127.0.0.1:3400")
ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / "public"
PACKS = PUBLIC / "petpacks"
TERMINAL = ("done", "failed")

SKIN_LABEL = {"lace": "蕾丝花边", "bow": "缎带蝴蝶结", "frame": "装饰边框", "background": "装饰背景", "icon": "表情图标"}


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def queue_job(job_id: str, timeout: float = 8.0) -> dict:
    with urllib.request.urlopen(f"{MONITOR}/api/jobs/{job_id}", timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def write_state(path: Path, state: dict) -> None:
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def cutout(asset: Path, skin_id: str, skin_type: str, name: str, prompt: str, queue_id: str) -> Path:
    """白底抠透明：只有与边缘连通的近白才判背景（白蕾丝本体不能被抠掉）。"""
    from collections import deque

    from PIL import Image

    near = 246
    with Image.open(asset) as raw:
        img = raw.convert("RGBA")
    px = img.load()
    w, h = img.size
    seen = bytearray(w * h)
    queue = deque()

    def white(x: int, y: int) -> bool:
        r, g, b, _ = px[x, y]
        return r >= near and g >= near and b >= near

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
    if img.size[0] > 1600:  # 装饰素材不需要原图级分辨率
        scale = 1600.0 / img.size[0]
        img = img.resize((1600, max(1, int(round(img.size[1] * scale)))), Image.LANCZOS)

    out_dir = PACKS / "_skins" / skin_id
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / "slice.png"
    img.save(out, "PNG", optimize=True)

    index_path = PACKS / "_skins" / "index.json"
    try:
        data = json.loads(index_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            data = {}
    except Exception:
        data = {}
    skins = [s for s in (data.get("skins") or []) if isinstance(s, dict) and s.get("id") != skin_id]
    skins.insert(0, {
        "id": skin_id,
        "type": skin_type,
        "type_label": SKIN_LABEL.get(skin_type, skin_type),
        "name": name,
        "file": f"_skins/{skin_id}/slice.png",
        "created_at": now_iso(),
        "prompt": (prompt or "")[:400],
        "source_job": queue_id,
    })
    index_path.parent.mkdir(parents=True, exist_ok=True)
    index_path.write_text(
        json.dumps({"schema": "siqqis.skins.v1", "skins": skins[:50]}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return out


def reconcile(job_dir: Path) -> tuple[int, dict]:
    job_path = job_dir / "job.json"
    if not job_path.is_file():
        return 2, {"job_dir": str(job_dir), "reason": "no_job_json"}
    state = json.loads(job_path.read_text(encoding="utf-8"))
    if state.get("status") in TERMINAL:
        return 0, {"job_dir": str(job_dir), "reason": "terminal", "status": state.get("status")}
    queue_id = str(state.get("queue_job_id") or "")
    if not queue_id:
        return 2, {"job_dir": str(job_dir), "reason": "no_queue_job_id"}

    try:
        remote = queue_job(queue_id)
    except Exception as exc:
        return 3, {"job_dir": str(job_dir), "reason": f"queue_unreachable: {type(exc).__name__}: {exc}"}

    status = str(remote.get("status") or "")
    if status in ("queued", "running", "leased"):
        return 3, {"job_dir": str(job_dir), "reason": "queue_still_running", "queue_status": status}

    if status in ("failed", "cancelled", "canceled"):
        state.update(
            status="failed",
            stage="failed",
            stage_label="生成失败（队列回报）",
            error=str(remote.get("error") or status)[:600],
            updated_at=now_iso(),
            queue_status=status,
        )
        write_state(job_path, state)
        return 0, {"job_dir": str(job_dir), "reason": "queue_failed", "queue_status": status}

    if status != "done":
        return 3, {"job_dir": str(job_dir), "reason": f"queue_unknown_status:{status}"}

    request_path = job_dir / "request.json"
    request = json.loads(request_path.read_text(encoding="utf-8")) if request_path.is_file() else {}
    kind = str(request.get("kind") or state.get("kind") or "pack")
    asset = Path(str(remote.get("asset_path") or ""))
    if not asset.is_file() or asset.stat().st_size < 5000:
        state.update(
            status="stalled",
            stage="asset_missing",
            stage_label="队列说完成，但产物文件不存在",
            updated_at=now_iso(),
            queue_status=status,
        )
        write_state(job_path, state)
        return 0, {"job_dir": str(job_dir), "reason": "asset_missing", "asset": str(asset)}

    if kind == "skin":
        skin_type = str(request.get("skin_type") or "lace").lower()
        name = str(state.get("name") or SKIN_LABEL.get(skin_type, "皮肤素材"))
        out = cutout(asset, job_dir.name, skin_type, name, str(remote.get("prompt") or ""), queue_id)
        state.update(
            status="done",
            stage="done",
            stage_label="对账收尾：复用队列已出图，扣底入素材库",
            progress=100,
            error=None,
            updated_at=now_iso(),
            queue_status=status,
            preview=f"_skins/{job_dir.name}/slice.png",
        )
        write_state(job_path, state)
        return 0, {"job_dir": str(job_dir), "reason": "skin_recovered", "file": str(out), "asset": str(asset)}

    state.update(
        status="stalled",
        stage="asset_ready",
        stage_label="出图已完成，但建包需要 runner 继续跑（重新发起一次会重建）",
        updated_at=now_iso(),
        queue_status=status,
        queue_asset=str(asset),
    )
    write_state(job_path, state)
    return 0, {"job_dir": str(job_dir), "reason": "asset_ready_needs_runner", "asset": str(asset)}


def main(argv: list[str]) -> int:
    if len(argv) >= 2 and argv[1] == "--all":
        jobs_root = ROOT / "workshop" / "jobs"
        results = []
        for job_dir in sorted(p for p in jobs_root.iterdir() if p.is_dir()):
            code, payload = reconcile(job_dir)
            results.append({"code": code, **payload})
        print(json.dumps({"ok": True, "results": results}, ensure_ascii=False, indent=1))
        return 0
    if len(argv) < 2:
        print(__doc__)
        return 1
    code, payload = reconcile(Path(argv[1]))
    print(json.dumps({"code": code, **payload}, ensure_ascii=False))
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv))