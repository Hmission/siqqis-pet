"""
N 层任务 ID 继承模型
Task Hierarchy - N-Level ID Inheritance Model

设计原则：
- 任务 ID 通过前缀继承父级，天然可解析出完整血缘链
- 每一层只拆一级，逐层拆分、逐层验证
- 层数不硬编码——由流水线中 task_split 节点的数量决定
- 三套系统共用此模型：画布(设计)、智能体调试中心(验证)、调度台(执行)

ID 格式示例：
  Level 0 (视频任务): TASK-12345678
  Level 1 (场景任务): TASK-12345678_scene_001
  Level 2 (分镜任务): TASK-12345678_scene_001_shot_002
  未来扩展 (章节):   TASK-12345678_chapter_001_scene_003_shot_001
"""

import re
import uuid
import logging
from enum import Enum
from typing import Optional, List, Tuple
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)


# ============================================================
# 层级枚举
# ============================================================

class TaskLevel(str, Enum):
    """
    任务层级。可扩展——新增层级只需加枚举值，
    ID 生成器会自动支持任意深度的继承。
    """
    VIDEO = "video"          # Level 0: 视频任务（根）
    CHAPTER = "chapter"      # Level 1: 章节（长脚本时使用，本期暂不实现拆分）
    SCENE = "scene"          # Level 1/2: 场景（按场拆分）
    SHOT = "shot"            # Level 2/3: 分镜/镜头（按镜头拆分）
    CHARACTER = "character"  # 特殊: 按角色拆分（不在层级链上，平行维度）


# 层级前缀映射：用于 ID 中的缩写
LEVEL_PREFIX_MAP = {
    TaskLevel.VIDEO: "",             # 根任务不加前缀
    TaskLevel.CHAPTER: "ch",
    TaskLevel.SCENE: "sc",
    TaskLevel.SHOT: "sh",
    TaskLevel.CHARACTER: "char",
}

# 反向映射：从 ID 前缀解析层级
PREFIX_LEVEL_MAP = {v: k for k, v in LEVEL_PREFIX_MAP.items() if v}


# ============================================================
# ID 生成与解析
# ============================================================

def generate_root_task_id() -> str:
    """
    生成根任务 ID（Level 0 视频任务）。
    格式: TASK-{8位大写十六进制}
    与调度台 dispatch_client.py 的格式一致。
    """
    return f"TASK-{uuid.uuid4().hex[:8].upper()}"


def generate_child_task_id(
    parent_task_id: str,
    level: TaskLevel,
    index: int,
) -> str:
    """
    根据父任务 ID 生成子任务 ID。

    规则：{parent_task_id}_{level_prefix}_{index:03d}

    示例：
      generate_child_task_id("TASK-12345678", TaskLevel.SCENE, 1)
        → "TASK-12345678_sc_001"
      generate_child_task_id("TASK-12345678_sc_001", TaskLevel.SHOT, 3)
        → "TASK-12345678_sc_001_sh_003"
    """
    prefix = LEVEL_PREFIX_MAP.get(level, level.value)
    if not prefix:
        raise ValueError(f"根任务 (VIDEO) 不能作为子任务生成: level={level}")
    return f"{parent_task_id}_{prefix}_{index:03d}"


def parse_task_id(task_id: str) -> dict:
    """
    解析任务 ID，提取完整的血缘信息。

    返回:
        {
            "task_id": "TASK-12345678_sc_001_sh_003",
            "root_task_id": "TASK-12345678",
            "parent_task_id": "TASK-12345678_sc_001",
            "level": TaskLevel.SHOT,
            "depth": 2,
            "segments": [
                {"level": "sc", "index": 1},
                {"level": "sh", "index": 3},
            ]
        }
    """
    # 根任务: TASK-XXXXXXXX
    root_match = re.match(r'^(TASK-[A-Fa-f0-9]{8})', task_id)
    if not root_match:
        # 非标准 ID（如 proj_xxx 旧格式），尽力解析
        return {
            "task_id": task_id,
            "root_task_id": task_id,
            "parent_task_id": "",
            "level": TaskLevel.VIDEO,
            "depth": 0,
            "segments": [],
        }

    root_id = root_match.group(1)
    remainder = task_id[len(root_id):]

    # 解析后续片段: _prefix_NNN
    segments = []
    pattern = re.compile(r'_([a-z]+)_(\d{3})')
    for m in pattern.finditer(remainder):
        prefix = m.group(1)
        index = int(m.group(2))
        level = PREFIX_LEVEL_MAP.get(prefix, prefix)
        segments.append({"level": prefix, "index": index})

    # 推断当前层级
    if not segments:
        current_level = TaskLevel.VIDEO
    else:
        last_prefix = segments[-1]["level"]
        current_level = PREFIX_LEVEL_MAP.get(last_prefix, TaskLevel.VIDEO)

    # 推断父任务 ID
    if not segments:
        parent_id = ""
    elif len(segments) == 1:
        parent_id = root_id
    else:
        # 去掉最后一段就是父 ID
        last_segment_str = f"_{segments[-1]['level']}_{segments[-1]['index']:03d}"
        parent_id = task_id[: -len(last_segment_str)]

    return {
        "task_id": task_id,
        "root_task_id": root_id,
        "parent_task_id": parent_id,
        "level": current_level,
        "depth": len(segments),
        "segments": segments,
    }


def get_root_task_id(task_id: str) -> str:
    """从任意层级的任务 ID 中提取根任务 ID。"""
    info = parse_task_id(task_id)
    return info["root_task_id"]


def get_parent_task_id(task_id: str) -> str:
    """从任意层级的任务 ID 中提取父任务 ID。根任务返回空字符串。"""
    info = parse_task_id(task_id)
    return info["parent_task_id"]


# ============================================================
# Pydantic 模型（用于结构化传输）
# ============================================================

class HierarchicalTaskInfo(BaseModel):
    """
    层级任务信息 —— 附加在每个子任务上的血缘元数据。
    task_split_executor 输出的每个任务都应携带此结构。
    """
    task_id: str                          # 当前任务 ID
    parent_task_id: str = ""              # 父任务 ID（根任务为空）
    root_task_id: str = ""                # 根任务 ID（永远是 Level 0）
    level: str = "video"                  # 当前层级（TaskLevel 的 value）
    depth: int = 0                        # 深度（0=根, 1=第一层拆分, 2=第二层...）
    level_index: int = 0                  # 在同级中的序号（从 1 开始）
    siblings_count: int = 0               # 同级总数


class TaskHierarchyContext(BaseModel):
    """
    任务层级上下文 —— 在画布/智能体调试中心/调度台之间传递。
    project_context_node 输出此结构，下游节点通过 __context_* 或引脚读取。
    """
    project_name: str = ""                # 项目名称（用户可读）
    project_id: str = ""                  # 项目 ID（自动或手动）
    project_desc: str = ""                # 项目描述（可选）
    root_task_id: str = ""                # 根任务 ID
    current_parent_task_id: str = ""      # 当前层级的父任务 ID（供下一层 task_split 继承）
    current_level: str = "video"          # 当前所在层级
    current_depth: int = 0                # 当前深度
