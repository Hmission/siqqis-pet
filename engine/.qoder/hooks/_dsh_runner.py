#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
#GT _dsh_runner | DSH 桥接适配层：payload 归一 + 工具名映射 + 批量/单发执行守卫 | ADR-0399
  SSOT: docs/platform/GOVERNANCE_IRON_RULES_GT_SSOT.md · .dsh/README.md
  铁律: 宿主中立（守卫=CC 方言共享体，本层只适配不治理）| fail-open（绝不把宿主拖死）
  入口: DSH 桥接（@deepseek-ai/dsh-hooks-claude-code）→ 出口: 守卫 stdout/exit 2 · data/runtime/dsh_hook_{entry,audit}.jsonl
  测试: tests/hooks/test_dsh_runner_batch.py

DSH hook 适配执行器（2026-12-08 Qoder→DSH 钩子移植 · 2026-12-09 批量模式）。

经 DSH profile 的 @deepseek-ai/dsh-hooks-claude-code 桥接插件注册，
把 DSH 桥接的 Claude Code 方言 payload 适配给 Qoder 守卫脚本。

用法（hooks.json command）:
  <python.exe> <repo>/.qoder/hooks/_dsh_runner.py <目标脚本>.py              # 单个
  <python.exe> <repo>/.qoder/hooks/_dsh_runner.py --batch --budget 20 a.py b.py  # 批量

批量模式存在的原因（2026-12-09 实测）:
  桥接 lib/index.js:172 是 `for group / for hook / await runHook(...)` —— 严格串行，
  且每个钩子都新起一条  shell→python 进程链。实测本窗 10.65 个钩子/工具调用、
  串行 6.74s/调用，其中约 400ms/钩子是桥接+进程启动成本，与治理逻辑无关。
  把同 matcher 组的多个守卫收进一次调用，可以把 N 次进程链降到 1 次。
  守卫脚本本体零改动（仍是 CC 方言：stdin JSON → exit 0/2）。

职责（全部 fail-open，绝不崩溃阻断宿主；设计同 _guard_runner.py）:
  1. 工作区定界: cwd 向上探不到含 .qoder/ 或 .git/ 的仓库根 → 静默放行
     （SIQQIS 守卫只在 SIQQIS 系仓库生效，其他工作区零打扰）
  2. 工具名映射: DSH 工具名 → Qoder 工具名（pwsh→Bash、subagent→Task、
     web_search→WebSearch…），子脚本按 Qoder 工具名判定，本体零改动
  3. 输入归一: web_search queries[]→query；subagent 补 subagent_type
  4. 逃生文件: .qoder/hooks/.skip-<脚本词干> 存在 → 静默放行（P1-5 同机制）
  5. 输出适配（DSH 桥接 codec 语义）:
     - 子 exit 2 → 透传 exit 2 + stderr（桥接映射为阻断原因，模型可见）
     - UserPromptSubmit: Qoder 的 {"permission","agent_message"} 或纯文本
       → 包装 hookSpecificOutput.additionalContext（桥接不识别 agent_message，
       也不消费纯 stdout 上下文）
     - PostToolUse: _CONTEXT_WRAP_POST 名单内脚本 → stdout+stderr 包装为
       additionalContext；其余脚本输出仅留痕（桥接 stderrSummary）
     - SessionStart: 结构化 JSON 透传，纯文本不包装（登记类钩子无需上下文）
  6. 编码: 子 stdin GBK（子进程 locale 解码），子输出 bytes 按 utf-8→gbk
     双试探解码，本执行器 stdout/stderr 强制 UTF-8（DSH 桥接 Node 按 UTF-8 解）
  7. 宿主身份（2026-12-09）: 给子进程注入 SIQQIS_HOST=dsh / SIQQIS_HOST_SESSION，
     宿主身份由桥接层声明，守卫不猜；供 host_session_anchor 落账。

批量执行模式:
  SIQQIS_DSH_BATCH_MODE=inline（默认）同进程 runpy 执行，进程量 N→1；
  任一守卫出现"非 SystemExit 的异常"→ 该守卫自动回退 subprocess 重跑一次
  （语义以子进程为准），并在审计里留 note=fallback。
  SIQQIS_DSH_BATCH_MODE=proc 强制全部走 subprocess（排查用，语义与单发完全一致）。
  总预算 --budget 秒（默认 20）: 超出则剩余守卫跳过并审计 note=budget，
  保证不把宿主钩子调用拖过桥接 timeout。

逃生口: SIQQIS_SKIP_DSH_HOOK=1 环境变量；SIQQIS_HOOK_TIMEOUT 覆盖单子超时（默认 20s）。
"""
from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import time
from pathlib import Path

HOOKS_DIR = Path(__file__).resolve().parent

# DSH 桥接（Node）按 UTF-8 解码钩子输出 → 本执行器强制 UTF-8。
# 与 _guard_runner 的"跟随流编码"不同：那边宿主是 GBK 解码，这边是 Node UTF-8。
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

if os.environ.get("SIQQIS_SKIP_DSH_HOOK") == "1":
    sys.exit(0)

HOST_KIND = "dsh"

# ── 工具名映射: DSH → Qoder（子脚本按 Qoder 名判定） ──
_TOOL_MAP = {
    "pwsh": "Bash",
    "bash": "Bash",
    "read": "Read",
    "write": "Write",
    "edit": "Edit",
    "grep": "Grep",
    "glob": "Glob",
    "skill": "Skill",
    "subagent": "Task",
    "subagent_fork": "Task",
    "web_search": "WebSearch",
    "web_fetch": "WebFetch",
    "present": "Present",
    "ask_user_question": "AskUserQuestion",
    "todo_write": "TodoWrite",
}

# PostToolUse 输出包装为模型可见上下文的脚本名单。
# 不包装: search-depth-guard.py（每次工具调用的统计输出，包装会刷屏浪费 token；
# 其配额阻断职责已由 PreToolUse 的 search-depth-precheck.py 承担）。
_CONTEXT_WRAP_POST = frozenset({
    "gt-selfdesc-guard.py",
    "post-edit-lint-hint.py",
    "engine-worker-stale-guard.py",
    "semantic-tripwire-guard.py",
    "pitfall-inject-guard.py",
    "ast-trim-guard.py",
})

# ── UserPromptSubmit 节奏差异修正（2026-12-09 实测） ──
# Qoder：UserPromptSubmit = 一条用户消息触发一次。
# DSH：它随 agent 每一步的 inbox claim 触发（实测 8 步 8 次，每组 2 钩子共 16 次），
#      于是"记忆召回"这种回合级注入每步重刷一遍（zero-shot-inject 单次 ~900ms、
#      输出完全一致）。宿主节奏差异 → 在适配层收敛，守卫本体不动。
# 只节流贵且幂等的那几个；pet_activity 这类廉价状态钩子照常每步跑。
# TTL 取 600s 是因为真正的边界是「回合」而不是时间：DSH 的 Stop 钩子会在回合结束时
# 调 dsh_chain_probe.py --reset-up-throttle 清掉标记 → 下一回合第一条消息必然注入。
# 时间 TTL 只是兜底（Stop 没触发时最多 10 分钟内自愈）。
_UP_THROTTLE_SCRIPTS = frozenset({"zero-shot-inject.py"})
UP_THROTTLE_S = float(os.environ.get("SIQQIS_DSH_UP_THROTTLE_S", "600"))
UP_THROTTLE_STATE = HOOKS_DIR.parent.parent / "data" / "runtime" / "dsh_up_throttle.json"


def _up_throttle_should_skip(session_id: str, script: str) -> bool:
    if script not in _UP_THROTTLE_SCRIPTS or UP_THROTTLE_S <= 0 or not session_id:
        return False
    try:
        data = json.loads(UP_THROTTLE_STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if not isinstance(data, dict):
        return False
    last = data.get(f"{session_id}:{script}")
    if not isinstance(last, (int, float)):
        return False
    return (time.time() - float(last)) < UP_THROTTLE_S


def _up_throttle_mark(session_id: str, script: str) -> None:
    if script not in _UP_THROTTLE_SCRIPTS or not session_id:
        return
    try:
        try:
            data = json.loads(UP_THROTTLE_STATE.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                data = {}
        except (OSError, ValueError):
            data = {}
        now = time.time()
        # 只保留最近 1 小时，防无界增长
        data = {k: v for k, v in data.items() if isinstance(v, (int, float)) and now - v < 3600}
        data[f"{session_id}:{script}"] = now
        UP_THROTTLE_STATE.parent.mkdir(parents=True, exist_ok=True)
        tmp = str(UP_THROTTLE_STATE) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f)
        os.replace(tmp, UP_THROTTLE_STATE)
    except OSError:
        pass


# ────────────────────────────────────────────────────────── 基础工具


def _decode(data: bytes) -> str:
    """双编码试探解码（同 _guard_runner: 先 UTF-8 后 GBK）。"""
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


def _find_repo_root(start: Path) -> Path | None:
    """从 start 向上找 SIQQIS 系仓库根（最多 8 层）。

    判据（2026-12-08 收紧）: 有 .git/ 或有 .qoder/hooks/ 才算。
    家目录 <用户目录>\\.qoder 只是 Qoder 用户级残留（无 hooks/），
    不算仓库根 → 非 SIQQIS 工作区零打扰；连仓（<连仓实例> 有 .git+.qoder/hooks）照常生效。
    """
    try:
        p = start.resolve()
    except OSError:
        return None
    for _ in range(8):
        if (p / ".git").is_dir() or (p / ".qoder" / "hooks").is_dir():
            return p
        if p.parent == p:
            return None
        p = p.parent
    return None


def _wrap_context(event: str, text: str) -> str:
    """包装为桥接 codec 识别的 hookSpecificOutput.additionalContext JSON。"""
    return json.dumps(
        {"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}},
        ensure_ascii=False,
    )


def _audit(repo_root: Path | None, record: dict) -> None:
    """钩子调用审计（宿主侧证据，不依赖 DSH 的 Zstd 会话日志）。

    落 data/runtime/dsh_hook_audit.jsonl，每行一条；fail-open。
    重启后验证钩子是否真在跑：看此文件是否有新鲜条目。
    """
    try:
        root = repo_root if repo_root is not None else _find_repo_root(HOOKS_DIR)
        if root is None:
            return
        log_dir = root / "data" / "runtime"
        log_dir.mkdir(parents=True, exist_ok=True)
        from datetime import datetime
        record["ts"] = datetime.now().astimezone().isoformat(timespec="seconds")
        with open(log_dir / "dsh_hook_audit.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _entry_log(scripts: list[str], argv: list[str]) -> None:
    """入口即留痕（2026-12-09）: 证明桥接确实调用了 runner，与后续逻辑无关。"""
    try:
        entry_dir = HOOKS_DIR.parent.parent / "data" / "runtime"
        entry_dir.mkdir(parents=True, exist_ok=True)
        from datetime import datetime as _dt
        with open(entry_dir / "dsh_hook_entry.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": _dt.now().astimezone().isoformat(timespec="seconds"),
                                "script": scripts[0] if len(scripts) == 1 else f"batch:{len(scripts)}",
                                "scripts": scripts if len(scripts) > 1 else None,
                                "argv": argv}, ensure_ascii=False) + "\n")
    except Exception:
        pass


# ────────────────────────────────────────────────────────── payload 准备


def _load_payload() -> tuple[dict, str]:
    raw = ""
    try:
        raw = sys.stdin.read()
    except Exception:
        pass
    payload: dict = {}
    try:
        parsed = json.loads(raw or "{}")
        if isinstance(parsed, dict):
            payload = parsed
    except (json.JSONDecodeError, ValueError):
        pass
    return payload, raw


def _prepare(payload: dict) -> tuple[dict, str, Path | None]:
    """cwd 定界 + 工具名映射 + 输入归一。返回 (payload, cwd, repo_root)。"""
    # 窗口身份注入（2026-12-09 复查）：batch inline 用同进程 runpy，走不到 _child_env，
    # 子守卫读不到 SIQQIS_HOST_SESSION 就回退 DWS_SESSION（用户级共享）→ 任一窗锚一次全桶免检。
    # 这里把 payload 的会话 id 注入本进程环境，inline/proc 两条路径口径一致。
    _sid = payload.get("session_id")
    if isinstance(_sid, str) and _sid.strip() and not os.environ.get("SIQQIS_HOST_SESSION"):
        os.environ["SIQQIS_HOST_SESSION"] = _sid.strip()
    # 工作目录解析（2026-12-09 修复）:
    # DSH 桥接的 payload 只有 session_id/transcript_path/hook_event_name/tool_name/
    # tool_input/tool_use_id —— **没有 cwd**（见 lib/index.js::base）。直接
    # os.getcwd() 会拿到 DSH 安装目录，定界必然失败 → 全部静默放行（实测踩坑）。
    # 顺序: payload.cwd → env SIQQIS_REPO_ROOT → 本文件祖先推断（.qoder/hooks 的祖父）。
    cwd = payload.get("cwd") if isinstance(payload.get("cwd"), str) and payload.get("cwd") else ""
    if not cwd:
        cwd = os.environ.get("SIQQIS_REPO_ROOT", "")
    if not cwd:
        cwd = str(HOOKS_DIR.parent.parent)
    payload["cwd"] = cwd

    tn_raw = payload.get("tool_name")
    tn_raw = tn_raw if isinstance(tn_raw, str) else ""
    payload["tool_name"] = _TOOL_MAP.get(tn_raw.lower(), tn_raw)
    ti = payload.get("tool_input")
    if isinstance(ti, dict):
        tn_low = tn_raw.lower()
        if tn_low == "web_search":
            qs = ti.get("queries")
            if isinstance(qs, list) and not ti.get("query"):
                ti["query"] = "\n".join(str(q) for q in qs)
        if tn_low in ("subagent", "subagent_fork"):
            ti.setdefault("subagent_type", "general-purpose")
        payload["tool_input"] = ti
    if not payload.get("cwd"):
        payload["cwd"] = cwd
    return payload, cwd, _find_repo_root(Path(cwd))


def _child_env(repo_root: Path, payload: dict) -> dict:
    env = dict(os.environ)
    env["SIQQIS_REPO_ROOT"] = str(repo_root)
    # 宿主身份由桥接层声明，不让守卫猜（2026-12-09 P0-B）
    env["SIQQIS_HOST"] = HOST_KIND
    sid = payload.get("session_id")
    if isinstance(sid, str) and sid:
        env["SIQQIS_HOST_SESSION"] = sid
    return env


def _escape_audit(script_name: str, state: str, meta: dict) -> None:
    """受控逃生留痕：谁、哪个守卫、什么原因、何时到期（ADR-0421 §7）。"""
    try:
        rec = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "guard": script_name[:-3] if script_name.endswith(".py") else script_name,
            "state": state,
            "reason": (meta or {}).get("reason"),
            "by": (meta or {}).get("by"),
            "expires_at": (meta or {}).get("expires_at"),
        }
        log = HOOKS_DIR.parents[1] / "data" / "runtime" / "escape_audit.jsonl"
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _escape_meta(marker: Path) -> dict:
    """读取逃生标记。必须是带 expires_at 的 JSON；空文件/纯文本（旧格式）一律视为已过期。"""
    try:
        raw = marker.read_text(encoding="utf-8").strip()
    except OSError:
        return {}
    if not raw:
        return {}
    try:
        meta = json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        return {}
    if not isinstance(meta, dict):
        return {}
    try:
        meta["_expires"] = float(meta.get("expires_at") or 0)
    except (TypeError, ValueError):
        return {}
    return meta


def _skipped(script_name: str) -> bool:
    """受控逃生：TTL 到期自动失效、每次使用留痕并出声；无 TTL 的旧标记直接退役。"""
    stem = script_name[:-3]
    marker = HOOKS_DIR / f".skip-{stem}"
    if not marker.exists():
        return False
    meta = _escape_meta(marker)
    now = time.time()
    if not meta or meta.get("_expires", 0) <= now:
        try:
            marker.unlink()
        except OSError:
            pass
        _escape_audit(script_name, "expired", meta)
        try:
            sys.stderr.write(f"[escape] {stem} 逃生标记已过期/无效，已自动退役\n")
        except Exception:
            pass
        return False
    _escape_audit(script_name, "active", meta)
    try:
        mins = max(0, int((meta["_expires"] - now) / 60))
        sys.stderr.write(
            f"[escape] {stem} 因受控逃生口放行，剩余 {mins} 分钟（reason={meta.get('reason') or '-'}）\n"
        )
    except Exception:
        pass
    return True


# ────────────────────────────────────────────────────────── 单守卫执行


def _run_proc(script: Path, payload: dict, repo_root: Path, cwd: str,
              timeout: float) -> tuple[int, str, str]:
    """子进程执行（语义基准）。"""
    try:
        r = subprocess.run(
            [sys.executable, str(script)],
            input=json.dumps(payload, ensure_ascii=False).encode("gbk", errors="replace"),
            capture_output=True,
            text=False,
            cwd=cwd,
            env=_child_env(repo_root, payload),
            timeout=timeout,
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
        )
    except subprocess.TimeoutExpired:
        return -1, "", "timeout"
    except Exception as exc:  # noqa: BLE001 - fail-open
        return -1, "", f"spawn error: {exc}"
    return r.returncode, _decode(r.stdout), _decode(r.stderr)


class _Capture(io.TextIOBase):
    """可被 reconfigure 的 stdout/stderr 替身（守卫常用 reconfigure 改编码）。"""

    def __init__(self) -> None:
        self._parts: list[str] = []

    def write(self, s: str) -> int:  # type: ignore[override]
        self._parts.append(s)
        return len(s)

    def flush(self) -> None:
        return None

    def reconfigure(self, **_kwargs) -> None:  # noqa: D401 - 兼容垫片
        return None

    @property
    def encoding(self) -> str:  # type: ignore[override]
        return "utf-8"

    def getvalue(self) -> str:
        return "".join(self._parts)


class _StdinShim(io.TextIOBase):
    """守卫按 sys.stdin.read() 取 payload；同时兼容 .buffer.read()。"""

    def __init__(self, text: str) -> None:
        self._data = text.encode("utf-8", errors="replace")
        self._pos = 0

    def _take(self, size: int) -> bytes:
        if size is None or size < 0:
            chunk = self._data[self._pos:]
        else:
            chunk = self._data[self._pos:self._pos + size]
        self._pos += len(chunk)
        return chunk

    def read(self, size: int = -1) -> str:  # type: ignore[override]
        return self._take(size).decode("utf-8", errors="replace")

    def readline(self, size: int = -1) -> str:  # type: ignore[override]
        chunk = self._take(size)
        nl = chunk.find(b"\n")
        if nl >= 0:
            rest = chunk[nl + 1:]
            self._pos -= len(rest)
            chunk = chunk[:nl + 1]
        return chunk.decode("utf-8", errors="replace")

    @property
    def buffer(self):  # noqa: ANN201 - 兼容垫片
        shim = self

        class _Buf:
            def read(self, size: int = -1) -> bytes:
                return shim._take(size)

            def readline(self, size: int = -1) -> bytes:  # pragma: no cover
                return shim._take(size)

        return _Buf()


def _run_inline(script: Path, payload_text: str, repo_root: Path, cwd: str,
                session_id: str) -> tuple[int, str, str]:
    """同进程 runpy 执行（省掉一次解释器启动）。

    隔离手段: 每次执行重置 argv/stdin/stdout/stderr、工作目录与环境变量快照，
    防止守卫之间互相污染。非 SystemExit 异常 → 返回 rc=-99 由调用方回退子进程。
    """
    import runpy  # noqa: PLC0415 - 仅批量 inline 模式需要

    old_argv, old_stdin = sys.argv, sys.stdin
    old_out, old_err = sys.stdout, sys.stderr
    try:
        old_cwd: str | None = os.getcwd()
    except OSError:  # pragma: no cover
        old_cwd = None
    env_snapshot = dict(os.environ)
    out, err = _Capture(), _Capture()
    rc = 0
    try:
        try:
            os.chdir(cwd)
        except OSError:
            pass
        child_env = _child_env(repo_root, {"session_id": session_id})
        os.environ.clear()
        os.environ.update({k: str(v) for k, v in child_env.items()})
        sys.argv = [str(script)]
        sys.stdin = _StdinShim(payload_text)
        sys.stdout, sys.stderr = out, err
        try:
            runpy.run_path(str(script), run_name="__main__")
        except SystemExit as exc:
            code = exc.code
            rc = code if isinstance(code, int) else (0 if code is None else 1)
        except BaseException:  # noqa: BLE001 - 交给调用方回退子进程
            rc = -99
    finally:
        sys.argv, sys.stdin = old_argv, old_stdin
        sys.stdout, sys.stderr = old_out, old_err
        if old_cwd is not None:
            try:
                os.chdir(old_cwd)
            except OSError:
                pass
        os.environ.clear()
        os.environ.update(env_snapshot)
    return rc, out.getvalue(), err.getvalue()


def _run_guard(script_name: str, payload: dict, payload_text: str, repo_root: Path,
               cwd: str, mode: str, timeout: float) -> tuple[int, str, str]:
    script = HOOKS_DIR / script_name
    if not script.exists():
        return 0, "", ""
    if _skipped(script_name):
        _audit(repo_root, {"skip": "escape", "script": script_name})
        return 0, "", ""

    if mode == "inline":
        sid = payload.get("session_id")
        sid = sid if isinstance(sid, str) else ""
        rc, out, err = _run_inline(script, payload_text, repo_root, cwd, sid)
        if rc != -99:
            return rc, out, err
        # 守卫不是 import 安全的 → 以子进程为准重跑一次，语义不打折
        rc, out, err = _run_proc(script, payload, repo_root, cwd, timeout)
        _audit(repo_root, {"note": "fallback_proc", "script": script_name, "rc": rc})
        return rc, out, err
    return _run_proc(script, payload, repo_root, cwd, timeout)


# ────────────────────────────────────────────────────────── 输出适配


def _context_text(script_name: str, out: str, err: str, event: str) -> str:
    """把单个守卫输出按事件语义折算成 additionalContext 文本（无则空串）。"""
    out = out.strip()
    err = err.strip()
    if event == "UserPromptSubmit":
        if out.startswith("{"):
            try:
                parsed = json.loads(out)
                if isinstance(parsed, dict):
                    if "hookSpecificOutput" in parsed:
                        ctx = parsed.get("hookSpecificOutput") or {}
                        if isinstance(ctx, dict) and isinstance(ctx.get("additionalContext"), str):
                            return ctx["additionalContext"]
                        return ""
                    am = parsed.get("agent_message")
                    if isinstance(am, str) and am.strip():
                        return am
            except Exception:
                pass
        return "\n".join(x for x in (out, err) if x)
    if event == "PostToolUse":
        if out.startswith("{") and "hookSpecificOutput" in out:
            try:
                parsed = json.loads(out)
                ctx = (parsed.get("hookSpecificOutput") or {}) if isinstance(parsed, dict) else {}
                return ctx.get("additionalContext") if isinstance(ctx.get("additionalContext"), str) else ""
            except Exception:
                return ""
        if script_name in _CONTEXT_WRAP_POST:
            return "\n".join(x for x in (out, err) if x)
    return ""


def _emit(event: str, results: list[tuple[str, int, str, str]]) -> int:
    """把整批结果折算成桥接可消费的输出；返回进程退出码。"""
    blocked = [r for r in results if r[1] == 2]
    if blocked:
        err = "\n".join(x for x in (r[3].strip() for r in blocked) if x)
        reason = err or "blocked by SIQQIS guard"
        if event == "PreToolUse":
            # 2026-12-09 实测（两次复现）：桥接经 shell 执行钩子命令时 **exit code 2 会丢失**，
            # 守卫明明 BLOCKED（审计 rc=2）却没拦住工具 —— 门禁"表面在工作、实际全放行"。
            # 改用协议支持的 hookSpecificOutput.permissionDecision=deny（仅在 exit 0 时
            # 解析 stdout），不依赖退出码传递，阻断可靠。
            sys.stdout.write(json.dumps({
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "deny",
                    "permissionDecisionReason": reason,
                }
            }, ensure_ascii=False))
            return 0
        if err:
            sys.stderr.write(err)
        return 2

    if event == "UserPromptSubmit":
        texts = [t for t in (_context_text(s, o, e, event) for s, rc, o, e in results) if t.strip()]
        if len(texts) == 1 and texts[0].lstrip().startswith("{"):
            sys.stdout.write(texts[0])  # 已是桥接格式 → 透传
            return 0
        merged = "\n".join(texts).strip()
        if merged:
            sys.stdout.write(_wrap_context("UserPromptSubmit", merged))
        return 0

    if event == "PostToolUse":
        texts = [t for t in (_context_text(s, o, e, event) for s, rc, o, e in results) if t.strip()]
        merged = "\n".join(texts).strip()
        if merged:
            sys.stdout.write(_wrap_context("PostToolUse", merged))
        return 0

    if event == "SessionStart":
        for _s, _rc, o, _e in results:
            if o.strip().startswith("{"):
                sys.stdout.write(o.strip())  # 结构化输出透传（首个即可）
                return 0
        return 0

    # PreToolUse / Stop / 未知事件: exit 0 放行, 输出留痕即可
    return 0


# ────────────────────────────────────────────────────────── 入口


def _normalize_scripts(argv: list[str]) -> list[str]:
    out: list[str] = []
    for name in argv:
        # 只允许 .py 脚本名, 防路径穿越（同 _guard_runner）
        if name.endswith(".py") and "/" not in name and "\\" not in name:
            out.append(name)
    return out


def main() -> int:
    argv = [a for a in sys.argv[1:] if not a.startswith("--")]
    if "--batch" in sys.argv:
        # 解析 --budget N
        budget = 20.0
        for i, token in enumerate(sys.argv):
            if token == "--budget" and i + 1 < len(sys.argv):
                try:
                    budget = float(sys.argv[i + 1])
                except ValueError:
                    pass
        scripts = [a for a in argv]
        # --budget 的值可能被 _normalize_scripts 过滤掉，安全
        scripts = _normalize_scripts(scripts)
    else:
        budget = 0.0
        scripts = _normalize_scripts(argv[:1])

    if not scripts:
        return 0

    _entry_log(scripts, sys.argv[1:])

    payload, raw = _load_payload()
    payload, cwd, repo_root = _prepare(payload)

    if repo_root is None:
        # 定界失败也留一条审计，避免再次"静默失守"不可见
        _audit(None, {"skip": "scope", "script": scripts[0] if len(scripts) == 1 else f"batch:{len(scripts)}", "cwd": cwd})
        return 0

    event_raw = payload.get("hook_event_name")
    event = event_raw if isinstance(event_raw, str) else ""
    tn_raw = payload.get("tool_name") or ""

    per_timeout = float(os.environ.get("SIQQIS_HOOK_TIMEOUT", "20"))
    # 2026-12-09 安全回退：inline 同进程模式存在「从第 2 个守卫起读不到 payload →
    # 静默放行」的缺陷（实测 nginx+nssm 组合 inline 放行 / proc 阻断），
    # 会让门禁表面有审计记录却不拦截。默认必须为 proc，正确性优先。
    # 待 inline 的 stdin 隔离缺陷修复并加回归测试后，再经 SIQQIS_DSH_BATCH_MODE=inline 显式启用。
    mode = os.environ.get("SIQQIS_DSH_BATCH_MODE", "proc").strip().lower()
    if len(scripts) == 1:
        # 单发保持 2026-12-08 的既有语义（子进程），批量才走同进程
        mode = "proc"

    started = time.monotonic()
    results: list[tuple[str, int, str, str]] = []
    sid = payload.get("session_id")
    sid = sid if isinstance(sid, str) else ""
    # 2026-12-09 实测修正：inline 必须吃**映射后**的 payload。
    # 此前传的是 stdin 原文（tool_name 仍是 pwsh），而 proc 模式传的是映射后的
    # {tool_name: Bash} —— 于是同一批守卫在两种模式下看到的工具名不同：
    # nssm-guard 等按 Qoder 名（Bash）判定，碰到原文的 "pwsh" 直接跳过 → 静默放行。
    # 实测对照：`nssm status foo` 单发 rc=2、批量 proc rc=2、批量 inline 修前 rc=0（漏检）。
    payload_text = json.dumps(payload, ensure_ascii=False)
    for script_name in scripts:
        remaining = (budget - (time.monotonic() - started)) if budget else per_timeout
        if budget and remaining <= 0.5:
            _audit(repo_root, {"event": event, "tool": tn_raw, "script": script_name,
                               "rc": -2, "note": "budget"})
            continue
        if event == "UserPromptSubmit" and _up_throttle_should_skip(sid, script_name):
            _audit(repo_root, {"event": event, "tool": tn_raw, "script": script_name,
                               "rc": 0, "note": "up_throttle"})
            continue
        rc, out, err = _run_guard(script_name, payload, payload_text, repo_root, cwd, mode,
                                  min(per_timeout, remaining) if budget else per_timeout)
        _audit(repo_root, {"event": event, "tool": tn_raw, "script": script_name, "rc": rc})
        if event == "UserPromptSubmit" and rc == 0:
            _up_throttle_mark(sid, script_name)
        results.append((script_name, rc, out, err))
        if rc == 2 and len(scripts) > 1:
            # 已达阻断结论；其余守卫仍跑（PostToolUse 观察者语义），但不再累加上下文
            pass

    if not results:
        return 0

    # 非 0/2 的失败码一律 fail-open（同单发语义）
    normalized = [(s, (0 if rc not in (0, 2) else rc), o, e) for s, rc, o, e in results]
    return _emit(event, normalized)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception:
        sys.exit(0)  # fail-open