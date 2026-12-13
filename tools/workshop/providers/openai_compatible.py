"""OpenAI 兼容图像 API：用户自备服务，云端或本地皆可。

key 只从环境变量读，配置里只存变量名；日志与异常一律不落 key。
"""

from __future__ import annotations

import base64
import json
import os
import urllib.request
from pathlib import Path

from .base import ImageProvider

CONTRACT = "docs/ai/TOOLCHAIN_CONTRACT.md#051-生图"


class OpenAICompatibleProvider(ImageProvider):
    id = "openai_compatible"
    label = "自备图像 API（OpenAI 兼容）"

    def __init__(self, cfg: dict, out_dir: Path):
        self.base_url = str(cfg.get("base_url") or "").rstrip("/")
        self.model = cfg.get("model") or ""
        self.api_key_env = cfg.get("api_key_env") or "PET_IMAGE_API_KEY"
        self.out_dir = Path(out_dir)

    def _key(self) -> str:
        return os.environ.get(self.api_key_env, "")

    def ready(self) -> tuple[bool, str | None]:
        if not self.base_url:
            return False, f"未填 base_url。部署方法见 {CONTRACT}"
        if not self._key():
            return False, f"环境变量 {self.api_key_env} 未设置（key 只放环境变量，不入配置文件）"
        return True, None

    def generate(self, prompt: str, params: dict, log=print, on_submit=None) -> str:
        ok, why = self.ready()
        if not ok:
            raise RuntimeError(f"生图 provider 未就位：{why}")
        payload = {
            "model": self.model,
            "prompt": prompt,
            "n": int(params.get("n") or 1),
            "size": str(params.get("size") or "1024x1536"),
            "response_format": "b64_json",
        }
        req = urllib.request.Request(
            f"{self.base_url}/v1/images/generations",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self._key()}",
                "User-Agent": "siqqis-pet-workshop",
            },
            method="POST",
        )
        log(f"提交生图请求（{self.label}，model={self.model or 'default'}）")
        with urllib.request.urlopen(req, timeout=600) as resp:
            doc = json.loads(resp.read().decode("utf-8"))
        item = (doc.get("data") or [{}])[0]
        target = self.out_dir / "source.png"
        if item.get("b64_json"):
            target.write_bytes(base64.b64decode(item["b64_json"]))
        elif item.get("url"):
            with urllib.request.urlopen(item["url"], timeout=300) as img:
                target.write_bytes(img.read())
        else:
            # 不回显整个响应：可能含请求元数据。只报形状。
            raise RuntimeError(f"图像 API 未返回 b64_json 或 url，响应键：{sorted(doc.keys())}")
        if not target.is_file() or target.stat().st_size < 10000:
            raise RuntimeError(f"出图产物缺失或过小：{target}")
        return str(target)