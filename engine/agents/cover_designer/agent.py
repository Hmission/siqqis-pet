"""
封面设计智能体。

从一句创编脚本中提取封面参数，填充 HTML 模板，调用通用渲染器生成透明 PNG。

输入: WENLU 脚本 JSON（含 shots、title、style_description）
输出: MediaAsset（透明通道 PNG）
"""

from __future__ import annotations

import hashlib
import logging
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional

from services.html_to_png_renderer import render_html_to_png
from utils.storage_paths import (
    ASSET_STATUS_PENDING,
    ASSET_TYPE_IMAGE,
    ensure_execution_asset_dirs,
    get_execution_assets_by_type,
)

logger = logging.getLogger(__name__)

# ── 封面 HTML 模板 ──────────────────────────────────────────────

_COVER_TEMPLATES: Dict[str, str] = {}

_TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"


def _load_template(name: str) -> str:
    if name in _COVER_TEMPLATES:
        return _COVER_TEMPLATES[name]
    path = _TEMPLATES_DIR / f"{name}.html"
    if path.is_file():
        _COVER_TEMPLATES[name] = path.read_text(encoding="utf-8")
    else:
        logger.warning(f"[cover_designer] 模板不存在: {name}，使用内置默认模板")
        _COVER_TEMPLATES[name] = _DEFAULT_TEMPLATE
    return _COVER_TEMPLATES[name]


_DEFAULT_TEMPLATE = """<div class="cover-root" style="
  width:{width}px;height:{height}px;
  display:flex;align-items:center;justify-content:center;
  flex-direction:column;
  font-family:'PingFang SC','Microsoft YaHei','Noto Sans SC',sans-serif;
">
  <h1 class="cover-title" style="
    font-size:{title_size}px;color:{title_color};
    text-shadow:0 3px 16px rgba(0,0,0,0.55);
    margin:0;text-align:center;max-width:85%;
    font-weight:800;letter-spacing:2px;
  ">{title_text}</h1>
  <p class="cover-subtitle" style="
    font-size:{subtitle_size}px;color:{subtitle_color};
    margin-top:20px;opacity:0.9;text-align:center;max-width:70%;
    font-weight:400;
  ">{subtitle_text}</p>
</div>"""


def _build_cover_html(
    template_id: str,
    params: Dict[str, Any],
    width: int = 1920,
    height: int = 1080,
) -> str:
    """填充 HTML 模板。"""
    template = _load_template(template_id)
    filled = template.format(
        width=width,
        height=height,
        **{k: str(v) for k, v in params.items()},
    )
    return filled


# ── 封面参数提取（LLM） ─────────────────────────────────────────

_COVER_PARAMS_PROMPT = """你是一个视频封面设计师。根据以下视频脚本，提取封面设计参数。

脚本内容：
{script_summary}

请以 JSON 格式返回封面参数（只返回 JSON，不要其他文字）：
{{
  "title_text": "视频主标题（不超过15字）",
  "subtitle_text": "副标题或一句话简介（不超过30字）",
  "title_size": 72,
  "subtitle_size": 32,
  "title_color": "#ffffff",
  "subtitle_color": "rgba(255,255,255,0.85)",
  "template_id": "title_center"
}}

可选 template_id: title_center, title_bottom, minimal_badge"""


async def _extract_cover_params_via_llm(
    script_data: Dict[str, Any],
) -> Dict[str, Any]:
    """通过 LLM 从脚本中提取封面参数。"""
    try:
        from agents.executors.llm_executor import LLMExecutor

        shots = script_data.get("shots", [])
        title = script_data.get("title", "")
        style = script_data.get("style_description", "")
        shot_summaries = []
        for shot in shots[:5]:
            narration = (shot.get("narration") or shot.get("narration_text") or "")[:80]
            if narration:
                shot_summaries.append(narration)

        script_summary = f"标题: {title}\n风格: {style}\n分镜摘要:\n" + "\n".join(
            f"- {s}" for s in shot_summaries
        ) if shot_summaries else f"标题: {title}\n风格: {style}"

        executor = LLMExecutor()
        result = await executor.call_llm(
            prompt=_COVER_PARAMS_PROMPT.format(script_summary=script_summary),
            response_format="json_object",
        )

        import json
        params = json.loads(result) if isinstance(result, str) else result
        return {
            "title_text": str(params.get("title_text", title or "视频标题")),
            "subtitle_text": str(params.get("subtitle_text", style or "")),
            "title_size": int(params.get("title_size", 72)),
            "subtitle_size": int(params.get("subtitle_size", 32)),
            "title_color": str(params.get("title_color", "#ffffff")),
            "subtitle_color": str(params.get("subtitle_color", "rgba(255,255,255,0.85)")),
            "template_id": str(params.get("template_id", "title_center")),
        }
    except Exception as e:
        logger.warning(f"[cover_designer] LLM 提取封面参数失败: {e}，使用启发式默认值")
        return _heuristic_cover_params(script_data)


def _heuristic_cover_params(script_data: Dict[str, Any]) -> Dict[str, Any]:
    """启发式封面参数（LLM 不可用时的后备）。"""
    title = str(script_data.get("title") or "视频标题")
    style = str(script_data.get("style_description") or "")
    return {
        "title_text": title[:15],
        "subtitle_text": style[:30],
        "title_size": 72,
        "subtitle_size": 32,
        "title_color": "#ffffff",
        "subtitle_color": "rgba(255,255,255,0.85)",
        "template_id": "title_center",
    }


# ── 主流程 ──────────────────────────────────────────────────────


async def generate_cover_png(
    script_data: Dict[str, Any],
    execution_id: str = "",
    node_id: str = "cover_designer",
    *,
    template_id: str = "title_center",
    width: int = 1920,
    height: int = 1080,
) -> Dict[str, Any]:
    """从脚本生成封面透明 PNG，注册为 MediaAsset。

    Returns:
        {"ok": True, "asset_id": "...", "asset_url": "...", "params": {...}}
    """
    if not execution_id:
        import uuid
        execution_id = f"cover-{uuid.uuid4().hex[:8]}"

    # 1. 提取参数
    params = await _extract_cover_params_via_llm(script_data)
    effective_template = params.pop("template_id", template_id)

    # 2. 渲染 HTML
    html = _build_cover_html(effective_template, params, width, height)

    # 3. 渲染 PNG
    png_bytes = await render_html_to_png(
        html_markup=html,
        styles="",
        width=width,
        height=height,
        transparent=True,
    )

    # 4. 注册为 asset
    ensure_execution_asset_dirs(execution_id)
    file_hash = hashlib.sha256(png_bytes).hexdigest()[:12]
    timestamp = datetime.utcnow().strftime("%Y%m%dT%H%M%S")
    asset_id = f"cover_{timestamp}_{file_hash}"
    filename = f"{asset_id}.png"

    out_dir = get_execution_assets_by_type(execution_id, ASSET_STATUS_PENDING, ASSET_TYPE_IMAGE)
    out_path = out_dir / filename
    out_path.write_bytes(png_bytes)

    asset_url = f"/api/creative/cover/preview/{asset_id}"

    logger.info(
        "[cover_designer] 封面生成完成 asset_id=%s size=%d template=%s",
        asset_id, len(png_bytes), effective_template,
    )

    return {
        "ok": True,
        "asset_id": asset_id,
        "asset_url": asset_url,
        "file_path": str(out_path),
        "file_size": len(png_bytes),
        "template_id": effective_template,
        "params": params,
        "width": width,
        "height": height,
    }
