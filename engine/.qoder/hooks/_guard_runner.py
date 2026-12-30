#!/usr/bin/env python
"""WorkBuddy 用户级 hook 守卫执行器 (L3, 2026-08-09).

用户级 hooks 对所有项目生效, 但 SIQQIS 钩子脚本只在母仓/连仓存在。
本守卫从 hook stdin 读 cwd, 检查目标脚本是否存在:
- 存在 (SIQQIS 项目) → 执行目标脚本, 透传 exit code (0/2)
- 不存在 (其他项目) → 静默 exit 0, 不打扰

用法 (在 settings.json hooks command 中):
  python <repo>/.qoder/hooks/_guard_runner.py gate-guard.py

设计: 独立脚本避免 python -c 多层转义 (bash→json→python 引号地狱)。

--- 2026-08-09 修复 (P1-4/P1-5/P1-7/P2-9, 用户钦定: 门禁不挡正常执行) ---
1. P1-4 编码: stdout/stderr 跟随流编码 + errors=replace (2026-08-09 复查修正 —
   宿主 WorkBuddy 用 GBK 解码 hook 输出, 强制 UTF-8 会让 em dash/盒线等字符
   触发宿主 UnicodeDecodeError → 工具调用失败死锁。跟随流编码: 宿主 GBK
   场景输出 GBK 可解, Bash UTF-8 场景输出 UTF-8 可解, 两端自洽)
2. P1-5 逃生文件: .qoder/hooks/.skip-<脚本名> 存在即静默放行
   (AI 无法给 hook 子进程注入 env, 文件标记是唯一可靠的逃生通道)
3. P2-9 payload 规范化: 统一 tool_name/tool_input 字段后透传子 hook,
   消除各 hook 字段名不一致 (tool_name/toolName/name; tool_input/toolInput/arguments)
4. P1-7 SIQQIS_REPO_ROOT: 从 payload.cwd 向上探测仓库根并注入 env,
   子 hook 优先用它解析数据目录, 解决连仓 BASE_DIR 错位
   (母仓作为 fallback, 见各子 hook)
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

HOOKS_DIR = Path(__file__).resolve().parent

# P1-4 (2026-08-09 复查修正): 保持流编码 + errors=replace, 不强制 UTF-8.
# 宿主 GBK 链路下 UTF-8 输出会触发宿主解码崩; replace 让 GBK 没有的字符
# (盒线等) 降级为 '?', 保证"阻断必可读、调用必不崩"。
#
# W8c (2026-10-10 Qoder CN 实测): Qoder CN 给 hook 子进程分配 **pty**（isatty=True），
# 宿主按机器 ANSI 码页(cp936)解码 stderr，旧逻辑在 tty 分支强推 UTF-8 →
# 指南针中文整框乱码（`┌` U+250C 的 UTF-8 字节 E2 95 8C 被当 GBK 读）。
# 故 tty 分支改为跟随机器首选码页（cp936 机器→GBK，UTF-8 机器→UTF-8）；
# **非 tty 管道分支保持原 gbk/replace 不动**，Codex / WorkBuddy / Qoder 国际版零影响。
import locale as _siqqis_locale

for _s in (sys.stdout, sys.stderr):
    try:
        if _s.isatty():
            _pref = (_siqqis_locale.getpreferredencoding(False) or "").lower()
            _enc = "gbk" if _pref in ("cp936", "gbk", "gb2312") else "utf-8"
            _s.reconfigure(encoding=_enc, errors="replace")
        else:
            _s.reconfigure(encoding="gbk", errors="replace")
    except Exception:
        try:
            _s.reconfigure(errors="replace")
        except Exception:
            pass


def _find_repo_root(start: Path) -> Path | None:
    """从 start 向上找含 .qoder/ 或 .git/ 的仓库根 (最多 8 层)。"""
    p = start.resolve()
    for _ in range(8):
        if (p / ".qoder").is_dir() or (p / ".git").is_dir():
            return p
        if p.parent == p:
            return None
        p = p.parent
    return None


def _normalize_payload(raw: str, cwd: str) -> tuple[dict, str]:
    """解析并规范化 hook 事件 payload (P2-9)。

    统一字段:
      tool_name  ← tool_name / toolName / name / tool.name
      tool_input ← tool_input / toolInput / arguments / input / params
    返回 (payload, cwd)。
    """
    payload: dict = {}
    try:
        parsed = json.loads(raw or "{}")
        if isinstance(parsed, dict):
            payload = parsed
    except (json.JSONDecodeError, ValueError):
        pass

    if not isinstance(payload, dict):
        payload = {}

    # 统一 tool_name (顶层 → 嵌套 tool 对象)
    if not payload.get("tool_name"):
        for k in ("toolName", "name"):
            v = payload.get(k)
            if isinstance(v, str) and v:
                payload["tool_name"] = v
                break
        else:
            nested = payload.get("tool") if isinstance(payload.get("tool"), dict) else None
            if nested:
                for k in ("name", "tool_name", "id"):
                    v = nested.get(k)
                    if isinstance(v, str) and v:
                        payload["tool_name"] = v
                        break

    # 统一 tool_input
    if "tool_input" not in payload:
        for k in ("toolInput", "arguments", "input", "params"):
            v = payload.get(k)
            if isinstance(v, (dict, str)):
                payload["tool_input"] = v
                break

    # cwd 解析: payload.cwd 优先, 其次真实 cwd
    pc = payload.get("cwd")
    if isinstance(pc, str) and pc:
        cwd = pc
    if not payload.get("cwd"):
        payload["cwd"] = cwd
    return payload, cwd


def _decode_bytes(data: bytes) -> str:
    """2026-08-10: 双编码试探解码子 hook 输出 (先 UTF-8 后 GBK).

    已修 hook 按 isatty 分流输出 GBK (宿主管道场景); 未修 hook 仍输出
    UTF-8。UTF-8 解码失败再退 GBK, 保证两种来源都不崩不乱码。
    """
    if not data:
        return ""
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        pass
    try:
        return data.decode("gbk", errors="replace")
    except Exception:
        return data.decode("utf-8", errors="replace")


def main() -> int:
    if len(sys.argv) < 2:
        return 0
    script_name = sys.argv[1]
    # 只允许 .py 脚本名, 防路径穿越
    if not script_name.endswith(".py") or "/" in script_name or "\\" in script_name:
        return 0

    # 从 hook stdin 读事件 (含 cwd)
    raw = ""
    try:
        raw = sys.stdin.read()
    except Exception:
        pass
    payload, cwd = _normalize_payload(raw, os.getcwd())

    script = HOOKS_DIR / script_name
    if not script.exists():
        # 非 SIQQIS 项目 (无该钩子) → 静默放行
        return 0

    # P1-5: 逃生文件标记 .skip-<脚本名> 存在 → 静默放行
    stem = script_name[:-3] if script_name.endswith(".py") else script_name
    escape_file = HOOKS_DIR / f".skip-{stem}"
    if escape_file.exists():
        return 0

    # P1-7: 探测所属仓库根, 注入 SIQQIS_REPO_ROOT 供子 hook 解析数据目录
    repo_root = _find_repo_root(Path(cwd))
    env = dict(os.environ)
    if repo_root is not None:
        env["SIQQIS_REPO_ROOT"] = str(repo_root)

    # 透传环境 + 规范化后的事件 payload 执行目标钩子
    # 2026-08-10 根因级收尾 (太极逻辑: 引擎统一治理, 节点不管编码):
    # 所有子 hook 输出都汇聚于此 — 编码在汇聚端统一处理, 不再依赖各
    # hook 自行 reconfigure。bytes 读取 + 先 UTF-8 后 GBK 双编码试探:
    # 未修 hook (UTF-8 输出) 与已修 hook (GBK 输出) 均能正确解码;
    # 再以本进程输出流编码 (宿主管道=GBK) 透传, 宿主侧不再乱码/不崩。
    # input 以 GBK 编码字节传递, 与子 hook 的 stdin 默认编码 (locale) 一致。
    try:
        r = subprocess.run(
            [sys.executable, str(script)],
            input=json.dumps(payload, ensure_ascii=False).encode(
                "gbk", errors="replace"
            ),
            capture_output=True,
            text=False,
            cwd=cwd,
            env=env,
            timeout=float(os.environ.get("SIQQIS_HOOK_TIMEOUT", "20")),
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
        )
    except subprocess.TimeoutExpired:
        return 0
    except Exception:
        return 0

    if r.stdout:
        sys.stdout.write(_decode_bytes(r.stdout))
    if r.stderr:
        sys.stderr.write(_decode_bytes(r.stderr))
    # 只透传 0/2 (放行/阻断), 其他异常码归 0 (fail-open)
    return r.returncode if r.returncode in (0, 2) else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception:
        sys.exit(0)  # fail-open
