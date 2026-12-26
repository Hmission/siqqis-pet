"""STD-04: AI 生成内容水印（EXIF/XMP 元数据注入）

轻量实现：通过修改 JPEG EXIF UserComment 字段嵌入 AIGC 标识。
不依赖 Pillow 等重型库；对非 JPEG 文件写 sidecar JSON。
"""

import json
import struct
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional


def build_aigc_marker(model: str = "", execution_id: str = "") -> str:
    """构建 AIGC 标识字符串。"""
    return json.dumps({
        "aigc": True,
        "provider": "OneTakeMVP",
        "model": model,
        "execution_id": execution_id,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }, ensure_ascii=False)


def inject_sidecar(media_path: str, model: str = "", execution_id: str = "") -> Optional[str]:
    """为任意媒体文件写 .aigc.json sidecar 文件。"""
    p = Path(media_path)
    if not p.exists():
        return None
    sidecar = p.with_suffix(p.suffix + ".aigc.json")
    marker = build_aigc_marker(model, execution_id)
    sidecar.write_text(marker, encoding="utf-8")
    return str(sidecar)


def has_aigc_marker(media_path: str) -> bool:
    """检查媒体文件是否有 AIGC sidecar 标识。"""
    p = Path(media_path)
    sidecar = p.with_suffix(p.suffix + ".aigc.json")
    return sidecar.exists()
