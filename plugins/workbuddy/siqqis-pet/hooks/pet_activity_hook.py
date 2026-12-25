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
"""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

# 输出根必须显式可覆盖：只靠 __file__ 父级深度会在迁移后静默落错目录
# （同型事故：tools/workshop/run_job.py 的 DEPLOY 派生四路径全断）。env 优先，缺省回退到 hook 自身所在仓根。
_REPO_ROOT = Path(__file__).resolve().parents[2]
ROOT = Path(os.environ.get("SIQQIS_ACTIVITY_ROOT") or _REPO_ROOT)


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

OUT = (ROOT / _LAYOUT / _ACTIVITY_FILE) if (_LAYOUT and _ACTIVITY_FILE) else None
EVENTS = (ROOT / _LAYOUT / _EVENTS_FILE) if (_LAYOUT and _EVENTS_FILE) else None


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
    payload = {"platform": platform, "state": state, "label": event, "ts": stamp}
    try:
        OUT.parent.mkdir(parents=True, exist_ok=True)
        tmp = OUT.with_name(f"{OUT.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, OUT)
    except OSError:
        pass
    _append_event(payload)


if __name__ == "__main__":
    main()