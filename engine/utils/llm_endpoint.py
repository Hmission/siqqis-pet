"""LLM provider base_url → chat/completions endpoint 的**唯一**归一器。

背景（2026-09-06 评分体检 ADR-0376 L9）：`services/local_llm_client.py` 里
`f\"{BASE.rstrip('/')}/v1/chat/completions\"` 无条件追加 `/v1`，而小脑（cerebellum）
配置里的 base 已经带 `/compatible-mode/v1` → 拼成
`.../compatible-mode/v1/v1/chat/completions` → 恒 404。后果不是崩溃而是**静默降级**：
`daemon/auto_retrospective.py` 的洞察永远拿不到内容，`auto_retrospective_summary`
恒为空串，九链 evolution 的复盘面看起来"在跑"其实没有产出。

同一判据在仓内已被独立写过 4 份（`daemon/llm.py`、`api_gateway/adapters/llm/dashscope.py`、
`scripts/guardian/_guardian_common.py`、`scripts/driver/_driver_parts/_common_driver.py`），
本模块是第 5 份，也是**此后唯一允许的新增引用点**；旧副本收编挂 ADR-0376 L12。
"""

from __future__ import annotations

import re

# 已经是完整 endpoint 或非 chat 类接口的路径段：一律原样返回，不再追加
_PASSTHROUGH_SEGMENTS = ("/chat/completions", "/responses", "/images/", "/contents/", "/embeddings")

_MS_V1_SUFFIX = "/msv1"
_VERSIONED_TAIL = re.compile(r"/v\d+$")
_VERSIONED_MID = re.compile(r"/v\d+/")


def chat_completions_url(base: str) -> str:
    """把 provider base_url 归一成 chat/completions 端点（幂等：对已归一结果再调不变）。

    规则顺序（先特异后通用）：
      1. 空/全斜杠 → 原样返回空串（调用方自己决定降级）
      2. 已含完整 endpoint 或非 chat 接口段 → 原样
      3. `/msv1` 结尾（月系网关私有段）→ 替换为 `/v1/chat/completions`
      4. 以 `/vN` 结尾或路径中含 `/vN/` → 只补 `/chat/completions`（**这条就是防双 `/v1/`**）
      5. 其余纯 host[:port] → 补 `/v1/chat/completions`
    """
    b = (base or "").strip().rstrip("/")
    if not b or b == "http://" or b == "https://":
        return b
    if any(seg in b for seg in _PASSTHROUGH_SEGMENTS):
        return b
    if b.endswith(_MS_V1_SUFFIX):
        return f"{b[: -len(_MS_V1_SUFFIX)]}/v1/chat/completions"
    if _VERSIONED_TAIL.search(b) or _VERSIONED_MID.search(b):
        return f"{b}/chat/completions"
    return f"{b}/v1/chat/completions"
