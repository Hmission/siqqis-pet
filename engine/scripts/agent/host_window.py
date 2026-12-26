# -*- coding: utf-8 -*-
"""窗口级身份桥（ADR-0399 闸一）。

问题：Qoder CN 的 Bash 侧 `DWS_SESSION` 由 profile 继承、全窗口同值（实测一桶 17 窗），
使 agent_router 的 owner_session 主权校验退化为桶级校验。

本模块只做一件事：best-effort 解析**当前窗口**的宿主会话 id。解析序：
  1. env `SIQQIS_HOST_SESSION`（显式注入；测试/可编程宿主用）
  2. `data/session_runtime/_window_map/<ppid>.json`（SessionStart 钩子写入，键=钩子父进程 pid；
     在 Bash 内沿父进程链上溯最多 6 层匹配）
  3. 解析不出 → None（不猜、不做第三层兜底；下游只在"有值"时校验）

另提供共桶读数（供门禁/回归提示）：bucket_windows / bucket_is_shared。
纯读，恒不抛。
"""
from __future__ import annotations

import json
import hashlib
import os
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LEDGER = ROOT / "data" / "session_runtime" / "host_session_ledger.jsonl"
WINDOW_MAP_DIR = ROOT / "data" / "session_runtime" / "_window_map"
MAX_ANCESTOR_DEPTH = 6
DEFAULT_BUCKET_WINDOW_S = 12 * 3600


def _read_json(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _ancestor_pids(max_depth: int = MAX_ANCESTOR_DEPTH) -> list[int]:
    """当前进程的 pid + 祖先进程 pid 链（Windows 用 psutil 不可依赖 → 走 ctypes）。"""
    pids: list[int] = []
    try:
        pid = os.getpid()
    except Exception:
        return pids
    if os.name != "nt":
        for _ in range(max_depth + 1):
            if pid <= 0 or pid in pids:
                break
            pids.append(pid)
            try:
                ppid = os.getppid() if len(pids) == 1 else int(
                    Path(f"/proc/{pid}/stat").read_text().split()[3])
            except Exception:
                break
            pid = ppid
        return pids
    try:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        TH32CS_SNAPPROCESS = 0x00000002

        class PROCESSENTRY32(ctypes.Structure):
            _fields_ = [
                ("dwSize", wintypes.DWORD),
                ("cntUsage", wintypes.DWORD),
                ("th32ProcessID", wintypes.DWORD),
                ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)),
                ("th32ModuleID", wintypes.DWORD),
                ("cntThreads", wintypes.DWORD),
                ("th32ParentProcessID", wintypes.DWORD),
                ("pcPriClassBase", ctypes.c_long),
                ("dwFlags", wintypes.DWORD),
                ("szExeFile", ctypes.c_char * 260),
            ]

        snap = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        if snap == ctypes.c_void_p(-1).value:
            return [os.getpid()]
        parent_of: dict[int, int] = {}
        try:
            entry = PROCESSENTRY32()
            entry.dwSize = ctypes.sizeof(PROCESSENTRY32)
            ok = kernel32.Process32First(snap, ctypes.byref(entry))
            while ok:
                parent_of[int(entry.th32ProcessID)] = int(entry.th32ParentProcessID)
                ok = kernel32.Process32Next(snap, ctypes.byref(entry))
        finally:
            kernel32.CloseHandle(snap)
        cur = os.getpid()
        for _ in range(max_depth + 1):
            if cur <= 0 or cur in pids:
                break
            pids.append(cur)
            cur = parent_of.get(cur, 0)
    except Exception:
        return [os.getpid()]
    return pids


def _current_window_sid_with_source() -> tuple[str | None, str]:
    env = os.environ.get("SIQQIS_HOST_SESSION", "").strip()
    if env:
        return env, "env:SIQQIS_HOST_SESSION"
    if WINDOW_MAP_DIR.is_dir():
        for pid in _ancestor_pids():
            rec = _read_json(WINDOW_MAP_DIR / f"{pid}.json")
            if rec:
                sid = str(rec.get("host_session_id") or "").strip()
                if sid:
                    return sid, "window_map"
    return None, "unresolved"


def current_window_sid() -> str | None:
    return _current_window_sid_with_source()[0]


def _ledger_rows() -> list[dict]:
    if not LEDGER.is_file():
        return []
    out = []
    try:
        for line in LEDGER.read_text(encoding="utf-8", errors="replace").splitlines():
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
            except Exception:
                continue
            if isinstance(rec, dict):
                out.append(rec)
    except Exception:
        return []
    return out


def bucket_windows(dws_session: str | None = None, window_s: float = DEFAULT_BUCKET_WINDOW_S) -> list[str]:
    """同一 DWS 桶内近 window_s 秒出现过的宿主会话 id（去重）。无 env_dws 的旧条目跳过。"""
    dws = (dws_session or os.environ.get("DWS_SESSION", "")).strip()
    if not dws:
        return []
    now = time.time()
    seen: dict[str, float] = {}
    for rec in _ledger_rows():
        if str(rec.get("env_dws") or "").strip() != dws:
            continue
        try:
            ep = float(rec.get("epoch", 0))
        except Exception:
            continue
        if ep and now - ep > window_s:
            continue
        sid = str(rec.get("host_session_id") or "").strip()
        if sid:
            seen[sid] = max(seen.get(sid, 0.0), ep)
    return sorted(seen, key=lambda s: seen[s], reverse=True)  # 最近活跃在前


def bucket_is_shared(dws_session: str | None = None, window_s: float = DEFAULT_BUCKET_WINDOW_S) -> bool:
    return len(bucket_windows(dws_session, window_s)) >= 2


_SID_KEYS = ("session_id", "sessionId", "conversation_id", "conversationId")


def _payload_session_id(payload: dict | None) -> str:
    if not isinstance(payload, dict):
        return ""
    for key in _SID_KEYS:
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    for field in ("tool_input", "toolInput", "input", "context", "meta"):
        nested = payload.get(field)
        if isinstance(nested, dict):
            for key in _SID_KEYS:
                value = nested.get(key)
                if isinstance(value, str) and value.strip():
                    return value.strip()
    return ""


def _bucket_collides(bucket: str, window_sid: str) -> bool:
    for rec in _ledger_rows():
        if str(rec.get("bucket_id") or "") == bucket and str(rec.get("host_session_id") or "") != window_sid:
            return True
    return False


def bucket_id_for_window(window_sid: str) -> str:
    """把宿主会话 UUID 稳定映射为短 bucket id；保留 8 位目录布局，碰撞退 12 位。"""
    sid = (window_sid or "").strip()
    if not sid:
        return ""
    head = sid.split("-")[0]
    if len(head) >= 8 and all(c in "0123456789abcdefABCDEF" for c in head[:8]):
        base = head[:8].lower()
    else:
        base = hashlib.sha256(sid.encode("utf-8")).hexdigest()[:8]
    if _bucket_collides(base, sid):
        return hashlib.sha256(sid.encode("utf-8")).hexdigest()[:12]
    return base


def _ledger_bucket_for(window_sid: str) -> str:
    for rec in reversed(_ledger_rows()):
        if str(rec.get("host_session_id") or "") == window_sid:
            bucket = str(rec.get("bucket_id") or "").strip()
            if bucket:
                return bucket
    return ""


def identity_mode() -> str:
    env = os.environ.get("SIQQIS_IDENTITY_MODE", "").strip().lower()
    if env in ("legacy", "shadow", "host"):
        return env
    try:
        cfg = json.loads((ROOT / "config" / "governance_policy.json").read_text(encoding="utf-8"))
        mode = str(((cfg.get("window_identity") or {}).get("mode") or "shadow")).strip().lower()
        return mode if mode in ("legacy", "shadow", "host") else "shadow"
    except Exception:
        return "shadow"


def resolve_identity(payload: dict | None = None) -> dict:
    """解析本窗身份：window_id（归属/审计）+ bucket_id（状态桶）+ 来源/共桶读数。"""
    payload_sid = _payload_session_id(payload)
    if payload_sid:
        window_id, source = payload_sid, "payload"
    else:
        window_id, source = _current_window_sid_with_source()
    env_dws = os.environ.get("DWS_SESSION", "").strip()
    bucket = ""
    if window_id:
        bucket = _ledger_bucket_for(window_id) or bucket_id_for_window(window_id)
    if not window_id:
        source = "dws_env" if env_dws else "unresolved"
    return {
        "window_id": window_id or None,
        "bucket_id": bucket or None,
        "source": source,
        "env_dws": env_dws or None,
        "env_bucket_shared": bool(env_dws and bucket_is_shared(env_dws)),
        "mode": identity_mode(),
    }


def _audit_identity_gap(ident: dict) -> None:
    try:
        log = ROOT / "logs" / "window_identity_gap.jsonl"
        log.parent.mkdir(parents=True, exist_ok=True)
        rec = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "source": ident.get("source"),
            "window_id": ident.get("window_id"),
            "env_dws": ident.get("env_dws"),
            "mode": ident.get("mode"),
        }
        with log.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        pass


def state_session_id(payload: dict | None = None) -> str | None:
    """模式感知的状态桶 id：host 才切 bucket；shadow/legacy 返回 None（保持旧行为）。"""
    ident = resolve_identity(payload)
    if ident.get("mode") != "host":
        return None
    bucket = str(ident.get("bucket_id") or "").strip()
    if bucket:
        return bucket
    env_dws = str(ident.get("env_dws") or "").strip()
    _audit_identity_gap(ident)
    return env_dws or None


def register_window(payload: dict | None = None) -> dict:
    """PreToolUse 动态登记：把当前 hook 父进程 pid 映射到本窗身份。

    SessionStart 钩子的父进程与本窗 Bash 的祖先链可能不重合（实测 miss）；
    工具调用钩子由宿主 worker 拉起，其 ppid 更接近 Bash 的父/祖先，动态补登记。
    """
    ident = resolve_identity(payload)
    window_id = str(ident.get("window_id") or "").strip()
    if not window_id:
        return ident
    bucket = str(ident.get("bucket_id") or "").strip() or bucket_id_for_window(window_id)
    ppid = os.getppid()
    rec = {
        "host_session_id": window_id,
        "bucket_id": bucket,
        "cwd": os.getcwd()[:300],
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "epoch": time.time(),
        "hook_ppid": ppid,
        "source": "hook_pretooluse",
    }
    try:
        WINDOW_MAP_DIR.mkdir(parents=True, exist_ok=True)
        path = WINDOW_MAP_DIR / f"{ppid}.json"
        prev = _read_json(path)
        if prev and prev.get("host_session_id") == window_id and prev.get("bucket_id") == bucket:
            return ident
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    except Exception:
        pass
    return ident


def identity_hint(payload: dict | None = None) -> str:
    """显式注入提示：给出本窗 window_id，供 agent 在 Bash 侧重注入。"""
    ident = resolve_identity(payload)
    window_id = str(ident.get("window_id") or "").strip()
    if not window_id:
        return ""
    if os.environ.get("SIQQIS_HOST_SESSION", "").strip():
        return ""
    bucket = str(ident.get("bucket_id") or "-")
    return (f"[SIQQIS_CORE IDENTITY] window_id={window_id} bucket={bucket} | "
            f"Bash 治理命令前缀: SIQQIS_HOST_SESSION={window_id}")


if __name__ == "__main__":
    print(json.dumps(resolve_identity(), ensure_ascii=False, indent=2))