"""本地模型服务队列（我们开发机那套，默认不启用）。

它只是一个普通的图像任务队列端点：提交 → 轮询 → 取产物路径。
**不含任何 GPU 租约/授权抢占**——排队与显存让位是服务自己的职责。
"""

from __future__ import annotations

import json
import shutil
import time
import urllib.request
from pathlib import Path

from .base import ImageProvider

CONTRACT = "docs/ai/TOOLCHAIN_CONTRACT.md#051-生图"


def _http_json(url, payload=None, method=None, timeout=30):
    data = None
    headers = {"User-Agent": "siqqis-pet-workshop"}
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as response:
        raw = response.read()
    return json.loads(raw.decode("utf-8")) if raw else {}


class LocalMonitorProvider(ImageProvider):
    id = "local_monitor"
    label = "本地模型服务队列"

    def __init__(self, cfg: dict, out_dir: Path):
        self.base = str(cfg.get("monitor_base") or "").rstrip("/")
        self.repo_id = cfg.get("repo_id") or "pet"
        self.out_dir = Path(out_dir)

    def ready(self) -> tuple[bool, str | None]:
        if not self.base:
            return False, f"未填 monitor_base。部署方法见 {CONTRACT}"
        try:
            _http_json(f"{self.base}/api/entrypoints", timeout=5)
        except Exception as exc:
            return False, f"服务不可达（{self.base}）：{exc}"
        return True, None

    def generate(self, prompt: str, params: dict, log=print, on_submit=None,
                 task_type: str = "image", timeout_s: int = 3600) -> str:
        ok, why = self.ready()
        if not ok:
            raise RuntimeError(f"生图 provider 未就位：{why}")
        data = _http_json(f"{self.base}/api/jobs", {
            "repo_id": self.repo_id,
            "task_type": task_type,
            "priority": "interactive",
            "prompt": prompt,
            "params": params,
        }, method="POST")
        job_id = str(data.get("id") or "")
        if not job_id:
            raise RuntimeError(f"队列没有返回 job id：{sorted(data.keys())}")
        # 队列 id 必须交回调用方落盘：runner 被宿主杀掉后靠它回查真实结局
        if on_submit:
            on_submit(job_id, task_type)
        log(f"已提交队列 {task_type} job：{job_id}")

        deadline = time.time() + timeout_s
        last = None
        done = None
        while time.time() < deadline:
            cur = _http_json(f"{self.base}/api/jobs/{job_id}", timeout=10)
            status = str(cur.get("status") or "")
            if status != last:
                log(f"队列 {job_id} 状态：{status}")
                last = status
            if status == "done":
                done = cur
                break
            if status in ("failed", "cancelled", "canceled"):
                raise RuntimeError(f"队列任务 {status}：{cur.get('error') or 'unknown'}")
            time.sleep(2)
        if done is None:
            raise RuntimeError(f"队列任务等待超时：{job_id}")

        asset = Path(str(done.get("asset_path") or ""))
        if not asset.is_file() or asset.stat().st_size < 10000:
            raise RuntimeError(f"出图任务没有可用产物：{asset}")
        target = self.out_dir / "source.png"
        shutil.copy2(asset, target)
        return str(target)