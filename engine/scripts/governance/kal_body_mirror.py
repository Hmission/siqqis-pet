"""Kal Body Mirror · 奴家全身镜 · 6 环单页投影器。

只读消费六个数据源（神经骨架 / 系统肌肉 / 免疫系统 / 本体感觉 / 业务器官 / 长大事件）→
输出 ``data/_governance/kal_body_mirror_latest.md`` 单页 markdown。

设计文档：``docs/platform/KAL_BODY_MIRROR_DESIGN.md``
SOP：``docs/sop/KAL_BODY_MIRROR_SOP.md``

红线：
- 零副作用（除写镜子文件本身）。
- partial 真值闸：缺源标 ``partial=true``，不折算 0、不伪健康。
- 不调 LLM、不改 manifest、不取代硅炁 UI。

CLI：
    python scripts/governance/kal_body_mirror.py            # 写 latest.md
    python scripts/governance/kal_body_mirror.py --json     # 同时落 latest.json
    python scripts/governance/kal_body_mirror.py --stdout   # 直出 stdout 不写文件
    python scripts/governance/kal_body_mirror.py --quick    # 跳过 git（Ring 6 partial）
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
# Windows 管道/PowerShell 重定向下 stdout 回落 GBK，打印 ✅/❌/🔒/↔ 等字符即 UnicodeEncodeError；
# 本脚本判成败只信退出码 → 崩溃会把全绿伪装成失败（家规先例: safe_stage.py / hook_health.py /
# check_code_norms.py）。自含导入 + 异常不抛：补保护绝不反碎宿主脚本。
try:
    import sys as _siqqis_core_guard_sys
    for _siqqis_core_guard_s in (_siqqis_core_guard_sys.stdout, _siqqis_core_guard_sys.stderr):
        if hasattr(_siqqis_core_guard_s, "reconfigure"):
            _siqqis_core_guard_s.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = Path(__file__).resolve().parents[2]
DATA_GOV = ROOT / "data" / "_governance"
LATEST_MD = DATA_GOV / "kal_body_mirror_latest.md"
LATEST_JSON = DATA_GOV / "kal_body_mirror_latest.json"
HISTORY_DIR = DATA_GOV / "kal_body_mirror_history"
HISTORY_KEEP = 30


@dataclass
class RingResult:
    """每个 Ring 的标准结果格式。"""

    ring_id: int
    name_zh: str
    name_en: str
    partial: bool = False
    fields: Dict[str, Any] = field(default_factory=dict)
    errors: List[str] = field(default_factory=list)
    posture: str = "unknown"  # ok | watch | alert | unknown


def _now_iso_local() -> str:
    """返回本地时区 ISO 时间字符串。"""
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _now_utc_iso() -> str:
    """返回 UTC ISO 时间字符串。"""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _safe_read_json(path: Path) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """读取 JSON 文件，失败返回 (None, error_msg)。"""
    if not path.exists():
        return None, f"file not found: {path.relative_to(ROOT) if path.is_relative_to(ROOT) else path}"
    try:
        return json.loads(path.read_text(encoding="utf-8")), None
    except (json.JSONDecodeError, OSError) as exc:
        return None, f"read error: {type(exc).__name__}: {str(exc)[:100]}"


def _file_age_minutes(path: Path) -> Optional[float]:
    """返回文件最后修改时间到现在的分钟数。"""
    if not path.exists():
        return None
    try:
        mtime = datetime.fromtimestamp(path.stat().st_mtime)
        delta = datetime.now() - mtime
        return delta.total_seconds() / 60.0
    except OSError:
        return None


# ----------------------------------------------------------------------------
# Ring 1 · 神经骨架（星图）
# ----------------------------------------------------------------------------


def collect_ring1_starmap() -> RingResult:
    ring = RingResult(ring_id=1, name_zh="神经骨架", name_en="nervous_skeleton")
    digest_script = ROOT / "siqqis_core" / "src" / "siqqis_core" / "scripts" / "governance" / "starmap_query.py"
    if not digest_script.exists():
        ring.partial = True
        ring.errors.append(f"starmap_query.py not found at {digest_script.relative_to(ROOT)}")
        return ring
    try:
        result = subprocess.run(
            [sys.executable, str(digest_script), "digest", "--json"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            timeout=20,
            encoding="utf-8",
            errors="replace",
        )
    except subprocess.TimeoutExpired:
        ring.partial = True
        ring.errors.append("starmap_query digest timeout (>20s)")
        return ring
    except OSError as exc:
        ring.partial = True
        ring.errors.append(f"subprocess error: {exc}")
        return ring

    if result.returncode != 0:
        ring.partial = True
        ring.errors.append(f"digest exit={result.returncode}: {(result.stderr or '')[:120]}")
        return ring

    try:
        digest = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        ring.partial = True
        ring.errors.append(f"digest json parse fail: {exc}")
        return ring

    score = digest.get("score")
    grade = digest.get("grade")
    fresh = digest.get("fresh")
    orphans = digest.get("orphans")
    drifts = digest.get("drifts")
    next_actions = digest.get("top_next_actions") or []
    warnings = digest.get("warnings") or []

    ring.fields = {
        "score": score,
        "grade": grade,
        "fresh": fresh,
        "orphans": orphans,
        "drifts": drifts,
        "top_next_actions": [
            {"cap_id": a.get("cap_id") or a.get("ref"), "reverse_refs": a.get("reverse_references") or a.get("score")}
            for a in next_actions[:3]
        ],
        "warnings": warnings,
    }
    if isinstance(score, (int, float)) and score < 60:
        ring.posture = "alert"
    elif warnings or (isinstance(orphans, int) and orphans > 20):
        ring.posture = "watch"
    elif isinstance(score, (int, float)) and score >= 80 and not warnings:
        ring.posture = "ok"
    else:
        ring.posture = "watch"
    return ring


# ----------------------------------------------------------------------------
# Ring 2 · 系统肌肉（服务器脉搏）
# ----------------------------------------------------------------------------


def collect_ring2_server_pulse() -> RingResult:
    ring = RingResult(ring_id=2, name_zh="系统肌肉", name_en="system_muscle")
    pulse_dir = ROOT / "data" / "metrics" / "server_pulse"
    if not pulse_dir.exists():
        ring.partial = True
        ring.errors.append("data/metrics/server_pulse/ not found · aggregator never ran")
        return ring

    jsonl_files = sorted(pulse_dir.glob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not jsonl_files:
        ring.partial = True
        ring.errors.append("no jsonl in data/metrics/server_pulse/ · aggregator dormant")
        return ring

    latest_file = jsonl_files[0]
    age_min = _file_age_minutes(latest_file)
    last_line: Optional[Dict[str, Any]] = None
    try:
        with latest_file.open("r", encoding="utf-8", errors="replace") as fh:
            for raw in fh:
                raw = raw.strip()
                if not raw:
                    continue
                try:
                    last_line = json.loads(raw)
                except json.JSONDecodeError:
                    continue
    except OSError as exc:
        ring.partial = True
        ring.errors.append(f"jsonl read error: {exc}")
        return ring

    if last_line is None:
        ring.partial = True
        ring.errors.append("jsonl exists but no parseable lines")
        return ring

    score = last_line.get("score")
    queue = last_line.get("queue") or {}
    anomalies = last_line.get("anomalies") or []
    workers = last_line.get("workers") or []
    workers_brief = [{"kind": w.get("kind"), "running": (w.get("status") or {}).get("running")} for w in workers]

    ring.fields = {
        "snapshot_file": str(latest_file.relative_to(ROOT)).replace("\\", "/"),
        "snapshot_age_minutes": round(age_min, 1) if age_min is not None else None,
        "score": score,
        "queue_total": queue.get("total"),
        "anomaly_count": len(anomalies),
        "anomalies_top": [a.get("message_zh") or a.get("code") for a in anomalies[:3]],
        "workers": workers_brief,
    }
    if not isinstance(score, (int, float)):
        ring.partial = True
        ring.posture = "unknown"
    elif score < 50 or len(anomalies) >= 3:
        ring.posture = "alert"
    elif score < 80 or anomalies:
        ring.posture = "watch"
    else:
        ring.posture = "ok"
    if age_min is not None and age_min > 60:
        ring.partial = True
        ring.errors.append(f"snapshot stale ({round(age_min, 1)}min old)")
    return ring


# ----------------------------------------------------------------------------
# Ring 3 · 免疫系统（攻性防壁 + 拦截 + awakeable）
# ----------------------------------------------------------------------------


def collect_ring3_immune() -> RingResult:
    ring = RingResult(ring_id=3, name_zh="免疫系统", name_en="immune")
    fields: Dict[str, Any] = {}
    partial_subs: List[str] = []

    verdict_data, err = _safe_read_json(ROOT / "data" / "firewall" / "latest_verdict.json")
    if verdict_data is None:
        partial_subs.append(f"verdict: {err}")
    else:
        fields["verdict"] = verdict_data.get("verdict")
        fields["suspicious_signal_count"] = verdict_data.get("suspicious_signal_count")
        fields["verdict_ts"] = verdict_data.get("ts")

    drift_data, err = _safe_read_json(ROOT / "data" / "firewall" / "predictive_drift" / "latest.json")
    if drift_data is None:
        partial_subs.append(f"drift: {err}")
    else:
        fields["drift_state"] = drift_data.get("state")
        fields["drift_kl"] = drift_data.get("symmetric_kl")
        fields["drift_alerted"] = drift_data.get("alerted")
        fields["drift_threshold"] = drift_data.get("warn_threshold")

    coverage_data, err = _safe_read_json(ROOT / "data" / "_governance" / "intercept_coverage.json")
    if coverage_data is None:
        partial_subs.append(f"intercept_coverage: {err}")
    else:
        covered = coverage_data.get("covered") or []
        missing = coverage_data.get("missing") or []
        fields["intercept_covered"] = len(covered)
        fields["intercept_missing"] = missing

    awake_balance, err = _safe_read_json(ROOT / "data" / "_governance" / "awakeable_token_balance.json")
    if awake_balance is None:
        partial_subs.append(f"awakeable_balance: {err}")
    else:
        fields["awakeable_open_tokens"] = awake_balance.get("open_token_count")
        issues = awake_balance.get("issues") or []
        fields["awakeable_issues"] = [{"kind": i.get("kind"), "count": i.get("count")} for i in issues[:3]]

    awake_ghost, err = _safe_read_json(ROOT / "data" / "_governance" / "awakeable_ghost_blocking.json")
    if awake_ghost is None:
        partial_subs.append(f"awakeable_ghost: {err}")
    else:
        fields["awakeable_ghost_count"] = awake_ghost.get("ghost_count")

    coverage_hist = ROOT / "data" / "firewall" / "stage_coverage_history.jsonl"
    if coverage_hist.exists():
        try:
            last = None
            with coverage_hist.open("r", encoding="utf-8", errors="replace") as fh:
                for raw in fh:
                    raw = raw.strip()
                    if not raw:
                        continue
                    try:
                        last = json.loads(raw)
                    except json.JSONDecodeError:
                        continue
            if last:
                fields["weapons_on"] = last.get("total_on")
                fields["weapons_total"] = last.get("total_weapons")
                stages = last.get("stages") or {}
                fields["stage_summary"] = {
                    k: f"{(v or {}).get('on', 0)}/{(v or {}).get('total', 0)}" for k, v in stages.items()
                }
        except OSError as exc:
            partial_subs.append(f"stage_coverage read error: {exc}")
    else:
        partial_subs.append("stage_coverage_history.jsonl not found")

    ring.fields = fields
    ring.errors = partial_subs
    if partial_subs and len(partial_subs) >= 4:
        ring.partial = True
        ring.posture = "unknown"
    elif partial_subs:
        ring.partial = True

    if not ring.partial or not partial_subs:
        verdict = fields.get("verdict")
        drift_alerted = fields.get("drift_alerted")
        ghost_count = fields.get("awakeable_ghost_count") or 0
        if verdict == "engage" or (isinstance(ghost_count, int) and ghost_count > 0):
            ring.posture = "alert"
        elif verdict == "alert" or drift_alerted:
            ring.posture = "watch"
        elif verdict == "quiet":
            ring.posture = "ok"
        else:
            ring.posture = "watch"
    return ring


# ----------------------------------------------------------------------------
# Ring 4 · 本体感觉（脉搏 + 心跳 + body_feeling）
# ----------------------------------------------------------------------------

_PULSE_PATTERN = re.compile(
    r"\[\s*v\.([\d\.]+)\s+p\.([\d\.]+)\s+l\.([\d\.]+)\s+c\.([\d\.]+)\s+t\.([\d\.]+)\s+g\.([\d\.]+)\s+s\.([\d\.]+)\s*\]"
)
_BODY_PATTERN = re.compile(r"^-?\s*body:\s*(.+?)\s*$", re.MULTILINE)
_POSTURE_PATTERN = re.compile(r"^-?\s*posture:\s*(.+?)\s*$", re.MULTILINE)
_TASK_PATTERN = re.compile(r"^-?\s*task:\s*(.+?)\s*$", re.MULTILINE)


def collect_ring4_proprioception() -> RingResult:
    ring = RingResult(ring_id=4, name_zh="本体感觉", name_en="proprioception")
    fields: Dict[str, Any] = {}

    heartbeat_path = ROOT / "data" / "guardian" / "heartbeat.jsonl"
    age_min = _file_age_minutes(heartbeat_path)
    fields["heartbeat_path"] = "data/guardian/heartbeat.jsonl"
    fields["heartbeat_exists"] = heartbeat_path.exists()
    fields["heartbeat_age_minutes"] = round(age_min, 1) if age_min is not None else None

    pid_file = ROOT / "data" / "guardian" / "guardian.pid"
    daemon_pid: Optional[int] = None
    daemon_alive: Optional[bool] = None
    if pid_file.exists():
        try:
            pid_str = pid_file.read_text(encoding="utf-8").strip()
            daemon_pid = int(pid_str) if pid_str else None
        except (OSError, ValueError):
            daemon_pid = None
        if daemon_pid is not None:
            daemon_alive = _pid_alive(daemon_pid)
    fields["guardian_pid"] = daemon_pid
    fields["guardian_alive"] = daemon_alive
    fields["guardian_off_flag"] = (ROOT / "data" / "control" / "guardian_off.flag").exists()

    subc_path = ROOT / ".cursor" / "rules" / "subconscious.mdc"
    pulse_oneline: Optional[str] = None
    pulse_dims: Optional[Dict[str, float]] = None
    body_text: Optional[str] = None
    posture_text: Optional[str] = None
    task_text: Optional[str] = None
    if subc_path.exists():
        try:
            text = subc_path.read_text(encoding="utf-8", errors="replace")
            m = _PULSE_PATTERN.search(text)
            if m:
                v, p, l_, c, t_, g, s = (float(x) for x in m.groups())
                pulse_dims = {"v": v, "p": p, "l": l_, "c": c, "t": t_, "g": g, "s": s}
                pulse_oneline = m.group(0)
            mb = _BODY_PATTERN.search(text)
            if mb:
                body_text = mb.group(1).strip()
            mp = _POSTURE_PATTERN.search(text)
            if mp:
                posture_text = mp.group(1).strip()
            mt = _TASK_PATTERN.search(text)
            if mt:
                task_text = mt.group(1).strip()
        except OSError as exc:
            ring.errors.append(f"subconscious read error: {exc}")
    else:
        ring.errors.append("subconscious.mdc not found")

    fields["pulse_oneline"] = pulse_oneline
    fields["pulse_dims"] = pulse_dims
    fields["body_feeling"] = body_text
    fields["posture_self"] = posture_text
    fields["task_self"] = task_text

    if pulse_oneline is None:
        ring.partial = True
        ring.errors.append("pulse oneliner not parseable")

    conflict = False
    if age_min is not None and age_min > 60 and body_text and "心跳在线" in body_text:
        conflict = True
    fields["self_narrative_conflict"] = conflict

    if conflict or (age_min is not None and age_min > 60):
        ring.posture = "alert"
    elif pulse_dims:
        all_high = (
            pulse_dims.get("p", 0) >= 0.95
            and pulse_dims.get("l", 0) >= 0.95
            and pulse_dims.get("c", 0) >= 0.95
            and pulse_dims.get("t", 0) >= 0.95
        )
        if all_high and pulse_dims.get("g", 1.0) < 0.30 and (age_min is None or age_min > 10):
            ring.posture = "watch"
            ring.errors.append("pulse 满分嫌疑（p/l/c/t≥0.95）+ 心跳/数据 stale · 可能仪表盘撒谎")
        elif pulse_dims.get("g", 1.0) < 0.30:
            ring.posture = "watch"
        elif pulse_dims.get("v", 0) < 0.40:
            ring.posture = "watch"
        else:
            ring.posture = "ok"
    elif age_min is not None and age_min < 10:
        ring.posture = "watch"
    else:
        ring.posture = "unknown"

    ring.fields = fields
    return ring


def _pid_alive(pid: int) -> Optional[bool]:
    """跨平台粗略 pid 存活检查；失败返回 None。"""
    if pid <= 0:
        return False
    if os.name == "nt":
        try:
            out = subprocess.run(
                ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
                capture_output=True,
                text=True,
                timeout=5,
                encoding="utf-8",
                errors="replace",
            )
            return bool(out.stdout) and str(pid) in out.stdout
        except (OSError, subprocess.TimeoutExpired):
            return None
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return None


# ----------------------------------------------------------------------------
# Ring 5 · 业务器官（美育 / 史料 / 太极）
# ----------------------------------------------------------------------------


def collect_ring5_business() -> RingResult:
    ring = RingResult(ring_id=5, name_zh="业务器官", name_en="business_organs")
    fields: Dict[str, Any] = {}
    template_root = ROOT / "human_review" / "web_ui" / "templates"

    if template_root.exists():
        meiyu_files = list(template_root.glob("meiyu-*.html"))
        archive_files = list(template_root.glob("archive-*.html"))
        meiyu_partials = list(template_root.glob("_meiyu*.html"))
        archive_partials = list(template_root.glob("_partial_archive*.html"))
        fields["meiyu_templates"] = len(meiyu_files)
        fields["meiyu_partials"] = len(meiyu_partials)
        fields["archive_templates"] = len(archive_files)
        fields["archive_partials"] = len(archive_partials)
        fields["meiyu_top"] = sorted(p.stem for p in meiyu_files)[:5]
        fields["archive_top"] = sorted(p.stem for p in archive_files)[:5]
    else:
        ring.partial = True
        ring.errors.append("templates dir not found")

    taiji_design = ROOT / "docs" / "platform" / "TAIJI_ASYNC_LOOP_TOPOLOGY_ENGINE_OBSERVABILITY_V1.md"
    fields["taiji_design_present"] = taiji_design.exists()
    fields["taiji_status"] = "shaping (bug-fixing per king · 0426)"

    ring.fields = fields
    if not ring.partial:
        if (fields.get("meiyu_templates") or 0) >= 5 and (fields.get("archive_templates") or 0) >= 5:
            ring.posture = "ok"
        elif (fields.get("meiyu_templates") or 0) > 0 or (fields.get("archive_templates") or 0) > 0:
            ring.posture = "watch"
        else:
            ring.posture = "watch"
    return ring


# ----------------------------------------------------------------------------
# Ring 6 · 长大事件（24h git）
# ----------------------------------------------------------------------------


def collect_ring6_growth(*, quick: bool = False) -> RingResult:
    ring = RingResult(ring_id=6, name_zh="长大事件", name_en="growth_events")
    if quick:
        ring.partial = True
        ring.errors.append("quick mode · git skipped")
        ring.posture = "unknown"
        return ring

    fields: Dict[str, Any] = {}
    try:
        out = subprocess.run(
            ["git", "log", "--since=24 hours ago", "--oneline"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            timeout=15,
            encoding="utf-8",
            errors="replace",
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        ring.partial = True
        ring.errors.append(f"git unavailable: {exc}")
        ring.posture = "unknown"
        return ring

    if out.returncode != 0:
        ring.partial = True
        ring.errors.append(f"git log exit={out.returncode}")
        ring.posture = "unknown"
        return ring

    lines = [ln.strip() for ln in (out.stdout or "").splitlines() if ln.strip()]
    fields["commits_24h"] = len(lines)
    fields["commits_top"] = lines[:5]

    try:
        added = subprocess.run(
            ["git", "log", "--since=24 hours ago", "--name-only", "--diff-filter=A", "--pretty=format:"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            timeout=15,
            encoding="utf-8",
            errors="replace",
        )
        new_files = [ln.strip() for ln in (added.stdout or "").splitlines() if ln.strip()]
        fields["new_files_24h"] = len(set(new_files))
        fields["new_sops_24h"] = sorted(
            set(Path(f).stem for f in new_files if f.startswith("docs/sop/") and f.endswith(".md"))
        )
        fields["new_designs_24h"] = sorted(
            set(Path(f).stem for f in new_files if f.startswith("docs/platform/") and f.endswith(".md"))
        )[:10]
        fields["new_rules_24h"] = sorted(
            set(Path(f).stem for f in new_files if f.startswith(".cursor/rules/") and f.endswith(".mdc"))
        )
    except (OSError, subprocess.TimeoutExpired):
        fields["new_files_24h"] = None

    if fields.get("commits_24h", 0) > 0:
        ring.posture = "ok"
    else:
        ring.posture = "watch"
    ring.fields = fields
    return ring


# ----------------------------------------------------------------------------
# 渲染
# ----------------------------------------------------------------------------

_POSTURE_EMOJI = {
    "ok": "🟢",
    "watch": "🟡",
    "alert": "🔴",
    "unknown": "⚪",
}


def _summarize_overall(rings: List[RingResult]) -> Tuple[str, str, List[str]]:
    """返回 (posture, one_liner, partial_ring_names)。"""
    has_alert = any(r.posture == "alert" for r in rings)
    has_watch = any(r.posture == "watch" for r in rings)
    partial_names = [f"Ring{r.ring_id}·{r.name_zh}" for r in rings if r.partial]

    if has_alert:
        posture = "alert"
        one_liner = "身体有红灯·先按 SOP §D 自愈再聊业务"
    elif has_watch:
        posture = "watch"
        one_liner = "身体可继续·有黄灯请留意"
    elif partial_names:
        posture = "unknown"
        one_liner = "部分环 partial·镜子诚实降级"
    else:
        posture = "ok"
        one_liner = "全身六环在岗·可安心推业务"
    return posture, one_liner, partial_names


def _render_kv_lines(fields: Dict[str, Any], indent: str = "- ") -> List[str]:
    """把 fields 字典渲染成 - key: value 行（友好打印）。"""
    out = []
    for key, val in fields.items():
        if val is None:
            out.append(f"{indent}{key}: _(none)_")
        elif isinstance(val, bool):
            out.append(f"{indent}{key}: {'true' if val else 'false'}")
        elif isinstance(val, (int, float, str)):
            out.append(f"{indent}{key}: {val}")
        elif isinstance(val, list):
            if not val:
                out.append(f"{indent}{key}: []")
            else:
                rendered = ", ".join(
                    json.dumps(item, ensure_ascii=False) if isinstance(item, (dict, list)) else str(item)
                    for item in val
                )
                if len(rendered) > 200:
                    rendered = rendered[:200] + "..."
                out.append(f"{indent}{key}: [{rendered}]")
        elif isinstance(val, dict):
            inner = ", ".join(f"{k}={v}" for k, v in val.items())
            if len(inner) > 200:
                inner = inner[:200] + "..."
            out.append(f"{indent}{key}: {{{inner}}}")
        else:
            out.append(f"{indent}{key}: {val!r}")
    return out


def render_markdown(rings: List[RingResult], ts_local: str, ts_utc: str) -> str:
    posture, one_liner, partial_names = _summarize_overall(rings)
    posture_emoji = _POSTURE_EMOJI.get(posture, "⚪")

    parts: List[str] = []
    parts.append(f"# 奴家全身镜 · Kal Body Mirror · v0.1")
    parts.append("")
    parts.append(f"_本地时间: {ts_local} · UTC: {ts_utc}_")
    parts.append("")
    parts.append("## 总览")
    parts.append("")
    parts.append(f"- posture: {posture_emoji} {posture}")
    parts.append(f"- one_liner: {one_liner}")
    if partial_names:
        parts.append(f"- partial_rings: [{', '.join(partial_names)}]")
    else:
        parts.append("- partial_rings: []")
    parts.append("")

    for ring in rings:
        emoji = _POSTURE_EMOJI.get(ring.posture, "⚪")
        partial_tag = " · `partial=true`" if ring.partial else ""
        parts.append(f"## Ring {ring.ring_id} · {ring.name_zh} · {ring.name_en}{partial_tag}")
        parts.append("")
        parts.append(f"- posture: {emoji} {ring.posture}")
        if ring.fields:
            parts.extend(_render_kv_lines(ring.fields))
        if ring.errors:
            parts.append("- errors:")
            for err in ring.errors:
                parts.append(f"  - {err}")
        parts.append("")

    parts.append("## 镜子告诉奴家什么")
    parts.append("")
    parts.append(_advice_paragraph(rings, posture))
    parts.append("")
    parts.append("---")
    parts.append("")
    parts.append("_设计: docs/platform/KAL_BODY_MIRROR_DESIGN.md · SOP: docs/sop/KAL_BODY_MIRROR_SOP.md_")
    parts.append("")
    return "\n".join(parts)


def _advice_paragraph(rings: List[RingResult], overall: str) -> str:
    """根据各 Ring 状态生成单段中文推荐。"""
    bits: List[str] = []
    by_id = {r.ring_id: r for r in rings}

    r4 = by_id.get(4)
    if r4 and r4.fields.get("self_narrative_conflict"):
        bits.append("**心跳-自述冲突**：先按 `KAL_BODY_MIRROR_SOP §D` 复活 daemon，再聊业务。")

    r1 = by_id.get(1)
    if r1 and not r1.partial:
        score = r1.fields.get("score")
        warn = r1.fields.get("warnings") or []
        if isinstance(score, (int, float)) and score < 70:
            bits.append(f"星图健康 {score} 偏低，跑 `starmap_query trend --last 5` 看回落源。")
        elif warn:
            bits.append("星图 warnings 非空，本班写动作前先看 trend。")

    r3 = by_id.get(3)
    if r3 and not r3.partial:
        if r3.fields.get("drift_alerted"):
            kl = r3.fields.get("drift_kl")
            bits.append(f"防壁预测漂移 KL={kl} 已 alert，按 `OFFENSIVE_FIREWALL_SOP` 看 v1.4 §G34。")
        if (r3.fields.get("awakeable_open_tokens") or 0) >= 5:
            bits.append("awakeable open_token≥5，跟一下昨天的人审尾巴。")

    r4_pulse = (r4 and r4.fields.get("pulse_dims")) or {}
    g_val = r4_pulse.get("g") if r4_pulse else None
    if g_val is not None and g_val < 0.30:
        bits.append("成长分 g 仍低位，按 `PROPRIOCEPTIVE_PULSE_SOP §三` 诊断（沉淀/复用/纠错/整合/连续 五类证据）。")

    r6 = by_id.get(6)
    if r6 and not r6.partial:
        commits = r6.fields.get("commits_24h", 0)
        new_sops = r6.fields.get("new_sops_24h") or []
        if commits > 0:
            bits.append(f"24h 长大事件：{commits} commits / {len(new_sops)} 新 SOP，奴家把这一笔记进身体。")

    if not bits:
        bits.append("六环在岗·镜子无紧急事项·可安心推业务。")
    return " ".join(bits)


# ----------------------------------------------------------------------------
# 入口
# ----------------------------------------------------------------------------


def collect_all(*, quick: bool = False) -> List[RingResult]:
    rings: List[RingResult] = []
    rings.append(collect_ring1_starmap())
    rings.append(collect_ring2_server_pulse())
    rings.append(collect_ring3_immune())
    rings.append(collect_ring4_proprioception())
    rings.append(collect_ring5_business())
    rings.append(collect_ring6_growth(quick=quick))
    return rings


def write_outputs(
    md: str,
    rings: List[RingResult],
    *,
    json_flag: bool,
    stdout: bool,
    ts_utc: str,
) -> Dict[str, str]:
    written: Dict[str, str] = {}
    if stdout:
        sys.stdout.write(md)
        sys.stdout.flush()
        return written

    DATA_GOV.mkdir(parents=True, exist_ok=True)
    LATEST_MD.write_text(md, encoding="utf-8", newline="\n")
    written["latest_md"] = str(LATEST_MD.relative_to(ROOT)).replace("\\", "/")

    HISTORY_DIR.mkdir(parents=True, exist_ok=True)
    history_name = f"{ts_utc.replace(':', '').replace('-', '')}.md"
    history_path = HISTORY_DIR / history_name
    try:
        history_path.write_text(md, encoding="utf-8", newline="\n")
        written["history_md"] = str(history_path.relative_to(ROOT)).replace("\\", "/")
    except OSError:
        pass

    try:
        all_history = sorted(HISTORY_DIR.glob("*.md"), key=lambda p: p.stat().st_mtime, reverse=True)
        for stale in all_history[HISTORY_KEEP:]:
            try:
                stale.unlink()
            except OSError:
                pass
    except OSError:
        pass

    if json_flag:
        payload = {
            "ts_utc": ts_utc,
            "version": "0.1",
            "rings": [asdict(r) for r in rings],
        }
        LATEST_JSON.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
            newline="\n",
        )
        written["latest_json"] = str(LATEST_JSON.relative_to(ROOT)).replace("\\", "/")
    return written


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Kal Body Mirror · 奴家全身镜 · 6 环单页投影器",
    )
    parser.add_argument("--json", action="store_true", help="同时落 latest.json")
    parser.add_argument("--stdout", action="store_true", help="不写文件，直出 stdout")
    parser.add_argument("--quick", action="store_true", help="跳过 Ring 6（不调 git）")
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    ts_local = _now_iso_local()
    ts_utc = _now_utc_iso()
    rings = collect_all(quick=args.quick)
    md = render_markdown(rings, ts_local, ts_utc)
    written = write_outputs(
        md,
        rings,
        json_flag=args.json,
        stdout=args.stdout,
        ts_utc=ts_utc,
    )
    if not args.stdout:
        posture, one_liner, partial_names = _summarize_overall(rings)
        sys.stdout.write(f"[kal_body_mirror] posture={posture} · {one_liner}\n")
        if partial_names:
            sys.stdout.write(f"[kal_body_mirror] partial: {', '.join(partial_names)}\n")
        for kind, path in written.items():
            sys.stdout.write(f"[kal_body_mirror] wrote {kind}: {path}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
