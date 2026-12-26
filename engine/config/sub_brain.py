"""
副脑（Sub-Brain）与小脑（Cerebellum）配置单一源。

- 副脑：qwen3.8-flash（阿里云百炼 DashScope，2026-09-07 ADR-0378 双脑统一；config_id=dashscope_1788522576959）
- 小脑：qwen3.8-flash（阿里云百炼 DashScope，2026-09-04 大王定调；config_id=dashscope_1788522576959）

2026-09-07 ADR-0378：人格横评 v1.2 榜 qwen3.8-flash 98±0.6★ 登顶 + credits 倍率最低(0.04x vs max 0.2x)，
大王定调双脑统一到 qwen3.8-flash。旧副脑卡 qwen3.8-max(dashscope_1788522542342) 可经 SIQQIS_SUB_BRAIN_* 环境变量回退。

所有需要调用「副脑 / 小脑」的模块统一从此 import，禁止散落硬编码模型名。

修改前置条件:
- 改模型路由前先确认 services/local_llm_client.py 与 services/model_router.py 的调用面
- 涉及凭证时只声明 config_id / endpoint，不写入或打印 secret

修改约束:
- 临时切换只改 SIQQIS_SUB_BRAIN_TASK_BACKEND，不改 SUB_BRAIN_CONFIG_ID 语义
- 模型升级通过 SIQQIS_SUB_BRAIN_*/SIQQIS_CEREBELLUM_* 覆盖，不在业务调用处硬编码
"""

from __future__ import annotations

import os

# ── 副脑（qwen3.8-flash · 百炼 DashScope · 2026-09-07 ADR-0378 双脑统一）──
SUB_BRAIN_MODEL = os.environ.get(
    "SIQQIS_SUB_BRAIN_MODEL",
    "deepseek-v4.1-flash",  # W24（大王令）：副脑/心跳统一切 V4.1-Flash
)

SUB_BRAIN_CONFIG_ID = os.environ.get(
    "SIQQIS_SUB_BRAIN_CONFIG_ID",
    "dashscope_1789791881836",  # 2026-09-07 统一 flash；旧副脑卡 qwen3.8-max=dashscope_1788522542342（env 可回退）  # W24: V4.1-Flash 条目
)

SUB_BRAIN_BASE_URL = os.environ.get(
    "SIQQIS_SUB_BRAIN_BASE_URL",
    # 2026-09-05 P2: 公共域 dashscope.aliyuncs.com 对业务空间 key 必 401（铁律 8.2 实证），
    # 真实调用走配置中心卡片；此处默认值仅供 diag 工具展示形态，指向配套专属域。
    "https://dashscope.aliyuncs.com/compatible-mode/v1",  # W24: 公共域（现网 key 配套）
)

SUB_BRAIN_TIMEOUT = int(os.environ.get(
    "SIQQIS_SUB_BRAIN_TIMEOUT",
    "30",
))

SUB_BRAIN_DISPLAY_NAME = "副脑"
SUB_BRAIN_SHORT_TAG = "sub_brain"

# 策略（2026-09-07 ADR-0378）：双脑统一 qwen3.8-flash；副脑任务仍归位 SUB_BRAIN_TASK_BACKEND=sub_brain（现指向 flash）。
# 如需临时回退旧副脑卡 qwen3.8-max，用 SIQQIS_SUB_BRAIN_CONFIG_ID=dashscope_1788522542342 + SIQQIS_SUB_BRAIN_MODEL=qwen3.8-max 覆盖。
SUB_BRAIN_TASK_BACKEND = os.environ.get(
    "SIQQIS_SUB_BRAIN_TASK_BACKEND",
    "sub_brain",
).strip().lower()

SUB_BRAIN_UPGRADE_TARGET = os.environ.get(
    "SIQQIS_SUB_BRAIN_UPGRADE_TARGET",
    "Qwen3.8",
)

# ── 小脑（qwen3.8-flash · 百炼 DashScope）────────────────────────────────
# 2026-09-04: 大王定调，小脑从 DeepSeek V4 Flash 切换到 qwen3.8-flash（旧卡 api.deepseek 余额不足 402）。
# 旧值可通过 SIQQIS_CEREBELLUM_* 环境变量回退。
CEREBELLUM_MODEL = os.environ.get(
    "SIQQIS_CEREBELLUM_MODEL",
    "deepseek-v4.1-flash",  # W24（大王令）：副脑/心跳统一切 V4.1-Flash
)

CEREBELLUM_CONFIG_ID = os.environ.get(
    "SIQQIS_CEREBELLUM_CONFIG_ID",
    "dashscope_1789791881836",  # 配置中心 qwen3.8-flash；旧值 deepseek_1778054316788（DeepSeek V4 Flash）  # W24: V4.1-Flash 条目
)

CEREBELLUM_BASE_URL = os.environ.get(
    "SIQQIS_CEREBELLUM_BASE_URL",
    # 同 SUB_BRAIN_BASE_URL：业务空间 key 必须配套专属域（铁律 8.2）
    "https://dashscope.aliyuncs.com/compatible-mode/v1",  # W24: 公共域（现网 key 配套）
)

CEREBELLUM_TIMEOUT = int(os.environ.get(
    "SIQQIS_CEREBELLUM_TIMEOUT",
    "30",
))

CEREBELLUM_DISPLAY_NAME = "小脑 deepseek-v4.1-flash"
CEREBELLUM_SHORT_TAG = "cerebellum_deepseek_v41_flash"  # W24
