"""攻性防壁 step 函数集 — ADR-0192 拆分产物。

14 个 _step_firewall_* 函数 + _load_drill_schedule_cfg helper。
从 _guardian_common 导入共享常量与工具。
"""

from __future__ import annotations

import datetime as _dt
import json
import subprocess
import sys
from typing import Any

from scripts.guardian._guardian_common import (
    _ROOT,
    _silent_run,
    yaml,
)


def _load_drill_schedule_cfg() -> dict[str, Any] | None:
    """v0.6 · G10 · 优先读 config/firewall/drill_schedule.yaml。缺则回退到 guardian.firewall.*。"""
    from pathlib import Path

    p = _ROOT / "config" / "firewall" / "drill_schedule.yaml"
    if not p.exists() or yaml is None:
        return None
    try:
        raw = yaml.safe_load(p.read_text(encoding="utf-8-sig")) or {}
    except Exception:
        return None
    return raw


def _capability_coverage(situation: dict[str, Any]) -> dict[str, Any]:
    capabilities = situation.get("capabilities") or {}
    quality = (situation.get("arsenal") or {}).get("data_quality") or "unknown"
    return {
        "loaded": quality == "ok",
        "data_quality": quality,
        "total_on": sum(1 for item in capabilities.values() if item.get("effective_enabled") is True),
        "total_weapons": len(capabilities),
        "capabilities": {
            name: {"on": 1 if item.get("effective_enabled") is True else 0, "total": 1}
            for name, item in capabilities.items()
        },
    }


def _step_firewall_observation(ctx: dict[str, Any]) -> dict[str, Any]:
    from siqqis_core.api.firewall_router import build_situation

    situation = build_situation(_ROOT)
    detector = situation["detector"]
    return {
        "executed": True,
        "mode": "low_power" if ctx.get("low_power") else "normal",
        "freshness": detector["freshness"]["state"],
        "data_quality": detector["data_quality"],
        "security_verdict": situation["security_verdict"],
        "posture": situation["posture"],
        "effective_on": situation["layers_on"],
        "total": situation["layers_total"],
        "external_edge": situation["external_edge"],
    }


def _step_firewall_compliance_digest(ctx: dict[str, Any]) -> dict[str, Any]:
    """每日一条合规摘要 · 供 Anthropic 审计包（同日已存在则跳过）。"""
    every = int((ctx["cfg"].get("firewall") or {}).get("compliance_digest_every_n_tick") or 144)
    if ctx["tick_no"] % every != 1 and ctx["tick_no"] != 1:
        return {"skip": True, "reason": f"every_{every}_ticks"}
    digest_dir = _ROOT / "data" / "firewall" / "daily_compliance_digest"
    digest_dir.mkdir(parents=True, exist_ok=True)
    today = _dt.datetime.now(_dt.timezone.utc).date().isoformat()
    out_path = digest_dir / f"{today}.json"
    if out_path.exists():
        return {"skip": True, "path": str(out_path.relative_to(_ROOT))}

    from siqqis_core.api.firewall_router import build_situation
    from siqqis_core.firewall.events import is_synthetic, read_jsonl_tail
    from scripts.firewall.immune_learner import read_drills_recent

    situation = build_situation(_ROOT)
    arsenal_snapshot = {
        "loaded": situation["arsenal"]["data_quality"] == "ok",
        "data_quality": situation["arsenal"]["data_quality"],
        "posture": situation["posture"],
        "layers_on": situation["layers_on"],
        "layers_total": situation["layers_total"],
    }
    capability_coverage_snap = _capability_coverage(situation)
    drills_read = read_drills_recent(_ROOT, 3)
    drills_recent_tail = drills_read["drills"]
    attack_log_health = {
        "present": situation["stranger_attempts"]["data_quality"] == "ok",
        "data_quality": situation["stranger_attempts"]["data_quality"],
        "honey_triggered": situation["stranger_attempts"]["honey_triggered"],
        "honey_triggered_24h": situation["stranger_attempts"]["honey_triggered_24h"],
        "synthetic_excluded": situation["stranger_attempts"]["synthetic_excluded"],
    }
    drill_schedule_snap = _load_drill_schedule_cfg() or {"loaded": False, "reason": "file_missing"}
    stage_history_read = read_jsonl_tail(_ROOT / "data" / "firewall" / "stage_coverage_history.jsonl", max_lines=10)
    capability_history_tail = stage_history_read["events"]
    immune_path = _ROOT / "data" / "firewall" / "immune_suggestions" / "latest.json"
    if immune_path.exists():
        try:
            immune_snap = json.loads(immune_path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            immune_snap = {"status": "error", "reason": f"{type(exc).__name__}:{exc}"}
    else:
        immune_snap = {"status": "unknown", "reason": "file_missing"}

    whitepaper_path = _ROOT / "docs" / "platform" / "SIQQIS_OFFENSIVE_FIREWALL_COMPLIANCE_WHITEPAPER.md"
    whitepaper_info: dict[str, Any] = {
        "present": bool(whitepaper_path.exists()),
        "mtime": None,
        "size": None,
    }
    if whitepaper_info["present"]:
        try:
            st = whitepaper_path.stat()
            whitepaper_info["mtime"] = (
                _dt.datetime.fromtimestamp(st.st_mtime, _dt.timezone.utc).isoformat().replace("+00:00", "Z")
            )
            whitepaper_info["size"] = int(st.st_size)
        except Exception:
            pass

    sop_path = _ROOT / "docs" / "sop" / "OFFENSIVE_FIREWALL_SOP.md"
    sop_coverage: dict[str, Any] = {"present": bool(sop_path.exists())}
    if sop_coverage["present"]:
        try:
            text = sop_path.read_text(encoding="utf-8", errors="ignore")
            required_scenes = [
                "场景 L",
                "场景 M",
                "场景 N",
                "场景 O",
                "场景 P",
                "场景 Q",
                "场景 R",
                "场景 S",
                "场景 T",
            ]
            sop_coverage["scenes"] = {s: (s in text) for s in required_scenes}
            # 兼容 v0.3（L/M/N）· v0.4（O/P/Q）· v0.5（R/S/T）
            sop_coverage["ui_trinity_ready"] = all(
                sop_coverage["scenes"].get(k, False) for k in ("场景 L", "场景 M", "场景 N")
            )
            sop_coverage["sprint1_ready"] = all(
                sop_coverage["scenes"].get(k, False)
                for k in ("场景 L", "场景 M", "场景 N", "场景 O", "场景 P", "场景 Q")
            )
            sop_coverage["sprint2_ready"] = all(sop_coverage["scenes"].values())
        except Exception as e:
            sop_coverage["error"] = str(e)[:120]

    verdict_mix: dict[str, Any] = {}
    synthetic_mix: dict[str, Any] = {}
    attack_read = read_jsonl_tail(_ROOT / "data" / "firewall" / "attack_log.jsonl", max_lines=500)
    if attack_read["status"] == "ok":
        for event in attack_read["events"]:
            mix = synthetic_mix if is_synthetic(event) else verdict_mix
            value = str(event.get("verdict") or event.get("type") or "?")
            mix[value] = int(mix.get(value, 0)) + 1
    else:
        verdict_mix["_error"] = attack_read.get("reason")

    toggle_tail = ""
    toggle_log = _ROOT / "logs" / "firewall" / "toggle.log"
    try:
        if toggle_log.exists():
            tls = toggle_log.read_text(encoding="utf-8").splitlines()[-30:]
            toggle_tail = "\n".join(tls[-10:])
    except OSError as exc:
        toggle_tail = f"read_error:{type(exc).__name__}"

    compliance_alerts: list[str] = []
    if not whitepaper_info["present"]:
        compliance_alerts.append("whitepaper_missing")
    if sop_coverage.get("present") and not sop_coverage.get("ui_trinity_ready", True):
        compliance_alerts.append("sop_scenes_l_m_n_incomplete")
    if sop_coverage.get("present") and not sop_coverage.get("sprint1_ready", True):
        compliance_alerts.append("sop_scenes_o_p_q_incomplete")
    if sop_coverage.get("present") and not sop_coverage.get("sprint2_ready", True):
        compliance_alerts.append("sop_scenes_r_s_t_incomplete")
    if arsenal_snapshot.get("loaded") is False:
        compliance_alerts.append(f"arsenal_unloaded:{arsenal_snapshot.get('reason', 'unknown')}")
    if not capability_coverage_snap.get("loaded"):
        compliance_alerts.append(f"capability_coverage_unloaded:{capability_coverage_snap.get('data_quality', 'unknown')}")
    if isinstance(attack_log_health, dict) and attack_log_health.get("present") is False:
        compliance_alerts.append("attack_log_absent")
    if drills_read["status"] != "ok":
        compliance_alerts.append(f"drills_unavailable:{drills_read.get('reason', drills_read['status'])}")
    if immune_snap.get("status") != "ok":
        compliance_alerts.append(f"immune_suggestions_unavailable:{immune_snap.get('reason', immune_snap.get('status'))}")

    payload = {
        "ok": True,
        "ts": _dt.datetime.now(_dt.timezone.utc).isoformat().replace("+00:00", "Z"),
        "tick": ctx["tick_no"],
        "verdict_mix": verdict_mix,
        "synthetic_event_mix": synthetic_mix,
        "toggle_log_tail": toggle_tail,
        "king_phrase_audit": "see lineage type firewall_http_toggle for HTTP actions",
        "arsenal": {
            "loaded": bool(arsenal_snapshot.get("loaded")),
            "data_quality": arsenal_snapshot.get("data_quality"),
            "posture": arsenal_snapshot.get("posture"),
            "layers_on": arsenal_snapshot.get("layers_on"),
            "layers_total": arsenal_snapshot.get("layers_total"),
        },
        "capability_coverage": {
            "loaded": capability_coverage_snap.get("loaded", False),
            "data_quality": capability_coverage_snap.get("data_quality"),
            "total_on": capability_coverage_snap.get("total_on"),
            "total_weapons": capability_coverage_snap.get("total_weapons"),
            "per_capability_on": {
                name: info.get("on") for name, info in capability_coverage_snap.get("capabilities", {}).items()
            },
        },
        "drills_recent_tail": drills_recent_tail,
        "attack_log_24h_health": attack_log_health,
        "drill_schedule": {
            "enabled": drill_schedule_snap.get("enabled"),
            "interval_hours": drill_schedule_snap.get("interval_hours"),
            "next_scenario": drill_schedule_snap.get("next_scenario"),
            "next_run_ts": drill_schedule_snap.get("next_run_ts"),
            "rotation": drill_schedule_snap.get("rotation"),
        },
        "capability_coverage_history_tail": capability_history_tail,
        "immune_suggestions": {
            "status": immune_snap.get("status", "unknown"),
            "count": immune_snap.get("count"),
            "generated_at": immune_snap.get("generated_at"),
            "actions": [s.get("action") for s in (immune_snap.get("suggestions") or [])],
        },
        "source_status": {
            "arsenal": arsenal_snapshot.get("data_quality"),
            "drills": drills_read["status"],
            "attack_log": attack_log_health.get("data_quality"),
            "stage_history": stage_history_read["status"],
            "immune_suggestions": immune_snap.get("status", "unknown"),
        },
        "whitepaper": whitepaper_info,
        "sop_coverage": sop_coverage,
        "compliance_alerts": compliance_alerts,
    }
    try:
        out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as e:
        return {"error": str(e)}
    return {"written": True, "path": str(out_path.relative_to(_ROOT))}


def _step_firewall_weekly_drill(ctx: dict[str, Any]) -> dict[str, Any]:
    """SOP §O · 红队自动排班（v0.6 · 读 drill_schedule.yaml · 回退到 guardian.firewall.*）。

    合规硬门闸：
      - 端口 ∈ {7099, 8000, 8099}
      - 场景 ∈ {light, scraper, fake_admin, ua_spoof}
      - rounds ≤ 3
    `rotation` 每次轮换（last_scheduled_run.rotation_index++）。
    """
    schedule_cfg = _load_drill_schedule_cfg()
    cfg_fw = ctx["cfg"].get("firewall") or {}

    requires_adr_approved: dict[str, str] = {}
    if schedule_cfg:
        sched = schedule_cfg.get("schedule") or {}
        policy = schedule_cfg.get("policy") or {}
        enabled = bool(sched.get("enabled", False))
        interval_h = int(sched.get("interval_hours") or 168)
        rotation = list(sched.get("rotation") or ["light"])
        target_port = int(sched.get("target_port") or 7099)
        rounds = int(sched.get("rounds") or 1)
        allowed_ports = set(policy.get("allowed_ports") or [7099, 8000, 8099])
        allowed_scenarios = set(policy.get("allowed_scenarios") or ["light", "scraper", "fake_admin", "ua_spoof"])
        max_rounds = int(policy.get("max_rounds") or 3)
        # v1.2 · G25 · ADR 批准态门闩映射：{scenario: adr_id}
        requires_adr_approved = dict(policy.get("requires_adr_approved") or {})
        source = "drill_schedule.yaml"
    else:
        enabled = bool(cfg_fw.get("weekly_drill_enabled", False))
        interval_h = int(cfg_fw.get("weekly_drill_interval_hours") or 168)
        rotation = [str(cfg_fw.get("weekly_drill_scenario") or "light")]
        target_port = int(cfg_fw.get("weekly_drill_target_port") or 7099)
        rounds = 1
        allowed_ports = {7099, 8000, 8099}
        allowed_scenarios = {"light", "scraper", "fake_admin", "ua_spoof"}
        max_rounds = 3
        source = "guardian.firewall.*"

    if not enabled:
        return {"skip": True, "reason": "disabled_by_config", "source": source}
    if ctx.get("low_power"):
        return {"paused": True, "reason": "low_power", "source": source}
    if target_port not in allowed_ports:
        return {"error": f"refuse_non_local_port:{target_port}", "source": source}
    if rounds > max_rounds or rounds < 1:
        return {"error": f"refuse_rounds:{rounds}_max_{max_rounds}", "source": source}

    drills_dir = _ROOT / "data" / "firewall" / "drills"
    drills_dir.mkdir(parents=True, exist_ok=True)
    last_run_file = drills_dir / "last_scheduled_run.json"
    last_run: dict[str, Any] = {}
    if last_run_file.exists():
        try:
            last_run = json.loads(last_run_file.read_text(encoding="utf-8-sig") or "{}")
        except Exception:
            last_run = {}

    # 到点检查：基于 last_ts + interval_hours
    now_dt = _dt.datetime.now(_dt.timezone.utc)
    due = True
    last_ts = last_run.get("ts")
    if last_ts:
        try:
            last_dt = _dt.datetime.fromisoformat(str(last_ts).replace("Z", "+00:00"))
            if (now_dt - last_dt) < _dt.timedelta(hours=interval_h):
                due = False
        except Exception:
            due = True
    if not due:
        return {
            "skip": True,
            "reason": f"not_due_yet_interval_{interval_h}h",
            "next_run_after": last_ts,
            "source": source,
        }

    rot_idx = int(last_run.get("rotation_index", -1)) + 1
    if rotation:
        rot_idx %= len(rotation)
    scenario = rotation[rot_idx] if rotation else "light"
    if scenario not in allowed_scenarios:
        return {"error": f"refuse_scenario:{scenario}", "source": source}

    # v1.2 · G25 · ADR 批准态门闩：若 scenario ∈ requires_adr_approved · ADR 未批则跳过
    # 纪律：永不自动挂未批准的 scenario · 任何灰度上线都须大王人工 CLI 批 ADR
    if scenario in requires_adr_approved:
        adr_id = requires_adr_approved[scenario]
        try:
            from scripts.firewall import adr_approval_gate as _gate  # type: ignore

            gate_res = _gate.check(adr_id)
            if not gate_res.get("approved"):
                return {
                    "skip": True,
                    "reason": f"adr_gate_blocked:{scenario}_needs_{adr_id}",
                    "scenario": scenario,
                    "adr_id": adr_id,
                    "adr_status": gate_res.get("status"),
                    "source": source,
                    "policy_note": "v1.2 G25 · ADR 未批准前不挂真 drill · 见 scripts/firewall/adr_approval_gate.py",
                }
        except Exception as e:
            # 守卡悲观姿态：门闩模块挂了也拒绝执行（fail-closed）
            return {
                "skip": True,
                "reason": f"adr_gate_module_unavailable:{e.__class__.__name__}",
                "scenario": scenario,
                "adr_id": adr_id,
                "source": source,
                "policy_note": "v1.2 G25 · gate 模块异常 · fail-closed 拒跑",
            }

    drill_py = _ROOT / "scripts" / "firewall" / "red_team_drill.py"
    if not drill_py.exists():
        return {"error": "drill_missing", "source": source}
    try:
        r = _silent_run(
            [
                sys.executable,
                str(drill_py),
                "--scenario",
                scenario,
                "--target",
                f"http://127.0.0.1:{target_port}",
                "--rounds",
                str(rounds),
            ],
            capture_output=True,
            text=True,
            timeout=60,
            cwd=str(_ROOT),
        )
        # 写 last_scheduled_run.json
        last_run_file.write_text(
            json.dumps(
                {
                    "ts": now_dt.isoformat().replace("+00:00", "Z"),
                    "scenario": scenario,
                    "target_port": target_port,
                    "rounds": rounds,
                    "rotation_index": rot_idx,
                    "rc": r.returncode,
                    "source": source,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        return {
            "executed": True,
            "scenario": scenario,
            "target_port": target_port,
            "rounds": rounds,
            "rotation_index": rot_idx,
            "rc": r.returncode,
            "source": source,
            "stdout_tail": (r.stdout or "")[-300:],
            "stderr_tail": (r.stderr or "")[-200:],
        }
    except subprocess.TimeoutExpired:
        return {"error": "timeout_60s", "source": source}
    except Exception as e:
        return {"error": str(e)[:200], "source": source}


def _step_firewall_attack_log_audit(ctx: dict[str, Any]) -> dict[str, Any]:
    """SOP §P · attack_log 自动抽检（默认每 12 tick · low_power 跳过）。"""
    cfg_fw = ctx["cfg"].get("firewall") or {}
    if not bool(cfg_fw.get("attack_log_audit_enabled", True)):
        return {"skip": True, "reason": "disabled_by_config"}
    if ctx.get("low_power"):
        return {"paused": True, "reason": "low_power"}
    every = int(cfg_fw.get("attack_log_audit_every_n_tick") or 72)
    if ctx["tick_no"] % every != 1 and ctx["tick_no"] != 1:
        return {"skip": True, "reason": f"every_{every}_ticks"}
    tail_n = int(cfg_fw.get("attack_log_audit_tail") or 50)
    review_py = _ROOT / "scripts" / "firewall" / "attack_log_review.py"
    out_dir = _ROOT / "data" / "firewall" / "attack_log_audit"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H")
    out_path = out_dir / f"{stamp}.json"
    if out_path.exists():
        return {"skip": True, "reason": "already_this_hour", "path": str(out_path.relative_to(_ROOT))}
    if not review_py.exists():
        return {"error": "review_missing"}
    try:
        r = _silent_run(
            [sys.executable, str(review_py), "--tail", str(tail_n), "--json-summary"],
            capture_output=True,
            text=True,
            timeout=45,
            cwd=str(_ROOT),
        )
        raw = (r.stdout or "").strip()
        summary: Any
        try:
            summary = json.loads(raw) if raw else {"raw": ""}
        except Exception:
            summary = {"raw_tail": raw[-400:]}
        payload = {
            "ts": _dt.datetime.now(_dt.timezone.utc).isoformat().replace("+00:00", "Z"),
            "tail": tail_n,
            "rc": r.returncode,
            "summary": summary,
            "stderr_tail": (r.stderr or "")[-200:],
        }
        out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return {"written": True, "path": str(out_path.relative_to(_ROOT))}
    except subprocess.TimeoutExpired:
        return {"error": "timeout_45s"}
    except Exception as e:
        return {"error": str(e)[:200]}


def _step_firewall_stage_coverage_history(ctx: dict[str, Any]) -> dict[str, Any]:
    """SOP §S · 八域能力覆盖历史时序写入（默认每 12 tick · 1 行 JSONL）。"""
    cfg_fw = ctx["cfg"].get("firewall") or {}
    if not bool(cfg_fw.get("stage_coverage_history_enabled", True)):
        return {"skip": True, "reason": "disabled_by_config"}
    if ctx.get("low_power"):
        return {"paused": True, "reason": "low_power"}
    every = int(cfg_fw.get("stage_coverage_history_every_n_tick") or 72)
    if ctx["tick_no"] % every != 1 and ctx["tick_no"] != 1:
        return {"skip": True, "reason": f"every_{every}_ticks"}
    from siqqis_core.api.firewall_router import build_situation

    situation = build_situation(_ROOT)
    cov = _capability_coverage(situation)
    if not cov["loaded"]:
        return {"error": "capability_coverage_unavailable", "data_quality": cov["data_quality"]}
    out_path = _ROOT / "data" / "firewall" / "stage_coverage_history.jsonl"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    line = {
        "ts": _dt.datetime.now(_dt.timezone.utc).isoformat().replace("+00:00", "Z"),
        "total_on": cov["total_on"],
        "total_weapons": cov["total_weapons"],
        "capabilities": cov["capabilities"],
    }
    try:
        with out_path.open("a", encoding="utf-8") as fp:
            fp.write(json.dumps(line, ensure_ascii=False) + "\n")
    except OSError as exc:
        return {"error": f"write_fail:{type(exc).__name__}"}

    trim_error = None
    try:
        raw = out_path.read_text(encoding="utf-8-sig").splitlines()
        if len(raw) > 365:
            out_path.write_text("\n".join(raw[-365:]) + "\n", encoding="utf-8")
    except OSError as exc:
        trim_error = f"{type(exc).__name__}:{exc}"
    return {
        "written": True,
        "total_on": line["total_on"],
        "total_weapons": line["total_weapons"],
        "trim_error": trim_error,
    }


def _step_firewall_immune_learner(ctx: dict[str, Any]) -> dict[str, Any]:
    """SOP §T · v0.6 · G9 · 免疫学习快照（默认每 24 tick · 不自动改配置）。"""
    cfg_fw = ctx["cfg"].get("firewall") or {}
    if not bool(cfg_fw.get("immune_learner_enabled", True)):
        return {"skip": True, "reason": "disabled_by_config"}
    if ctx.get("low_power"):
        return {"paused": True, "reason": "low_power"}
    every = int(cfg_fw.get("immune_learner_every_n_tick") or 144)
    if ctx["tick_no"] % every != 1 and ctx["tick_no"] != 1:
        return {"skip": True, "reason": f"every_{every}_ticks"}
    script = _ROOT / "scripts" / "firewall" / "immune_learner.py"
    if not script.exists():
        return {"error": "immune_learner_missing"}
    try:
        r = _silent_run(
            [sys.executable, str(script), "--once", "--json"],
            capture_output=True,
            text=True,
            timeout=30,
            cwd=str(_ROOT),
        )
        summary: Any
        try:
            summary = json.loads((r.stdout or "").strip() or "{}")
        except Exception:
            summary = {"raw_tail": (r.stdout or "")[-200:]}
        return {
            "executed": True,
            "rc": r.returncode,
            "count": summary.get("count") if isinstance(summary, dict) else None,
            "signals": (summary.get("signals") if isinstance(summary, dict) else None),
        }
    except subprocess.TimeoutExpired:
        return {"error": "timeout_30s"}
    except Exception as e:
        return {"error": str(e)[:200]}


def _step_firewall_ml_baseline(ctx: dict[str, Any]) -> dict[str, Any]:
    """SOP §AA · v0.8 · G15 · 每 N tick 刷新 ML 训练基线（只读样本 · 不训练）。"""
    cfg_fw = ctx["cfg"].get("firewall") or {}
    if not bool(cfg_fw.get("ml_baseline_enabled", True)):
        return {"skip": True, "reason": "disabled_by_config"}
    if ctx.get("low_power"):
        return {"paused": True, "reason": "low_power"}
    every = int(cfg_fw.get("ml_baseline_every_n_tick") or 2016)
    if ctx["tick_no"] % every != 1 and ctx["tick_no"] != 1:
        return {"skip": True, "reason": f"every_{every}_ticks"}
    script = _ROOT / "scripts" / "firewall" / "ml_trainer.py"
    if not script.exists():
        return {"error": "ml_trainer_missing"}
    try:
        r = _silent_run(
            [sys.executable, str(script), "--baseline"],
            capture_output=True,
            text=True,
            timeout=30,
            cwd=str(_ROOT),
        )
        return {
            "executed": True,
            "rc": r.returncode,
            "stdout_tail": (r.stdout or "")[-200:],
            "stderr_tail": (r.stderr or "")[-200:],
        }
    except subprocess.TimeoutExpired:
        return {"error": "timeout_30s"}
    except Exception as e:
        return {"error": str(e)[:200]}


def _step_firewall_immune_sample_archive(ctx: dict[str, Any]) -> dict[str, Any]:
    """SOP §X · v0.7 · G11 骨架 · 每日归档一份 ML 训练样本（默认每 288 tick · 约 24h）。"""
    cfg_fw = ctx["cfg"].get("firewall") or {}
    if not bool(cfg_fw.get("immune_sample_enabled", True)):
        return {"skip": True, "reason": "disabled_by_config"}
    if ctx.get("low_power"):
        return {"paused": True, "reason": "low_power"}
    every = int(cfg_fw.get("immune_sample_every_n_tick") or 288)
    if ctx["tick_no"] % every != 1 and ctx["tick_no"] != 1:
        return {"skip": True, "reason": f"every_{every}_ticks"}
    script = _ROOT / "scripts" / "firewall" / "immune_sample_collector.py"
    if not script.exists():
        return {"error": "sample_collector_missing"}
    try:
        r = _silent_run(
            [sys.executable, str(script), "--once"],
            capture_output=True,
            text=True,
            timeout=30,
            cwd=str(_ROOT),
        )
        return {
            "executed": True,
            "rc": r.returncode,
            "stdout_tail": (r.stdout or "")[-200:],
            "stderr_tail": (r.stderr or "")[-200:],
        }
    except subprocess.TimeoutExpired:
        return {"error": "timeout_30s"}
    except Exception as e:
        return {"error": str(e)[:200]}


def _step_firewall_cooldown_daily(ctx: dict[str, Any]) -> dict[str, Any]:
    """SOP §AG · v1.0 · G22 · 每日生成免疫冷冻日报（只读 · 永不自动 apply）。"""
    cfg_fw = ctx["cfg"].get("firewall") or {}
    if not bool(cfg_fw.get("cooldown_daily_enabled", True)):
        return {"skip": True, "reason": "disabled_by_config"}
    if ctx.get("low_power"):
        return {"paused": True, "reason": "low_power"}
    every = int(cfg_fw.get("cooldown_daily_every_n_tick") or 288)
    if ctx["tick_no"] % every != 1 and ctx["tick_no"] != 1:
        return {"skip": True, "reason": f"every_{every}_ticks"}
    script = _ROOT / "scripts" / "firewall" / "cooldown_daily_report.py"
    if not script.exists():
        return {"error": "cooldown_daily_report_missing"}
    try:
        r = _silent_run(
            [sys.executable, str(script)],
            capture_output=True,
            text=True,
            timeout=30,
            cwd=str(_ROOT),
        )
        return {
            "executed": True,
            "rc": r.returncode,
            "stdout_tail": (r.stdout or "")[-200:],
            "stderr_tail": (r.stderr or "")[-200:],
        }
    except subprocess.TimeoutExpired:
        return {"error": "timeout_30s"}
    except Exception as e:
        return {"error": str(e)[:200]}


def _step_firewall_dual_track_consistency(ctx: dict[str, Any]) -> dict[str, Any]:
    """SOP §AN · v1.3 · G29 · 双轨一致性守卡（detector ↔ verdict_v2 drift）。"""
    cfg_fw = ctx["cfg"].get("firewall") or {}
    if not bool(cfg_fw.get("dual_track_consistency_enabled", True)):
        return {"skip": True, "reason": "disabled_by_config"}
    if ctx.get("low_power"):
        return {"paused": True, "reason": "low_power"}
    every = int(cfg_fw.get("dual_track_consistency_every_n_tick") or 288)
    if ctx["tick_no"] % every != 1 and ctx["tick_no"] != 1:
        return {"skip": True, "reason": f"every_{every}_ticks"}
    script = _ROOT / "scripts" / "firewall" / "dual_track_consistency.py"
    if not script.exists():
        return {"error": "dual_track_consistency_missing"}
    try:
        r = _silent_run(
            [sys.executable, str(script), "--persist", "--json"],
            capture_output=True,
            text=True,
            timeout=30,
            cwd=str(_ROOT),
        )
        alerted = False
        state = "unknown"
        try:
            parsed = json.loads(r.stdout or "{}")
            alerted = bool(parsed.get("alerted"))
            state = str(parsed.get("state") or "unknown")
        except Exception:
            pass
        return {
            "executed": True,
            "rc": r.returncode,
            "state": state,
            "alerted": alerted,
            "stdout_tail": (r.stdout or "")[-400:],
            "stderr_tail": (r.stderr or "")[-200:],
            "policy_note": "drift 仅提示 · 绝不自动升档 verdict_v2",
        }
    except subprocess.TimeoutExpired:
        return {"error": "timeout_30s"}
    except Exception as e:
        return {"error": str(e)[:200]}


def _step_firewall_predictive_drift_kl(ctx: dict[str, Any]) -> dict[str, Any]:
    """v1.4 · G32 · history 分布对称 KL（只观测 · 不写 verdict_v2）。"""
    cfg_fw = ctx["cfg"].get("firewall") or {}
    if not bool(cfg_fw.get("predictive_drift_kl_enabled", True)):
        return {"skip": True, "reason": "disabled_by_config"}
    if ctx.get("low_power"):
        return {"paused": True, "reason": "low_power"}
    every = int(cfg_fw.get("predictive_drift_kl_every_n_tick") or 288)
    if ctx["tick_no"] % every != 1 and ctx["tick_no"] != 1:
        return {"skip": True, "reason": f"every_{every}_ticks"}
    script = _ROOT / "scripts" / "firewall" / "predictive_drift_kl.py"
    if not script.exists():
        return {"error": "predictive_drift_kl_missing"}
    try:
        r = _silent_run(
            [sys.executable, str(script), "--json", "--persist"],
            capture_output=True,
            text=True,
            timeout=30,
            cwd=str(_ROOT),
        )
        parsed: dict[str, Any] = {}
        try:
            parsed = json.loads(r.stdout or "{}")
        except Exception:
            pass
        return {
            "executed": True,
            "rc": r.returncode,
            "state": parsed.get("state"),
            "symmetric_kl": parsed.get("symmetric_kl"),
            "alerted": bool(parsed.get("alerted")),
            "stdout_tail": (r.stdout or "")[-400:],
            "stderr_tail": (r.stderr or "")[-200:],
        }
    except subprocess.TimeoutExpired:
        return {"error": "timeout_30s"}
    except Exception as e:
        return {"error": str(e)[:200]}


def _step_firewall_reverse_drift_audit(ctx: dict[str, Any]) -> dict[str, Any]:
    """v1.4 · G34 · detector quiet + verdict_v2 engaged 观测审计（仅计数落盘）。"""
    cfg_fw = ctx["cfg"].get("firewall") or {}
    if not bool(cfg_fw.get("reverse_drift_audit_enabled", True)):
        return {"skip": True, "reason": "disabled_by_config"}
    if ctx.get("low_power"):
        return {"paused": True, "reason": "low_power"}
    every = int(cfg_fw.get("reverse_drift_audit_every_n_tick") or 288)
    if ctx["tick_no"] % every != 1 and ctx["tick_no"] != 1:
        return {"skip": True, "reason": f"every_{every}_ticks"}
    script = _ROOT / "scripts" / "firewall" / "reverse_drift_auditor.py"
    if not script.exists():
        return {"error": "reverse_drift_auditor_missing"}
    try:
        r = _silent_run(
            [sys.executable, str(script), "--json", "--persist", "--hours", "168"],
            capture_output=True,
            text=True,
            timeout=30,
            cwd=str(_ROOT),
        )
        parsed: dict[str, Any] = {}
        try:
            parsed = json.loads(r.stdout or "{}")
        except Exception:
            pass
        return {
            "executed": True,
            "rc": r.returncode,
            "reverse_drift_pattern_count": parsed.get("reverse_drift_pattern_count"),
            "records_scanned": parsed.get("records_scanned"),
            "evidence_path": parsed.get("evidence_path"),
            "stdout_tail": (r.stdout or "")[-400:],
            "stderr_tail": (r.stderr or "")[-200:],
        }
    except subprocess.TimeoutExpired:
        return {"error": "timeout_30s"}
    except Exception as e:
        return {"error": str(e)[:200]}


def _step_firewall_sessions_backfill(ctx: dict[str, Any]) -> dict[str, Any]:
    """eng-offensive-firewall · W11.3 · 每 1h 从 honey_trap_catches 回填到 attack_sessions。"""
    try:
        if ctx.get("low_power"):
            return {"paused": True, "reason": "low_power"}

        fw_dir = _ROOT / "data" / "firewall"
        last_run_file = fw_dir / "sessions_backfill_last_run.json"
        last_run_file.parent.mkdir(parents=True, exist_ok=True)

        interval_h = 1.0
        now_dt = _dt.datetime.now(_dt.timezone.utc)
        if last_run_file.exists():
            try:
                last_ts = json.loads(last_run_file.read_text(encoding="utf-8") or "{}").get("ts")
                if last_ts:
                    last_dt = _dt.datetime.fromisoformat(str(last_ts).replace("Z", "+00:00"))
                    if (now_dt - last_dt) < _dt.timedelta(hours=interval_h):
                        return {"skip": True, "reason": f"not_due_yet_interval_{interval_h}h"}
            except Exception:
                pass

        from scripts.firewall.attack_sessions_backfill import backfill as _bf

        res = _bf()

        last_run_file.write_text(
            json.dumps(
                {
                    "ts": _dt.datetime.now(_dt.timezone.utc).isoformat().replace("+00:00", "Z"),
                    "interval_hours": interval_h,
                    "written": res.get("written", 0),
                    "skipped_dup": res.get("skipped_dup", 0),
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        return {
            "ran": True,
            "catches_read": res.get("catches_read", 0),
            "sessions_aggregated": res.get("sessions_aggregated", 0),
            "written": res.get("written", 0),
            "skipped_dup": res.get("skipped_dup", 0),
            "errors": len(res.get("errors") or []),
        }
    except Exception as exc:
        return {"error": f"{type(exc).__name__}: {exc}"}


def _step_firewall_kpi_weekly(ctx: dict[str, Any]) -> dict[str, Any]:
    """eng-offensive-firewall · W11.2 · 每 168h 计算一次 MSR/ARC KPI。"""
    try:
        fw_dir = _ROOT / "data" / "firewall"
        last_run_file = fw_dir / "kpi_last_run.json"
        last_run_file.parent.mkdir(parents=True, exist_ok=True)

        if ctx.get("low_power"):
            return {"paused": True, "reason": "low_power"}

        interval_h = 168
        now_dt = _dt.datetime.now(_dt.timezone.utc)
        due = True
        if last_run_file.exists():
            try:
                last_ts = json.loads(last_run_file.read_text(encoding="utf-8") or "{}").get("ts")
                if last_ts:
                    last_dt = _dt.datetime.fromisoformat(str(last_ts).replace("Z", "+00:00"))
                    if (now_dt - last_dt) < _dt.timedelta(hours=interval_h):
                        due = False
            except Exception:
                due = True

        # 先暴露现态（即使未 due）
        msr_weekly = fw_dir / "msr_weekly.json"
        arc_weekly = fw_dir / "arc_weekly.json"
        snapshot: dict[str, Any] = {}
        for name, path in (("msr", msr_weekly), ("arc", arc_weekly)):
            if path.exists():
                try:
                    snapshot[name] = json.loads(path.read_text(encoding="utf-8-sig") or "{}")
                except Exception:
                    snapshot[name] = {"error": "parse_fail"}

        if not due:
            return {
                "skip": True,
                "reason": f"not_due_yet_interval_{interval_h}h",
                "msr": snapshot.get("msr", {}).get("msr"),
                "arc": snapshot.get("arc", {}).get("arc"),
                "msr_alert": snapshot.get("msr", {}).get("msr_alert"),
                "session_count": snapshot.get("msr", {}).get("session_count"),
            }

        # 到点：调子进程算 + 写盘
        import subprocess as _sp

        res = _sp.run(
            [sys.executable, str(_ROOT / "scripts" / "firewall" / "kpi_msr_arc.py"), "--quiet"],
            cwd=str(_ROOT),
            capture_output=True,
            text=True,
            timeout=60,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )

        last_run_file.write_text(
            json.dumps(
                {
                    "ts": _dt.datetime.now(_dt.timezone.utc).isoformat().replace("+00:00", "Z"),
                    "interval_hours": interval_h,
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        # 再读一次最新
        snapshot2: dict[str, Any] = {}
        for name, path in (("msr", msr_weekly), ("arc", arc_weekly)):
            if path.exists():
                try:
                    snapshot2[name] = json.loads(path.read_text(encoding="utf-8-sig") or "{}")
                except Exception:
                    pass

        return {
            "ran": True,
            "rc": res.returncode,
            "msr": snapshot2.get("msr", {}).get("msr"),
            "arc": snapshot2.get("arc", {}).get("arc"),
            "msr_alert": snapshot2.get("msr", {}).get("msr_alert"),
            "session_count": snapshot2.get("msr", {}).get("session_count"),
        }
    except Exception as exc:
        return {"error": f"{type(exc).__name__}: {exc}"}
