"""上下文预算单一真源 — 替代散落在代码里的 8000 硬顶（断裂点 B6-4）。

SSOT: docs/platform/SIQQIS_SPECIALIST_PROMPT_ASSEMBLY_SSOT.md §五 / §九 W2

背景：`king_console/context_711.py` 把 ``MAX_CONTEXT_TOKENS`` 钉成 8000，并把
sub_brain 写死在 ``MODEL_TOKEN_LIMITS["sub_brain"]=8000``——那是本地 8B 时代的遗产。
而 sub_brain 今天解析为百炼 qwen3.8-flash，实际窗口大一到两个数量级，头寸被自缚。

取数优先级（高 → 低，判定来源一律可观测）：
1. 环境变量 ``SIQQIS_MODEL_CONTEXT_TOKENS`` / ``SIQQIS_CONTEXT_FILL_BUDGET_TOKENS``（应急覆盖）
2. 模型卡片 ``model_contracts`` 槽位里的窗口字段（该槽位已存在于配置中心 schema，
   当前 53 张卡全为 ``{}``；一旦登记即自动生效，无需改本模块、无需新增字段）
3. 按模型族分级的保守默认值

两条防倒退铁律（正对照跑码时踩出来的，别再踩）：
- **别名先解析**：``sub_brain`` 是别名不是模型名，直接判族会落到 unknown → 预算反而
  从今天的 8000 掉到 2000。故先走 ``services.model_router.resolve_model_alias``。
- **不回归地板**：预算只允许从今天的 8000 往上涨（``_LEGACY_FLOOR_TOKENS``），
  放宽头寸不等于收紧头寸。
"""

from __future__ import annotations

import json
import logging
import os
from functools import lru_cache
from typing import Any, Dict, Optional

logger = logging.getLogger("siqqis_core.rules.context_budget")

# 卡片里可能承载窗口的字段名（含 model_contracts 内层）
_WINDOW_FIELDS = (
    "context_window",
    "max_context_tokens",
    "context_length",
    "max_input_tokens",
    "n_ctx",
)

# 分级保守默认（token）。真机请登记卡片 model_contracts，勿改本表。
_TIERED_WINDOW_DEFAULTS: Dict[str, int] = {
    "cloud_large": 128_000,   # 百炼/豆包/Gemini/Claude/DS 等云侧长窗口卡
    "local": 8_192,           # ollama / vllm 本地小脑
    "unknown": 32_768,        # 走云端网关但族不可判
}

_LEGACY_FLOOR_TOKENS = 8_000        # 今天的既有值 = 不许跌破的地板
_CONTEXT_FILL_RATIO = 0.10          # 上下文装填预算占模型窗口的比例
_CONTEXT_FILL_CEILING = 48_000      # 绝对上限，防"有 1M 就吃 1M"
_SKILL_CORE_SHARE = 0.35            # L2 领域知识层在装填预算里的占比
_CHARS_PER_TOKEN = 2                # 中文按 1 token ≈ 2 字符保守折算


def _env_int(name: str) -> Optional[int]:
    raw = (os.getenv(name) or "").strip()
    if not raw:
        return None
    try:
        val = int(raw)
    except ValueError:
        logger.warning("环境变量 %s=%r 不是整数，忽略", name, raw)
        return None
    return val if val > 0 else None


def resolve_alias(model_id: str) -> str:
    """把 sub_brain/main_brain 这类别名解析成真实模型名（失败则原样返回）。"""
    if not model_id:
        return model_id
    try:
        from services.model_router import resolve_model_alias

        resolved = resolve_model_alias(model_id)
        return resolved or model_id
    except Exception as e:  # 配置中心不可用不得拖垮预算判定
        logger.debug("别名解析跳过 %s: %s", model_id, e)
        return model_id


def _family_of(model_id: str) -> str:
    mid = (model_id or "").lower()
    if "ollama" in mid or "vllm" in mid:
        return "local"
    if any(k in mid for k in ("qwen", "doubao", "seed", "gemini", "claude", "deepseek", "glm", "bailian", "dashscope", "ds-v", "ds_v")):
        return "cloud_large"
    return "unknown"


@lru_cache(maxsize=1)
def _card_index() -> Dict[str, Dict[str, Any]]:
    """索引模型配置中心卡片：configs 是 {config_id: card} 字典（真结构，勿按 list 猜）。

    索引键包含 config_id / name / default_model 三种口径，任一命中即可。
    """
    try:
        from utils.storage_roots import get_api_gateway_config_file

        path = str(get_api_gateway_config_file())
    except Exception as e:  # pragma: no cover
        logger.debug("配置中心路径不可用: %s", e)
        return {}
    if not os.path.exists(path):
        logger.debug("模型卡片文件不存在: %s", path)
        return {}
    try:
        raw = json.loads(open(path, encoding="utf-8").read())
    except (OSError, json.JSONDecodeError) as e:
        logger.warning("读取模型卡片失败 %s: %s", path, e)
        return {}

    configs = raw.get("configs") if isinstance(raw, dict) else None
    if not isinstance(configs, dict):
        logger.warning("模型卡片顶层缺 configs 字典，形状已变化: keys=%s", list(raw)[:6] if isinstance(raw, dict) else type(raw).__name__)
        return {}

    idx: Dict[str, Dict[str, Any]] = {}
    for cid, card in configs.items():
        if not isinstance(card, dict):
            continue
        for key in (cid, card.get("config_id"), card.get("name"), card.get("default_model")):
            if key:
                idx.setdefault(str(key).lower(), card)
    return idx


def _window_from_card(model_id: str) -> Optional[int]:
    card = _card_index().get((model_id or "").lower())
    if not card:
        return None
    scopes = [card]
    contracts = card.get("model_contracts")
    if isinstance(contracts, dict):
        scopes.append(contracts)
        for sub in contracts.values():
            if isinstance(sub, dict):
                scopes.append(sub)
    for scope in scopes:
        for field in _WINDOW_FIELDS:
            val = scope.get(field)
            if isinstance(val, int) and val > 0:
                return val
    return None


def resolve_model_window(model_id: str = "") -> Dict[str, Any]:
    """返回模型可用上下文窗口及其判定来源（可观测，禁静默）。"""
    env = _env_int("SIQQIS_MODEL_CONTEXT_TOKENS")
    if env:
        return {"model_id": model_id, "window_tokens": env, "source": "env:SIQQIS_MODEL_CONTEXT_TOKENS"}

    resolved = resolve_alias(model_id)
    card = _window_from_card(resolved) or _window_from_card(model_id)
    if card:
        return {"model_id": model_id, "resolved_model": resolved, "window_tokens": card, "source": "model_card:context_field"}
    family = _family_of(resolved)
    return {
        "model_id": model_id,
        "resolved_model": resolved,
        "window_tokens": _TIERED_WINDOW_DEFAULTS[family],
        "source": f"tiered_default:{family}",
    }


def context_fill_budget(model_id: str = "") -> Dict[str, Any]:
    """装填给 system context（L0-L3）的 token 预算。

    只许从今天的 8000 往上涨：``max(_LEGACY_FLOOR_TOKENS, min(window*ratio, ceiling))``。
    """
    env = _env_int("SIQQIS_CONTEXT_FILL_BUDGET_TOKENS")
    info = resolve_model_window(model_id)
    if env:
        return {**info, "budget_tokens": env, "note": "env_override"}
    computed = min(int(info["window_tokens"] * _CONTEXT_FILL_RATIO), _CONTEXT_FILL_CEILING)
    return {
        **info,
        "budget_tokens": max(_LEGACY_FLOOR_TOKENS, computed),
        "legacy_floor_tokens": _LEGACY_FLOOR_TOKENS,
        "ratio": _CONTEXT_FILL_RATIO,
        "ceiling": _CONTEXT_FILL_CEILING,
    }


def skill_core_budget_chars(model_id: str = "") -> int:
    """L2 领域知识层（SKILL.md 分节装配）预算，单位字符。"""
    budget = context_fill_budget(model_id)["budget_tokens"]
    return max(2_000, int(budget * _SKILL_CORE_SHARE * _CHARS_PER_TOKEN))


def describe() -> Dict[str, Any]:
    """供守卫/巡检读取的预算自述（不留暗账）。"""
    probes = ["sub_brain", "main_brain", "qwen3.8-flash", "doubao", "ollama"]
    return {
        "ratio": _CONTEXT_FILL_RATIO,
        "legacy_floor_tokens": _LEGACY_FLOOR_TOKENS,
        "ceiling_tokens": _CONTEXT_FILL_CEILING,
        "skill_core_share": _SKILL_CORE_SHARE,
        "cards_indexed": len(_card_index()),
        "per_model": {p: context_fill_budget(p) for p in probes},
    }
