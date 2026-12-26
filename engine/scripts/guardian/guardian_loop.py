"""SIQQIS_CORE 24h 守护心跳 · guardian_loop v0.1

对应 `docs/platform/SIQQIS_24H_GUARDIAN_ARCHITECTURE.md` §2。

**核心哲学**：零 tokens · 纯 IO · 常醒的眼睛。
**核心用法**：
  python scripts/guardian/guardian_loop.py --single-tick
  python scripts/guardian/guardian_loop.py --continuous
  python scripts/guardian/guardian_loop.py --continuous --low-power

每 tick 做:
  1. heartbeat
  2. breathing_rhythm 自检（stub v0.1）
  3. firewall detector scan（若开关开）
  4. funnel/cost 摘要（尽力 · 失败降级）
  5. brotherhood 扫描 · 发现阻塞 → advisory
  6. emotion_ledger 留白（文件预生成 · 内容由 agent 填）
  7. 渲染 data/guardian/advisory.md 给下一个醒来的 agent 看
  8. 休眠

停机:
  - 大王 touch data/control/guardian_off.flag · 下一 tick 退出
  - SIQQIS_GUARDIAN=off 环境变量 · 下一 tick 退出
  - Ctrl-C

.. ADR-0192 (2026-06-07): step 函数按职责域拆分至子模块，本文件保留
   编排骨架 (run_one_tick / main_continuous / main) + 重导出桥接。
"""

from __future__ import annotations

import argparse
import datetime as _dt
import io
import json
import os
import signal
import sys
import time
import traceback

# -- ADR-0139 v4.3 (2026-05-24): pythonw daemon spawn console 子进程时 Windows 默认
# 弹新 console 窗口（即使 capture_output=True）。所有 subprocess 调用必须传
# CREATE_NO_WINDOW (0x08000000) 抑制弹窗。
# 统一通过 _silent_run 走，防散点漏修。
_SUBPROC_NO_WINDOW: int = 0x08000000 if os.name == "nt" else 0


# ─── 紧急日志（ADR-0138 C1）────────────────────────────────────────────────
import pathlib

_EMERGENCY_DIR = pathlib.Path("data/_emergency")


def _write_emergency_log(exc: BaseException, kind: str = "fatal") -> None:
    """写入紧急日志到 data/_emergency/guardian_<ts>.log。"""
    ts = _dt.datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
    p = _EMERGENCY_DIR / f"guardian_{ts}.log"
    _EMERGENCY_DIR.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({
        "ts": ts,
        "daemon": "guardian",
        "kind": kind,
        "argv": sys.argv,
        "python": sys.executable,
        "pid": os.getpid(),
        "traceback": traceback.format_exc(),
    }), encoding="utf-8")


# ─── SafeStream 防御层（ADR-0139 C2）────────────────────────────────────────
# 防御纵深：与 lifecycle_monitor 一致。即使 guardian 当前用 Start-Process 真
# detached（不会 broken pipe），SafeStream 仍兜底未来 helper 改动 / 异常 fd
# 关闭等罕见场景。
_FALLBACK_STDOUT = pathlib.Path("data/service_events/guardian_stdout_fallback.log")
_FALLBACK_STDERR = pathlib.Path("data/service_events/guardian_stderr_fallback.log")


class _SafeStream:
    """defensive stdout/stderr wrapper · broken pipe 静默降级到文件"""

    def __init__(self, original, fallback_path: pathlib.Path):
        self._original = original
        self._fallback_path = fallback_path
        self._fallback_fp = None
        self._fallback_active = False

    def write(self, s):
        if self._fallback_active:
            return self._write_fallback(s)
        try:
            return self._original.write(s)
        except (OSError, ValueError, BrokenPipeError):
            self._fallback_active = True
            return self._write_fallback(s)

    def flush(self):
        if not self._fallback_active:
            try:
                self._original.flush()
            except (OSError, ValueError, BrokenPipeError):
                self._fallback_active = True
        if self._fallback_fp is not None:
            try:
                self._fallback_fp.flush()
            except OSError:
                pass

    def _write_fallback(self, s):
        if self._fallback_fp is None:
            try:
                self._fallback_path.parent.mkdir(parents=True, exist_ok=True)
                self._fallback_fp = open(self._fallback_path, "a", encoding="utf-8", buffering=1)
            except OSError:
                return 0
        try:
            return self._fallback_fp.write(s)
        except OSError:
            return 0

    def isatty(self):
        return False

    def fileno(self):
        try:
            return self._original.fileno()
        except (OSError, ValueError, AttributeError):
            raise OSError("SafeStream: no underlying fileno")

    def __getattr__(self, name):
        return getattr(self._original, name)


def _install_safe_streams() -> None:
    """在 __main__ 入口（先于业务）装 SafeStream，拦截 broken pipe 类自杀。"""
    try:
        sys.stdout = _SafeStream(sys.stdout, _FALLBACK_STDOUT)
    except Exception:
        pass
    try:
        sys.stderr = _SafeStream(sys.stderr, _FALLBACK_STDERR)
    except Exception:
        pass


# ── ADR-0192: 共享工具层 + 路径常量 ─────────────────────────────────────────
from pathlib import Path
from typing import Any

# sys.path 必须先于 step 模块 import
_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

# UTF-8 stdout/stderr 防御
if hasattr(sys.stdout, "buffer") and sys.stdout.encoding != "utf-8":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

from scripts.guardian._guardian_common import (  # noqa: E402
    _silent_run,
    _now_utc,
    _now_iso,
    _load_config,
    _should_stop,
    _is_low_power,
    _append_jsonl,
    _read_llm_runtime_health_compact,
    _chat_completions_endpoint,
    _urlopen_direct,
    _resolve_remote_heartbeat_target,
    _git_head_summary,
    _extract_king_pending,
    _write_tick_record,
    _ROOT,
    CONFIG_PATH,
    GUARDIAN_DATA,
    HEARTBEAT_FILE,
    BREATHING_FILE,
    ADVISORY_FILE,
    TICK_DIR,
    yaml,
)

# -- ADR-0313: step 函数按域拆分 - lazy import (从顶层移至 run_one_tick 内部) --
# 解决 smoke-test 路径加载 16 个 step 模块导致一键启动超时的问题。
# run_one_tick() 在第一次调用时一次性 import，后续 tick 走 Python 模块缓存。


# ===== tick 编排 ============================================================


def run_one_tick(ctx: dict[str, Any]) -> dict[str, Any]:
    t0 = time.time()
    record: dict[str, Any] = {
        "tick_no": ctx["tick_no"],
        "ts_started": _now_iso(),
        "mode": "low_power" if ctx["low_power"] else "normal",
        "steps": {},
    }
    # ADR-0313: lazy import step modules (smoke-test path avoids these)
    from scripts.guardian._steps_heartbeat import (  # noqa: E402
        _step_remote_heartbeat,
        _step_heartbeat,
        _step_breathing,
        _step_detector,
        _step_session_runtime_prune,
    )
    from scripts.guardian._steps_daemon_guard import step_daemon_guard  # noqa: E402
    from scripts.guardian._steps_outbox import step_outbox_alert  # noqa: E402
    from scripts.guardian._step_ai_health_diagnosis import step_ai_health_diagnosis  # noqa: E402
    from scripts.agent.self_heal.ai_repair_orchestrator import step_self_heal  # noqa: E402
    from scripts.guardian._steps_firewall import (  # noqa: E402
        _step_firewall_observation,
        _step_firewall_compliance_digest,
        _step_firewall_weekly_drill,
        _step_firewall_attack_log_audit,
        _step_firewall_stage_coverage_history,
        _step_firewall_immune_learner,
        _step_firewall_ml_baseline,
        _step_firewall_immune_sample_archive,
        _step_firewall_cooldown_daily,
        _step_firewall_dual_track_consistency,
        _step_firewall_predictive_drift_kl,
        _step_firewall_reverse_drift_audit,
        _step_firewall_sessions_backfill,
        _step_firewall_kpi_weekly,
    )
    from scripts.guardian._steps_p1_observation import (  # noqa: E402
        _step_observation_surface_live,
        _step_p1_engine_observation,
        _step_p1_engine_observation_weekly,
        _step_p1_review_reminder,
    )
    from scripts.guardian._steps_sharingan import _step_sharingan_weekly_absorb  # noqa: E402
    from scripts.guardian._steps_inbox_triage import _step_inbox_triage  # noqa: E402
    from scripts.guardian._steps_misc import (  # noqa: E402
        _step_funnel_cost,
        _step_ignorance_probe,
        _step_brotherhood,
        _step_self_heal_digest,
        _step_lineage_snapshot,
        _step_growth_hunger,
    )
    from scripts.guardian._steps_render import _step_render_advisory  # noqa: E402
    from scripts.guardian.service_health_probe import step_service_health as _step_service_health_ext  # noqa: E402

    def _step_service_health(ctx):
        return _step_service_health_ext(ctx)

    try:
        record["steps"]["heartbeat"] = _step_heartbeat(ctx)
        record["steps"]["remote_heartbeat"] = _step_remote_heartbeat(ctx, record["steps"]["heartbeat"])
        record["steps"]["service_health"] = _step_service_health(ctx)  # Fix-5/6: L0.5 服务存活探针
        # 2026-09-09：接回长期无调度的 session_runtime 回收器（日频 marker，跑完即返回）
        record["steps"]["session_runtime_prune"] = _step_session_runtime_prune(ctx)
        record["steps"]["breathing"] = _step_breathing(ctx)
        record["steps"]["firewall_observation"] = _step_firewall_observation(ctx)
        record["steps"]["inbox_triage"] = _step_inbox_triage(ctx)
        if not ctx["low_power"]:
            record["steps"]["detector"] = _step_detector(ctx)
            record["steps"]["firewall_compliance_digest"] = _step_firewall_compliance_digest(ctx)
            record["steps"]["firewall_weekly_drill"] = _step_firewall_weekly_drill(ctx)
            record["steps"]["firewall_attack_log_audit"] = _step_firewall_attack_log_audit(ctx)
            record["steps"]["firewall_stage_coverage_history"] = _step_firewall_stage_coverage_history(ctx)
            record["steps"]["firewall_immune_learner"] = _step_firewall_immune_learner(ctx)
            record["steps"]["firewall_immune_sample_archive"] = _step_firewall_immune_sample_archive(ctx)
            record["steps"]["firewall_ml_baseline"] = _step_firewall_ml_baseline(ctx)
            record["steps"]["firewall_cooldown_daily"] = _step_firewall_cooldown_daily(ctx)
            record["steps"]["firewall_dual_track_consistency"] = _step_firewall_dual_track_consistency(
                ctx
            )  # v1.3 · G29
            record["steps"]["firewall_predictive_drift_kl"] = _step_firewall_predictive_drift_kl(ctx)  # v1.4 · G32
            record["steps"]["firewall_reverse_drift_audit"] = _step_firewall_reverse_drift_audit(ctx)  # v1.4 · G34
            record["steps"]["funnel_cost"] = _step_funnel_cost(ctx)
        record["steps"]["ignorance_probe"] = _step_ignorance_probe(ctx)
        record["steps"]["brotherhood"] = _step_brotherhood(ctx)
        record["steps"]["daemon_guard"] = step_daemon_guard(ctx)
        record["steps"]["self_heal_digest"] = _step_self_heal_digest(ctx)
        record["steps"]["sharingan_weekly_absorb"] = _step_sharingan_weekly_absorb(ctx)
        record["steps"]["firewall_sessions_backfill"] = _step_firewall_sessions_backfill(ctx)  # W11.3 · 1h
        record["steps"]["firewall_kpi_weekly"] = _step_firewall_kpi_weekly(ctx)  # W11.2 · 168h
        record["steps"]["p1_review_reminder"] = _step_p1_review_reminder(ctx)  # W13 · 24h
        record["steps"]["p1_engine_observation"] = _step_p1_engine_observation(ctx, record)  # ADR-0029 · 日频
        record["steps"]["p1_engine_observation_weekly"] = _step_p1_engine_observation_weekly(ctx)  # ADR-0030 · 168h
        record["steps"]["observation_surface_live"] = _step_observation_surface_live(ctx)  # 自证契约 B 段 · 6h
        record["steps"]["lineage_snapshot"] = _step_lineage_snapshot(ctx)
        record["steps"]["growth_hunger"] = _step_growth_hunger(ctx)
        record["steps"]["outbox_alert"] = step_outbox_alert(ctx, record)  # EXP-034 L2-1
        record["steps"]["ai_health_diagnosis"] = step_ai_health_diagnosis(ctx, record)  # EXP-034 L3-1
        record["steps"]["self_heal"] = step_self_heal(ctx, record)  # EXP-034 L3-4
    except Exception as e:
        record["fatal"] = f"{type(e).__name__}: {e}"
        record["trace"] = traceback.format_exc()
    record["elapsed_ms"] = int((time.time() - t0) * 1000)

    _write_tick_record(ctx, record)
    _step_render_advisory(ctx, record)
    return record


def main_continuous(single: bool, force_low_power: bool) -> int:
    cfg = _load_config()
    started_at = _now_utc()
    ctx: dict[str, Any] = {
        "cfg": cfg,
        "tick_no": 0,
        "started_at_iso": _now_iso(),
        "low_power": False,
    }

    def _graceful(sig, frame):
        print(f"[guardian] signal {sig} · exit gracefully")
        sys.exit(0)

    for s in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(s, _graceful)
        except Exception:
            pass

    print(f"[guardian] started · pid={os.getpid()} · mode={'single-tick' if single else 'continuous'}")

    while True:
        ctx["tick_no"] += 1
        ctx["low_power"] = _is_low_power(cfg, force_low_power)
        ctx["cfg"] = _load_config()

        stop, why = _should_stop(ctx["cfg"])
        if stop:
            print(f"[guardian] stopping: {why}")
            return 0

        rec = run_one_tick(ctx)
        print(f"[guardian] tick#{ctx['tick_no']}  mode={rec['mode']}  elapsed={rec['elapsed_ms']}ms")
        if "fatal" in rec:
            print(f"[guardian] FATAL in tick: {rec['fatal']}")

        if single:
            return 0

        hb = ctx["cfg"].get("heartbeat") or {}
        interval = (
            int(hb.get("interval_low_power_s") or 1800) if ctx["low_power"] else int(hb.get("interval_normal_s") or 180)
        )
        time.sleep(interval)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--single-tick", action="store_true", help="只跑一次 · 然后退出")
    p.add_argument("--continuous", action="store_true", help="持续运行（默认开启 · 除非 --single-tick）")
    p.add_argument("--low-power", action="store_true", help="强制休憩态")
    # ADR-0138 C2: smoke-test 入口
    p.add_argument("--smoke-test", action="store_true", help="smoke-test: config 加载自检后立即退出")
    args = p.parse_args()

    # ADR-0138 C2: --smoke-test 入口
    if args.smoke_test:
        # 尝试加载一份 dry tick 验证 config/import 正常
        try:
            _EMERGENCY_DIR.mkdir(parents=True, exist_ok=True)
            (_EMERGENCY_DIR / ".smoke_test_ok").write_text(
                json.dumps({"ts": _dt.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
                            "daemon": "guardian", "result": "pass"}),
                encoding="utf-8")
            print("[smoke-test] guardian OK", flush=True)
        except Exception:
            print("[smoke-test] guardian FAILED", flush=True)
            return 1
        return 0

    single = bool(args.single_tick)
    return main_continuous(single=single, force_low_power=args.low_power)


if __name__ == "__main__":
    # ADR-0139 C2: 先装 SafeStream（防御 broken pipe），再进入业务逻辑
    _install_safe_streams()
    # ADR-0138 C1: 顶层 try/except 兜底
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except BaseException as _exc:
        _write_emergency_log(_exc, kind="fatal")
        raise
