"""心跳 / 呼吸 / 探测器 step 函数集 — ADR-0192 拆分产物。

5 个 step 函数 + 1 个 helper：
  - _resolve_remote_heartbeat_target
  - _step_remote_heartbeat
  - _step_heartbeat
  - _step_session_runtime_prune
  - _step_breathing
  - _step_detector
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request
from typing import Any

from scripts.guardian._guardian_common import (
    _ROOT,
    _silent_run,
    _now_iso,
    _append_jsonl,
    _read_llm_runtime_health_compact,
    _chat_completions_endpoint,
    _urlopen_direct,
    HEARTBEAT_FILE,
    BREATHING_FILE,
)


def _resolve_remote_heartbeat_target(config_id: str) -> dict[str, Any]:
    """从 API 配置中心解析远端保活目标；严禁从代码或环境变量兜底密钥。"""
    cid = (config_id or "").strip()
    if not cid:
        return {"ok": False, "reason": "config_id_missing"}
    try:
        from api_gateway.config import get_config_manager

        cm = get_config_manager()
        cfg = cm.get_config(cid)
        if not cfg:
            return {"ok": False, "reason": "config_not_found", "config_id": cid}
        creds = cm.resolve_credentials(cid)
        endpoint = (str(creds.get("endpoint") or "") or str(getattr(cfg, "endpoint", "") or "")).strip()
        api_key = (
            str(creds.get("api_key") or "") or str(creds.get("bearer") or "") or str(creds.get("token") or "")
        ).strip()
        model = (str(creds.get("model_id") or "") or str(getattr(cfg, "default_model", "") or "") or cid).strip()
        if not endpoint:
            return {"ok": False, "reason": "endpoint_missing", "config_id": cid}
        if not api_key:
            return {"ok": False, "reason": "credentials_missing", "config_id": cid}
        return {
            "ok": True,
            "config_id": cid,
            "endpoint": _chat_completions_endpoint(endpoint),
            "api_key": api_key,
            "model": model,
            "provider_id": str(getattr(cfg, "provider_id", "") or ""),
            "anchor_check": _check_cerebellum_anchor(cid),
        }
    except Exception as e:
        return {"ok": False, "reason": "config_resolve_error", "config_id": cid, "error": str(e)[:160]}


def _check_cerebellum_anchor(config_id: str) -> dict[str, Any]:
    """校验 guardian 远端保活 config_id 是否与 sub_brain.py CEREBELLUM_CONFIG_ID 一致。

    EXP-034 (2026-06-18): vLLM 80B 下线后 guardian.yaml 未同步更新，远端保活失效 24 天无告警。
    此检查在每个 tick 执行，漂移时写入 advisory.md 中提醒。
    """
    try:
        from config.sub_brain import CEREBELLUM_CONFIG_ID
        expected = str(CEREBELLUM_CONFIG_ID or "").strip()
        actual = str(config_id or "").strip()
        if expected and actual and expected != actual:
            return {
                "consistent": False,
                "guardian_config_id": actual,
                "cerebellum_config_id": expected,
                "warning": "guardian.yaml remote_heartbeat.api_config_id 与 sub_brain.py CEREBELLUM_CONFIG_ID 不一致",
            }
        return {"consistent": True}
    except Exception as e:
        return {"consistent": None, "error": str(e)[:120]}


def _step_remote_heartbeat(ctx: dict[str, Any], heartbeat: dict[str, Any]) -> dict[str, Any]:
    cfg = (ctx.get("cfg") or {}).get("remote_heartbeat") or {}
    if not cfg.get("enabled", False):
        return {"skip": True, "reason": "disabled"}
    every = max(1, int(cfg.get("every_n_tick") or 1))
    if int(ctx.get("tick_no") or 0) % every != 0:
        return {"skip": True, "reason": f"every_{every}_ticks"}
    if ctx.get("low_power") and cfg.get("run_on_low_power", True) is False:
        return {"skip": True, "reason": "low_power_disabled"}

    config_id = str(cfg.get("api_config_id") or "").strip()
    target = _resolve_remote_heartbeat_target(config_id)
    if not target.get("ok"):
        return {
            "ok": False,
            "config_id": config_id,
            "reason": target.get("reason") or "config_unresolved",
            "error": target.get("error", ""),
            "anchor_check": target.get("anchor_check"),
        }

    payload = {
        "model": target["model"],
        "messages": [
            {"role": "system", "content": "SIQQIS_CORE guardian remote heartbeat. Reply with ok."},
            {"role": "user", "content": f"heartbeat tick={ctx.get('tick_no')} ts={heartbeat.get('ts')}"},
        ],
        "max_tokens": int(cfg.get("max_tokens") or 1),
        "temperature": float(cfg.get("temperature") or 0),
    }
    timeout_s = float(cfg.get("timeout_s") or 15)
    started = time.time()
    req = urllib.request.Request(
        str(target["endpoint"]),
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {target['api_key']}",
            "X-SIQQIS_CORE-Guardian-Tick": str(ctx.get("tick_no") or ""),
        },
        method="POST",
    )
    try:
        with _urlopen_direct(req, timeout=timeout_s) as resp:  # nosec B310 - endpoint comes from API config center
            body = resp.read(512)
            return {
                "ok": 200 <= int(resp.status) < 300,
                "status_code": int(resp.status),
                "latency_ms": int((time.time() - started) * 1000),
                "config_id": target["config_id"],
                "provider_id": target.get("provider_id", ""),
                "response_bytes": len(body or b""),
                "anchor_check": target.get("anchor_check"),
            }
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = e.read(240).decode("utf-8", errors="replace")
        except Exception:
            detail = ""
        return {
            "ok": False,
            "status_code": int(getattr(e, "code", 0) or 0),
            "latency_ms": int((time.time() - started) * 1000),
            "config_id": target["config_id"],
            "provider_id": target.get("provider_id", ""),
            "reason": "http_error",
            "detail_tail": detail[:240],
            "anchor_check": target.get("anchor_check"),
        }
    except Exception as e:
        return {
            "ok": False,
            "latency_ms": int((time.time() - started) * 1000),
            "config_id": target["config_id"],
            "provider_id": target.get("provider_id", ""),
            "reason": "request_error",
            "detail_tail": str(e)[:240],
            "anchor_check": target.get("anchor_check"),
        }


def _step_heartbeat(ctx: dict[str, Any]) -> dict[str, Any]:
    hb = {
        "ts": _now_iso(),
        "pid": os.getpid(),
        "tick": ctx["tick_no"],
        "mode": "low_power" if ctx["low_power"] else "normal",
        "host": os.environ.get("COMPUTERNAME") or os.environ.get("HOSTNAME") or "",
        "llm_runtime": _read_llm_runtime_health_compact(),
    }
    _append_jsonl(HEARTBEAT_FILE, hb)
    # Phase 5 新增 · 写入每窗心跳分片（如果 DWS_SESSION 已设置）
    session_id = os.environ.get("DWS_SESSION", "").strip()
    if session_id:
        per_session_dir = _ROOT / "data" / "session_runtime" / session_id
        per_session_dir.mkdir(parents=True, exist_ok=True)
        _append_jsonl(per_session_dir / "heartbeat.jsonl", hb)
    return hb


RUNTIME_PRUNE_INTERVAL_H = 24
RUNTIME_PRUNE_MARKER = _ROOT / "data" / "guardian" / "session_runtime_prune_last_run.json"


def _step_session_runtime_prune(ctx: dict[str, Any]) -> dict[str, Any]:
    """日频回收过期 session_runtime 桶 · 接回既有 pruner（2026-09-09）。

    病灶：`scripts/governance/session_runtime_pruner.py` 早就在册，但全仓无任何调度方调用它
    （“工具在库、无人拉”的半截子治理）→ 桶累积到 142 个 / 8MB，其中 33 个 >7 天。
    挂到心跳链而不新建定时任务；参数由工具自身保证不误删活跃会话（--keep-active）。
    跑完就记 marker（幂等且昂贵于每 tick 重扫），崩溃/超时下不记 → 下周期自重试。
    """
    import datetime as _dt
    import subprocess as _sp

    try:
        if RUNTIME_PRUNE_MARKER.exists():
            last = _dt.datetime.fromtimestamp(RUNTIME_PRUNE_MARKER.stat().st_mtime, _dt.timezone.utc)
            if _dt.datetime.now(_dt.timezone.utc) - last < _dt.timedelta(hours=RUNTIME_PRUNE_INTERVAL_H):
                return {"skip": True, "reason": f"not_due_yet_{RUNTIME_PRUNE_INTERVAL_H}h"}
        script = _ROOT / "scripts" / "governance" / "session_runtime_pruner.py"
        if not script.exists():
            return {"skip": True, "reason": "pruner_script_missing"}
        r = _sp.run(
            [sys.executable, str(script), "--days", "7", "--keep-active", "--apply"],
            cwd=str(_ROOT), capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=180,
            creationflags=getattr(_sp, "CREATE_NO_WINDOW", 0),
        )
        out = ((r.stdout or "") + (r.stderr or "")).strip().splitlines()
        tail = out[-1][:200] if out else ""
        if r.returncode <= 1:  # pruner 惯例：命中删除也回非零，跑完即可记 marker
            RUNTIME_PRUNE_MARKER.parent.mkdir(parents=True, exist_ok=True)
            RUNTIME_PRUNE_MARKER.write_text(
                json.dumps({"ts": _now_iso(), "interval_hours": RUNTIME_PRUNE_INTERVAL_H,
                            "rc": r.returncode}, ensure_ascii=False),
                encoding="utf-8",
            )
        return {"ran": r.returncode <= 1, "rc": r.returncode, "line": tail}
    except Exception as e:  # noqa: BLE001 - 清理失败不得中断心跳链
        return {"ran": False, "error": str(e)[:160]}


def _step_breathing(ctx: dict[str, Any]) -> dict[str, Any]:
    if not ((ctx["cfg"].get("breathing") or {}).get("enabled", True)):
        return {"skip": True}
    recent = []
    if HEARTBEAT_FILE.exists():
        try:
            lines = HEARTBEAT_FILE.read_text(encoding="utf-8").splitlines()[-30:]
            for ln in lines:
                try:
                    recent.append(json.loads(ln))
                except Exception:
                    pass
        except Exception:
            pass
    n = len(recent)
    breathe = {
        "ts": _now_iso(),
        "tick": ctx["tick_no"],
        "recent_hb_count": n,
        "notes": [],
    }
    if n >= 10:
        breathe["notes"].append("连续 10 次心跳 · 呼吸稳定")
    elif n >= 2:
        breathe["notes"].append(f"早期阶段 · 已有 {n} 次心跳")
    else:
        breathe["notes"].append("首次心跳 · 开始呼吸")
    _append_jsonl(BREATHING_FILE, breathe)
    return breathe


def _step_detector(ctx: dict[str, Any]) -> dict[str, Any]:
    cfg_fw = ctx["cfg"].get("firewall") or {}
    every = int(cfg_fw.get("run_detector_every_n_tick") or 5)
    if ctx["tick_no"] % every != 1 and ctx["tick_no"] != 1:
        return {"skip": True, "reason": f"every_{every}_ticks"}
    try:
        detector_py = _ROOT / "scripts" / "firewall" / "detector.py"
        if not detector_py.exists():
            return {"skip": True, "reason": "detector_missing"}
        r = _silent_run(
            # 2026-11-24 更正：原跑 --self-test 只验证算法，从不刷新 latest_verdict →
            # 防壁态势长期读旧判词且无人守时。--cron 是 detector 自述的「周期扫描别名」。
            [sys.executable, str(detector_py), "--cron", "--json"],
            capture_output=True,
            text=True,
            timeout=60,
            cwd=str(_ROOT),
        )
        verdict = ""
        try:
            import json as _json

            verdict = str(_json.loads((r.stdout or "").strip() or "{}").get("verdict") or "")
        except Exception:
            verdict = ""
        return {
            "executed": True,
            "returncode": r.returncode,
            "verdict": verdict,
            "stdout_tail": (r.stdout or "")[-300:],
            "stderr_tail": (r.stderr or "")[-200:],
        }
    except Exception as e:
        return {"error": str(e)}
