"""Action Safety — 危险命令硬拦截（黑名单）

用途：在执行 shell 命令前检查是否包含危险操作，代码级拦截，不依赖 AI 自觉。
适用：系统级智能体（大王/大致/塔台/导演/管道工）的 Action 执行层。
"""

import re
from typing import Tuple, List

# ── 危险命令黑名单（正则模式 + 人话理由） ──────────────────────────

DANGER_PATTERNS: List[Tuple[str, str]] = [
    # Git 破坏性操作
    (r"git\s+reset\s+--hard", "git reset --hard 会丢失所有未提交更改"),
    (r"git\s+push\s+.*--force", "git push --force 会覆盖远程历史"),
    (r"git\s+push\s+.*-f\b", "git push -f 会覆盖远程历史"),
    (r"git\s+clean\s+-fd", "git clean -fd 会删除未跟踪文件"),
    (r"git\s+checkout\s+--\s+\.", "git checkout -- . 会丢弃所有本地修改"),
    (r"git\s+branch\s+-D\s+main\b", "删除 main 分支是毁灭性操作"),
    (r"git\s+branch\s+-D\s+master\b", "删除 master 分支是毁灭性操作"),

    # 文件系统破坏性操作（Linux/Mac）
    (r"rm\s+-rf\s+/(?!\w)", "rm -rf / 会删除整个文件系统"),
    (r"rm\s+-rf\s+~", "rm -rf ~ 会删除用户主目录"),
    (r"rm\s+-rf\s+\.\s*$", "rm -rf . 会删除当前目录所有内容"),

    # 文件系统破坏性操作（Windows）
    (r"del\s+/[sS]\s+/[qQ]\s+[A-Za-z]:\\", "del /s /q 递归删除整个盘符"),
    (r"rmdir\s+/[sS]\s+/[qQ]\s+[A-Za-z]:\\", "rmdir /s /q 递归删除整个盘符"),
    (r"format\s+[A-Za-z]:", "format 会格式化整个磁盘"),

    # 数据库危险操作
    (r"DROP\s+DATABASE", "DROP DATABASE 会删除整个数据库"),
    (r"TRUNCATE\s+TABLE", "TRUNCATE TABLE 会清空整个表"),

    # 进程/系统危险操作
    (r"kill\s+-9\s+1\b", "kill -9 1 会杀死 init 进程"),
    (r"chmod\s+-R\s+777\s+/(?!\w)", "chmod -R 777 / 会开放整个系统权限"),
    (r">\s*/etc/", "重定向写入 /etc 会覆盖系统配置"),

    # 环境变量清除
    (r"unset\s+PATH\b", "清除 PATH 会导致所有命令不可用"),
]


def check_command_safety(command: str) -> Tuple[bool, str]:
    """检查命令是否安全。

    Returns:
        (is_safe, reason): True=安全；False=危险，reason 说明原因
    """
    if not command or not command.strip():
        return True, ""
    for pattern, reason in DANGER_PATTERNS:
        if re.search(pattern, command, re.IGNORECASE):
            return False, f"🚫 危险命令拦截：{reason}"
    return True, ""


def safe_execute(command: str, executor_fn=None):
    """安全执行命令：先检查黑名单，通过后才执行。

    Args:
        command: 要执行的命令
        executor_fn: 实际执行函数，None 则只检查不执行

    Returns:
        dict: {"allowed": bool, "reason": str, "result": any}
    """
    is_safe, reason = check_command_safety(command)
    if not is_safe:
        return {"allowed": False, "reason": reason, "result": None}

    if executor_fn:
        result = executor_fn(command)
        return {"allowed": True, "reason": "", "result": result}

    return {"allowed": True, "reason": "", "result": None}
