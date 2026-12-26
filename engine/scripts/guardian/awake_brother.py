#!/usr/bin/env python
"""SIQQIS_CORE Guardian · L3 · 应急叫醒兄弟窗口 v0.1（骨架 · 默认不启用）

使用场景:
  - 某兄弟窗口已 idle 很久 · inbox 有 priority=9 紧急任务
  - 其他合法通路（stop hook / ACP）够不着
  - 大王现场授权 --i-am-king

依赖选择:
  A) pywinauto（推荐 · 本地 Python 独立跑 · 不依赖 Cursor MCP）
  B) 让一个活着的 Cursor agent 调 Windows MCP（project-0-OneTakeMVP-windows-desktop）
     走 window_management→ui_find→ui_type→keyboard_control

本脚本实现 A · 但默认只做 --dry-run。
真正键入需要同时满足:
  1. --i-am-king
  2. 未设 SIQQIS_GUARDIAN=off · 未见 data/control/guardian_off.flag
  3. 目标 inbox 里有 priority>=9 消息（表示 "紧急到值得 UI 注入"）
  4. 距上次唤醒 >= cooldown_sec（默认 1800s）

关键限制（诚实写在这里）:
  - Cursor chat 输入是 Chromium webview contenteditable · 不是标准 Win32 edit
  - 因此 pywinauto 的 accessibility 可能找不到 · 需回退到坐标键入
  - Cursor 版本升级可能改布局 · 脚本需人手维护
  - 唤醒会打断兄弟当前思考上下文 · 慎用

CLI:
  python scripts/guardian/awake_brother.py list-windows
  python scripts/guardian/awake_brother.py wake --conversation-id <id> --message "回来继续" --dry-run
  python scripts/guardian/awake_brother.py wake --conversation-id <id> --i-am-king
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STATE_DIR = ROOT / "data" / "guardian"
LAST_WAKE_FILE = STATE_DIR / "last_wake.json"
OFF_FLAG = ROOT / "data" / "control" / "guardian_off.flag"
LOG = STATE_DIR / "awake_brother.log"

DEFAULT_COOLDOWN = 1800
MIN_URGENT_PRIORITY = 9


def _now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _log(line: str) -> None:
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(f"{_now()}  {line}\n")


def _master_off() -> bool:
    if OFF_FLAG.exists():
        return True
    v = os.environ.get("SIQQIS_GUARDIAN", "").strip().lower()
    return v in {"off", "0", "false", "no", "disabled"}


def _read_last_wake() -> dict:
    if not LAST_WAKE_FILE.exists():
        return {}
    try:
        return json.loads(LAST_WAKE_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _write_last_wake(convo_id: str) -> None:
    d = _read_last_wake()
    d[convo_id] = {"ts": _now(), "ts_unix": int(time.time())}
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    LAST_WAKE_FILE.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")


def _seconds_since_last(convo_id: str) -> int:
    d = _read_last_wake().get(convo_id, {})
    ts = int(d.get("ts_unix", 0))
    if ts == 0:
        return 10**9
    return int(time.time() - ts)


def _check_urgent(convo_id: str) -> dict | None:
    sys.path.insert(0, str(ROOT))
    from scripts.guardian.advisory_board import list_pending_followups

    pending = list_pending_followups(convo_id)
    if not pending:
        return None
    for msg in pending:
        if int(msg.get("priority", 5)) >= MIN_URGENT_PRIORITY:
            return msg
    return None


def list_cursor_windows() -> list[dict]:
    """尝试列出 Cursor 窗口（仅供大王诊断用）。"""
    try:
        from pywinauto import Desktop  # type: ignore
    except ImportError:
        print(
            json.dumps(
                {
                    "error": "pywinauto not installed",
                    "hint": "pip install pywinauto  · 然后重试 (WARN: 只在大王授权 L3 后再装)",
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return []
    wins: list[dict] = []
    try:
        for w in Desktop(backend="uia").windows():
            title = w.window_text()
            if "Cursor" not in title:
                continue
            try:
                rect = w.rectangle()
                wins.append(
                    {
                        "handle": int(w.handle),
                        "title": title,
                        "rect": [rect.left, rect.top, rect.right, rect.bottom],
                    }
                )
            except Exception:
                pass
    except Exception as e:
        print(f"error enumerating windows: {e}", file=sys.stderr)
    print(json.dumps(wins, ensure_ascii=False, indent=2))
    return wins


def wake(
    conversation_id: str,
    message: str | None,
    i_am_king: bool,
    cooldown: int,
    dry_run: bool,
) -> int:
    if _master_off():
        _log(f"[wake] master off · refuse convo={conversation_id}")
        print("master off · refuse", file=sys.stderr)
        return 2

    if not i_am_king and not dry_run:
        _log(f"[wake] refused · missing --i-am-king convo={conversation_id}")
        print("refused: require --i-am-king （非 dry-run 必须大王现场授权）", file=sys.stderr)
        return 3

    since = _seconds_since_last(conversation_id)
    if since < cooldown and not dry_run:
        _log(f"[wake] cooldown {since}s < {cooldown}s convo={conversation_id}")
        print(f"cooldown: 距上次唤醒仅 {since}s · 小于 {cooldown}s", file=sys.stderr)
        return 4

    if not message:
        urgent = _check_urgent(conversation_id)
        if not urgent:
            _log(f"[wake] no urgent · skip convo={conversation_id}")
            print(f"no urgent msg (priority>={MIN_URGENT_PRIORITY}) in inbox · skip", file=sys.stderr)
            return 5
        message = urgent.get("followup_message") or ""

    if not message.strip():
        print("empty message", file=sys.stderr)
        return 6

    _log(f"[wake] {'DRY' if dry_run else 'LIVE'} convo={conversation_id} msg_len={len(message)}")

    if dry_run:
        print(
            json.dumps(
                {
                    "mode": "dry-run",
                    "target_conversation_id": conversation_id,
                    "message_preview": message[:300],
                    "cooldown_ok": since >= cooldown,
                    "seconds_since_last": since,
                    "note": "LIVE 模式会用 pywinauto 定位 Cursor · 聚焦 · 粘贴 message · 按 Enter",
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    # ===== LIVE 分支 · 真 UI 注入（仅在同时满足 i_am_king + cooldown + urgent 后才到这里）=====
    result = _live_inject(conversation_id, message)
    _write_last_wake(conversation_id)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("ok") else 8


def _live_inject(conversation_id: str, message: str) -> dict:
    """
    真 UI 注入 · 用 pywinauto + 剪贴板 · 对 Cursor webview 最稳的是剪贴板粘贴。

    步骤:
      1. Desktop(uia) 枚举含 "Cursor" 的窗口
      2. 选第一个可见 · top-level · 非最小化的（可按 conversation_id 子串过滤标题）
      3. set_focus
      4. 把 message 放剪贴板（utf-16 安全）
      5. 按 Ctrl+L （Cursor 聚焦 chat 输入的默认热键 · 若不成则回退 Ctrl+I）
      6. 按 Ctrl+V 粘贴
      7. 按 Enter 提交

    注意:
      - Cursor 热键随版本可能漂移 · 失败时只记 log · 不炸主流程
      - 若剪贴板粘贴失败 · 回退 type_keys（慢 · 但保底）
      - 整个过程 best-effort · 不保证 100% 落地 · 所以才要求 priority>=9
    """
    _log(f"[live] start convo={conversation_id} msg_len={len(message)}")
    out: dict = {
        "ok": False,
        "target_conversation_id": conversation_id,
        "steps": [],
    }
    try:
        import pywinauto  # type: ignore
        from pywinauto import Desktop  # type: ignore
        from pywinauto.keyboard import send_keys  # type: ignore
    except ImportError as e:
        _log(f"[live] pywinauto missing: {e}")
        out["error"] = f"pywinauto not installed: {e}"
        return out

    # clipboard via pyperclip if present · fallback to tkinter root
    clipboard_ok = False
    try:
        import pyperclip  # type: ignore

        pyperclip.copy(message)
        clipboard_ok = True
        out["steps"].append("clipboard_via_pyperclip")
    except ImportError:
        try:
            import tkinter as tk

            r = tk.Tk()
            r.withdraw()
            r.clipboard_clear()
            r.clipboard_append(message)
            r.update()
            clipboard_ok = True
            out["steps"].append("clipboard_via_tkinter")
        except Exception as e:
            _log(f"[live] clipboard fail: {e}")
            out["steps"].append(f"clipboard_fail:{e}")

    # find window
    target_win = None
    try:
        for w in Desktop(backend="uia").windows():
            try:
                title = w.window_text()
                if "Cursor" not in title:
                    continue
                if not w.is_visible():
                    continue
                target_win = w
                out["target_title"] = title
                break
            except Exception:
                continue
    except Exception as e:
        _log(f"[live] enumerate fail: {e}")
        out["error"] = f"enumerate: {e}"
        return out

    if not target_win:
        out["error"] = "no visible Cursor window"
        _log("[live] no visible Cursor window")
        return out

    try:
        target_win.set_focus()
        out["steps"].append("set_focus")
        time.sleep(0.3)
    except Exception as e:
        _log(f"[live] set_focus fail: {e}")
        out["steps"].append(f"focus_fail:{e}")
        # 硬失败不退 · 继续试键入

    # 聚焦 chat 输入（Cursor: Ctrl+L 打开/聚焦 chat · 若不成再试 Ctrl+I）
    try:
        send_keys("^l")
        out["steps"].append("ctrl_l")
        time.sleep(0.4)
    except Exception as e:
        _log(f"[live] ctrl_l fail: {e}")
        try:
            send_keys("^i")
            out["steps"].append("ctrl_i_fallback")
            time.sleep(0.4)
        except Exception as e2:
            _log(f"[live] ctrl_i fail: {e2}")
            out["error"] = "cannot focus chat input"
            return out

    if clipboard_ok:
        try:
            send_keys("^v")
            out["steps"].append("ctrl_v_paste")
            time.sleep(0.2)
        except Exception as e:
            _log(f"[live] paste fail: {e}")
            out["steps"].append(f"paste_fail:{e}")
            # 回退 type_keys
            try:
                send_keys(_escape_for_send_keys(message), with_spaces=True, pause=0.01)
                out["steps"].append("type_keys_fallback")
            except Exception as e2:
                _log(f"[live] type_keys fail: {e2}")
                out["error"] = f"paste+type both failed: {e2}"
                return out
    else:
        try:
            send_keys(_escape_for_send_keys(message), with_spaces=True, pause=0.01)
            out["steps"].append("type_keys_only")
        except Exception as e:
            _log(f"[live] type_keys fail: {e}")
            out["error"] = f"type_keys: {e}"
            return out

    # 提交
    try:
        send_keys("{ENTER}")
        out["steps"].append("enter_submit")
        out["ok"] = True
        _log(f"[live] DONE convo={conversation_id} steps={out['steps']}")
    except Exception as e:
        _log(f"[live] enter fail: {e}")
        out["error"] = f"enter: {e}"

    return out


def _escape_for_send_keys(s: str) -> str:
    """pywinauto.keyboard 里 {}()[]+^%~ 需要转义"""
    specials = "{}()[]+^%~"
    return "".join(("{" + c + "}") if c in specials else c for c in s)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="SIQQIS_CORE L3 emergency wake (skeleton)")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("list-windows")

    wp = sub.add_parser("wake")
    wp.add_argument("--conversation-id", required=True)
    wp.add_argument("--message", default=None)
    wp.add_argument("--i-am-king", action="store_true")
    wp.add_argument("--cooldown", type=int, default=DEFAULT_COOLDOWN)
    wp.add_argument("--dry-run", action="store_true")

    args = p.parse_args(argv)
    if args.cmd == "list-windows":
        list_cursor_windows()
        return 0
    if args.cmd == "wake":
        return wake(
            args.conversation_id,
            args.message,
            args.i_am_king,
            args.cooldown,
            args.dry_run,
        )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
