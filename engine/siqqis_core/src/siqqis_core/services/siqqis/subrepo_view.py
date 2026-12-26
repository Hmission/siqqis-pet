"""ADR-0377 W4 · 肢体矩阵视图：具身看见肢体，但不与具身同分。

三条结构纪律（靠写法保证，不靠口头承诺）：
  1. 只读产物、不在面板里现采：本模块只读连仓注册表 + daemon 已落的 repo_pulse 产物。
     渲染一次看板就替 8 个仓跑一遍 git，会把「面板上次何时更新」这个最关键事实冲掉，
     还会让 8888 变成子仓 git 的执行器（ADR-0297 边界）。即时现采是另一个显式入口。
  2. 具身与肢体零共享聚合：本模块不 import 九链/治理分/技能树任何构建器，那些构建器
     也不 import 本模块。没有共享路径，就没有「把别人仓的红绿并进自己的分数」。
  3. 缺数据必须指名原因：每一格要么有实测值（含真实的 0），要么 unavailable + 为什么。
     「产物不存在」「产物读坏了」「本轮没轮到」三种病不许在界面上长成一个样。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from scripts.agent.method_absorption import STATES

BASE_DIR = Path(__file__).resolve().parents[5]
PATROL_DIR = BASE_DIR / "data" / "patrol"
PULSE_STATE = PATROL_DIR / "repo_pulse_state.json"
PULSE_LOG = PATROL_DIR / "repo_pulse.jsonl"
PULSE_REPORT = PATROL_DIR / "patrol_30_subrepo_integrity.jsonl"

_TAIL_LINES = 400          # 每产物只取末 N 行：8 仓 × 12 轮/日，整文件读进来迟早拖垮面板
_TAIL_BYTES = 1 << 20
_SAMPLE_LIMIT = 6          # 异常样本只显示前 6 条，全量在异常面 jsonl 里
_PROBE_TIMEOUT = 120
_probe_lock = threading.Lock()

# export 状态 → 人话原因（灰显时指名，不给默认分）。键必须与 repo_pulse 的 _pulse_read_export 一致。
_EXPORT_REASONS = {
    "export_not_declared": "注册表未声明 status_export（母仓不伸手要）",
    "export_path_invalid": "声明的 export 文件名含路径分隔符 → 只允许仓根直属文件名",
    "export_missing": "分身未自愿 export（仓根无该文件；不算故障，也不算健康）",
    "export_unreadable": "export 存在但 stat 失败",
    "export_too_large": "export 超过体积上限 → 拒读，不猜内容",
    "export_unparseable": "export 不是合法 JSON → 拒读，不猜内容",
    "export_not_object": "export 顶层不是对象 → 拒读，不猜结构",
    "export_schema_mismatch": "export schema 与注册表声明不符 → 拒读，不猜版本",
    "export_repo_mismatch": "export 自报的 repo_id 与本仓身份不符 → 不取数据（不把 A 仓自述挂到 B 仓头上）",
    "export_missing_required": "export 缺必填字段（schema/repo_id/pulse_at 之一）→ 值不投影，只指名缺哪个",
    "not_in_tier": "该仓 tier 不采 export（注册表分档，故意不看 ≠ 漏看）",
}

# 能力自登记（ADR-0377 W8-I）：不写这块，本面板在自我描述面就是「隐形」的。
# 血证：上一波交付后实测 —— 星图 markdown、capability_manifest、observability_manifest 对
# subrepos/repo_pulse 全 0 命中，而线上确有两条路由在服务；更机制的是 52 项全检里没有一项
# 校验「线上路由 ⊆ 能力清单」，所以「表面在跑、系统不认」不会任何人报红。
# 能力清单是扫 `__siqqis_core_manifest__` 生成的（scripts/agent/capability_scanner.py），
# 手改 config/capability_manifest.json 会被下一轮扫描洗掉 —— 真源必须落在代码旁边。
__siqqis_core_manifest__ = {
    "dimension": "governance",
    "capabilities": [
        {
            "id": "siqqis_subrepos_matrix",
            "file": "siqqis_core/src/siqqis_core/services/siqqis/subrepo_view.py",
            "type": "service",
            "tier": "core",
            "health_probe": {
                "method": "file_exists",
                "target": "siqqis_core/src/siqqis_core/services/siqqis/subrepo_view.py",
            },
            # 只读产物不现采：这四个就是本表面的全部输入，多一个就说明越了 ADR-0297 边界
            "upstream": [
                "config/repo_registry.json",
                "data/patrol/repo_pulse.jsonl",
                "data/patrol/repo_pulse_state.json",
                "data/patrol/patrol_30_subrepo_integrity.jsonl",
                "_hot_data/data/governance/method_absorption_events.jsonl",
            ],
            "downstream": [
                "/api/siqqis/subrepos",
                "/api/siqqis/subrepos/{repo_id}/pulse",
                "/siqqis/subrepos",
            ],
            "observability_surface": {
                "siqqis_panel": "subrepos_matrix",
                "api_endpoint": "/api/siqqis/subrepos",
                "rationale_if_none": None,
            },
            "adr_trace": ["ADR-0377", "ADR-0297", "ADR-0376"],
            "notes": "具身/肢体分域呈现面：仓清单唯一真源 + repo_pulse 三面只读投影；"
                     "绝不 import 九链/治理分构建器（零共享聚合路径是防跨仓污染的结构纪律）。",
        },
    ],
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _age_hours(iso) -> float | None:
    """ISO8601(Z) → 距今小时数；解析不了就返回 None（由调用方回显原因，不假设「很新」）。"""
    s = str(iso or "").strip()
    if not s:
        return None
    try:
        t = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - t).total_seconds() / 3600.0


def _cell(value, reason: str = "") -> dict:
    """一格：有实测值就报值（0 也是值），没有就明写不可得原因。绝不出现「看着合理的默认」。"""
    if value is None:
        return {"state": "unavailable", "value": None, "reason": reason or "无实测数据"}
    return {"state": "ok", "value": value, "reason": ""}


def _read_json_object(path: Path) -> tuple:
    """→ (dict|None, error)。文件缺失/坏 JSON/非对象三种病各自一条 error。"""
    if not path.is_file():
        return None, f"{path.name} 不存在（母仓尚未完成第一轮肢体脉动，或产物被移走）"
    try:
        data = json.loads(path.read_bytes().decode("utf-8"))
    except Exception as e:  # noqa: BLE001 — 视图必须能把坏产物指名出来，不能吞成 {}
        return None, f"{path.name} 解析失败 {type(e).__name__}: {str(e)[:120]}"
    if not isinstance(data, dict):
        return None, f"{path.name} 顶层不是对象（读到 {type(data).__name__}）"
    return data, ""


def _read_tail(path: Path, limit: int) -> tuple:
    """有界读末尾若干行 → (records 按时间正序, error)。

    坏行只计数并跳过：把一条解析失败的 jsonl 当作「没有异常」是本轮要根治的同形病。
    """
    if not path.is_file():
        return [], f"{path.name} 不存在"
    try:
        size = path.stat().st_size
        with path.open("rb") as fh:
            if size > _TAIL_BYTES:
                fh.seek(-_TAIL_BYTES, os.SEEK_END)
                fh.readline()          # 丢掉可能被截断的半行
                blob = fh.read()
            else:
                blob = fh.read()
    except OSError as e:
        return [], f"{path.name} 读取失败 {type(e).__name__}"
    lines = [l for l in blob.decode("utf-8", errors="replace").splitlines() if l.strip()]
    recs, bad = [], 0
    for line in lines[-limit:]:
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            bad += 1
            continue
        if isinstance(obj, dict):
            recs.append(obj)
    err = "" if not bad else f"{path.name} 末 {limit} 行内 {bad} 行解析失败（已跳过，不猜内容）"
    return recs, err


def _ack_face(cfg: dict, git: dict) -> dict:
    """把仓内「已定性 ack」（注册表 silent_delete_ack）与本轮实测命中数拼成一格。

    为何要在面板上说这句：silent_delete_count 现在只算未定性的数（比如 LLM_Local 从
    54 变成 2）。不补上「52 已定性且证据是什么、什么时候要复核」，下一位调查者
    只会看到一个更小但仍无理由的数字，得重新查一遍。
    """
    ack = cfg.get("silent_delete_ack")
    if not isinstance(ack, dict) or not ack:
        return {"state": "not_declared"}
    return {
        "state": "declared",
        "kind": ack.get("kind") or None,
        "prefixes": ack.get("prefixes") or [],
        "acked_at": ack.get("acked_at") or None,
        "review_after": ack.get("review_after") or None,
        "evidence": (str(ack.get("verified") or "")[:300] or None),
        "acked_this_round": git.get("acked_delete_count"),
        "note": git.get("ack_note") or None,
    }


def _debt_lines(cfg: dict, git: dict) -> list:
    """欠债列 = 仓里自己声明的 known_debt + 由 ack 派生的定性行（ADR-0379）。

    定性行不是装饰：免检一旦过期或被跳过，数字会从「52 已定性」默默变成「54 无声删除」，
    而没人知道为什么变了。所以复核期与失效原因必须跟着数字上面板。
    """
    lines = list(cfg.get("known_debt") or [])
    acked = git.get("acked_delete_count")
    ack = cfg.get("silent_delete_ack")
    if isinstance(ack, dict) and ack:
        review = str(ack.get("review_after") or "?")
        if isinstance(acked, int) and acked:
            lines.append(f"已定性搬迁 {acked} 文件不计入无声删除（证据见注册表 · 复核期至 {review}）")
        note = str(git.get("ack_note") or "").strip()
        if note:
            lines.append(f"定性 ack 未生效：{note}")
    return lines


def _git_cell(git: dict, key: str, observed: bool, why_not: str = "") -> dict:
    """git 三态取格：哨兵值要翻译成原因，合法字面量（no_upstream）仍算有值。

    why_not 由调用方按真实原因传入（产物读不到 / 产物在但本仓没条目 / 龄期超阈），
    不得在视图里把「相位未到」与「产物缺失」挤在一个括号里当同一种病（W8-D）。
    """
    if not observed:
        return _cell(None, why_not or "本轮无该仓观测记录（原因未归因）")
    v = git.get(key)
    if v is None:
        return _cell(None, "该字段本轮未写入产物（旧一轮产物？须看 observed_at）")
    if v == "skipped_budget":
        return _cell(None, "该仓 git 采集超预算被跳过（status=budget_exceeded）")
    if v == "probe_failed":
        return _cell(None, "git 探测失败（黑盒只读三次重试后仍失败；属环境/仓不可用，非「无变更」）")
    return _cell(v)


def _port_rows(cfg: dict, sig_ports) -> list:
    """端口列逐条给状态：not_in_tier / none_declared 是「未采」，绝不能显示成「没开」。"""
    declared = [ep for ep in (cfg.get("endpoints") or []) if isinstance(ep, dict)]
    if not declared:
        return []
    reason = ""
    if not isinstance(sig_ports, dict):
        reason = {
            "not_in_tier": f"tier={cfg.get('tier')} 不采端口（注册表分档）",
            "none_declared": "注册表未声明端点",
        }.get(str(sig_ports), "本轮脉动未返回端口结果")
    rows = []
    for ep in declared:
        nm = str(ep.get("name") or ep.get("port"))
        if reason:
            rows.append({"name": nm, "port": ep.get("port"), **_cell(None, reason)})
            continue
        v = sig_ports.get(nm)
        if v is None:
            rows.append({"name": nm, "port": ep.get("port"),
                         **_cell(None, "注册表声明了该端点，但本轮脉动未返回其状态")})
        elif str(v).startswith("open_but_owned_by:"):
            # 端口通不等于“是本仓的服务”：听的人属另一个仓（或根本没在表里）→ 灰显并指名归属
            owner = str(v).split(":", 1)[1] or "未知"
            rows.append({"name": nm, "port": ep.get("port"), "tcp": "open", "listener_owner": owner,
                         **_cell(None, f"端口通，但监听进程归属 {owner}（不是本仓）→ 不得记在本仓账上")})
        else:
            rows.append({"name": nm, "port": ep.get("port"), **_cell(v)})
    return rows


def _export_cell(sig_export) -> dict:
    if not isinstance(sig_export, dict):
        return _cell(None, "本轮脉动未返回 export 结果")
    st = str(sig_export.get("state") or "")
    if st in ("export_ok", "export_stale"):
        val = {"state": st,
               "schema": sig_export.get("schema") or (sig_export.get("substatus") or {}).get("schema"),
               "fields": sig_export.get("fields") or [],
               "extra_fields": sig_export.get("extra_fields") or [],
               "stale": st == "export_stale",
               "age_basis": sig_export.get("age_basis"),
               "self_reported_age_hours": sig_export.get("self_reported_age_hours"),
               "file_age_hours": sig_export.get("file_age_hours"),
               "max_age_hours": sig_export.get("max_age_hours"),
               "pulse_at_unparseable": sig_export.get("pulse_at_unparseable"),
               "substatus": sig_export.get("substatus") or {}}
        return _cell(val)
    reason = _EXPORT_REASONS.get(st, f"export 状态 {st}")
    if st == "export_missing_required" and sig_export.get("missing_fields"):
        reason = f"{reason}：缺 {', '.join(str(x) for x in sig_export['missing_fields'])}"
    if st == "export_repo_mismatch":
        reason = (f"{reason}：自报 {sig_export.get('declared_repo_id')!r} ≠ 本仓 "
                  f"{sig_export.get('expected_repo_id')!r}")
    for k in ("reason", "declared", "expected", "got"):
        extra = sig_export.get(k)
        if extra:
            reason = f"{reason}（{k}={extra}）"
            break
    return _cell(None, reason)


def _services_cell(cfg: dict, sig_services) -> dict:
    if isinstance(sig_services, dict):
        st = str(sig_services.get("state") or "")
        if st == "ok":
            val = {"state": st, "matched": sig_services.get("matched") or {},
                   "not_found": sig_services.get("not_found") or []}
            # 扫过多少 / 其中多少读不动：这是「确实没装」与「没扫到」的唯一区别，不得丢
            if sig_services.get("services_scanned") is not None:
                val["scanned"] = sig_services["services_scanned"]
            if sig_services.get("read_failed"):
                val["read_failed"] = sig_services["read_failed"]
            return _cell(val)
        if st == "not_declared":
            return _cell(None, "注册表未声明 services")
        return _cell(None, f"服务态不可得：{st} {sig_services.get('reason') or ''}".strip())
    if str(sig_services) == "not_in_tier":
        return _cell(None, "该仓 tier 不采服务态（仅 full 档采；故意不看 ≠ 没服务）")
    return _cell(None, "本轮脉动未返回服务态")


def _read_method_absorption() -> dict:
    from scripts.agent.method_absorption import (
        default_method_absorption_path,
        read_method_absorption_observation,
    )

    ledger = default_method_absorption_path()
    try:
        return read_method_absorption_observation(ledger)
    except (OSError, ValueError, ImportError) as exc:
        return {
            "status": "partial",
            "reason": f"method_reader_failed:{type(exc).__name__}",
            "source_path": str(ledger),
            "counts": {state: 0 for state in STATES},
            "methods": {},
            "total": 0,
            "invalid_rows": 0,
        }


def _method_projection(repo_id: str | None, observation: dict) -> dict:
    counts = {state: 0 for state in STATES}
    for row in (observation.get("methods") or {}).values():
        if isinstance(row, dict) and (repo_id is None or row.get("source_repo_id") == repo_id):
            state = row.get("state")
            if state in counts:
                counts[state] += 1
    total = sum(counts.values())
    status = str(observation.get("status") or "partial")
    reason = str(observation.get("reason") or "unknown")
    if status == "available" and total == 0:
        reason = "no_methods_observed_for_repo"
    return {
        "status": status,
        "reason": reason,
        "source_path": observation.get("source_path"),
        "counts": counts,
        "total": total,
        "invalid_rows": int(observation.get("invalid_rows") or 0),
        "counted_in_mother_scores": False,
    }


def build_subrepos_view() -> dict:
    """肢体矩阵唯一载荷：注册表（谁是肢体、按什么档采）+ repo_pulse 产物（实际看到什么）。"""
    from utils.repo_identity import load_registry_with_status

    reg, reg_err = load_registry_with_status()
    mother_id = str(((reg or {}).get("authority") or {}).get("mother_repo_id") or "")
    view = {
        "view": "limb_matrix",
        "generated_at": _now_iso(),
        "ok": False,
        "boundary": {
            "embodied_surface": "/siqqis_core（九链·六桥·技能树·治理分只算具身母仓）",
            "mother_repo_id": mother_id or "未声明",
            "limb_health_counted_in_embodied_scores": False,
            "method_absorption_counted_in_embodied_scores": False,
            "isolation": "ADR-0377 §4 铁律2：肢体红绿永不并入具身的九链分 / 治理分 / 技能树分",
            "read_only_boundary": "ADR-0297 §2.5：只读 git 三态 + 分身自愿 export + 声明过的端口；禁读子仓内容、禁执行子仓脚本、禁代修",
            "live_collection_in_panel": False,
            "on_demand_probe": "POST /api/siqqis/subrepos/{repo_id}/pulse（看一眼不算一轮巡逻，故不落产物）",
        },
        "registry": {
            "path": "config/repo_registry.json",
            "schema": (reg or {}).get("schema") or None,
            "loaded": bool(reg),
            "error": reg_err,
        },
    }
    if not reg:
        view["repos"] = []
        view["empty_reason"] = (
            f"连仓注册表不可用：{reg_err or '未知原因'} → 没有仓清单就没有矩阵。"
            "此处返回空表并指名原因，绝不返回一个看起来健康的空矩阵。"
        )
        return view

    contract = reg.get("export_contract") or {}
    patrol_meta = reg.get("patrol") or {}
    ignore_paths = [i.get("path") for i in reg.get("ignore") or [] if isinstance(i, dict) and i.get("path")]
    all_repos = [r for r in reg.get("repos") or [] if isinstance(r, dict) and r.get("id")]

    method_observation = _read_method_absorption()
    view["method_absorption"] = _method_projection(None, method_observation)

    state, state_err = _read_json_object(PULSE_STATE)
    entries, log_err = _read_tail(PULSE_LOG, _TAIL_LINES)
    reports, report_err = _read_tail(PULSE_REPORT, _TAIL_LINES)

    latest: dict = {}
    for e in entries:                       # 正序遍历，后写的盖住先写的 = 每仓最新一条
        rid = str(e.get("repo_id") or "")
        if rid:
            latest[rid] = e
    last_anom: dict = {}
    for e in reports:
        rid = str(e.get("repo_id") or "")
        if rid:
            last_anom[rid] = e
    state_repos = (state or {}).get("repos") or {}

    stale_hours = patrol_meta.get("pulse_stale_after_hours")
    state_updated = (state or {}).get("updated_at")
    state_age = _age_hours(state_updated)
    if stale_hours is None:
        stale = None
        stale_note = "注册表未声明 patrol.pulse_stale_after_hours → 不硬编阈值，新鲜度只报年龄不判定"
    elif state_age is None:
        stale = None
        stale_note = "状态产物无 updated_at（或时间戳不可解析）→ 不假设「很新」"
    else:
        stale = state_age > float(stale_hours)
        stale_note = ""
    view["pulse"] = {
        "phase": patrol_meta.get("daemon_phase"),
        "alert_consecutive": patrol_meta.get("alert_consecutive"),
        "state_updated_at": state_updated,
        "state_age_hours": round(state_age, 2) if state_age is not None else None,
        "stale_after_hours": stale_hours,
        "stale": stale,
        "stale_note": stale_note,
        # 【两个龄期不是一回事】上面这个 stale 只看状态产物的整体年龄：只要有一仓写过
        # 它就是年轻的，盖不住「某一仓被跳过/断供 10 小时」——每仓新鲜度看 rows[].observed_age_hours。
        "basis": ("state_* = 整个状态产物的年龄（只能回答「daemon 还在写吗」）；"
                  "每仓「最近何时被看到」看 rows[].observed_age_hours，同一个阈值判定"
                  "（patrol.pulse_stale_after_hours），不另造口径。"),
        "artifacts": {
            "state_error": state_err,
            "log_error": log_err,
            "report_error": report_err,
            "log_tail_lines": len(entries),
            "report_tail_lines": len(reports),
        },
    }

    max_age_days = float(reg.get("evidence_max_age_days") or 30)
    rows = []
    for cfg in all_repos:
        rid = str(cfg.get("id"))
        if str(cfg.get("role") or "") == "mother":
            continue                        # 具身不在此矩阵里刷分（它的自感知面在 /siqqis_core）
        tier = str(cfg.get("tier") or "passive")
        obs = latest.get(rid)
        st_rec = state_repos.get(rid) or {}
        observed = isinstance(obs, dict)
        git = (obs or {}).get("git") or {}
        sig = (obs or {}).get("signals") or {}

        status_val = (obs or {}).get("status") if observed else None
        # 【全局年轻不等于本仓被看过】产物整体是新的，也可能这一仓本轮被跳过/未采到。
        # 龄期只拿本仓自己的 observed_at 算，阈值沿用注册表 patrol.pulse_stale_after_hours。
        obs_age = _age_hours((obs or {}).get("observed_at")) if observed else None
        if not observed:
            # 两个产物都缺时两个都要点名：拿 or 取第一个会把「哪个产物坏了」这条信息丢掉
            missing = "、".join(x for x in dict.fromkeys([log_err, state_err]) if x)
            obs_reason = (f"正向面产物不可用：{missing}" if missing else
                          "正向面产物在、但里面没有本仓的条目 —— 该仓被跳过或从未采到，不是「它很好」")
        elif obs_age is None:
            obs_reason = "产物里 observed_at 缺失或不可解析 → 不假设「很新」，只报无龄期"
        else:
            obs_reason = ""
        if obs_age is None or stale_hours is None:
            obs_stale = None
            obs_basis = ("阈值未声明（注册表无 patrol.pulse_stale_after_hours）→ 只报龄期不判定"
                         if stale_hours is None else "无可用 observed_at → 不猜龄期")
        else:
            obs_stale = obs_age > float(stale_hours)
            obs_basis = f"patrol.pulse_stale_after_hours={stale_hours}"
        status_reason = obs_reason
        ev = cfg.get("evidence") or {}
        ev_age = None
        probed = str(ev.get("probed_at") or "")
        try:
            ev_age = round((time.time() - time.mktime(time.strptime(probed[:10], "%Y-%m-%d"))) / 86400.0, 1)
        except ValueError:
            pass

        anom = last_anom.get(rid)
        anom_age = _age_hours(anom.get("detected_at")) if anom else None
        row = {
            "repo_id": rid,
            "name": cfg.get("name"),
            "role": cfg.get("role"),
            "tier": tier,
            "path": cfg.get("path"),
            "kind": cfg.get("kind"),
            "lifecycle": cfg.get("lifecycle") or "active",
            "capability_source": _cell(cfg.get("capability_source"),
                                      "注册表未声明能力来源（自持形态，未凭印象填写）"),
            "runtime_depends_on": _cell(cfg.get("runtime_depends_on"),
                                       "运行时不依赖任何仓（自带副本）"),
            # ADR-0402 起 engine_source 已废；保留本键只为老前端不崩，值恒取自 runtime_depends_on
            "engine_source": _cell(cfg.get("runtime_depends_on"),
                                   "运行时不依赖任何仓（自带副本）"),
            "status": _cell(status_val, status_reason),
            "observed_at": (obs or {}).get("observed_at"),
            # 龄期与是否超阈一起给出：只看 ISO 串要人自己减时差（且它是 UTC），极易心算错
            "observed_age_hours": round(obs_age, 2) if obs_age is not None else None,
            "observed_stale": obs_stale,
            "observed_stale_basis": obs_basis,
            "observed_reason": obs_reason,
            "git": {
                "branch": _git_cell(git, "branch", observed, obs_reason),
                "head": _git_cell(git, "head", observed, obs_reason),
                "porcelain_count": _git_cell(git, "porcelain_count", observed, obs_reason),
                "ahead_behind": _git_cell(git, "ahead_behind", observed, obs_reason),
                "silent_delete_count": _git_cell(git, "silent_delete_count", observed, obs_reason),
            },
            "signals": {
                "export": _export_cell(sig.get("export")),
                "ports": _port_rows(cfg, sig.get("ports")),
                "services": _services_cell(cfg, sig.get("services")),
            },
            "streak": {
                "abnormal_streak": st_rec.get("abnormal_streak"),
                "silent_delete_consecutive": st_rec.get("consecutive"),
                "last_clean_at": st_rec.get("last_clean_at"),
                "in_state_artifact": bool(st_rec),
                "note": "" if st_rec else "状态产物里没有本仓（从未观测或产物早于本轮）→ 连续计数未知",
            },
            "anomaly": None if not anom else {
                "kind": anom.get("kind"),
                "count": anom.get("count"),
                "detected_at": anom.get("detected_at"),
                "age_hours": round(anom_age, 2) if anom_age is not None else None,
                "sample": [str(s) for s in (anom.get("sample") or [])[:_SAMPLE_LIMIT]],
                "sample_total": len(anom.get("sample") or []),
                "guidance": anom.get("guidance"),
            },
            "evidence": {
                "probed_at": probed or None,
                "age_days": ev_age,
                "max_age_days": max_age_days,
                "stale": None if ev_age is None else ev_age > max_age_days,
                "observed": ev.get("observed"),
            },
            "known_debt": _debt_lines(cfg, git),
            "method_absorption": _method_projection(rid, method_observation),
            "silent_delete_ack": _ack_face(cfg, git),
            "registered_by": cfg.get("registered_by"),
        }
        if isinstance(status_val, str) and status_val == "unreachable":
            row["path_state"] = "unreachable"
        rows.append(row)

    declared_ids = {str(c.get("id")) for c in all_repos if str(c.get("role") or "") != "mother"}
    ignored_ids = sorted({str(c.get("id")) for c in all_repos
                          if str(c.get("role") or "") != "mother" and c.get("path") in ignore_paths})
    expect_ids = declared_ids - set(ignored_ids)
    gap = sorted(expect_ids - set(latest))
    counts: dict = {}
    for r in rows:
        key = str(((r.get("status") or {}).get("value")) or "never_observed")
        counts[key] = counts.get(key, 0) + 1

    view["repos"] = rows
    view["coverage"] = {
        "repos_registered_total": len(all_repos),
        "repos_limbs": len(declared_ids),
        "repos_expected": len(expect_ids),
        "repos_observed": len([r for r in rows if (r.get("status") or {}).get("state") == "ok"]),
        "coverage_gap": gap,
        "ignored": {"ids": ignored_ids, "entries": reg.get("ignore") or [],
                    "note": "故意不观测 ≠ 漏观测，故不计入 coverage_gap"},
    }
    view["status_counts"] = counts
    view["watch"] = {
        "dead_copy_watch": reg.get("dead_copy_watch") or [],
        "superseded": reg.get("superseded") or {},
        "scan_roots": reg.get("scan_roots") or [],
        "note": "未登记仓探测与死拷贝处置属 scripts/governance/check_repo_registry.py 的职责，"
                "面板不重复实现一遍判定 —— 两处各算一次就会两处各错一次",
    }
    view["export_contract"] = {
        "filename": contract.get("filename"),
        "schema": contract.get("schema"),
        "max_age_hours": contract.get("max_age_hours"),
        "note": contract.get("note") or "",
    }
    view["ok"] = not state_err and bool(rows)
    return view


def probe_repo_now(repo_id: str) -> dict:
    """按需即时现采：转交 W2 的采集器单仓跑一次（子进程隔离，绝不落产物）。

    为什么走子进程：把 daemon 巡逻模块 import 进 web 进程，等于让面板进程背上 37 项
    检查的模块级依赖（DB/NSSM/inbox…）。采集逻辑仍只有一份实现。
    """
    rid = str(repo_id or "").strip()
    if not rid or len(rid) > 64 or any(c in rid for c in "/\\"):
        return {"status": "probe_refused", "repo_id": rid[:64],
                "reason": "repo_id 形状不合法（只接受注册表里的短身份，不接受路径）"}
    if not _probe_lock.acquire(blocking=False):
        return {"status": "busy", "repo_id": rid,
                "reason": "已有一个即时现采在跑；本端点不排队，避免连点把子仓 git 打爆"}
    try:
        cmd = [sys.executable, "-m", "daemon.patrol_impl._checks", "--pulse-repo", rid]
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=_PROBE_TIMEOUT, cwd=str(BASE_DIR), shell=False,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception as e:  # noqa: BLE001 — 探针失败必须回原因，不能回一个空矩阵
        return {"status": "probe_failed", "repo_id": rid,
                "reason": f"子进程异常 {type(e).__name__}: {str(e)[:200]}"}
    finally:
        _probe_lock.release()
    out = (r.stdout or "").strip()
    try:
        data = json.loads(out)
    except json.JSONDecodeError:
        return {"status": "probe_failed", "repo_id": rid, "returncode": r.returncode,
                "reason": "采集器输出不可解析（不开口猜）",
                "stderr_tail": (r.stderr or "")[-400:]}
    data["probe_returncode"] = r.returncode
    return data
