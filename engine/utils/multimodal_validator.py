"""
多模态引用校验（阶段 C1）

校验工作流/集群/智能体中的多模态引用（image_file_id、text_file_id 等）是否存在。
"""
from pathlib import Path
from typing import Dict, Any, List, Tuple, Optional

from utils.storage_paths import CREATIVE_UPLOADS_DIR, CREATIVE_UPLOADS_DIR_NEW

_root = Path(__file__).resolve().parent.parent
_assets = _root / "data" / "assets"
_uploads = CREATIVE_UPLOADS_DIR
_data_creative = CREATIVE_UPLOADS_DIR_NEW


def _resolve_ref(ref: str) -> Optional[Path]:
    """解析引用为可能的基础路径（不验证存在性）。"""
    if not ref or not isinstance(ref, str):
        return None
    ref = ref.strip()
    if not ref:
        return None
    for base in (_data_creative, _uploads, _assets):
        if not base.exists():
            continue
        p = base / ref
        if p.exists():
            return p
        # 可能是纯 id，无扩展名
        for ext in ("", ".json", ".txt", ".png", ".jpg", ".jpeg", ".webp", ".mp4", ".wav", ".mp3"):
            q = base / f"{ref}{ext}" if ext else base / ref
            if q.exists():
                return q
    return None


def validate_multimodal_references(data: Dict[str, Any]) -> Tuple[bool, List[str]]:
    """
    校验多模态引用。
    返回 (is_valid, missing_refs)。
    """
    missing: List[str] = []
    nodes = data.get("nodes") or []
    for n in nodes:
        d = n.get("data") or {}
        cfg = d.get("config") or {}
        for key in ("image_file_id", "text_file_id", "video_file_id", "audio_file_id",
                    "image_ref", "text_ref", "file_id", "fileId"):
            v = cfg.get(key)
            if not v:
                continue
            refs = [v] if isinstance(v, str) else (v if isinstance(v, (list, tuple)) else [])
            for r in refs:
                if not isinstance(r, str):
                    continue
                if _resolve_ref(r) is None:
                    missing.append(f"node {n.get('id', '?')}.config.{key}={r!r}")
    meta = data.get("metadata") or {}
    cfg = meta.get("config") or {}
    for key in ("text_inputs", "image_inputs", "video_inputs", "audio_inputs", "script_inputs"):
        inp = cfg.get(key)
        if not isinstance(inp, dict):
            continue
        for nid, val in inp.items():
            if not isinstance(val, dict):
                continue
            for fk in ("file_id", "fileId", "file_ref", "content_ref"):
                r = val.get(fk)
                if not r or not isinstance(r, str):
                    continue
                if _resolve_ref(r) is None:
                    missing.append(f"metadata.config.{key}[{nid}].{fk}={r!r}")
    return (len(missing) == 0, missing)
