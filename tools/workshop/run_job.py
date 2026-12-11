import argparse
import gc
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import traceback
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

from petpack_index import upsert_pack

ROOT = Path(__file__).resolve().parent.parent
DEPLOY = ROOT.parent
JOBS = ROOT / "workshop" / "jobs"
PUBLIC = ROOT / "public"
PACKS = PUBLIC / "petpacks"
SEE = DEPLOY / "see_through"
PSD2LIVE = DEPLOY / "psd2live" / "app" / "PSD2Live.exe"
PY = SEE / ".venv3" / "Scripts" / "python.exe"
MONITOR = os.environ.get("LLM_MONITOR", "http://127.0.0.1:3400")
LEASE_TTL_MS = 180000
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
SAFE_ID = re.compile(r"^[a-z0-9][a-z0-9-]{2,60}$")
CJK = re.compile(r"[\u4e00-\u9fff]")


def now_iso():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def tail_file(path, limit=4000):
    try:
        data = Path(path).read_bytes()[-limit:]
        return data.decode("utf-8", errors="replace").strip()
    except Exception:
        return ""


def http_json(url, payload=None, method=None, timeout=30):
    data = None
    headers = {"User-Agent": "siqqis-pet-runner"}
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as response:
        raw = response.read()
    return json.loads(raw.decode("utf-8")) if raw else {}


def queue_request(method, path, payload=None, timeout=30):
    return http_json(MONITOR + path, payload, method=method, timeout=timeout)


def queue_wait(job, job_id, timeout_s=3600):
    deadline = time.time() + timeout_s
    last = None
    while time.time() < deadline:
        data = queue_request("GET", "/api/jobs/" + job_id, timeout=10)
        status = str(data.get("status") or "")
        if status != last:
            job.log(f"队列 {job_id} 状态：{status}")
            last = status
        if status == "done":
            return data
        if status in ("failed", "cancelled", "canceled"):
            raise RuntimeError(f"队列任务 {status}：{data.get('error') or 'unknown'}")
        time.sleep(2)
    raise RuntimeError(f"队列任务等待超时：{job_id}")


def submit_queue_job(job, task_type, prompt, params, timeout_s=3600):
    data = queue_request("POST", "/api/jobs", {
        "repo_id": "pet",
        "task_type": task_type,
        "priority": "interactive",
        "prompt": prompt,
        "params": params,
    })
    job_id = str(data.get("id") or "")
    if not job_id:
        raise RuntimeError(f"队列没有返回 job id：{data}")
    # 落盘队列 id：runner 被宿主杀掉（关窗口会 kill 子进程）后，需要靠它回查真实结局
    job.state.update(queue_job_id=job_id, queue_task_type=task_type)
    job.log(f"已提交队列 {task_type} job：{job_id}")
    job.write()
    return queue_wait(job, job_id, timeout_s)


def lease_request(method, path, payload=None, timeout=10):
    return http_json(MONITOR + path, payload, method=method, timeout=timeout)


def acquire_gpu_lease(job, owner, ttl_ms=LEASE_TTL_MS, wait_s=1800):
    deadline = time.time() + wait_s
    while time.time() < deadline:
        try:
            data = lease_request("POST", "/api/gpu-lease", {"owner": owner, "ttl_ms": ttl_ms})
            token = data["lease"]["token"]
            record_lease(job, owner, token)
            job.log("已取得 GPU 独占租约（H3/Qwen4 已让位）")
            return token
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            if exc.code != 409:
                raise RuntimeError(f"GPU 租约失败：HTTP {exc.code} {body[:300]}")
            job.log(f"GPU 正忙，排队等待窗口：{body[:200]}")
            time.sleep(10)
    raise RuntimeError("等待 GPU 窗口超时")


def record_lease(job, owner, token):
    """把租约 token 落盘：宿主退出时 main.js 才能凭它 DELETE 释放，而不是等 TTL 干等。"""
    job.state["gpu_lease"] = {"owner": owner, "token": token} if token else None
    job.write()


def _lease_heartbeat(holder, stop, job):
    while not stop.wait(15):
        try:
            lease_request("POST", f"/api/gpu-lease/{holder['token']}/renew",
                          {"ttl_ms": LEASE_TTL_MS})
            record_lease(job, holder["owner"], holder["token"])
        except urllib.error.HTTPError as exc:
            if exc.code != 404:
                job.log(f"GPU 租约续期失败：HTTP {exc.code}")
                continue
            try:
                data = lease_request("POST", "/api/gpu-lease",
                                     {"owner": holder["owner"], "ttl_ms": LEASE_TTL_MS})
                holder["token"] = data["lease"]["token"]
                record_lease(job, holder["owner"], holder["token"])
                job.log("监控重启，GPU 租约已重新取得")
            except Exception as again:
                job.log(f"GPU 租约重新取得失败：{again}")
        except Exception as exc:
            job.log(f"GPU 租约续期失败：{exc}")


class Job:
    def __init__(self, request):
        self.request = request
        self.job_id = str(request["job_id"])
        self.dir = Path(request.get("job_dir") or (JOBS / self.job_id))
        self.dir.mkdir(parents=True, exist_ok=True)
        self.started = time.time()
        self.state = {
            "schema": "siqqis.petjob.v1",
            "job_id": self.job_id,
            "pack_id": request.get("pack_id") or self.job_id,
            "name": str(request.get("name") or "AI 形象")[:60],
            "mode": request.get("mode") or "prompt",
            "status": "queued",
            "stage": "queued",
            "stage_label": "排队中",
            "progress": 0,
            "created_at": request.get("created_at") or now_iso(),
            "updated_at": now_iso(),
            "elapsed_s": 0,
            "error": None,
            "log_tail": [],
        }

    def write(self):
        self.state["updated_at"] = now_iso()
        self.state["elapsed_s"] = round(time.time() - self.started, 1)
        tmp = self.dir / "job.json.tmp"
        tmp.write_text(json.dumps(self.state, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.dir / "job.json")

    def stage(self, stage, label, progress):
        self.state.update(
            status="running",
            stage=stage,
            stage_label=label,
            progress=max(0, min(100, progress)),
        )
        self.write()
        self.log(f"[stage] {stage} {label}")

    def log(self, message):
        line = f"{now_iso()} {message}"
        print(line, flush=True)
        with open(self.dir / "runner.log", "a", encoding="utf-8") as handle:
            handle.write(line + "\n")
        self.state["log_tail"] = (self.state.get("log_tail") or [])[-7:] + [line[-300:]]

    def fail(self, exc):
        self.state.update(
            status="failed",
            stage="failed",
            stage_label="生成失败",
            error=str(exc)[:600],
        )
        self.write()
        self.log(f"[failed] {exc}")


def run_cmd(job, args, cwd, log_name, env_extra=None, timeout=1800):
    log_path = job.dir / log_name
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    if env_extra:
        env.update(env_extra)
    with open(log_path, "ab") as log:
        log.write((f"\n$ {args!r}\n").encode("utf-8", errors="replace"))
        log.flush()
        proc = subprocess.Popen(
            [str(arg) for arg in args],
            cwd=str(cwd),
            stdout=log,
            stderr=subprocess.STDOUT,
            env=env,
            creationflags=CREATE_NO_WINDOW,
        )
        try:
            code = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
            raise RuntimeError(f"{Path(args[0]).name} 超时（{timeout}s）")
    if code != 0:
        detail = tail_file(log_path)
        raise RuntimeError(f"{Path(args[0]).name} 退出码 {code}：{detail[-500:]}")
    return log_path


def build_prompt(text):
    text = str(text or "").strip()
    prefix = (
        "masterpiece, best quality, ultra-detailed anime character, single character, "
        "full body standing, front view, A-pose, "
    )
    suffix = (
        ", simple pure white background, no handheld props, no occlusion, clean lineart, "
        "soft studio lighting, visual novel sprite, symmetrical composition, full body in frame, "
        "margins above head and below feet, no text, no watermark"
    )
    return f"{prefix}{text}{suffix}"


def translate_prompt(job, text):
    text = str(text or "").strip()
    if not CJK.search(text):
        return text
    model = tokenizer = None
    try:
        os.environ.setdefault("HF_HUB_OFFLINE", "1")
        os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
        from transformers import MarianMTModel, MarianTokenizer

        name = "Helsinki-NLP/opus-mt-zh-en"
        tokenizer = MarianTokenizer.from_pretrained(name)
        model = MarianMTModel.from_pretrained(name)
        batch = tokenizer([text], return_tensors="pt")
        translated = tokenizer.batch_decode(
            model.generate(**batch), skip_special_tokens=True
        )[0].strip()
        if translated:
            job.log(f"中文提示词已本地转英文：{translated}")
            return translated
    except Exception as exc:
        job.log(f"中文提示词翻译失败，按原文使用：{exc}")
    finally:
        del model, tokenizer
        gc.collect()
    return text


def generate_source(job):
    prompt = build_prompt(translate_prompt(job, job.request.get("prompt")))
    if not prompt:
        raise RuntimeError("提示词为空")
    job.stage("generate", "排队等待出图窗口（约 30–60 秒）", 5)
    done = submit_queue_job(job, "image", prompt, {"size": "3:4", "n": 1})
    asset = Path(str(done.get("asset_path") or ""))
    if not asset.is_file() or asset.stat().st_size < 10000:
        raise RuntimeError(f"出图任务没有可用产物：{asset}")
    shutil.copy2(asset, job.dir / "source.png")
    job.log(f"原图已生成：{asset.stat().st_size} bytes（队列 {done.get('id')}）")


def prepare_upload(job):
    from PIL import Image

    src = Path(job.request.get("image_path") or "")
    if not src.is_file():
        raise RuntimeError("上传图片不存在")
    if src.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp", ".bmp"}:
        raise RuntimeError("上传图片格式不支持")
    with Image.open(src) as image:
        image.load()
        width, height = image.size
        if width < 512 or height < 512:
            raise RuntimeError("上传图片至少需要 512×512")
        image.convert("RGBA").save(job.dir / "source.png", "PNG")
    job.log(f"上传图片已接收：{src.name} {width}×{height}")


def validate_source(job):
    from PIL import Image

    src = job.dir / "source.png"
    if not src.is_file() or src.stat().st_size < 10000:
        raise RuntimeError("原图缺失或文件过小")
    with Image.open(src) as image:
        image.verify()
    job.log(f"原图校验通过：{src.stat().st_size} bytes")


def decompose(job):
    see_dir = job.dir / "see_through"
    see_dir.mkdir(parents=True, exist_ok=True)
    src = job.dir / "source.png"
    job.stage("decompose_wait", "排队等待 GPU 窗口（拆层）", 20)
    holder = {"owner": f"pet:{job.job_id}", "token": ""}
    holder["token"] = acquire_gpu_lease(job, holder["owner"])
    stop = threading.Event()
    heartbeat = threading.Thread(target=_lease_heartbeat, args=(holder, stop, job), daemon=True)
    heartbeat.start()
    try:
        job.stage("decompose", "正在拆层", 22)
        log = run_cmd(
            job,
            [
                PY,
                SEE / "inference" / "scripts" / "inference_psd.py",
                "--srcp",
                src,
                "--save_dir",
                see_dir,
                "--save_to_psd",
                "--tblr_split",
                "--disable_progressbar",
                "--seed",
                "42",
            ],
            SEE,
            "decompose.log",
            env_extra={
                "PYTHONPATH": str(SEE / "common"),
                "HF_HOME": str(DEPLOY.parent / "model_cache" / "hf_see_through"),
                "HF_HUB_OFFLINE": "1",
                "TRANSFORMERS_OFFLINE": "1",
                "HF_HUB_DISABLE_TELEMETRY": "1",
            },
            timeout=2400,
        )
        psd = see_dir / f"{src.stem}.psd"
        if not psd.is_file():
            candidates = sorted(see_dir.glob("*.psd"), key=lambda path: path.stat().st_mtime, reverse=True)
            if not candidates:
                raise RuntimeError(f"拆层没有产出 PSD：{tail_file(log)[-500:]}")
            psd = candidates[0]
        target = job.dir / "decomposed.psd"
        shutil.move(str(psd), str(target))
        job.log(f"拆层完成：{target.name}")
        return target
    finally:
        stop.set()
        try:
            lease_request("DELETE", f"/api/gpu-lease/{holder['token']}")
            record_lease(job, holder["owner"], None)
            job.log("GPU 独占租约已释放")
        except Exception as exc:
            job.log(f"GPU 租约释放失败：{exc}")


def normalize(job, src):
    target = job.dir / "normalized.psd"
    run_cmd(
        job,
        [PY, SEE / "normalize_psd_sides.py", src, target],
        SEE,
        "normalize.log",
        timeout=300,
    )
    if not target.is_file():
        raise RuntimeError("左右校准没有产出 PSD")
    job.log("左右校准完成")
    return target


def fix_eyes(job, src):
    target = job.dir / "model.psd"
    preview = job.dir / "preview.png"
    try:
        run_cmd(
            job,
            [PY, ROOT / "workshop" / "fix_eye_order.py", src, target, preview],
            ROOT,
            "eye_fix.log",
            timeout=300,
        )
    except Exception as exc:
        job.log(f"眼睛层序修复失败，继续使用原始拆层：{exc}")
        shutil.copy2(src, target)
    if not target.is_file():
        raise RuntimeError("绑定前 PSD 缺失")
    job.log("眼睛层序检查完成")
    return target


def rig(job, src):
    rig_dir = job.dir / "rig"
    rig_dir.mkdir(parents=True, exist_ok=True)
    log = run_cmd(
        job,
        [
            PSD2LIVE,
            "--input",
            src,
            "--output",
            rig_dir,
            "--lang",
            "zh",
            "--mesh-spacing",
            "8",
            "--atlas",
            "4096",
        ],
        PSD2LIVE.parent,
        "rig.log",
        timeout=900,
    )
    models = sorted(rig_dir.glob("*.model3.json"))
    if not models:
        raise RuntimeError(f"PSD2Live 没有产出 model3.json：{tail_file(log)[-500:]}")
    model = models[0]
    job.log(f"绑定完成：{model.name}")
    return rig_dir, model


def head_accessory_present(job):
    try:
        import numpy as np
        from psd_tools import PSDImage

        pattern = re.compile(r"^(headwear|earwear|eyewear|neckwear)([-_]?[lr])?$", re.I)
        psd = PSDImage.open(job.dir / "model.psd")
        for layer in psd.descendants():
            if layer.kind != "pixel" or not pattern.match(layer.name.strip()):
                continue
            arr = np.asarray(layer.numpy())
            if arr.ndim == 3 and arr.shape[2] >= 4 and float(arr[..., 3].max()) > 0:
                return True
    except Exception as exc:
        job.log(f"配饰检测失败：{exc}")
    return False


def package(job, rig_dir, model):
    pack_id = str(job.request.get("pack_id") or job.job_id)
    if not SAFE_ID.match(pack_id):
        raise RuntimeError("形象包 id 不合法")
    pack_dir = PACKS / pack_id
    if pack_dir.exists():
        raise RuntimeError("形象包 id 已存在")
    pack_model = pack_dir / "model"
    shutil.copytree(rig_dir, pack_model)
    model_rel = f"model/{model.name}"
    preview_src = job.dir / "preview.png"
    preview_rel = None
    thumb_rel = None
    if preview_src.is_file():
        shutil.copy2(preview_src, pack_dir / "preview.png")
        preview_rel = "preview.png"
        try:
            from PIL import Image

            with Image.open(preview_src) as image:
                image.thumbnail((320, 320))
                image.save(pack_dir / "thumb.png")
            thumb_rel = "thumb.png"
        except Exception as exc:
            job.log(f"缩略图生成失败：{exc}")
    name = job.state["name"]
    manifest = {
        "schema": "siqqis.petpack.v2",
        "id": pack_id,
        "name": name,
        "version": "0.1.0",
        "license": "UNLICENSED",
        "runtime": "moc3",
        "model": model_rel,
        "canvas": [1280, 1280],
        "profile": "siqqis.rig.v1",
        "created_at": now_iso(),
        "source": job.state["mode"],
        "engine": "see-through+psd2live",
        "note": "AI 生成" if job.state["mode"] == "prompt" else "上传图片",
    }
    if preview_rel:
        manifest["preview"] = preview_rel
    if thumb_rel:
        manifest["thumb"] = thumb_rel
    if head_accessory_present(job):
        manifest["accessory"] = "PartHeadAccessories"
    (pack_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    index_path = PACKS / "index.json"
    entry = {
        "id": pack_id,
        "name": name,
        "note": manifest["note"],
        "created_at": manifest["created_at"],
    }
    if thumb_rel or preview_rel:
        entry["preview"] = thumb_rel or preview_rel
    upsert_pack(index_path, entry)
    job.state.update(
        pack_id=pack_id,
        pack_name=name,
        pack_dir=pack_dir.relative_to(ROOT).as_posix(),
        preview=preview_rel,
    )
    job.log(f"形象包已写入：{pack_id}")


SKIN_TYPES = {
    "lace": {
        "label": "蕾丝花边",
        "size": "4:1",
        "prompt": (
            "decorative lace trim border strip, horizontal seamless repeating pattern, "
            "white victorian lace, scalloped edge, small floral rosettes, diamond cutouts, "
            "flat front view, isolated on pure white background, high detail, no text"
        ),
    },
    "bow": {
        "label": "缎带蝴蝶结",
        "size": "1:1",
        "prompt": (
            "elegant satin ribbon bow, front view, symmetrical, two loops and two curled tails, "
            "soft sheen, clean edges, isolated on pure white background, high detail, no text"
        ),
    },
    "frame": {
        "label": "装饰边框",
        "size": "3:2",
        "prompt": (
            "ornate decorative card frame border, filigree corners, delicate swirls, "
            "isolated on pure white background, front view, high detail, no text"
        ),
    },
    "background": {
        "label": "装饰背景",
        "size": "3:4",
        "prompt": "dreamy decorative anime background, soft light, elegant ornaments, no characters, no text",
    },
    "icon": {
        "label": "表情图标",
        "size": "1:1",
        "prompt": (
            "cute chibi anime girl expression icon, head and shoulders, "
            "isolated on pure white background, clean lineart, no text"
        ),
    },
}


def run_skin_job(job):
    """皮肤装饰素材作业：提示词 -> 本地图像队列 -> 白底抠透明 -> _skins 素材库。"""
    skin_type = str(job.request.get("skin_type") or "lace").strip().lower()
    spec = SKIN_TYPES.get(skin_type)
    if not spec:
        raise RuntimeError(f"未知皮肤类型：{skin_type}")
    user_text = translate_prompt(job, job.request.get("prompt") or "")
    prompt = spec["prompt"] + (", " + user_text if user_text else "")

    job.stage("generate", "排队等待出图窗口（皮肤素材，约 30-60 秒）", 10)
    done = submit_queue_job(job, "image", prompt, {"size": spec["size"], "n": 1})
    asset = Path(str(done.get("asset_path") or ""))
    if not asset.is_file() or asset.stat().st_size < 5000:
        raise RuntimeError(f"出图任务没有可用产物：{asset}")
    job.log(f"素材已生成：{asset.stat().st_size} bytes（队列 {done.get('id')}）")

    job.stage("postprocess", "正在抠底与裁边", 70)
    from PIL import Image

    skin_id = job.job_id
    out_dir = PACKS / "_skins" / skin_id
    out_dir.mkdir(parents=True, exist_ok=True)
    with Image.open(asset) as image:
        img = image.convert("RGBA")
    width, height = img.size
    pixels = img.load()
    for y in range(height):
        for x in range(width):
            r, g, b, a = pixels[x, y]
            if a and r >= 238 and g >= 238 and b >= 238:
                pixels[x, y] = (r, g, b, 0)
    bbox = img.getbbox()
    if bbox:
        img = img.crop(bbox)
    out_file = out_dir / "slice.png"
    img.save(out_file, "PNG")
    job.log(f"透明素材已写入：{out_file.relative_to(PUBLIC).as_posix()} {img.size[0]}x{img.size[1]}")

    index_path = PACKS / "_skins" / "index.json"
    try:
        data = json.loads(index_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            data = {}
    except Exception:
        data = {}
    skins = [s for s in (data.get("skins") or []) if isinstance(s, dict) and s.get("id") != skin_id]
    skins.insert(
        0,
        {
            "id": skin_id,
            "type": skin_type,
            "type_label": spec["label"],
            "name": job.state.get("name") or spec["label"],
            "file": f"_skins/{skin_id}/slice.png",
            "created_at": now_iso(),
            "prompt": prompt[:400],
        },
    )
    index_path.parent.mkdir(parents=True, exist_ok=True)
    index_path.write_text(
        json.dumps({"schema": "siqqis.skins.v1", "skins": skins[:50]}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    job.state.update(
        status="done",
        stage="done",
        stage_label="完成，已加入皮肤素材库",
        progress=100,
        error=None,
        skin={"id": skin_id, "type": skin_type, "file": f"petpacks/_skins/{skin_id}/slice.png"},
    )
    job.write()
    job.log("skin job done")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--request", required=True)
    args = parser.parse_args()
    request = json.loads(Path(args.request).read_text(encoding="utf-8"))
    job = Job(request)
    try:
        if str(job.request.get("kind") or "pack") == "skin":
            run_skin_job(job)
            return 0
        mode = job.state["mode"]
        if mode == "prompt":
            job.stage("generate", "正在生成原图（约 30–60 秒）", 5)
            generate_source(job)
        else:
            job.stage("prepare", "正在读取上传图片", 8)
            prepare_upload(job)
        job.stage("validate", "正在校验原图", 14)
        validate_source(job)

        job.stage("decompose", "正在拆层（最久，约 3–8 分钟）", 20)
        decomposed = decompose(job)

        job.stage("normalize", "正在校准左右图层", 58)
        normalized = normalize(job, decomposed)

        job.stage("eye_fix", "正在修复眼睛层序", 64)
        model_psd = fix_eyes(job, normalized)

        job.stage("rig", "正在绑定骨骼与动作", 72)
        rig_dir, model = rig(job, model_psd)

        job.stage("package", "正在打包新形象", 92)
        package(job, rig_dir, model)

        job.state.update(
            status="done",
            stage="done",
            stage_label="完成，已加入衣橱",
            progress=100,
            error=None,
        )
        job.write()
        job.log("job done")
        return 0
    except Exception as exc:
        job.fail(exc)
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())