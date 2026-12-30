#!/usr/bin/env python
"""Qoder UserPromptSubmit hook - Bootstrap policy injection + 潜意识动态注入.

Ported from .cursor/hooks/zero-shot-inject.py for Qoder native hooks.
ADR-0146.

v2 (2026-06-26): 新增潜意识动态注入 — 每轮从 subconscious.mdc
提取 pulse/emotion/specialist 数据注入 agent_message。
解决 "潜意识做了但 Qoder 不消费" 的断裂问题。

Qoder adaptation notes:
- Cursor version injected bootstrap text via agent_message on first tool call.
- Qoder already auto-injects AGENTS.md every turn, so the bootstrap context
  is largely redundant. This hook serves as:
  1. Session tracker (first prompt marker)
  2. 潜意识动态注入 (pulse/emotion/specialist/phase per turn)
  3. Observability/audit trail

Since Qoder's AGENTS.md provides the identity + rules + pointers that Cursor's
zero-shot-inject had to compose dynamically, this hook is primarily an
observability/audit trail + subconscious injector.

Registered as UserPromptSubmit hook (not PreToolUse) since it fires on
the user's first message, not on a specific tool call.
"""
from __future__ import annotations

import json
import os
import sys
import time
# Windows 管道/PowerShell 重定向下 stdout 回落 GBK，打印 ✅/❌/🔒/↔ 等字符即 UnicodeEncodeError；
# 本脚本判成败只信退出码 → 崩溃会把全绿伪装成失败（家规先例: safe_stage.py / hook_health.py /
# check_code_norms.py）。自含导入 + 异常不抛：补保护绝不反碎宿主脚本。
try:
    import sys as _siqqis_guard_sys
    for _siqqis_guard_s in (_siqqis_guard_sys.stdout, _siqqis_guard_sys.stderr):
        if hasattr(_siqqis_guard_s, "reconfigure"):
            _siqqis_guard_s.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
MANIFEST_FILE = os.path.join(BASE_DIR, "config", "context_bootstrap_manifest.json")

# P0-1: Known pitfall auto-inject (ADR-0247)
# 2026-09-09 修静默降级：旧写法只靠 `sys.path[0]=脚本目录` 这一偶然成立，任何其他加载方式
# （被导入/管道启动/不同 cwd）都会静默退化成空壳——“已知坑”长期不出现且无人发现。
# 现显式把 hook 目录入路，并把导入失败原因记下来供下一轮出声。
_HOOKS_DIR = os.path.dirname(os.path.abspath(__file__))
if _HOOKS_DIR not in sys.path:
    sys.path.insert(0, _HOOKS_DIR)
PITFALL_IMPORT_ERROR = ""
try:
    from pitfall_matcher import match_pitfalls
except ImportError as _e:
    def match_pitfalls(_q):
        return []

    PITFALL_IMPORT_ERROR = f"{type(_e).__name__}: {_e}"
MARKER_DIR = os.path.join(BASE_DIR, "data", "session_context")
MARKER_FILE = os.path.join(MARKER_DIR, ".zero_shot_injected_session_qoder")
BREACH_LOG = os.path.join(BASE_DIR, "logs", "zero_shot_breach.jsonl")
MARKER_TTL_S = 7 * 86400  # 窗标记存活 7 天（防单文件无界增长）


def _session_id(event: dict | None = None) -> str:
    """Session identity priority:
    1) Event stdin session_id / trace_id / conversation_id
    2) DWS_SESSION env
    3) Day-granularity fallback
    """
    if isinstance(event, dict):
        for key in ("session_id", "sessionId", "conversation_id", "conversationId",
                     "trace_id", "traceId", "turn_id", "turnId"):
            v = event.get(key)
            if isinstance(v, str) and v.strip():
                return v.strip()
        meta = event.get("meta") or event.get("context") or {}
        if isinstance(meta, dict):
            for key in ("session_id", "sessionId", "conversation_id", "trace_id"):
                v = meta.get(key)
                if isinstance(v, str) and v.strip():
                    return v.strip()
    env = os.environ.get("DWS_SESSION")
    if env:
        return env
    return "day:" + time.strftime("%Y%m%d", time.gmtime())


def _already_injected(session: str) -> bool:
    """本窗是否已标记过首轮。

    2026-09-09 修跨窗互踩：旧格式单文件只存一个 session 字符串，多窗并发时后写的窗
    会把前写的顶掉 → 前窗被误判“未首投”反复重注，后窗可能被判“已首投”漏注。
    现改为 {session: ts} 字典，窗与窗不再互斥。
    读失败与空态同形是已登记坑（read-fail==empty overwrite）：不可读时一律拒写。
    """
    hit, _, _ = _lookup_marker(session)
    return hit


def _lookup_marker(session: str) -> tuple[bool, dict, bool]:
    if not os.path.exists(MARKER_FILE):
        return False, {}, True
    try:
        with open(MARKER_FILE, "r", encoding="utf-8") as f:
            raw = f.read().strip()
    except OSError as e:
        _log_breach(session, f"marker_unreadable:{type(e).__name__}")
        return False, {}, False  # 拒写，不得清空他窗标记
    if not raw:
        return False, {}, True
    if raw.startswith("{"):
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as e:
            _log_breach(session, f"marker_unparsable:{type(e).__name__}")
            return False, {}, False
        if not isinstance(data, dict):
            _log_breach(session, "marker_shape_invalid")
            return False, {}, False
        now = time.time()
        data = {k: v for k, v in data.items() if isinstance(v, (int, float)) and now - v < MARKER_TTL_S}
        return session in data, data, True
    # 旧格式（裸 session 字符串）：读成单键表，下次写入自动升级为新形
    return raw == session, {raw: time.time()}, True


def _mark(session: str) -> None:
    hit, markers, writable = _lookup_marker(session)
    if not writable:
        return  # 宁可不记，也不能覆盖写坏真源
    if hit:
        return
    markers[session] = time.time()
    try:
        os.makedirs(MARKER_DIR, exist_ok=True)
        tmp = MARKER_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(markers, f, ensure_ascii=False)
        os.replace(tmp, MARKER_FILE)  # 原子替，避免并发下读到半截 JSON
    except OSError:
        pass


def _log_breach(session: str, reason: str) -> None:
    try:
        os.makedirs(os.path.dirname(BREACH_LOG), exist_ok=True)
        with open(BREACH_LOG, "a", encoding="utf-8") as f:
            f.write(
                json.dumps(
                    {
                        "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                        "session": session,
                        "reason": reason,
                        "host": "qoder",
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
    except OSError:
        pass



def _resolve_subconscious_paths(session: str = "") -> list:
    """潜意识本体候选序：本窗分片 > 生命体桶分片 > 主文件。

    身份模型（2026-12-09 · DSH 宿主实测修正）：
      不同宿主的 `DWS_SESSION` 语义不同 ——
        · Qoder CN：profile 继承、**每窗一个** → 桶 == 窗，候选①②等价；
        · DSH：用户级环境变量、**全窗同桶** → 桶 = 这具「生命体」，窗 = host session_id。
      所以「按窗隔离」在 DSH 的正确含义是「按生命体隔离」：身体窗口读自己的生命体状态
      不是跳窗，**不读才是真的断链**。

    2026-09-09 拆兜底的原始理由仍然成立：不能"跟随主文件指针"去读一个来源不明的 sid
    （那才是真正的跳窗）。这里新增的候选②是**本进程自己的 DWS_SESSION**，来源确定，
    不是指针跟随。实测（本窗 cbf661be）：传窗口 id → 空态告警；传桶 a08c5df2 →
    读到 `pulse [v.0.86…] 心跳 OK`，而写手 17:38 还在更新 —— 说明心智一直在写，
    只是身体拿错了钥匙。
    """
    rules = os.path.join(BASE_DIR, "ide", "rules")
    main = os.path.join(rules, "subconscious.mdc")
    out = []
    sid = (session or "").replace(":", "_").replace("/", "_")
    if sid:
        out.append(os.path.join(rules, f"subconscious_{sid}.mdc"))
    bucket = (os.environ.get("DWS_SESSION", "") or "").strip().replace(":", "_").replace("/", "_")
    if bucket and bucket != sid:
        out.append(os.path.join(rules, f"subconscious_{bucket}.mdc"))
    out.append(main)
    return out


def _read_subconscious_pulse(session: str = "") -> str:
    """v2: Read subconscious pulse data.

    2026-09-09 补诚实标：该文件由周期链写，一旦停摆就会把陈旧状态当“现在”注入
    （实测本仓 subconscious.mdc 曾 494h 未更新而内文自称“心跳 OK age=1.8min”），
    故超 24h 未更新时在注入文本里标 [stale Nh]，使假健康无法蒙混。
    多候选时取第一个“能解析出内容”的文件（指针文件本身不含内容）。
    """
    for sub_path in _resolve_subconscious_paths(session):
        text = _read_subconscious_pulse_from(sub_path)
        if text:
            return text
    # 拆掉“跟读他窗分片”后，本窗无体感必须出声：空态与健康同形是已登记坑族。
    # 绝不再回到主文件指针里读另一个窗的体感冒充本窗。
    sid = (session or "").replace(":", "_").replace("/", "_")
    bucket = (os.environ.get("DWS_SESSION", "") or "").strip().replace(":", "_").replace("/", "_")
    names = []
    if sid:
        names.append(f"subconscious_{sid}.mdc")
    if bucket and bucket != sid:
        names.append(f"subconscious_{bucket}.mdc")
    where = " / ".join(names) if names else "本窗分片（DWS_SESSION 缺失）"
    return (f"⚠ 本窗潜意识未装填：{where} 均不存在且主文件无实体内容"
            "（主文件可能已被 loader 指针化、且来源不明，按按窗隔离原则不跟读）→ 请先跑 gate 装填再开工。")


def _read_subconscious_pulse_from(sub_path: str) -> str:
    try:
        with open(sub_path, "r", encoding="utf-8") as f:
            content = f.read()
    except OSError:
        return ""
    stale_tag = ""
    try:
        age_h = (time.time() - os.path.getmtime(sub_path)) / 3600.0
        if age_h > 24:
            stale_tag = f"[stale {age_h:.0f}h · 此为非实时，勿当现在态] "
    except OSError:
        pass
    # ... existing pulse parsing ...
    parts = []
    for line in content.split("\n"):
        if "proprioceptive_pulse" in line or line.strip().startswith("[v."):
            stripped = line.strip()
            if stripped.startswith("[v."):
                parts.append(f"pulse: {stripped}")
                break
    in_mirror = False
    mirror_lines = []
    for line in content.split("\n"):
        if "self_mirror_brief" in line:
            in_mirror = True
            continue
        if in_mirror:
            if line.strip().startswith("##") or line.strip().startswith("_type"):
                break
            stripped = line.strip()
            if stripped.startswith(("- posture", "- body", "- task")):
                mirror_lines.append(stripped.lstrip("- "))
    if mirror_lines:
        parts.append(" | ".join(mirror_lines))
    in_embodied = False
    for line in content.split("\n"):
        if "subconscious_embodied_pack" in line:
            in_embodied = True
            continue
        if in_embodied:
            if line.strip().startswith("##") or line.strip().startswith("_type"):
                break
            stripped = line.strip()
            if stripped.startswith("- signals:"):
                parts.append(stripped.lstrip("- signals:").strip())
                break
    for line in content.split("\n"):
        if "circadian_phase" in line:
            stripped = line.strip()
            if stripped.startswith("- circadian_phase:"):
                parts.append(stripped.lstrip("- circadian_phase:").strip())
                break
    if parts:
        return stale_tag + " | ".join(parts)
    return ""


def _read_active_tasks(session: str = "") -> list:
    """P1-1 (ADR-0249): Read active task state from snapshot for cross-window injection.

    2026-09-09 修跨窗串味：系统已有 `active_snapshot_<sid>.json` 按窗分片产物（见
    SIQQIS_MULTI_WINDOW_SOP 场景 B），但本函数只读全局文件 → 往每个窗注入的是
    “最后一个写全局快照的窗”的北极星/待办，正是跨窗漂移入口。现优先读本窗分片，
    2026-10-11：统一归属校验；无分片不再回落共享卡。共享经验经能力导航取用，任务不借窗。
    """
    try:
        from pathlib import Path
        sys.path.insert(0, BASE_DIR)
        from scripts.agent.session_mind_sources import load_owned_snapshot

        sid = os.environ.get("DWS_SESSION", "").strip() or (session or "").replace(":", "_").replace("/", "_")
        snap, _ = load_owned_snapshot(Path(BASE_DIR) / "data/session_context/active_snapshot.json", session_id=sid)
    except (ImportError, OSError, ValueError):
        return []
    if not snap:
        return []
    tasks = []
    decisions = snap.get("decision_mainline", [])
    if decisions:
        for d in decisions[:3]:
            tasks.append(f"[dec] {str(d)[:80]}")
    todos = snap.get("in_progress_todos", [])
    if todos:
        for t in todos[:2]:
            tasks.append(f"[todo] {str(t)[:80]}")
    return tasks


def _recall_9d(user_query: str, session: str) -> str:
    """UserPromptSubmit 9D recall：按任务提示词检索 top-N 记忆，硬上限 500 tokens。

    复用 nine_d_context_injector（唯一格式化/预算实现），hook 只做两件事：
    取本轮 prompt + 把结果并入 agent_message。失败 fail-open 且留痕。
    """
    if not user_query.strip():
        return ""
    try:
        if BASE_DIR not in sys.path:
            sys.path.insert(0, BASE_DIR)
        from scripts.agent.nine_d_context_injector import inject_memory_context

        text = inject_memory_context(
            user_query, max_tokens=500, max_items=6, include_stale=False, match="any"
        )
        if not text:
            return ""
        return "\n🧠 9D 召回:\n" + text
    except Exception as e:  # noqa: BLE001
        _log_breach(session, f"nine_d_recall_unavailable:{type(e).__name__}:{str(e)[:120]}")
        return ""


def main() -> None:
    """UserPromptSubmit hook — 首轮标记 + 每轮潜意识注入."""
    raw = ""
    try:
        raw = sys.stdin.read()
    except Exception:
        pass

    event: dict | None = None
    try:
        event = json.loads(raw) if raw.strip() else None
    except json.JSONDecodeError:
        event = None

    session = _session_id(event)
    # 2026-09-09 修死代码：旧实现对 _already_injected() 判两次，而首次分支内已 _mark()，
    # 导致下方第二个 `if not _already_injected(...)` 永不为真——已知坑与运行中任务两块
    # 内容自 Qoder 移植以来一次也没注入过。现在只算一次并复用。
    first_turn = not _already_injected(session)
    user_query = ""
    if isinstance(event, dict):
        user_query = str(event.get("text", event.get("prompt", event.get("query", ""))) or "")

    # ADR-0413 方案一：记一条**零内容**的触达事实（bond 脐带）。
    # 只落 {ts, session_id, len_bucket, has_question, source}；原话不进账本。
    # 钩子必须 fail-open：任何异常都不得影响本轮的注入与坑提醒。
    if user_query.strip():
        try:
            if BASE_DIR not in sys.path:
                sys.path.insert(0, BASE_DIR)
            from scripts.agent.king_turn_ledger import record_king_turn

            record_king_turn(
                prompt_len=len(user_query),
                has_question=("?" in user_query or "？" in user_query),
                session_id=session,
                base_dir=BASE_DIR,
            )
        except Exception as _e:  # noqa: BLE001
            _log_breach(session, f"king_turn_ledger_unavailable:{type(_e).__name__}")

    if first_turn:
        _mark(session)
        _log_breach(session, "first_prompt_tracked")
        
        # 指南针系统：使用共享库格式化（2026-09-09 收口：旧写法无兜底，共享库一导入失败
        # 整个注入就崩，而本 hook 其余路径均为 fail-open，形同“脉冲与坑提醒全丢”）
        try:
            sys.path.insert(0, BASE_DIR)
            from scripts.hooks.compass import format_compass_point, write_compass_to_stderr

            note = format_compass_point(
                note_id="CP-007",
                location="会话首次启动，AGENTS.md (Tier 1) 已自动注入",
                navigation="每轮须先输出 §0 三步心智恢复 → 调用 search_memory 召回记忆 → 再执行具体动作",
                deep_dive=[
                    "AGENTS.md §0 心智恢复协议（hook 强制）",
                    ".qoder/hooks/mind-bootstrap-guard.py（未输出 §0 则硬阻断）",
                    "config/siqqis_core_mind_bootstrap.md（完整协议）",
                ],
            )
            write_compass_to_stderr(note)
        except Exception as e:  # noqa: BLE001
            _log_breach(session, f"compass_unavailable:{type(e).__name__}")

    # §0 心智引导 + 潜意识动态注入（每轮）
    pulse_text = _read_subconscious_pulse(session)
    pulse_msg = f"\n🫀 潜意识脉冲: {pulse_text}" if pulse_text else ""
    # P0-1: Domain pitfall auto-inject (ADR-0247) + P1-1 运行中任务（ADR-0249）
    # ADR-0384 E4：坑注入**不再限首轮** —— 长链第 2~N 轮同样是判型发生地（本轮 taiji 误判
    # 就发生在长链后段，而旧逻辑此时完全不注入）。为避免每轮刷屏：首轮全量注入；
    # 非首轮仅当命中**判型类**提示（带 GT 标记：GT02/GT03/GT04/GT07）时注入。
    pitfall_msg = ""
    task_msg = ""
    if PITFALL_IMPORT_ERROR:
        _log_breach(session, f"pitfall_matcher_unavailable:{PITFALL_IMPORT_ERROR[:160]}")
    pitfalls = match_pitfalls(user_query)
    if pitfalls and (first_turn or any("GT" in str(p) for p in pitfalls)):
        pitfall_msg = "\n🕳️ 已知坑:\n" + "\n".join(f"  {p}" for p in pitfalls[:3])
    if first_turn:
        tasks = _read_active_tasks(session)
        if tasks:
            task_msg = "\n📋 运行中:\n" + "\n".join(f"  {t}" for t in tasks[:3])
    recall_msg = _recall_9d(user_query, session)

    result = {
        "permission": "allow",
        "agent_message": (
            "🧭 **每轮强制**: 先 gate → route，再执行。"
            "§0 三步心智恢复 → search_memory 召回记忆。"
            "🚫 **禁报估时**: 不得对用户说\"需要半天/X 天/工期/工作量\"，规划只报交付物与证据（AGENTS.md §1.5）。"
            f"{pulse_msg}"
            f"{recall_msg}"
            f"{pitfall_msg}"
            f"{task_msg}"
            "未执行 §0 前，PreToolUse hook 会硬阻断代码工具。"
        ),
    }
    sys.stdout.write(json.dumps(result, ensure_ascii=False))

    # Always allow - Qoder's AGENTS.md handles context injection
    sys.exit(0)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception:
        sys.exit(0)  # fail-open
