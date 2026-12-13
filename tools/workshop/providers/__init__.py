"""按 config/workshop.json 选生图 provider。未配置返回 None，不猜一个默认服务。"""

from __future__ import annotations

from pathlib import Path

from .base import ImageProvider
from .local_monitor import LocalMonitorProvider
from .openai_compatible import OpenAICompatibleProvider

_REGISTRY = {
    OpenAICompatibleProvider.id: OpenAICompatibleProvider,
    LocalMonitorProvider.id: LocalMonitorProvider,
}


def available_ids() -> list[str]:
    return sorted(_REGISTRY)


def load_provider(cfg: dict, out_dir: Path) -> ImageProvider | None:
    pid = cfg.get("image_provider")
    if not pid:
        return None
    cls = _REGISTRY.get(pid)
    if cls is None:
        raise RuntimeError(
            f"未知 image_provider：{pid}。可选：{', '.join(available_ids())}"
        )
    return cls((cfg.get("providers") or {}).get(pid) or {}, out_dir)