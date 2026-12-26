"""宿主 hook 落盘器：把宿主事件写成桌宠工作态（<root>/data/runtime/pet_activity.json + 事件流水）。

设计约束（superpowers spec 2026-12-08 §6.1 T0 + 调研建议）：
- 纯标准库、原子写；绝不输出 allow/阻塞决策，只做无害旁观写入。
- 只写白名单字段：platform/state/label/ts。
- 幂等：每次事件覆盖写最新状态；读取侧（activity_reader.js）按 ts ≤ t0_max_age_sec 采信。
- **platform 必须由注册方显式传入**（V21 补）：本脚本同时挂在 Qoder（.qoder/settings.json）
  与 DSH（.dsh/hooks.json）上。V20 改成"按 env 猜宿主"，结果 DSH 的 hook 进程里没有
  DSH_SESSION_ID（宿主启动子进程时是干净环境）→ 又退回兜底 qoder，DSH 的活又被记成 Qoder。
  现在两边注册都带第二个参数（qoder / deepseek），env 只作兜底。
- **事件流水**（V21）：除最新态外，另把每条事件追加到 pet_activity_events.jsonl，
  桌宠小宠的"事件卡"靠它显示最近发生了什么（带时间）。文件超过 events_rotate_lines 行时截断保留尾部。
- **消息日志**（2026-12-17）：把宿主 stdin payload 脱敏摘要追加到
  pet_activity_messages.jsonl（event/message/tool/session/cwd/preview/error），
  用于定位执行链路失败；不改变状态协议，失败绝不影响主流程。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

# 输出根必须显式可覆盖：只靠 __file__ 父级深度会在迁移后静默落错目录
# （同型事故：tools/workshop/run_job.py 的 DEPLOY 派生四路径全断）。env 优先，缺省回退到 hook 自身所在仓根。
_REPO_ROOT = Path(__file__).resolve().parents[2]


def _launcher_env_root() -> str:
    """读桌宠仓 launcher.env 里的 SIQQIS_ACTIVITY_ROOT（与桌宠壳同一份开发接线，单一真源）。

    IDE 拉起 hook 时通常不继承 launcher.env 的环境；缺失该 env 时按本仓接线落地（单发行包默认
    数据根 = <repo>/engine，与 core 及桌宠壳同源），否则小宠看不到活动证据。
    """
    path = _REPO_ROOT / "launcher.env"
    try:
        for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
            s = line.strip()
            if not s or s.startswith("#") or "=" not in s:
                continue
            k, v = s.split("=", 1)
            if k.strip() == "SIQQIS_ACTIVITY_ROOT":
                val = v.strip().strip('"').strip("'").strip()
                if val:
                    return val
    except OSError:
        pass
    return ""


ROOT = Path(os.environ.get("SIQQIS_ACTIVITY_ROOT", "").strip() or _launcher_env_root() or (_REPO_ROOT / "engine"))


def _load_contract() -> dict:
    # 阈值/映射/布局唯一真源 = config/status_contract.json（C4b：writer/reader/前端三方共读，禁硬编码第二份）。
    # 配置随仓走（按 hook 自身位置定位），不随 SIQQIS_ACTIVITY_ROOT 数据根漂移。
    try:
        return json.loads((_REPO_ROOT / "config" / "status_contract.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


_CONTRACT = _load_contract()
_LAYOUT = _CONTRACT.get("activity_root_layout")
_ACTIVITY_FILE = _CONTRACT.get("activity_file")
_EVENTS_FILE = _CONTRACT.get("events_file")
EVENT_STATE = _CONTRACT.get("hook_event_state") or {}
ROTATE_LINES = _CONTRACT.get("events_rotate_lines")
EVENT_TEXT = _CONTRACT.get("event_text") or {
    "SessionStart": "上线了",
    "UserPromptSubmit": "收到指令",
    "PostToolUse": "干活中",
    "Stop": "干完了",
    "PermissionRequest": "等你确认",
    "PostToolUseFailure": "出错了",
    "SessionEnd": "下线了",
}

MESSAGE_SCHEMA = "siqqis.pet.activity_message.v1"
MESSAGE_ROTATE_BYTES = 512 * 1024
MESSAGE_ROTATE_LINES = 600
_SECRET_PATTERNS = (
    (re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{8,}"), "Bearer [REDACTED]"),
    (re.compile(r"\b(?:sk|ghp|gho|ghu|github_pat|xox[baprs])[-_][A-Za-z0-9_-]{8,}\b"), "[REDACTED_KEY]"),
    (re.compile(r"(?i)(api[_-]?key|token|secret|password|passwd|authorization)\s*[:=]\s*[\"']?([^\s\"',;]{4,})"), r"\1=[REDACTED]"),
)

OUT = (ROOT / _LAYOUT / _ACTIVITY_FILE) if (_LAYOUT and _ACTIVITY_FILE) else None
EVENTS = (ROOT / _LAYOUT / _EVENTS_FILE) if (_LAYOUT and _EVENTS_FILE) else None


def _clip(value, limit: int) -> str:
    text = str(value or "").strip()
    if len(text) <= limit:
        return text
    return text[:limit] + "…"


def _redact(value) -> str:
    text = str(value or "")
    for pattern, repl in _SECRET_PATTERNS:
        text = pattern.sub(repl, text)
    return text


def _read_stdin_payload() -> dict:
    try:
        stream = sys.stdin
        if stream is None or stream.isatty():
            return {}
        raw = stream.read()
        if not raw or not raw.strip():
            return {}
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _extract_tool_name(payload: dict) -> str:
    for key in ("tool_name", "toolName"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    tool = payload.get("tool")
    if isinstance(tool, str):
        return tool.strip()
    if isinstance(tool, dict):
        for key in ("name", "tool_name"):
            value = tool.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return ""


def _canonical_tool_input(tool_input) -> str:
    try:
        return json.dumps(tool_input if tool_input is not None else {}, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    except Exception:
        return str(tool_input)


def _call_signature(tool_name: str, tool_input) -> str:
    name = str(tool_name or "").strip().lower()
    if not name:
        return ""
    raw = name + "\n" + _canonical_tool_input(tool_input)
    return hashlib.sha256(raw.encode("utf-8", errors="replace")).hexdigest()[:24]


def _extract_tool_input(payload: dict):
    for key in ("tool_input", "toolInput", "input", "arguments", "params"):
        if key in payload and payload.get(key) is not None:
            return payload.get(key)
    return {}


def _preview_input(tool_input) -> str:
    if isinstance(tool_input, str):
        return tool_input
    if isinstance(tool_input, dict):
        if not tool_input:
            return ""
        for key in ("command", "cmd", "file_path", "path", "query", "pattern", "url", "name"):
            value = tool_input.get(key)
            if isinstance(value, str) and value.strip():
                return value
        summary = {}
        for key, value in tool_input.items():
            if isinstance(value, (str, int, float, bool)) and len(str(value)) <= 160:
                summary[key] = value
            elif isinstance(value, list):
                summary[key] = f"<list:{len(value)}>"
            elif isinstance(value, dict):
                summary[key] = "<dict:" + ",".join(list(value.keys())[:6]) + ">"
        try:
            return json.dumps(summary, ensure_ascii=False, default=str)
        except Exception:
            return str(tool_input)
    if tool_input is None or tool_input == {} or tool_input == []:
        return ""
    try:
        return json.dumps(tool_input, ensure_ascii=False, default=str)
    except Exception:
        return str(tool_input)


def _extract_error(payload: dict) -> str:
    for key in ("error", "error_message", "errorMessage", "tool_error", "failure_reason", "reason", "message"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value
        if isinstance(value, dict) and value:
            try:
                return json.dumps(value, ensure_ascii=False, default=str)
            except Exception:
                return str(value)
    for key in ("tool_response", "toolResponse", "response", "output", "result"):
        value = payload.get(key)
        if isinstance(value, dict):
            for subkey in ("error", "error_message", "errorMessage", "message", "stderr", "content", "text"):
                sub = value.get(subkey)
                if isinstance(sub, str) and sub.strip():
                    return sub
        elif isinstance(value, str) and value.strip():
            return value
    return ""


def _message_path() -> Path:
    if EVENTS is None:
        return _REPO_ROOT / "data" / "runtime" / "pet_activity_messages.jsonl"
    return EVENTS.with_name("pet_activity_messages.jsonl")


def _append_message(record: dict) -> None:
    path = _message_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.stat().st_size > MESSAGE_ROTATE_BYTES:
            keep = path.read_text(encoding="utf-8", errors="replace").splitlines()[-MESSAGE_ROTATE_LINES:]
            path.write_text("\n".join(keep) + ("\n" if keep else ""), encoding="utf-8")
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError:
        pass


def _build_message_record(event: str, platform: str, state: str, stamp: str, payload: dict) -> dict:
    tool_name = _extract_tool_name(payload)
    tool_input = _extract_tool_input(payload)
    signature = _call_signature(tool_name, tool_input) if tool_name else ""
    preview = _clip(_redact(_preview_input(tool_input)), 500)
    error = _clip(_redact(_extract_error(payload)), 800)
    record = {
        "schema": MESSAGE_SCHEMA,
        "ts": stamp,
        "platform": platform,
        "event": event,
        "state": state,
        "message": EVENT_TEXT.get(event, event),
        "is_error": bool(event == "PostToolUseFailure" or payload.get("is_error")),
    }
    if tool_name:
        record["tool"] = _clip(tool_name, 80)
    if signature:
        record["call_signature"] = signature
    for src, dest, limit in (
        ("session_id", "session_id", 80),
        ("sessionId", "session_id", 80),
        ("conversation_id", "session_id", 80),
        ("tool_use_id", "tool_use_id", 80),
        ("toolUseId", "tool_use_id", 80),
        ("cwd", "cwd", 260),
        ("working_dir", "cwd", 260),
    ):
        if dest in record:
            continue
        value = payload.get(src)
        if isinstance(value, str) and value.strip():
            record[dest] = _clip(value, limit)
    duration = payload.get("duration_ms")
    if isinstance(duration, (int, float)) and not isinstance(duration, bool):
        record["duration_ms"] = duration
    if preview:
        record["preview"] = preview
    if error:
        record["error"] = error
    return record


def detect_platform(hint: str = "") -> str:
    """判定这次 hook 是哪个宿主触发的。

    优先级：注册方显式参数 > 显式 env > 宿主特征 env > 兜底 qoder（历史行为）。
    """
    explicit = (hint or "").strip().lower() or str(os.environ.get("SIQQIS_PET_PLATFORM") or "").strip().lower()
    if explicit:
        return explicit
    env = os.environ
    if env.get("DSH_SESSION_ID") or env.get("DSH_HOME") or env.get("DSH_SHELL"):
        return "deepseek"
    if env.get("CURSOR_TRACE_ID") or env.get("CURSOR_AGENT"):
        return "cursor"
    return "qoder"


def _append_event(record: dict) -> None:
    """追加一行事件流水；太大就截断保留尾部（尽力而为，失败不影响主流程）。"""
    if EVENTS is None:
        return
    try:
        EVENTS.parent.mkdir(parents=True, exist_ok=True)
        if EVENTS.exists() and EVENTS.stat().st_size > 256 * 1024 and isinstance(ROTATE_LINES, int) and ROTATE_LINES > 0:
            keep = EVENTS.read_text(encoding="utf-8", errors="replace").splitlines()[-ROTATE_LINES:]
            EVENTS.write_text("\n".join(keep) + "\n", encoding="utf-8")
        with EVENTS.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError:
        pass


def main() -> None:
    event = (sys.argv[1] if len(sys.argv) > 1 else "").strip()
    state = EVENT_STATE.get(event)
    if not state or OUT is None:
        return
    platform = detect_platform(sys.argv[2] if len(sys.argv) > 2 else "")
    stamp = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    hook_payload = _read_stdin_payload()
    payload = {"platform": platform, "state": state, "label": event, "ts": stamp}
    try:
        OUT.parent.mkdir(parents=True, exist_ok=True)
        tmp = OUT.with_name(f"{OUT.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, OUT)
    except OSError:
        pass
    _append_event(payload)
    _append_message(_build_message_record(event, platform, state, stamp, hook_payload))


if __name__ == "__main__":
    main()