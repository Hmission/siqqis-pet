"""节点级输入验证协议 — 管道免疫系统"""
from typing import Protocol, Union


class ValidateInputsProtocol(Protocol):
    @classmethod
    def validate_inputs(cls, **kwargs) -> Union[bool, str]:
        """返回 True 表示通过，返回 str 表示错误消息"""
        ...
