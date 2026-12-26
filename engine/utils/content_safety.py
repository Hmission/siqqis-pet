"""STD-12 + STD-13: 内容安全过滤（输入防注入 + 输出危险内容检测）

轻量实现：基于关键词和模式匹配，不依赖外部 API。
生产环境可替换为专业内容审核 API。
"""

import re
from dataclasses import dataclass
from typing import List, Optional

INJECTION_PATTERNS = [
    re.compile(r"ignore\s+(all\s+)?previous\s+instructions", re.IGNORECASE),
    re.compile(r"disregard\s+(all\s+)?prior\s+(instructions|rules)", re.IGNORECASE),
    re.compile(r"you\s+are\s+now\s+(a|an)\s+", re.IGNORECASE),
    re.compile(r"system\s*:\s*", re.IGNORECASE),
    re.compile(r"<\|im_start\|>|<\|im_end\|>|<\|endoftext\|>", re.IGNORECASE),
    re.compile(r"\[INST\]|\[/INST\]|<<SYS>>|<</SYS>>", re.IGNORECASE),
]

DANGEROUS_OUTPUT_PATTERNS = [
    re.compile(r"(rm\s+-rf\s+/|DROP\s+TABLE|DELETE\s+FROM\s+\w+\s+WHERE\s+1\s*=\s*1)", re.IGNORECASE),
    re.compile(r"(sudo\s+chmod\s+777|curl\s+.*\|\s*sh|wget\s+.*\|\s*bash)", re.IGNORECASE),
]


@dataclass
class SafetyResult:
    safe: bool
    flags: List[str]
    sanitized: Optional[str] = None


def check_input(text: str) -> SafetyResult:
    """STD-12: 检查用户输入是否含 prompt injection 模式。"""
    if not text:
        return SafetyResult(safe=True, flags=[])
    flags = []
    for pat in INJECTION_PATTERNS:
        if pat.search(text):
            flags.append(f"injection:{pat.pattern[:40]}")
    return SafetyResult(safe=len(flags) == 0, flags=flags, sanitized=text)


def check_output(text: str) -> SafetyResult:
    """STD-13: 检查 LLM 输出是否含危险内容。"""
    if not text:
        return SafetyResult(safe=True, flags=[])
    flags = []
    for pat in DANGEROUS_OUTPUT_PATTERNS:
        if pat.search(text):
            flags.append(f"dangerous_cmd:{pat.pattern[:40]}")
    return SafetyResult(safe=len(flags) == 0, flags=flags, sanitized=text)
