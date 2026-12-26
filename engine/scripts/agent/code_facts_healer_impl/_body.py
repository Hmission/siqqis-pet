# --- ADR-0230 P10+12: body from code_facts_healer.py (模式A) ---
#!/usr/bin/env python3
"""code_facts_healer.py — CAD-FL 告警自治器（ADR-0007.1 §J · PATROL-26）

硅炁 routing SSOT §3.8.2 的执行侧落点："告警你来处理"——
agent 对自己代码自省器官的异常自动修复。沉默即健康，不打扰大王。

tone → 动作对照（ADR-0007.1 §J.3 · 自上而下首个命中）:
  ok                          → no_op           沉默即健康
  alert[status=missing]       → rebuild_full    --code-facts --code-facts-duckdb
  alert[status=schema_mismatch] → rebuild_full  同上（保证 manifest/duckdb 一致）
  watch[warnings 含 'duckdb 未构建'] → rebuild_full
  watch[status=stale]         → rebuild_auto    duckdb 存在则带 --code-facts-duckdb
  watch[reasons 含 'orphan_anchors 24h'] → escalate_only 真实代码变化·让 agent 感知·不静默修
  watch[其他]                  → escalate_only   未知 warnings
  muted                       → escalate_only   snapshot 读盘异常
  unknown                     → escalate_only   防御分支

产出:
  data/governance/code_facts_healer.jsonl       — append-only 每次一条
  data/kernel_events.jsonl                       — escalate_only / 修复失败时写一条

CLI:
  python scripts/agent/code_facts_healer.py [--dry-run] [--force-rebuild] [--json]

退出码:
  0 = no_op（tone=ok） 或 rebuild 成功且回验为 ok
  1 = rebuild 执行失败 / 回验仍非 ok
  2 = escalate_only（需 agent 感知介入）

设计骨架参考: scripts/agent/nv_yao_insula_probe.py 的"非 daemon / 单次跑"范式。
出生: 2026-04-19 · Wave 6 续刀
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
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

# ADR-0230 模式A 拆分后多了一层 _impl/：_body.py → _impl → agent → scripts → 仓根 = 4 级。
# 旧写 3 级落在 <母仓>\scripts，使下方 ROOT/"scripts"/"search"/build_all_indexes.py 解析成
# scripts\scripts\...（不存在）→ code_facts 自愈器长期找不到自己的构建脚本，
# 日志也写进 scripts/data/governance/ 幻影面（与 subconscious_loader 同族）。
ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

HEALER_LOG_PATH = ROOT / "data" / "governance" / "code_facts_healer.jsonl"
KERNEL_EVENTS_PATH = ROOT / "data" / "kernel_events.jsonl"
BUILD_SCRIPT = ROOT / "scripts" / "search" / "build_all_indexes.py"
ENSURE_INDEXES_SCRIPT = ROOT / "scripts" / "governance" / "ensure_local_indexes.py"

# 日参省（§L · 博学是前置）：样本不足阈值时，retrospect 拒绝假装产出——
# "君子博学而日参省乎己"，博学在前；2 行日志硬出复盘是形式主义，不是纪检。
RETROSPECT_MIN_SAMPLES = 5
RETROSPECT_RECURRING_THRESHOLD = 3  # 同一 escalate reason 出现 ≥3 次视为"行有过"
RETROSPECT_SELF_HEAL_WATCH = 0.5  # 自治修复率低于此值视为"退步信号"

# 反求诸己（§M · 失败驱动的单次归因）：
# "行有不得，反求诸己"——只在失败路径扫历史·同组合成功率<阈值=慢性病·
# 同组合无先例=first_time 诚实说不知。与 §L 描述性聚合互补，做因果性单次归因。
ATTRIBUTION_HISTORY_LOOKBACK = 50  # 最近 N 次 healer 历史作反求语料
ATTRIBUTION_MIN_SAMPLES = 3  # 同组合历史 < 3 次 → insufficient_data
ATTRIBUTION_CHRONIC_THRESHOLD = 0.5  # 同组合历史成功率 < 此值 → chronic_failure

VERDICT_FIRST_TIME = "first_time"
VERDICT_INSUFFICIENT = "insufficient_data"
VERDICT_CHRONIC = "chronic_failure"
VERDICT_OCCASIONAL = "occasional_failure"
VERDICT_NO_CONCERN = "no_concern"

# 内省不疚（§N · 终态维度 · 三维综合自证）：
# "内省不疚，夫何忧何惧？"——聚合 §K/§L/§M 三维自检结果，给出整体心境判定。
# 三态：at_peace（已内省无疚）/ pending_samples（样本不足待验证）/ has_qualm（有疚）。
# 只读聚合·不写新事件（前三刀各自路径已写过·这里不重复信号·不自证表扬）。
PEACE_STATUS_AT_PEACE = "at_peace"
PEACE_STATUS_PENDING = "pending_samples"
PEACE_STATUS_HAS_QUALM = "has_qualm"
PEACE_ATTRIBUTION_LOOKBACK = 50  # 扫最近 N 次 healer 历史找 chronic_failure

# 审视的审视（§Q · 元行为 · 苏格拉底 "未经审视的人生不值得过"）：
# 前六刀给了审视能力·§Q 审视"审视行为本身是否发生"。
# 痕迹：调用 5 个自省 CLI（+ §Q 自己）时写一行 {at, mode} 到 gitignore 域。
# 不记审视结果·只记审视何时发生——苏格拉底式的反诘不关心结论·只关心行为存在。
EXAMINED_LIFE_PATH = ROOT / "data" / "governance" / "examined_life.jsonl"
EXAMINED_LIFE_WINDOW_DAYS = 7  # 判定是否"近期审视过"的窗口
EXAMINED_LIFE_MODES = (
    "self-critique",
    "snapshot-critique",
    "critique-diff",
    "retrospect",
    "inner-peace",
)  # 注：examined-life 自己也留痕但不计入五维 status 判定（避免元循环失真）
EXAMINED_STATUS_EXAMINED = "examined"
EXAMINED_STATUS_PARTIAL = "partially_examined"
EXAMINED_STATUS_UNEXAMINED = "unexamined"

# 能思的芦苇（§Q.13 · 帕斯卡扩展）：
# "人是一根会思考的芦苇"——静态声明本系统"能审什么·不能审什么·依赖什么"。
# 不是 §Q 的新增子刀·是 §Q 的元信息字段——回答 agent 可能高估七刀覆盖度时
# 需要的真相：我能思（七刀在），但我是芦苇（一滴水能致我死命）。
# 声明·不探测·不告警·不写事件——静态硬编码·随 ADR 迭代同步更新。
KNOWN_LIMITATIONS: Dict[str, Any] = {
    "domain": (
        "CAD-FL 自省器官仅覆盖代码事实层 "
        "(code_facts_manifest + duckdb + 7 类索引) · "
        "不扩到 LLM 推理质量 / 业务语义正确性 / runtime 健康（CPU/内存/磁盘/网络）"
    ),
    "cannot_examine": [
        "LLM 推理质量：healer 看 action 和 resolved·" "但不评估 '这个 action 的决策理由是否合理'",
        "业务语义正确性：manifest 可 ok·但里头业务规则可能是错的·" "§K-§Q 不懂业务",
        "独立治理域：shadow_drift_reports / human_review / canvas_perf 等"
        "完全在 §K PERIPHERAL_ORGANS 视野外（§O critique #3 已标此盲区的一角）",
        "runtime 健康：§K-§Q 均为 data-level 审视·不做 liveness probe / " "进程健康 / 资源占用监测",
        "审视的质量本身：§Q 只看 'CLI 是否被调用'·不评估 '调用的思考深度'",
    ],
    "critical_dependencies": [
        "data/code_facts_manifest.json · 主存·丢失即 §N/§O/§L 全瞎",
        "data/kernel_events.jsonl · 写权限丢失 → §L retrospect 看不到任何 escalate 历史",
        "data/governance/code_facts_healer.jsonl · 日志损坏 → §M attribution 样本归零",
        "DuckDB 存在与 schema 一致 · schema 不一致即 §N tone=alert",
        "Python 解释器本身 · 所有七刀的根芦苇·一口气就能毁灭",
    ],
    "pascal_note": (
        "'人是一根会思考的芦苇'——脆弱的知道比盲目的无畏更接近尊严 · "
        "本系统七刀能思·但清楚自己是 CAD-FL 域的芦苇 · "
        "一滴水（manifest 损坏 / Python 崩）足以致它于死命 · "
        "声明此局限·不是认输·是知道自己的边界"
    ),
}

# 改过轨迹（§P · 时间维度 · 王阳明 "不贵于无过，而贵于能改过"）：
# §O 识别了"过"（自我宽松点）· §P 追踪"过"在时间里是否被改动。
# 核心五态 diff：
#   newly_introduced  新冒出的过
#   improved          指标朝 industry_reference/理想方向变化
#   regressed         退回原状或更差
#   unchanged         没动（带 days_since_last_snapshot）
#   resolved          消失（已彻底改过·下次 compute 不再列此项）
# 快照文件 gitignore 域（data/governance/ 整体忽略）：
CRITIQUE_HISTORY_PATH = ROOT / "data" / "governance" / "code_facts_critique_history.jsonl"

# 解剖自己（§O · 元批判 · 鲁迅）：
# "更无情面地解剖我自己"——审查 §K/§L/§M/§N 四刀里是否有"自我宽松点"。
# critique ≠ qualm（§N） ≠ pending（§N）：
#   - qualm     "确实有问题"
#   - pending   "样本不足未验证"
#   - critique  "你可能在糊弄自己"（不下结论·只摆出质问让 agent 判断）
# pre-commit 常告警的索引清单（见 LOCAL_SEARCH_INDEX_GOVERNANCE_SSOT）·
# 用作 §O blind_spot critique 的证据锚点：
_INDEXES_UNDER_GOVERNANCE: List[str] = [
    "data/doc_index.json",
    "data/code_index.json",
    "data/call_graph.json",
    "data/hotspot_index.json",
    "data/block_index.json",
    "data/chain_map.json",
    "data/knowledge_graph.json",  # 已纳入 §K
]

# 周边器官感知（§K · 自知者明 · 只感知不修）：
# 在本 healer 的心跳里顺手扫一眼"代码自省"之外的同胞图谱器官的新鲜度。
# 不修 —— 因为这些图谱的异常（孤儿概念节点 / 循环依赖）本质是设计面问题，
# 不是重跑抽取就能自愈的，属于 agent/LLM 介入的决策域。healer 只负责**感知**
# 这一层真相并写入 kernel_events.jsonl，让下一个醒来的脑子看见。
PERIPHERAL_ORGANS: List[Dict[str, Any]] = [
    {
        "organ": "knowledge_graph",
        "path": ROOT / "data" / "knowledge_graph.json",
        "time_field": "built_at",
        "stale_hours": 72,  # 概念图谱变化慢，3 天才算陈旧
    },
    {
        "organ": "module_dependency_graph",
        "path": ROOT / "data" / "module_dependency_graph.json",
        "time_field": "generated_at",
        "stale_hours": 48,  # 模块依赖在日常重构中会变，2 天阈值
    },
]

ACTION_NO_OP = "no_op"
ACTION_REBUILD_FULL = "rebuild_full"
ACTION_REBUILD_AUTO = "rebuild_auto"
ACTION_ESCALATE_ONLY = "escalate_only"

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_ESCALATED = 2


@dataclass
class HealerDecision:
    action: str
    reason: str
    build_args: List[str]


def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _load_snapshot() -> Dict[str, Any]:
    """调 compute_code_facts_snapshot() 拿最新 CAD-FL 体征卡。

    独立函数，便于单测 monkeypatch（不走 httpx 不走 HTTP 栈，直接走 service）。
    """
    from siqqis_core.services.kernel_orrery_service import compute_code_facts_snapshot

    return compute_code_facts_snapshot()


def decide_action(snapshot: Dict[str, Any]) -> HealerDecision:
    """按 ADR-0007.1 §J.3 tone 分级 + warnings 文本识别，决策修复动作。

    决策自上而下，首个命中的分支即返回。所有分支都不使用侧副作用，仅分析输入。
    """
    signal = snapshot.get("signal") or {}
    tone = signal.get("tone") or "unknown"
    reasons: List[str] = list(signal.get("reasons") or [])
    warnings: List[str] = list(snapshot.get("warnings") or [])
    first_reason = reasons[0] if reasons else ""

    if tone == "ok":
        return HealerDecision(ACTION_NO_OP, "tone=ok · 沉默即健康", [])

    if tone == "alert":
        if "status=missing" in first_reason:
            return HealerDecision(
                ACTION_REBUILD_FULL,
                "status=missing · manifest 缺失，需完整重建",
                ["--code-facts", "--code-facts-duckdb"],
            )
        if "status=schema_mismatch" in first_reason:
            return HealerDecision(
                ACTION_REBUILD_FULL,
                "status=schema_mismatch · manifest↔duckdb 不一致，需同步重建",
                ["--code-facts", "--code-facts-duckdb"],
            )
        return HealerDecision(
            ACTION_ESCALATE_ONLY,
            "tone=alert 但原因不可识别：" + (first_reason or "(无 reasons)"),
            [],
        )

    if tone == "watch":
        if any("duckdb 未构建" in w for w in warnings):
            return HealerDecision(
                ACTION_REBUILD_FULL,
                "warnings: duckdb 未构建 · 完整重建",
                ["--code-facts", "--code-facts-duckdb"],
            )

        status = str(snapshot.get("status") or "")
        if status == "stale" or "status=stale" in first_reason:
            duckdb_exists = bool((snapshot.get("duckdb") or {}).get("exists"))
            args = ["--code-facts"] + (["--code-facts-duckdb"] if duckdb_exists else [])
            return HealerDecision(
                ACTION_REBUILD_AUTO,
                "status=stale · 按 duckdb 存在性自适应刷新",
                args,
            )

        if "orphan_anchors 24h" in first_reason or "孤儿锚波动" in signal.get("headline", ""):
            return HealerDecision(
                ACTION_ESCALATE_ONLY,
                "孤儿锚 24h 剧烈波动 · 真实代码变化 · 让 agent 感知不静默修：" + first_reason,
                [],
            )

        return HealerDecision(
            ACTION_ESCALATE_ONLY,
            "tone=watch 但未命中已知修复路径：warnings=" + json.dumps(warnings, ensure_ascii=False),
            [],
        )

    if tone == "muted":
        return HealerDecision(
            ACTION_ESCALATE_ONLY,
            "tone=muted · snapshot 读盘异常，agent 介入",
            [],
        )

    return HealerDecision(
        ACTION_ESCALATE_ONLY,
        f"unknown tone={tone!r}",
        [],
    )


def _run_build(args: List[str], timeout_sec: int = 600) -> Tuple[bool, str]:
    """subprocess 调索引保鲜入口，返回 (成功?, 合并输出)。

    经 ensure_local_indexes 统一写 configured DATA_ROOT + 本地 data，避免
    healer 修完 NAS 后本地读侧仍 schema_mismatch。
    独立函数便于单测 monkeypatch；超时 10 分钟保护（大仓全量 ~5-10s，留足余量）。
    """
    script = ENSURE_INDEXES_SCRIPT if ENSURE_INDEXES_SCRIPT.exists() else BUILD_SCRIPT
    cmd = [sys.executable, str(script), "--", *args]
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            timeout=timeout_sec,
            check=False, encoding="utf-8", errors="replace",
        )
    except subprocess.TimeoutExpired:
        return False, f"[timeout] {timeout_sec}s 超时：{' '.join(cmd)}"
    except Exception as exc:
        return False, f"[exec error] {exc!r}"
    combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
    ok = proc.returncode == 0
    tail = combined.strip().splitlines()[-20:] if combined.strip() else []
    return ok, "\n".join(tail)


def _append_jsonl(path: Path, payload: Dict[str, Any]) -> None:
    """append 一条 jsonl。失败吞掉——healer 自身不应因日志问题反噬。"""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(payload, ensure_ascii=False) + "\n")
    except Exception:
        pass


def compute_self_attribution(
    history: List[Dict[str, Any]],
    *,
    current_action: str,
    current_tone_before: str,
) -> Dict[str, Any]:
    """'行有不得，反求诸己'——失败事件驱动的单次自我归因（§M）。

    扫描历史里**同 (action, before.tone) 组合**的非 dry_run 尝试记录，
    算历史成功率 → verdict 五态：

    - no_concern: 同组合历史成功率 == 1.0 · 这次失败属于偶然，不必自责
    - first_time: 同组合无先例 · 无从反求，留给 agent 判断
    - insufficient_data: 同组合 < ATTRIBUTION_MIN_SAMPLES · 样本太小不敢下结论
    - occasional_failure: 成功率 ∈ [CHRONIC_THRESHOLD, 1.0) · 偶发
    - chronic_failure: 成功率 < CHRONIC_THRESHOLD · "你反复在同一个坑里跌"

    纯函数 · 不读文件 · 不写副作用 · 仅分析入参。
    只在失败路径（rebuild_failed / rebuilt_but_not_ok）被调用。
    """
    same_combo = [
        r
        for r in history
        if (r.get("decision") or {}).get("action") == current_action
        and ((r.get("before") or {}).get("tone")) == current_tone_before
        and not r.get("dry_run")
        and r.get("resolved") is not None  # 只算真正 rebuild 过（有回验结果）的
    ]

    if not same_combo:
        return {
            "verdict": VERDICT_FIRST_TIME,
            "same_combo_attempts": 0,
            "same_combo_successes": 0,
            "success_rate": None,
            "lookback": ATTRIBUTION_HISTORY_LOOKBACK,
            "note": (
                f"同组合 action={current_action!r} · tone={current_tone_before!r} "
                f"在最近 {ATTRIBUTION_HISTORY_LOOKBACK} 次历史中无先例 · 无从反求"
            ),
        }

    attempts = len(same_combo)
    successes = sum(1 for r in same_combo if r.get("resolved") is True)
    rate = round(successes / attempts, 3)

    if attempts < ATTRIBUTION_MIN_SAMPLES:
        verdict = VERDICT_INSUFFICIENT
        note = (
            f"同组合历史 {attempts} 次 < {ATTRIBUTION_MIN_SAMPLES} 次阈值 · "
            "样本太小不敢下归因结论（博学在前精神的继承）"
        )
    elif rate < ATTRIBUTION_CHRONIC_THRESHOLD:
        verdict = VERDICT_CHRONIC
        note = (
            f"同组合历史 {successes}/{attempts} 成功 · rate={rate} < "
            f"{ATTRIBUTION_CHRONIC_THRESHOLD} · "
            "反复在同一个坑里跌·建议 agent 重审 decide_action 在此 tone 下的分支"
        )
    elif rate < 1.0:
        verdict = VERDICT_OCCASIONAL
        note = f"同组合历史 {successes}/{attempts} 成功 · rate={rate} · " "偶发失败·不必过度归因自己"
    else:
        verdict = VERDICT_NO_CONCERN
        note = f"同组合历史 {successes}/{attempts} 全部成功 · 本次失败属偶然 · " "'行得'占主·此次只是脚下一滑"

    return {
        "verdict": verdict,
        "same_combo_attempts": attempts,
        "same_combo_successes": successes,
        "success_rate": rate,
        "lookback": ATTRIBUTION_HISTORY_LOOKBACK,
        "note": note,
    }


def _emit_kernel_event(
    reason: str,
    tone: str,
    action: str,
    snapshot: Dict[str, Any],
    *,
    self_attribution: Optional[Dict[str, Any]] = None,
) -> None:
    """escalate_only 或修复失败时，往 kernel_events.jsonl 写一条事件。

    让 agent 在下一次 session_mind_refresh / daemon patrol 时看到这条告警。

    §M: 若传入 self_attribution，会嵌入事件让 agent 直接看到 healer 的反求结论——
    "first_time" 是新情况，"chronic_failure" 是系统性问题，两类后续动作不同。
    """
    signal = snapshot.get("signal") or {}
    event = {
        "at": _iso_now(),
        "kind": "code_facts_healer_escalate",
        "severity": "warning" if tone in {"watch", "muted"} else "error",
        "tone": tone,
        "action": action,
        "reason": reason,
        "headline": signal.get("headline"),
        "pill": signal.get("pill"),
        "reference_to": signal.get("reference_to"),
        "source": "scripts/agent/code_facts_healer.py",
    }
    if self_attribution is not None:
        event["self_attribution"] = self_attribution
    _append_jsonl(KERNEL_EVENTS_PATH, event)


def _probe_one_organ(cfg: Dict[str, Any]) -> Dict[str, Any]:
    """对单个周边器官做一次新鲜度+可读性探测，返回体征 dict（不写事件）。

    三态判定（tone 语义与 CAD-FL 对齐）:
      - tone=ok    新鲜、可读、有时间戳
      - tone=watch 陈旧超阈值
      - tone=alert 文件不存在（数据层缺失）
      - tone=muted 文件在但读盘/解析/时间戳异常
    """
    organ = cfg["organ"]
    path: Path = cfg["path"]
    stale_hours = cfg["stale_hours"]

    try:
        rel_path = str(path.relative_to(ROOT)) if path.is_absolute() else str(path)
    except ValueError:
        rel_path = str(path)
    result: Dict[str, Any] = {
        "organ": organ,
        "path": rel_path,
        "stale_threshold_hours": stale_hours,
    }

    if not path.exists():
        result.update({"tone": "alert", "reason": "文件不存在", "age_hours": None})
        return result

    try:
        raw = path.read_text(encoding="utf-8")
        data = json.loads(raw)
    except Exception as exc:
        result.update({"tone": "muted", "reason": f"读盘/解析异常: {exc!r}", "age_hours": None})
        return result

    ts_field = cfg["time_field"]
    ts_raw = data.get(ts_field) if isinstance(data, dict) else None
    if not ts_raw or not isinstance(ts_raw, str):
        result.update({"tone": "muted", "reason": f"缺少时间字段 {ts_field!r}", "age_hours": None})
        return result

    try:
        # 支持 'Z' 尾缀与原生 tz offset 两种写法
        ts_norm = ts_raw.replace("Z", "+00:00") if ts_raw.endswith("Z") else ts_raw
        built_at = datetime.fromisoformat(ts_norm)
        if built_at.tzinfo is None:
            built_at = built_at.replace(tzinfo=timezone.utc)
    except Exception as exc:
        result.update({"tone": "muted", "reason": f"时间戳解析异常: {exc!r}", "age_hours": None})
        return result

    age_hours = (datetime.now(timezone.utc) - built_at).total_seconds() / 3600.0
    result["age_hours"] = round(age_hours, 2)
    result["built_at"] = ts_raw

    if age_hours > stale_hours:
        result.update(
            {
                "tone": "watch",
                "reason": f"陈旧 {age_hours:.1f}h > 阈值 {stale_hours}h",
            }
        )
    else:
        result.update({"tone": "ok", "reason": "新鲜"})
    return result


def probe_peripheral_organs(configs: Optional[List[Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    """扫一轮周边器官 · 返回每个的体征 dict（不触发任何 IO 副作用）。

    供 CLI 与单测独立调用；run_healer 在主流程尾部也会调一次并把非 ok 的写事件。
    """
    configs = configs or PERIPHERAL_ORGANS
    return [_probe_one_organ(cfg) for cfg in configs]


def _emit_peripheral_event(probe: Dict[str, Any]) -> None:
    """周边器官 tone != ok 时写一条 kernel_event（与 CAD-FL 主事件区分 kind）。"""
    event = {
        "at": _iso_now(),
        "kind": "graph_freshness_escalate",
        "severity": "error" if probe["tone"] == "alert" else "warning",
        "organ": probe["organ"],
        "tone": probe["tone"],
        "reason": probe["reason"],
        "age_hours": probe.get("age_hours"),
        "path": probe.get("path"),
        "source": "scripts/agent/code_facts_healer.py#probe_peripheral_organs",
        "note": "只感知不修 · 自治域外 · 需 agent/LLM 介入决策",
    }
    _append_jsonl(KERNEL_EVENTS_PATH, event)


def _parse_iso(s: Any) -> Optional[datetime]:
    """容错地把 ISO 时间串解析为 UTC datetime · 失败返回 None。

    支持 'Z' 尾缀与原生 tz offset；若无 tz 则按 UTC 兜底（healer 日志均 UTC）。
    """
    if not isinstance(s, str) or not s:
        return None
    try:
        norm = s.replace("Z", "+00:00") if s.endswith("Z") else s
        dt = datetime.fromisoformat(norm)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def _read_jsonl(path: Path) -> List[Dict[str, Any]]:
    """读 jsonl · 每行一个 dict · 坏行跳过 · 文件不存在返回 []。"""
    if not path.exists():
        return []
    rows: List[Dict[str, Any]] = []
    try:
        with path.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except Exception:
                    continue
                if isinstance(obj, dict):
                    rows.append(obj)
    except Exception:
        return rows
    return rows


def _filter_in_window(rows: List[Dict[str, Any]], window_from: datetime, *, key: str = "at") -> List[Dict[str, Any]]:
    """保留 at 字段在 [window_from, now] 窗口内的条目 · 时间解析失败视为不在窗口。"""
    kept: List[Dict[str, Any]] = []
    for row in rows:
        ts = _parse_iso(row.get(key))
        if ts is None:
            continue
        if ts >= window_from:
            kept.append(row)
    return kept


def run_retrospect(
    *,
    days: int = 7,
    now: Optional[datetime] = None,
    healer_log_path: Path = HEALER_LOG_PATH,
    events_log_path: Path = KERNEL_EVENTS_PATH,
    min_samples: int = RETROSPECT_MIN_SAMPLES,
) -> Dict[str, Any]:
    """日参省乎己——读过去 N 天 healer + kernel_events，产出复盘 dict。

    契约（ADR-0007.1 §L · "博学是前置"）:
      - 样本 < min_samples → {"status": "insufficient_samples", "samples": n, ...}
        诚实承认"没什么可省的"，不伪造发现。
      - 样本足够 → {"status": "complete", "window": {...}, "aggregates": {...},
        "findings": {...}}

    findings 是复盘的"信号层"——提炼出值得后续动作改变的几条：
      - recurring_reasons: 同一 escalate reason 出现次数 ≥ RETROSPECT_RECURRING_THRESHOLD
      - self_heal_rate: 自治修复率（rebuild_* 里 resolved=True 的比例）
      - peripheral_non_ok_count: 周边器官在窗期内被记为非 ok 的条目数
      - period_silent: 期内全 ok 且无 escalate（沉默即健康的外推）

    纯函数 · DI 友好 · 不写任何文件副作用（emit 由调用方决定）。
    """
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    window_from = now.replace(microsecond=0)
    # 用 timedelta 比 days= 传参更稳
    from datetime import timedelta

    window_from = now - timedelta(days=days)

    healer_rows = _filter_in_window(_read_jsonl(healer_log_path), window_from)
    event_rows = _filter_in_window(_read_jsonl(events_log_path), window_from)

    samples = len(healer_rows)
    window = {
        "days": days,
        "from": window_from.isoformat(timespec="seconds").replace("+00:00", "Z"),
        "to": now.isoformat(timespec="seconds").replace("+00:00", "Z"),
    }

    if samples < min_samples:
        return {
            "status": "insufficient_samples",
            "generated_at": _iso_now(),
            "window": window,
            "samples": samples,
            "min_samples": min_samples,
            "reason": (f"窗期内 healer 运行 {samples} 次 < 阈值 {min_samples} 次 · " "博学在前，样本不足不假装满"),
        }

    tone_dist: Dict[str, int] = {"ok": 0, "watch": 0, "alert": 0, "muted": 0, "unknown": 0}
    action_dist: Dict[str, int] = {
        ACTION_NO_OP: 0,
        ACTION_REBUILD_FULL: 0,
        ACTION_REBUILD_AUTO: 0,
        ACTION_ESCALATE_ONLY: 0,
    }
    rebuild_attempted = 0
    rebuild_resolved = 0
    for row in healer_rows:
        tone = ((row.get("before") or {}).get("tone")) or "unknown"
        tone_dist[tone] = tone_dist.get(tone, 0) + 1
        action = ((row.get("decision") or {}).get("action")) or "unknown"
        if action in action_dist:
            action_dist[action] += 1
        if action in {ACTION_REBUILD_AUTO, ACTION_REBUILD_FULL} and not row.get("dry_run"):
            rebuild_attempted += 1
            if row.get("resolved") is True:
                rebuild_resolved += 1

    self_heal_rate: Optional[float] = None
    if rebuild_attempted > 0:
        self_heal_rate = round(rebuild_resolved / rebuild_attempted, 3)

    # kernel_events 里的 escalate：按 reason 聚类（CAD-FL + 周边同等对待）
    escalate_reasons: Dict[str, int] = {}
    escalate_kinds: Dict[str, int] = {}
    for ev in event_rows:
        kind = ev.get("kind") or "unknown"
        if kind not in {"code_facts_healer_escalate", "graph_freshness_escalate"}:
            continue
        escalate_kinds[kind] = escalate_kinds.get(kind, 0) + 1
        reason = str(ev.get("reason") or "(无 reason)")[:200]
        escalate_reasons[reason] = escalate_reasons.get(reason, 0) + 1
    recurring_reasons = sorted(
        [{"reason": r, "count": c} for r, c in escalate_reasons.items() if c >= RETROSPECT_RECURRING_THRESHOLD],
        key=lambda x: (-x["count"], x["reason"]),
    )

    # 周边器官非 ok 计数：从 healer 日志的 peripheral 数组里扫
    peripheral_non_ok: Dict[str, int] = {}
    peripheral_max_age: Dict[str, float] = {}
    for row in healer_rows:
        for p in row.get("peripheral") or []:
            if not isinstance(p, dict):
                continue
            organ = p.get("organ") or "unknown"
            if p.get("tone") and p["tone"] != "ok":
                peripheral_non_ok[organ] = peripheral_non_ok.get(organ, 0) + 1
            age = p.get("age_hours")
            if isinstance(age, (int, float)):
                peripheral_max_age[organ] = max(peripheral_max_age.get(organ, 0.0), float(age))

    period_silent = tone_dist.get("ok", 0) == samples and not escalate_reasons and not peripheral_non_ok

    findings = {
        "period_silent": period_silent,
        "recurring_reasons": recurring_reasons,
        "self_heal_rate": self_heal_rate,
        "self_heal_attempted": rebuild_attempted,
        "self_heal_resolved": rebuild_resolved,
        "peripheral_non_ok": peripheral_non_ok,
        "peripheral_max_age_hours": {k: round(v, 2) for k, v in peripheral_max_age.items()},
    }

    # 是否值得写 kernel_event：三条触发之一（避免沉默期内硬写）
    escalate_worthy = (
        bool(recurring_reasons)
        or (self_heal_rate is not None and self_heal_rate < RETROSPECT_SELF_HEAL_WATCH)
        or bool(peripheral_non_ok)
    )

    return {
        "status": "complete",
        "generated_at": _iso_now(),
        "window": window,
        "samples": samples,
        "aggregates": {
            "tone_distribution": tone_dist,
            "action_distribution": action_dist,
            "escalate_kinds": escalate_kinds,
        },
        "findings": findings,
        "escalate_worthy": escalate_worthy,
    }


def _emit_retrospect_event(retro: Dict[str, Any]) -> None:
    """有发现时写一条 kind=code_facts_retrospect 到 kernel_events · 摘要+指针。

    沉默期不写——对称于 healer 本体的 tone=ok 沉默。
    样本不足也不写——诚实承认无素材可省。
    """
    if retro.get("status") != "complete":
        return
    if not retro.get("escalate_worthy"):
        return
    findings = retro.get("findings") or {}
    event = {
        "at": _iso_now(),
        "kind": "code_facts_retrospect",
        "severity": "warning",
        "window_days": (retro.get("window") or {}).get("days"),
        "samples": retro.get("samples"),
        "recurring_reasons_count": len(findings.get("recurring_reasons") or []),
        "self_heal_rate": findings.get("self_heal_rate"),
        "peripheral_non_ok": findings.get("peripheral_non_ok") or {},
        "source": "scripts/agent/code_facts_healer.py#run_retrospect",
        "note": "日参省乎己 · 详见 data/governance/code_facts_healer.jsonl 同窗期",
    }
    _append_jsonl(KERNEL_EVENTS_PATH, event)


def compute_inner_peace(
    *,
    days: int = 7,
    healer_log_path: Path = HEALER_LOG_PATH,
    events_log_path: Path = KERNEL_EVENTS_PATH,
    peripheral_probe=probe_peripheral_organs,
    retrospect_fn=None,
    attribution_lookback: int = PEACE_ATTRIBUTION_LOOKBACK,
) -> Dict[str, Any]:
    """'内省不疚，夫何忧何惧？'——三维综合自证（§N）。

    聚合:
      - §K 空间：probe_peripheral_organs() 任一非 ok → 疚
      - §L 时间：run_retrospect(days) · escalate_worthy=True → 疚；
                  insufficient_samples → pending（非疚非 at_peace）
      - §M 归因：扫最近 N 次 healer_log，有 self_attribution.verdict=chronic_failure
                  → 疚

    三态 status:
      at_peace         三维都检查 · 无疚 · 无 pending
      pending_samples  无疚 · 但至少一个维度样本不足（诚实承认未完成自省）
      has_qualm        至少一个维度有疚 · 列在 qualms

    纯函数 · 不写 kernel_events · 不新生事件（前三刀已写过·这里只聚合视图）。
    这对应孔子"内省不疚"的精神：自证不自吹·坦然不表扬。
    """
    qualms: List[Dict[str, Any]] = []
    pending: List[Dict[str, Any]] = []

    # §K 空间维度
    try:
        probes = peripheral_probe()
    except Exception as exc:
        probes = [{"organ": "_probe_error", "tone": "muted", "reason": f"{exc!r}"}]
    spatial_qualms = [p for p in probes if p.get("tone") and p["tone"] != "ok"]
    for p in spatial_qualms:
        qualms.append(
            {
                "dimension": "spatial",
                "source": "§K 周边器官",
                "organ": p.get("organ"),
                "tone": p.get("tone"),
                "reason": p.get("reason"),
            }
        )

    # §L 时间维度
    retro_call = retrospect_fn if retrospect_fn is not None else run_retrospect
    retro = retro_call(
        days=days,
        healer_log_path=healer_log_path,
        events_log_path=events_log_path,
    )
    retro_status = retro.get("status")
    if retro_status == "insufficient_samples":
        pending.append(
            {
                "dimension": "temporal",
                "source": "§L retrospect",
                "reason": retro.get("reason") or "样本不足未完成自省",
                "samples": retro.get("samples"),
                "min_samples": retro.get("min_samples"),
            }
        )
    elif retro_status == "complete" and retro.get("escalate_worthy"):
        findings = retro.get("findings") or {}
        qualms.append(
            {
                "dimension": "temporal",
                "source": "§L retrospect",
                "reason": "retrospect 识别到 escalate_worthy 的发现",
                "recurring_reasons_count": len(findings.get("recurring_reasons") or []),
                "self_heal_rate": findings.get("self_heal_rate"),
                "peripheral_non_ok": findings.get("peripheral_non_ok") or {},
            }
        )

    # §M 归因维度：扫最近 N 次历史找 chronic_failure
    history = _read_jsonl(healer_log_path)[-attribution_lookback:]
    chronic_rows = [
        r
        for r in history
        if isinstance(r.get("self_attribution"), dict) and r["self_attribution"].get("verdict") == VERDICT_CHRONIC
    ]
    if chronic_rows:
        # 只引用最近一条（避免 qualms 臃肿）+ 计数
        latest = chronic_rows[-1]
        qualms.append(
            {
                "dimension": "causal",
                "source": "§M self_attribution",
                "reason": "healer 历史存在 chronic_failure 未解决",
                "chronic_count": len(chronic_rows),
                "latest_action": (latest.get("decision") or {}).get("action"),
                "latest_tone": (latest.get("before") or {}).get("tone"),
                "latest_note": (latest.get("self_attribution") or {}).get("note"),
            }
        )

    # 三态判定
    if qualms:
        status = PEACE_STATUS_HAS_QUALM
        note = f"内省有疚 · {len(qualms)} 条·列在 qualms"
    elif pending:
        status = PEACE_STATUS_PENDING
        note = f"无疚但 {len(pending)} 个维度样本不足未完成自省 · " "诚实承认'尚未到 '不疚' 的资格"
    else:
        status = PEACE_STATUS_AT_PEACE
        note = "三维已省·问心无愧·何忧何惧"

    return {
        "status": status,
        "generated_at": _iso_now(),
        "window_days": days,
        "checked_dimensions": ["spatial", "temporal", "causal"],
        "qualms": qualms,
        "pending": pending,
        "note": note,
    }


def _current_self_heal_rate(history: List[Dict[str, Any]]) -> Optional[float]:
    """从 healer_log 算当前全局自治修复率（不按组合拆分）· None = 样本不足."""
    tried = [
        r
        for r in history
        if (r.get("decision") or {}).get("action") in {ACTION_REBUILD_AUTO, ACTION_REBUILD_FULL}
        and not r.get("dry_run")
        and r.get("resolved") is not None
    ]
    if not tried:
        return None
    resolved = sum(1 for r in tried if r.get("resolved") is True)
    return round(resolved / len(tried), 3)


def _blind_spot_indexes(
    root: Path,
    peripheral_configs: List[Dict[str, Any]],
    indexes_under_governance: List[str] = _INDEXES_UNDER_GOVERNANCE,
) -> List[str]:
    """列出 pre-commit 治理的索引中 · healer 周边器官未纳入 · 但仓里真实存在的文件."""
    covered = set()
    for cfg in peripheral_configs:
        p = cfg.get("path")
        if isinstance(p, Path):
            try:
                covered.add(str(p.relative_to(root)).replace("\\", "/"))
            except ValueError:
                covered.add(str(p).replace("\\", "/"))
    missing: List[str] = []
    for rel in indexes_under_governance:
        if rel.replace("\\", "/") in covered:
            continue
        if (root / rel).exists():
            missing.append(rel)
    return missing


def compute_self_critique(
    *,
    healer_log_path: Path = HEALER_LOG_PATH,
    peripheral_configs: List[Dict[str, Any]] = PERIPHERAL_ORGANS,
    root: Path = ROOT,
) -> Dict[str, Any]:
    """'更无情面地解剖我自己'——元批判（§O）：审查四刀是否有自我宽松点。

    与 §N 不同：
      - §N compute_inner_peace 问 "我有没有疚？"（客观判定）
      - §O compute_self_critique 问 "我是不是在糊弄自己？"（反思性质问）

    四条静态 critique 每条带 current_value 实证（读真实数据打自己脸）:
      1. threshold_leniency / self_heal_rate  - RETROSPECT_SELF_HEAL_WATCH=0.5 太松
      2. threshold_leniency / chronic_rate    - ATTRIBUTION_CHRONIC_THRESHOLD=0.5 太松
      3. blind_spot / peripheral_coverage     - pre-commit 治理的索引未全纳入周边
      4. attribution_bias / grouping          - §M 按 (action,tone) 精确分组稀释全局

    只读·不写事件（鲁迅精神：自己解剖自己，不到处宣传）。
    """
    critiques: List[Dict[str, Any]] = []

    history = _read_jsonl(healer_log_path)
    actual_rate = _current_self_heal_rate(history)

    # 1. 阈值宽松 · self_heal_rate
    critiques.append(
        {
            "kind": "threshold_leniency",
            "target": f"§L RETROSPECT_SELF_HEAL_WATCH={RETROSPECT_SELF_HEAL_WATCH}",
            "challenge": (
                f"'自治修复率 < {RETROSPECT_SELF_HEAL_WATCH} 才告警' 等于允许自己一半"
                "行动失败才开始警觉 · 主流 SRE SLO 常用 ≥ 0.95 · 这个阈值是对自己的宽松吗？"
            ),
            "industry_reference": 0.95,
            "current_value": actual_rate,
            "severity": "reflective",
        }
    )

    # 2. 阈值宽松 · chronic_threshold
    critiques.append(
        {
            "kind": "threshold_leniency",
            "target": f"§M ATTRIBUTION_CHRONIC_THRESHOLD={ATTRIBUTION_CHRONIC_THRESHOLD}",
            "challenge": (
                f"同组合要到 < {ATTRIBUTION_CHRONIC_THRESHOLD} 成功率才叫 'chronic_failure' · "
                f"意味着成功率 {ATTRIBUTION_CHRONIC_THRESHOLD + 0.01:.2f} 都被判为 'occasional' · "
                "是在归因还是在给自己开脱？"
            ),
            "industry_reference": 0.8,  # 同组合成功率 < 80% 就该警惕
            "current_threshold": ATTRIBUTION_CHRONIC_THRESHOLD,
            "severity": "reflective",
        }
    )

    # 3. 盲区 · 周边覆盖率
    blind = _blind_spot_indexes(root, peripheral_configs)
    critiques.append(
        {
            "kind": "blind_spot",
            "target": "§K PERIPHERAL_ORGANS",
            "challenge": (
                f"pre-commit 索引治理覆盖 {len(_INDEXES_UNDER_GOVERNANCE)} 个文件 · "
                f"§K 周边器官只感知 {len(peripheral_configs)} 个 · "
                f"漏掉 {len(blind)} 个（{', '.join(blind) or '无'}）"
                "——是'不关 CAD-FL 的事'还是'不敢扩感知范围'？"
            ),
            "uncovered_files": blind,
            "covered_count": len(peripheral_configs),
            "governance_count": len(_INDEXES_UNDER_GOVERNANCE),
            "severity": "reflective",
        }
    )

    # 4. 归因偏袒 · §M 分组粒度
    # 扫历史里所有失败记录（不分 tone）· 全局失败率 vs §M 分组后各小样本
    failures_by_action: Dict[str, int] = {}
    attempts_by_action: Dict[str, int] = {}
    for r in history:
        if r.get("dry_run") or r.get("resolved") is None:
            continue
        action = (r.get("decision") or {}).get("action") or "unknown"
        if action not in {ACTION_REBUILD_AUTO, ACTION_REBUILD_FULL}:
            continue
        attempts_by_action[action] = attempts_by_action.get(action, 0) + 1
        if r.get("resolved") is not True:
            failures_by_action[action] = failures_by_action.get(action, 0) + 1
    worst_global: Optional[Dict[str, Any]] = None
    for action, attempts in attempts_by_action.items():
        fails = failures_by_action.get(action, 0)
        rate = round(fails / attempts, 3) if attempts else 0.0
        if worst_global is None or rate > worst_global["global_failure_rate"]:
            worst_global = {
                "action": action,
                "attempts": attempts,
                "failures": fails,
                "global_failure_rate": rate,
            }
    critiques.append(
        {
            "kind": "attribution_bias",
            "target": "§M compute_self_attribution 分组粒度",
            "challenge": (
                "按 (action, before.tone) 精确分组 · 同一 action 在不同 tone 下都失败时 · "
                "会被拆成若干小样本 · 每组 < ATTRIBUTION_MIN_SAMPLES 就退化为 insufficient_data · "
                "全局失败模式在分组精度里被稀释——这是归因还是自辩？"
            ),
            "worst_action_global": worst_global,
            "severity": "reflective",
        }
    )

    return {
        "generated_at": _iso_now(),
        "critiques": critiques,
        "note": (
            "解剖自己·不等于自责·仅列出可能的自我宽松点供 agent 判断 · "
            "§O 不写事件·不自动周期跑·不产生 qualms·只做'锐利的一问'"
        ),
    }


# --- §P 改过轨迹（Remediation Trajectory · 王阳明） ------------------------


def _critique_identity(c: Dict[str, Any]) -> str:
    """critique 身份 = (kind, target) · 跨快照追踪同一条的演化."""
    return f"{c.get('kind') or ''}/{c.get('target') or ''}"


def _critique_metric(c: Dict[str, Any]) -> Dict[str, Any]:
    """抽取 critique 的可比较关键指标（避免对整个 dict 做 deep-equal）."""
    kind = c.get("kind")
    if kind == "threshold_leniency":
        return {
            "current_value": c.get("current_value"),
            "industry_reference": c.get("industry_reference"),
            "current_threshold": c.get("current_threshold"),
        }
    if kind == "blind_spot":
        return {
            "uncovered_files": sorted(c.get("uncovered_files") or []),
            "covered_count": c.get("covered_count"),
        }
    if kind == "attribution_bias":
        worst = c.get("worst_action_global") or {}
        return {
            "worst_global_failure_rate": worst.get("global_failure_rate"),
            "worst_action": worst.get("action"),
        }
    return {}


def _diff_direction(
    kind: str,
    prev: Dict[str, Any],
    curr: Dict[str, Any],
) -> str:
    """判断改过方向：improved / regressed / unchanged / structural_unchanged.

    规则按 kind 分：
    - threshold_leniency: current_value 朝 industry_reference 方向移动 = improved；
      反向 = regressed；两值都 None 或相等 = unchanged。
    - blind_spot: uncovered_files 变短 = improved；变长 = regressed；一致 = unchanged。
    - attribution_bias: 结构性批判·指标较难机器判定·标 structural_unchanged。
    """
    if kind == "blind_spot":
        p = len(prev.get("uncovered_files") or [])
        c = len(curr.get("uncovered_files") or [])
        if c < p:
            return "improved"
        if c > p:
            return "regressed"
        return "unchanged"

    if kind == "threshold_leniency":
        pv, cv = prev.get("current_value"), curr.get("current_value")
        ref = curr.get("industry_reference") or prev.get("industry_reference")
        if pv is None or cv is None or ref is None:
            # 缺实证值·只能靠阈值定义本身比较
            pt, ct = prev.get("current_threshold"), curr.get("current_threshold")
            if pt is None or ct is None:
                return "unchanged"
            # current_threshold 数字越大越宽松（以 CHRONIC/SELF_HEAL 的语义为例·
            # 都是"低于则告警"的下限阈值 · 定得越高越严）
            if ct > pt:
                return "improved"
            if ct < pt:
                return "regressed"
            return "unchanged"
        # 朝 ref 靠近 = improved
        prev_gap = abs(ref - pv)
        curr_gap = abs(ref - cv)
        if curr_gap < prev_gap - 1e-9:
            return "improved"
        if curr_gap > prev_gap + 1e-9:
            return "regressed"
        return "unchanged"

    if kind == "attribution_bias":
        return "structural_unchanged"

    return "unchanged"


def snapshot_self_critique(
    *,
    history_path: Path = CRITIQUE_HISTORY_PATH,
    note: Optional[str] = None,
    compute_fn: Callable[[], Dict[str, Any]] = compute_self_critique,
) -> Dict[str, Any]:
    """主动存档一次 critique 快照到 history_path（追加模式）.

    §O 不自动存档 · §P 通过 --snapshot-critique 显式入口保持"主体自主"。
    """
    critique = compute_fn()
    history_path.parent.mkdir(parents=True, exist_ok=True)
    entry = {
        "at": _iso_now(),
        "note": note or "",
        "critique": critique,
    }
    with history_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


def diff_self_critique(
    *,
    history_path: Path = CRITIQUE_HISTORY_PATH,
    compute_fn: Callable[[], Dict[str, Any]] = compute_self_critique,
) -> Dict[str, Any]:
    """对比"当前 critique" vs "历史最近一次快照"·输出改过轨迹.

    三种宏观场景：
      - first_run: 历史为空·无基线·鼓励 agent --snapshot-critique 建立基线
      - compared: 正常对比·输出 per-critique 状态 + 聚合计数
      - no_current: 当前 compute 失败（不预期发生·保护性分支）

    不写任何 kernel_event（延续 §O 克制）。
    """
    current = compute_fn()
    current_items = current.get("critiques") or []

    history = _read_jsonl(history_path)
    if not history:
        return {
            "generated_at": _iso_now(),
            "status": "first_run",
            "note": (
                "无历史快照·王阳明'能改过' 需先有'知过基线'·"
                "建议：python scripts/agent/code_facts_healer.py --snapshot-critique"
            ),
            "current_critique_count": len(current_items),
            "diffs": [],
            # §P.15 西塞罗扩展一致性·first_run 也返回此字段（status=insufficient_history）
            "persistent_unchanged": compute_persistent_critiques(
                history_path=history_path,
            ),
        }

    prev_entry = history[-1]
    prev_critique = (prev_entry.get("critique") or {}).get("critiques") or []
    prev_by_id = {_critique_identity(c): c for c in prev_critique}
    curr_by_id = {_critique_identity(c): c for c in current_items}

    days_since = None
    try:
        prev_dt = _parse_iso(prev_entry.get("at"))
        if prev_dt is not None:
            days_since = round((datetime.now(timezone.utc) - prev_dt).total_seconds() / 86400.0, 2)
    except Exception:
        days_since = None

    diffs: List[Dict[str, Any]] = []
    counters = {
        "newly_introduced": 0,
        "improved": 0,
        "regressed": 0,
        "unchanged": 0,
        "resolved": 0,
        "structural_unchanged": 0,
    }

    # 1. 当前的 · 逐条和历史对比
    for cid, curr_c in curr_by_id.items():
        if cid not in prev_by_id:
            diffs.append(
                {
                    "critique_id": cid,
                    "status": "newly_introduced",
                    "current_metric": _critique_metric(curr_c),
                }
            )
            counters["newly_introduced"] += 1
            continue
        prev_c = prev_by_id[cid]
        prev_m = _critique_metric(prev_c)
        curr_m = _critique_metric(curr_c)
        direction = _diff_direction(curr_c.get("kind") or "", prev_m, curr_m)
        diffs.append(
            {
                "critique_id": cid,
                "status": direction,
                "previous_metric": prev_m,
                "current_metric": curr_m,
                "days_since_last_snapshot": days_since,
            }
        )
        counters[direction] = counters.get(direction, 0) + 1

    # 2. 历史有而当前消失的 · 标 resolved
    for cid, prev_c in prev_by_id.items():
        if cid in curr_by_id:
            continue
        diffs.append(
            {
                "critique_id": cid,
                "status": "resolved",
                "previous_metric": _critique_metric(prev_c),
            }
        )
        counters["resolved"] += 1

    report = {
        "generated_at": _iso_now(),
        "status": "compared",
        "previous_snapshot_at": prev_entry.get("at"),
        "days_since_last_snapshot": days_since,
        "counters": counters,
        "diffs": diffs,
        "note": (
            "王阳明'不贵于无过，而贵于能改过' · "
            "看 counters['unchanged'] / ['regressed'] 是否过大 · "
            "前者 = 知过不改 · 后者 = 改回原状"
        ),
    }
    # §P.15 · 西塞罗扩展（执过不改的持续性识别） · 第二级响应
    report["persistent_unchanged"] = compute_persistent_critiques(
        history_path=history_path,
    )
    return report


# --- §P.15 · 西塞罗扩展（执过不改 · Q.15 二级响应） ----------------------
# "每个人都会犯错 · 但只有愚人才执过不改" —— 西塞罗
# §P（王阳明）追踪 critique 状态转移（improved/regressed/...）· 但单次 diff
# 不凸显"**长期持续 unchanged**"——即西塞罗指向的"执过不改"。
# 本扩展做跨多次快照的"连续存在"识别·仅呈现事实·不评判·不告警·不写 event。
PERSISTENT_WINDOW = 5  # 回看最近 5 次快照（含最新）
PERSISTENT_THRESHOLD = 3  # 连续 ≥ 3 次出现 = 执过不改

PERSISTENT_STATUS_MEASURED = "measured"
PERSISTENT_STATUS_INSUFFICIENT = "insufficient_history"


def compute_persistent_critiques(
    *,
    history_path: Path = CRITIQUE_HISTORY_PATH,
    window: int = PERSISTENT_WINDOW,
    threshold: int = PERSISTENT_THRESHOLD,
) -> Dict[str, Any]:
    """扫 critique 历史·识别"从最新快照往前连续出现 ≥ threshold 次"的 critique.

    语义：只有"当前仍存在（出现在最新快照中）·且向前追溯连续若干次都存在"
    才算持续未改。这对齐西塞罗"**执过不改**"——问题现在还在·且一直在。

    返回结构不含"愚蠢"评判——价值判断留给主体·仅提供事实层（Q.15 设计原则）。
    """
    history = _read_jsonl(history_path)
    generated_at = _iso_now()
    if not history:
        return {
            "generated_at": generated_at,
            "status": PERSISTENT_STATUS_INSUFFICIENT,
            "window": window,
            "threshold": threshold,
            "snapshots_in_window": 0,
            "persistent": [],
            "cicero_note": ("西塞罗'每个人都会犯错·但只有愚人才执过不改' · " "无历史快照·无法识别持续性"),
        }

    recent = history[-window:]
    snapshots_in_window = len(recent)

    latest_items = (recent[-1].get("critique") or {}).get("critiques") or []
    latest_map = {_critique_identity(c): c for c in latest_items}

    persistent: List[Dict[str, Any]] = []
    for cid, curr_c in latest_map.items():
        consecutive = 0
        first_seen_at: Optional[str] = None
        for entry in reversed(recent):  # 从最新 → 最老
            ids = {_critique_identity(c) for c in (entry.get("critique") or {}).get("critiques") or []}
            if cid in ids:
                consecutive += 1
                first_seen_at = entry.get("at")
            else:
                break
        if consecutive >= threshold:
            persistent.append(
                {
                    "critique_id": cid,
                    "kind": curr_c.get("kind"),
                    "target": curr_c.get("target"),
                    "consecutive_count": consecutive,
                    "first_seen_at": first_seen_at,
                    "last_seen_at": recent[-1].get("at"),
                    "cicero_label": "执过不改",
                }
            )

    persistent.sort(key=lambda x: -x["consecutive_count"])

    status = PERSISTENT_STATUS_MEASURED if snapshots_in_window >= threshold else PERSISTENT_STATUS_INSUFFICIENT

    return {
        "generated_at": generated_at,
        "status": status,
        "window": window,
        "threshold": threshold,
        "snapshots_in_window": snapshots_in_window,
        "persistent": persistent,
        "cicero_note": ("西塞罗'每个人都会犯错·但只有愚人才执过不改' · " "呈现事实·不评判愚智·主体自主"),
    }


# --- §Q 审视的审视（苏格拉底） -------------------------------------------


def _record_examined_life(
    mode: str,
    *,
    path: Path = EXAMINED_LIFE_PATH,
) -> None:
    """记录一次自省 CLI 调用·极轻量·不含审视结果·仅 {at, mode}.

    调用失败时静默吞异常——痕迹机制绝不能阻断自省主路径。
    """
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"at": _iso_now(), "mode": mode}, ensure_ascii=False) + "\n")
    except Exception:
        return


def compute_examined_life(
    *,
    path: Path = EXAMINED_LIFE_PATH,
    window_days: int = EXAMINED_LIFE_WINDOW_DAYS,
    modes: Tuple[str, ...] = EXAMINED_LIFE_MODES,
) -> Dict[str, Any]:
    """苏格拉底式反诘：你真的在使用六刀自省器官吗？

    三态 status：
      - examined        所有 modes 都在 window 内至少调用过一次
      - partially_examined  部分 modes 在 window 内调用过
      - unexamined      无任何痕迹 · 或所有 modes 最近调用都早于 window

    聚焦"自省行为是否发生"·不评判"审视说了什么"（那是前六刀的事）。
    不写 kernel_event·不触发任何其他维度的联动。
    """
    records = _read_jsonl(path)
    now = datetime.now(timezone.utc)
    window_start = now - timedelta(days=window_days)

    per_mode: Dict[str, Dict[str, Any]] = {}
    for mode in modes:
        mode_records = [r for r in records if r.get("mode") == mode]
        last_at: Optional[str] = None
        last_dt: Optional[datetime] = None
        if mode_records:
            last_at = mode_records[-1].get("at")
            last_dt = _parse_iso(last_at)
        in_window = 0
        for r in mode_records:
            dt = _parse_iso(r.get("at"))
            if dt is not None and dt >= window_start:
                in_window += 1
        days_since = None
        if last_dt is not None:
            days_since = round((now - last_dt).total_seconds() / 86400.0, 2)
        per_mode[mode] = {
            "last_at": last_at,
            "count_total": len(mode_records),
            "count_in_window": in_window,
            "days_since_last": days_since,
        }

    never_examined = [m for m in modes if per_mode[m]["count_total"] == 0]
    stale_examined = [m for m in modes if per_mode[m]["count_total"] > 0 and per_mode[m]["count_in_window"] == 0]
    fresh_examined = [m for m in modes if per_mode[m]["count_in_window"] > 0]

    if len(fresh_examined) == len(modes):
        status = EXAMINED_STATUS_EXAMINED
    elif len(fresh_examined) == 0:
        status = EXAMINED_STATUS_UNEXAMINED
    else:
        status = EXAMINED_STATUS_PARTIAL

    socratic_question: Optional[str] = None
    if status == EXAMINED_STATUS_UNEXAMINED:
        if never_examined == list(modes):
            socratic_question = "六刀自省器官齐备 · 但从未被调用过 · 器官等于不存在 · " "苏格拉底问：你在运行的是什么？"
        else:
            socratic_question = (
                f"所有自省模式都超过 {window_days} 天未调用 · "
                "审视能力存在但审视行为停滞 · 你上次真正审视自己是什么时候？"
            )
    elif status == EXAMINED_STATUS_PARTIAL:
        missed = never_examined + stale_examined
        socratic_question = (
            f"你在使用 {len(fresh_examined)}/{len(modes)} 个自省模式 · "
            f"遗漏：{', '.join(missed)} · 偏食的审视是完整的审视吗？"
        )

    return {
        "generated_at": _iso_now(),
        "window_days": window_days,
        "status": status,
        "modes": per_mode,
        "never_examined": never_examined,
        "stale_examined": stale_examined,
        "fresh_examined": fresh_examined,
        "socratic_question": socratic_question,
        "note": (
            "苏格拉底'未经审视的人生不值得过' · §Q 审视'审视行为是否发生' · " "不评判审视结果·不自动提醒·主体自主"
        ),
        # §Q.13 · 帕斯卡扩展：'人是一根会思考的芦苇'
        # 静态声明·三态均返回·让 agent 机器消费时同时看到"审视行为"和"审视边界"
        "known_limitations": KNOWN_LIMITATIONS,
    }


def _snapshot_digest(snapshot: Dict[str, Any]) -> Dict[str, Any]:
    """从 snapshot 挑健康度相关字段做日志摘要（避免 jsonl 臃肿）。"""
    sig = snapshot.get("signal") or {}
    return {
        "status": snapshot.get("status"),
        "tone": sig.get("tone"),
        "headline": sig.get("headline"),
        "reasons": sig.get("reasons"),
        "warnings_count": len(snapshot.get("warnings") or []),
        "git_head": snapshot.get("git_head"),
        "age_hours": snapshot.get("age_hours"),
        "trend_status": (snapshot.get("trend") or {}).get("status"),
    }


def run_healer(
    *,
    dry_run: bool = False,
    force_rebuild: bool = False,
    loader=_load_snapshot,
    runner=_run_build,
    peripheral_probe=probe_peripheral_organs,
) -> Dict[str, Any]:
    """主流程。返回 report dict（含 exit_code 供 CLI 读取）。

    `loader` / `runner` / `peripheral_probe` 是 DI 桩点，让单测不触到真实 IO。

    §K 周边器官感知：不管 CAD-FL 本体结果如何，主流程末尾都会扫一次 knowledge_graph
    与 module_dependency_graph 的新鲜度，非 ok 的写 kernel_events（只感知不修）。
    """
    started_at = _iso_now()
    before = loader()
    decision = decide_action(before)

    def _finalize(rep: Dict[str, Any]) -> Dict[str, Any]:
        """统一尾处理：扫周边器官 + 非 ok 写事件 + append healer 日志。"""
        try:
            probes = peripheral_probe()
        except Exception as exc:  # 周边探针自身不应反噬主流程
            probes = [{"organ": "_probe_error", "tone": "muted", "reason": f"{exc!r}"}]
        rep["peripheral"] = probes
        for p in probes:
            if p.get("tone") and p["tone"] != "ok":
                _emit_peripheral_event(p)
        _append_jsonl(HEALER_LOG_PATH, rep)
        return rep

    if force_rebuild and decision.action == ACTION_NO_OP:
        decision = HealerDecision(
            ACTION_REBUILD_AUTO,
            "tone=ok 但 --force-rebuild 强刷新",
            ["--code-facts", "--code-facts-duckdb"],
        )

    report: Dict[str, Any] = {
        "at": started_at,
        "before": _snapshot_digest(before),
        "decision": {"action": decision.action, "reason": decision.reason, "build_args": decision.build_args},
        "dry_run": dry_run,
        "force_rebuild": force_rebuild,
    }

    if decision.action == ACTION_NO_OP:
        report["result"] = "no_op"
        report["exit_code"] = EXIT_OK
        return _finalize(report)

    if decision.action == ACTION_ESCALATE_ONLY:
        report["result"] = "escalated"
        report["exit_code"] = EXIT_ESCALATED
        _emit_kernel_event(
            decision.reason,
            before.get("signal", {}).get("tone", "unknown"),
            decision.action,
            before,
        )
        return _finalize(report)

    if dry_run:
        report["result"] = "dry_run_plan"
        report["exit_code"] = EXIT_OK
        return _finalize(report)

    ok, tail = runner(decision.build_args)
    report["build"] = {"ok": ok, "tail": tail}

    # §M: 进入失败路径前，先准备好"反求诸己" 所需的历史语料
    before_tone = before.get("signal", {}).get("tone", "unknown")
    history = _read_jsonl(HEALER_LOG_PATH)[-ATTRIBUTION_HISTORY_LOOKBACK:]

    if not ok:
        attribution = compute_self_attribution(
            history,
            current_action=decision.action,
            current_tone_before=before_tone,
        )
        report["self_attribution"] = attribution
        report["result"] = "rebuild_failed"
        report["exit_code"] = EXIT_FAILED
        _emit_kernel_event(
            f"rebuild failed · action={decision.action} · tail: {tail[-200:] if tail else '(empty)'}",
            before_tone,
            decision.action,
            before,
            self_attribution=attribution,
        )
        return _finalize(report)

    after = loader()
    after_tone = (after.get("signal") or {}).get("tone")
    report["after"] = _snapshot_digest(after)
    resolved = after_tone == "ok"
    report["resolved"] = resolved

    if resolved:
        report["result"] = "rebuilt_ok"
        report["exit_code"] = EXIT_OK
    else:
        attribution = compute_self_attribution(
            history,
            current_action=decision.action,
            current_tone_before=before_tone,
        )
        report["self_attribution"] = attribution
        report["result"] = "rebuilt_but_not_ok"
        report["exit_code"] = EXIT_FAILED
        _emit_kernel_event(
            f"rebuild 成功但回验 tone={after_tone!r}（非 ok）· action={decision.action}",
            after_tone or "unknown",
            decision.action,
            after,
            self_attribution=attribution,
        )

    return _finalize(report)


def _parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="CAD-FL 告警自治器（ADR-0007.1 §J · PATROL-26）",
    )
    p.add_argument("--dry-run", action="store_true", help="只计算决策、不实际调 build_all_indexes")
    p.add_argument("--force-rebuild", action="store_true", help="即使 tone=ok 也跑一次 rebuild_auto（定期健康刷新用）")
    p.add_argument("--json", action="store_true", help="stdout 以 JSON 输出完整 report（便于 hook 消费）")
    p.add_argument(
        "--retrospect",
        action="store_true",
        help="日参省模式：读过去 N 天 healer+events 做复盘（见 §L）" "；不触发任何修复动作",
    )
    p.add_argument(
        "--inner-peace",
        action="store_true",
        help="内省不疚模式：聚合 §K/§L/§M 三维自检（见 §N）" "；只读聚合视图·不写任何事件·不自证表扬",
    )
    p.add_argument(
        "--self-critique",
        action="store_true",
        help="解剖自己模式：元批判四刀是否有自我宽松点（见 §O · 鲁迅）"
        "；列出 critiques·不下结论·不写事件·不自动周期跑",
    )
    p.add_argument(
        "--snapshot-critique",
        action="store_true",
        help="改过轨迹·存档当前 critique（见 §P · 王阳明）"
        "；显式入口·不自动·每次 append 一行到 governance 历史 JSONL",
    )
    p.add_argument(
        "--critique-diff",
        action="store_true",
        help="改过轨迹·对比 当前 critique vs 历史最近快照（见 §P）"
        "；状态：newly_introduced/improved/regressed/unchanged/resolved"
        "；不写事件·不联动 §N",
    )
    p.add_argument(
        "--examined-life",
        action="store_true",
        help="审视的审视·看六刀自省器官是否真在被使用（见 §Q · 苏格拉底）"
        "；三态：examined/partially_examined/unexamined"
        "；不写事件·不自动提醒·主体自主",
    )
    p.add_argument(
        "--note", type=str, default=None, help="--snapshot-critique 附注（可选·自由文本·建议写当次改动意图）"
    )
    p.add_argument("--days", type=int, default=7, help="--retrospect / --inner-peace 回看窗口天数（默认 7）")
    return p.parse_args(argv)


def _print_retrospect_human(retro: Dict[str, Any]) -> None:
    """--retrospect 非 --json 模式的人类可读输出（极简一行 + 信号缩写）。"""
    status = retro.get("status")
    win = retro.get("window") or {}
    if status == "insufficient_samples":
        print(
            f"[code_facts_retrospect] {retro.get('generated_at')} · "
            f"window={win.get('days')}d · samples={retro.get('samples')} "
            f"< min={retro.get('min_samples')} · 样本不足不假装满"
        )
        return
    findings = retro.get("findings") or {}
    aggregates = retro.get("aggregates") or {}
    tone = aggregates.get("tone_distribution") or {}
    silent = findings.get("period_silent")
    rate = findings.get("self_heal_rate")
    recurring = len(findings.get("recurring_reasons") or [])
    peri = findings.get("peripheral_non_ok") or {}
    silent_tag = "silent" if silent else "active"
    rate_tag = f"self_heal={rate}" if rate is not None else "self_heal=n/a"
    print(
        f"[code_facts_retrospect] {retro.get('generated_at')} · "
        f"window={win.get('days')}d · samples={retro.get('samples')} · "
        f"{silent_tag} · tone={tone} · {rate_tag} · "
        f"recurring_reasons={recurring} · peripheral_non_ok={peri} · "
        f"escalate_worthy={retro.get('escalate_worthy')}"
    )


def _print_inner_peace_human(peace: Dict[str, Any]) -> None:
    """--inner-peace 非 JSON 模式的人类可读一行 · 坦然极简."""
    status = peace.get("status")
    if status == PEACE_STATUS_AT_PEACE:
        print(
            f"[code_facts_inner_peace] {peace.get('generated_at')} · "
            f"window={peace.get('window_days')}d · at_peace · 三维已省·问心无愧"
        )
        return
    if status == PEACE_STATUS_PENDING:
        pending_sources = ",".join(p["source"] for p in (peace.get("pending") or []))
        print(
            f"[code_facts_inner_peace] {peace.get('generated_at')} · "
            f"window={peace.get('window_days')}d · pending_samples · "
            f"{pending_sources} 样本不足·未到'不疚'资格"
        )
        return
    qualm_sources = ",".join(q.get("source", "?") for q in (peace.get("qualms") or []))
    print(
        f"[code_facts_inner_peace] {peace.get('generated_at')} · "
        f"window={peace.get('window_days')}d · has_qualm · "
        f"{len(peace.get('qualms') or [])} 条疚点 · 来源: {qualm_sources}"
    )


def _print_self_critique_human(critique: Dict[str, Any]) -> None:
    """--self-critique 非 JSON 模式的人类可读·一条一行·锐利不啰嗦."""
    print(
        f"[code_facts_self_critique] {critique.get('generated_at')} · "
        f"{len(critique.get('critiques') or [])} 条无情面的质问："
    )
    for i, c in enumerate(critique.get("critiques") or [], 1):
        print(f"  [{i}] [{c.get('kind')}] {c.get('target')}")
        print(f"      {c.get('challenge')}")


def _print_critique_diff_human(diff: Dict[str, Any]) -> None:
    """--critique-diff 非 JSON 模式·一行一条·focus 不改/退回的."""
    st = diff.get("status")
    if st == "first_run":
        print(f"[code_facts_critique_diff] first_run · {diff.get('note')}")
        _print_persistent_unchanged_human(diff.get("persistent_unchanged") or {})
        return
    counters = diff.get("counters") or {}
    days = diff.get("days_since_last_snapshot")
    print(
        f"[code_facts_critique_diff] {diff.get('generated_at')} · "
        f"上次快照 {days} 天前 · "
        f"改过计数：improved={counters.get('improved', 0)} / "
        f"regressed={counters.get('regressed', 0)} / "
        f"unchanged={counters.get('unchanged', 0)} / "
        f"structural_unchanged={counters.get('structural_unchanged', 0)} / "
        f"resolved={counters.get('resolved', 0)} / "
        f"new={counters.get('newly_introduced', 0)}"
    )
    for d in diff.get("diffs") or []:
        if d.get("status") in {"unchanged", "structural_unchanged"}:
            continue  # 人类可读只 focus 变化项·沉默即健康
        print(f"  · [{d.get('status')}] {d.get('critique_id')}")
    _print_persistent_unchanged_human(diff.get("persistent_unchanged") or {})


def _print_persistent_unchanged_human(pu: Dict[str, Any]) -> None:
    """§P.15 西塞罗扩展 human 呈现·健康即沉默（无持续项则沉默）.

    只有当存在连续未改的 critique 时才打印"西塞罗之警" · 与帕斯卡芦苇段
    和苏格拉底之问同构——不堆叠信息、不评判愚智·只列事实。
    """
    persistent = pu.get("persistent") or []
    if not persistent:
        return
    threshold = pu.get("threshold")
    window = pu.get("window")
    print(f"  西塞罗之警（持续未改 · 最近 {window} 次快照内连续 ≥ {threshold} 次）：")
    for p in persistent:
        print(f"    · [{p.get('consecutive_count')}×] {p.get('critique_id')}")


def _print_examined_life_human(report: Dict[str, Any]) -> None:
    status = report.get("status")
    window = report.get("window_days")
    print(f"[code_facts_examined_life] {report.get('generated_at')} · " f"窗口 {window} 天 · status={status}")
    for mode, info in (report.get("modes") or {}).items():
        ds = info.get("days_since_last")
        ds_str = f"{ds} 天前" if ds is not None else "从未调用"
        print(
            f"  · {mode}: 最近 {ds_str} · "
            f"窗口内 {info.get('count_in_window', 0)} 次 · "
            f"总计 {info.get('count_total', 0)} 次"
        )
    q = report.get("socratic_question")
    if q:
        print(f"  苏格拉底之问：{q}")
    # §Q.13 · 帕斯卡的芦苇：human 模式"examined 时沉默"——
    # 健康即沉默·和苏格拉底之问在 examined 时消失同构。
    # 只在审视未到位（status != examined）时呈现·让人同时看到"审视不够"+"审视边界"·
    # 机器消费（--json）场景总是返回·确保 agent 不会高估七刀覆盖度。
    if status != EXAMINED_STATUS_EXAMINED:
        limits = report.get("known_limitations") or {}
        print("  能思的芦苇（帕斯卡）：")
        if limits.get("domain"):
            print(f"    域：{limits['domain']}")
        if limits.get("pascal_note"):
            print(f"    注：{limits['pascal_note']}")


def main(argv: Optional[List[str]] = None) -> int:
    args = _parse_args(argv)

    readonly_modes = [
        args.retrospect,
        args.inner_peace,
        args.self_critique,
        args.snapshot_critique,
        args.critique_diff,
        args.examined_life,
    ]
    if sum(bool(x) for x in readonly_modes) > 1:
        print(
            "[code_facts_healer] --retrospect / --inner-peace / --self-critique / "
            "--snapshot-critique / --critique-diff / --examined-life "
            "互斥（都是只读模式）",
            file=sys.stderr,
        )
        return EXIT_FAILED

    if args.self_critique:
        critique = compute_self_critique()
        if args.json:
            print(json.dumps(critique, ensure_ascii=False, indent=2))
        else:
            _print_self_critique_human(critique)
        _record_examined_life("self-critique")
        return EXIT_OK

    if args.snapshot_critique:
        entry = snapshot_self_critique(note=args.note)
        if args.json:
            print(json.dumps(entry, ensure_ascii=False, indent=2))
        else:
            n = len(entry.get("critique", {}).get("critiques") or [])
            print(
                f"[code_facts_snapshot_critique] {entry.get('at')} · "
                f"快照 {n} 条 critique · 追加到 {CRITIQUE_HISTORY_PATH}"
                + (f" · note: {args.note}" if args.note else "")
            )
        _record_examined_life("snapshot-critique")
        return EXIT_OK

    if args.critique_diff:
        diff = diff_self_critique()
        if args.json:
            print(json.dumps(diff, ensure_ascii=False, indent=2))
        else:
            _print_critique_diff_human(diff)
        _record_examined_life("critique-diff")
        return EXIT_OK

    if args.examined_life:
        report = compute_examined_life()
        if args.json:
            print(json.dumps(report, ensure_ascii=False, indent=2))
        else:
            _print_examined_life_human(report)
        # §Q 自己也留痕——优美的递归·审视"审视的审视"
        _record_examined_life("examined-life")
        return EXIT_OK

    if args.inner_peace:
        peace = compute_inner_peace(days=args.days)
        if args.json:
            print(json.dumps(peace, ensure_ascii=False, indent=2))
        else:
            _print_inner_peace_human(peace)
        _record_examined_life("inner-peace")
        return EXIT_OK

    if args.retrospect:
        retro = run_retrospect(days=args.days)
        _emit_retrospect_event(retro)
        if args.json:
            print(json.dumps(retro, ensure_ascii=False, indent=2))
        else:
            _print_retrospect_human(retro)
        _record_examined_life("retrospect")
        return EXIT_OK

    report = run_healer(dry_run=args.dry_run, force_rebuild=args.force_rebuild)

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        dec = report["decision"]
        line = f"[code_facts_healer] {report['at']} · action={dec['action']} · {dec['reason']}"
        if report.get("build"):
            line += f" · build_ok={report['build']['ok']}"
        if "resolved" in report:
            line += f" · resolved={report['resolved']}"
        line += f" · result={report['result']}"
        print(line)

    return int(report.get("exit_code", EXIT_OK))


if __name__ == "__main__":
    raise SystemExit(main())
