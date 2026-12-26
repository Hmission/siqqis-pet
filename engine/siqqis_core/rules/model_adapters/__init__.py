"""多模型 prompt 适配器。每个模型有不同的指令遵循特性，这里做适配。"""

from .base import ModelAdapter, get_adapter

__all__ = ["ModelAdapter", "get_adapter"]
