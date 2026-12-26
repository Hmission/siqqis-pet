"""
SIQQIS_CORE 内核研判层 — 守护进程的"脑子"

职责：感知层（脚本采集）→ 研判层（本模块）→ 执行层（自愈/上报）
- 32B 快速三分类：正常 / 异常 / 敏感
- 副脑深度分析：根因 + 方案（仅异常/敏感触发）
- 安全操作白名单：自愈执行
- 敏感上报：收件箱 + 桌面通知

内核铁律：永远不改代码，只管运行时。
"""

import json
import logging
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("kernel_judge")

BASE_DIR = Path(__file__).resolve().parent.parent.parent
from utils.storage_roots import get_king_evolution_root as _KER  # P3 拆桥
SYSTEM_STATE_FILE = BASE_DIR / "data" / "agent_inbox" / "system_state.json"
HEARTBEAT_FILE = _KER() / "heartbeat.json"
GOVERNANCE_POLICY_FILE = BASE_DIR / "config" / "governance_policy.json"
TASK_QUEUE_DIR = _KER() / "task_queue"
JUDGMENT_CACHE_FILE = _KER() / "kernel_judgment.json"
OUTBOX_PENDING_DIR = _KER() / "outbox_pending"


def _service_deployed(name: str) -> bool:
    """部署形态声明表读取（config/deployed_services.json SSOT，P4）。
    表/条目缺失保守 True（宁吵勿默）；60s 进程内缓存。"""
    import json as _json
    import time as _t
    cache = getattr(_service_deployed, "_cache", None)
    now = _t.time()
    if cache and now - cache[0] < 60:
        return cache[1].get(name, True)
    try:
        data = _json.loads((BASE_DIR / "config" / "deployed_services.json").read_text(encoding="utf-8"))
        result = {k: bool(v.get("deployed", True)) for k, v in data.get("services", {}).items()}
    except Exception:
        result = {}
    _service_deployed._cache = (now, result)  # noqa: SLF001
    return result.get(name, True)

# ── 安全操作白名单（内核只允许执行这些） ──────────────────────────
SAFE_OPS = {
    "reindex": {
        "label": "重建索引",
        "cmd": [sys.executable, str(BASE_DIR / "scripts" / "search" / "build_all_indexes.py")],
        "timeout": 120,
    },
    "cleanup_pycache": {
        "label": "清理 __pycache__",
        "cmd": [sys.executable, str(BASE_DIR / "scripts" / "migration" / "auto_startup_cleanup.py")],
        "timeout": 30,
    },
    "governance_fix": {
        "label": "治理快修",
        "cmd": [sys.executable, str(BASE_DIR / "scripts" / "governance" / "governance_health_check.py"), "--quick"],
        "timeout": 60,
        "writer_id": "kernel_judge_governance_fix",
    },
    "git_commit": {
        "label": "Git 自动提交",
        "cmd": [sys.executable, str(BASE_DIR / "scripts" / "governance" / "git_governance_async.py"), "--auto-message"],
        "timeout": 60,
    },
    "doc_sync": {
        "label": "文档治理同步",
        "cmd": [sys.executable, str(BASE_DIR / "scripts" / "governance" / "doc_governance_sync.py")],
        "timeout": 60,
    },
    "memory_cleanup": {
        "label": "记忆治理",
        "cmd": [sys.executable, str(BASE_DIR / "scripts" / "governance" / "memory_governance.py")],
        "timeout": 60,
    },
}


def _read_json(path: Path) -> Optional[Dict]:
    try:
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        pass
    return None


# =====================================================================
#  感知：采集内核状态快照
# =====================================================================


def collect_kernel_state() -> Dict[str, Any]:
    """采集当前内核全量状态，供研判和聊天使用。"""
    state = _read_json(SYSTEM_STATE_FILE) or {}
    hb = _read_json(HEARTBEAT_FILE) or {}
    policy = _read_json(GOVERNANCE_POLICY_FILE) or {}

    score = state.get("governance_score", -1)
    checks = state.get("checks", {})
    failed_checks = [
        {"name": c.get("name", k), "message": c.get("message", ""), "key": k}
        for k, c in checks.items()
        if not c.get("passed")
    ]
    passed_checks = [{"name": c.get("name", k), "key": k} for k, c in checks.items() if c.get("passed")]

    over_limit = state.get("files_over_limit", [])
    uncommitted = state.get("uncommitted_changes", 0)
    metrics_history = state.get("metrics_history", [])
    trend_scores = [m.get("score", 0) for m in metrics_history[-5:]] if metrics_history else []

    # 心跳
    daemon_status = hb.get("status", "unknown")
    uptime_s = hb.get("uptime_seconds", 0)
    last_heartbeat = hb.get("timestamp", "")

    # 主服务三态投影（2026-09-05 P4：改由部署形态声明表驱动，替代逐处 if 补丁）
    test_healthy = state.get("test_server_healthy", None)
    if test_healthy is False and not _service_deployed("main_service_8001"):
        test_healthy = None

    # 任务队列
    TASK_QUEUE_DIR.mkdir(parents=True, exist_ok=True)
    pending_tasks = sorted(TASK_QUEUE_DIR.glob("*.json"))

    # 路由状态
    routing_state = _read_json(_KER() / "agent_routing_state.json") or {}

    return {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "governance_score": score,
        "failed_checks": failed_checks,
        "passed_checks": passed_checks,
        "total_checks": len(checks),
        "files_over_limit": len(over_limit),
        "over_limit_top5": [f.get("path", str(f)) if isinstance(f, dict) else str(f) for f in over_limit[:5]],
        "uncommitted_changes": uncommitted,
        "trend_scores": trend_scores,
        "daemon_status": daemon_status,
        "uptime_seconds": uptime_s,
        "last_heartbeat": last_heartbeat,
        "main_service_healthy": test_healthy,
        "pending_task_count": len(pending_tasks),
        "current_agent": routing_state.get("current_agent"),
        "routed_at": routing_state.get("routed_at"),
        "line_limit": policy.get("rules", {}).get("file_max_lines", {}).get("warn_threshold", 2000),
    }


def format_state_for_prompt(ks: Dict[str, Any]) -> str:
    """将内核状态格式化为 LLM 可读的文本摘要。"""
    lines = [
        f"治理评分: {ks['governance_score']}/100",
        f"检查项: {len(ks['passed_checks'])} 通过, {len(ks['failed_checks'])} 未通过",
    ]
    if ks["failed_checks"]:
        lines.append("未通过项:")
        for c in ks["failed_checks"]:
            lines.append(f"  - {c['name']}: {c['message']}")
    lines.extend(
        [
            f"超标文件: {ks['files_over_limit']} 个"
            + (f" ({', '.join(ks['over_limit_top5'][:3])})" if ks["over_limit_top5"] else ""),
            f"未提交变更: {ks['uncommitted_changes']}",
            f"评分趋势: {' → '.join(str(s) for s in ks['trend_scores'])}" if ks["trend_scores"] else "评分趋势: 无历史",
            f"守护进程: {ks['daemon_status']}, 运行 {ks['uptime_seconds']//3600}h{(ks['uptime_seconds']%3600)//60}m",
            f"主服务: {'健康' if ks['main_service_healthy'] is True else ('未部署/未检测(母仓形态, 非故障)' if ks['main_service_healthy'] is None else '异常')}",
            f"待处理任务: {ks['pending_task_count']}",
        ]
    )
    if ks.get("current_agent"):
        lines.append(f"当前路由: {ks['current_agent']} (since {ks.get('routed_at', '?')})")
    return "\n".join(lines)


# =====================================================================
#  研判：32B 快速三分类
# =====================================================================

_TRIAGE_PROMPT = """你是 SIQQIS_CORE 内核研判引擎。根据以下系统状态，做出三分类判断。

[系统状态]
{state_text}

[分类规则]
- normal: 系统运行正常，无需干预
- abnormal: 存在可自动修复的问题（如索引过期、缓存过大、文件超标等）
- sensitive: 存在需要人工决策的问题（如治理评分骤降、服务不可达、安全风险等）

[输出格式 - 严格 JSON，不要其他内容]
{{"verdict": "normal|abnormal|sensitive", "reason": "一句话原因", "issues": ["问题1", "问题2"], "suggested_ops": ["op_name1"]}}

可用的 suggested_ops: {safe_ops_list}
如果是 normal，suggested_ops 为空数组。如果是 sensitive，suggested_ops 为空数组（需人工决策）。"""


def triage(kernel_state: Dict[str, Any], llm_caller=None) -> Dict[str, Any]:
    """
    QwenNext 小脑快速研判：正常 / 异常 / 敏感。
    llm_caller: callable(prompt, system_prompt, config, **kwargs) -> str
    如果 LLM 不可用，回退到规则引擎。
    """
    state_text = format_state_for_prompt(kernel_state)
    safe_ops_list = ", ".join(SAFE_OPS.keys())

    # 规则引擎兜底（无需 LLM）
    rule_result = _rule_based_triage(kernel_state)

    if llm_caller is None:
        return rule_result

    prompt = _TRIAGE_PROMPT.format(state_text=state_text, safe_ops_list=safe_ops_list)
    try:
        raw = llm_caller(
            prompt,
            system_prompt="你是系统运维研判引擎，只输出 JSON。",
            override_config_id="sub_brain",
            max_tokens_override=256,
        )
        # 提取 JSON
        raw = raw.strip()
        if raw.startswith("```"):
            raw = raw.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
        start = raw.find("{")
        end = raw.rfind("}") + 1
        if start >= 0 and end > start:
            result = json.loads(raw[start:end])
            if result.get("verdict") in ("normal", "abnormal", "sensitive"):
                return result
    except Exception as e:
        logger.warning("LLM triage failed, falling back to rules: %s", e)

    return rule_result


def _rule_based_triage(ks: Dict[str, Any]) -> Dict[str, Any]:
    """规则引擎兜底：无需 LLM 也能做基本研判。"""
    score = ks.get("governance_score", -1)
    issues = []
    ops = []

    # 敏感：服务不可达（仅对已部署形态报警：部署态读 config/deployed_services.json 声明表，P4 收编）
    if ks.get("main_service_healthy") is False and _service_deployed("main_service_8001"):
        return {"verdict": "sensitive", "reason": "主服务不可达", "issues": ["主服务健康检查失败"], "suggested_ops": []}

    # 敏感：评分骤降（>15 分）
    trend = ks.get("trend_scores", [])
    if len(trend) >= 2 and trend[-2] - trend[-1] > 15:
        return {
            "verdict": "sensitive",
            "reason": f"治理评分骤降 {trend[-2]}→{trend[-1]}",
            "issues": [f"评分从 {trend[-2]} 降到 {trend[-1]}"],
            "suggested_ops": [],
        }

    # 敏感：评分极低
    if 0 <= score < 50:
        return {
            "verdict": "sensitive",
            "reason": f"治理评分极低 ({score}/100)",
            "issues": [f"评分 {score} < 50"],
            "suggested_ops": [],
        }

    # 异常：评分偏低
    if 0 <= score < 75:
        issues.append(f"评分偏低 ({score}/100)")
        ops.append("governance_fix")

    # 异常：超标文件多
    if ks.get("files_over_limit", 0) > 5:
        issues.append(f"{ks['files_over_limit']} 个文件超标")

    # 异常：未提交变更过多
    uncommitted = ks.get("uncommitted_changes", 0)
    if isinstance(uncommitted, int) and uncommitted > 30:
        issues.append(f"{uncommitted} 个未提交变更")
        ops.append("git_commit")

    if issues:
        return {"verdict": "abnormal", "reason": "; ".join(issues), "issues": issues, "suggested_ops": ops}

    return {"verdict": "normal", "reason": "系统运行正常", "issues": [], "suggested_ops": []}


# =====================================================================
#  研判：副脑深度分析（仅异常/敏感时触发）
# =====================================================================

_DEEP_ANALYSIS_PROMPT = """你是 SIQQIS_CORE 内核深度分析引擎。为大王生成简洁的运维分析简报。

[系统状态]
{state_text}

[研判结果]
级别: {verdict}
原因: {reason}
问题: {issues}

请按以下格式输出（面向决策者，禁止代码/路径/JSON）：
> 口述摘要（50字以内，像当面汇报）

## 情况
用简表展示问题（问题 | 严重度 | 影响）

## 建议
最高优先级的 1-3 个行动项

## 请大王定夺
需要大王拍板什么（如有安全操作可自动执行，说明已自动处理了哪些）"""


def deep_analyze(kernel_state: Dict[str, Any], triage_result: Dict[str, Any], llm_caller=None) -> str:
    """副脑深度分析，生成面向决策者的分析简报。"""
    if llm_caller is None:
        return _format_rule_based_report(kernel_state, triage_result)

    state_text = format_state_for_prompt(kernel_state)
    prompt = _DEEP_ANALYSIS_PROMPT.format(
        state_text=state_text,
        verdict=triage_result.get("verdict", "unknown"),
        reason=triage_result.get("reason", ""),
        issues=", ".join(triage_result.get("issues", [])),
    )
    try:
        return llm_caller(
            prompt,
            system_prompt="你是运维分析引擎。输出面向决策者的简洁分析，禁止代码/路径/JSON。全文不超过 400 字。",
            override_config_id="sub_brain",
            max_tokens_override=1024,
        )
    except Exception as e:
        logger.warning("副脑 deep analysis failed: %s", e)
        return _format_rule_based_report(kernel_state, triage_result)


def _format_rule_based_report(ks: Dict, tr: Dict) -> str:
    """规则兜底报告（无需 LLM）。"""
    issues = tr.get("issues", [])
    score = ks.get("governance_score", -1)
    lines = [
        f"> 当前治理评分 {score}/100，{'运行正常' if tr['verdict'] == 'normal' else '存在' + str(len(issues)) + '个问题需关注'}。",
        "",
        "## 情况",
    ]
    if issues:
        lines.append("| 问题 | 严重度 |")
        lines.append("|---|---|")
        for issue in issues:
            severity = "高" if tr["verdict"] == "sensitive" else "中"
            lines.append(f"| {issue} | {severity} |")
    else:
        lines.append("系统运行正常，各项指标在安全范围内。")
    lines.extend(["", "## 建议"])
    ops = tr.get("suggested_ops", [])
    if ops:
        for op in ops:
            label = SAFE_OPS.get(op, {}).get("label", op)
            lines.append(f"1. **{label}**（可自动执行）")
    else:
        lines.append("当前无需额外操作。" if tr["verdict"] == "normal" else "建议人工评估后决定下一步。")
    return "\n".join(lines)


# =====================================================================
#  执行：安全操作白名单
# =====================================================================


# 无事可做的出口标记（2026-09-15 实测）：committer（git_governance_async）为避免 EXP-GOV-007 的假警报，
# 刻意把「暂存区为空 / 无变更」也按 rc=0 返回 —— 那对“命令没报错”是对的，
# 但不是“自愈生效了”。旧实现只看 rc==0 就打印‘成功’，于是出现
# 「报成功而异常照旧」（10:43 实测：报 git_commit 成功，下一行仍在报同样 23 项未提交）。
_NOOP_MARKERS = ("暂存区为空", "无变更需提交", "跳过提交", "nothing to commit",
                # W31：ASCII 真信号——中文在不同编码环境下可能损码，此串全链稳定
                "governable_files=0")


def execute_safe_op(op_name: str) -> Tuple[str, str]:
    """执行白名单中的安全操作。返回 (status, message)。

    status 三态：``done`` 真做了 / ``noop`` 无事可做（命令正常但零效果）/ ``failed`` 失败。
    三态不得压平：把 noop 报成 done，会拿“自动愈合”的假象掩掉仍在的真异常。
    """
    if op_name not in SAFE_OPS:
        return "failed", f"操作 {op_name} 不在白名单中"

    spec = SAFE_OPS[op_name]
    logger.info("内核自愈: 执行 %s (%s)", op_name, spec["label"])
    try:
        import os as _os

        _run_env = {**_os.environ}
        # W31：强制子进程 UTF-8（Windows 默认 gbk 会把中文 print 变乱码 → _NOOP_MARKERS 失配 → 假 done）
        _run_env.setdefault("PYTHONIOENCODING", "utf-8")
        if spec.get("writer_id"):
            _run_env["SIQQIS_WRITER_ID"] = spec["writer_id"]
        result = subprocess.run(
            spec["cmd"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=spec["timeout"],
            cwd=str(BASE_DIR),
            env=_run_env,
        )
        out = (result.stdout or "") + "\n" + (result.stderr or "")
        if result.returncode != 0:
            msg = f"{spec['label']} 失败"
            if result.stderr:
                msg += f": {result.stderr[:200]}"
            return "failed", msg
        hit = next((m for m in _NOOP_MARKERS if m in out), "")
        if hit:
            return "noop", f"{spec['label']} 无事可做（{hit}）"
        return "done", f"{spec['label']} 成功"
    except subprocess.TimeoutExpired:
        return "failed", f"{spec['label']} 超时 ({spec['timeout']}s)"
    except Exception as e:
        return "failed", f"{spec['label']} 异常: {str(e)[:200]}"


# =====================================================================
#  上报：收件箱 + 桌面通知
# =====================================================================


def escalate_to_king(title: str, body: str, priority: str = "important") -> None:
    """向大王收件箱推送告警。"""
    try:
        OUTBOX_PENDING_DIR.mkdir(parents=True, exist_ok=True)
        payload = {
            "source": "kernel_judge",
            "title": title,
            "body": body,
            "priority": priority,
        }
        fname = f"{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}_judge.json"
        (OUTBOX_PENDING_DIR / fname).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        logger.info("内核上报: %s [%s]", title, priority)
    except Exception as e:
        logger.error("escalate_to_king failed: %s", e)


# =====================================================================
#  完整研判流程：感知 → 研判 → 执行/上报
# =====================================================================


def run_judgment_cycle(llm_caller=None) -> Dict[str, Any]:
    """
    一次完整的研判循环。由 daemon 定时调用。

    Returns:
        judgment 结果 dict，同时写入缓存供聊天查询。
    """
    ks = collect_kernel_state()
    tr = triage(ks, llm_caller=llm_caller)
    verdict = tr.get("verdict", "normal")

    judgment = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "kernel_state": ks,
        "triage": tr,
        "actions_taken": [],
        "analysis": None,
    }

    if verdict == "normal":
        logger.info("内核研判: 正常 — %s", tr.get("reason"))

    elif verdict == "abnormal":
        logger.info("内核研判: 异常 — %s", tr.get("reason"))
        for op_name in tr.get("suggested_ops", []):
            status, msg = execute_safe_op(op_name)
            # 保留 ok 字段（兼容既有消费方），新增 status 说真话：
            # noop 不得当成功，否则“自动愈合”的假象会掩掉仍在的真异常。
            judgment["actions_taken"].append(
                {"op": op_name, "ok": status == "done", "status": status, "msg": msg}
            )
            if status == "noop":
                logger.warning("  自愈操作 %s: %s —— 未生效，异常仍在（下轮研判会再看到）", op_name, msg)
            else:
                logger.info("  自愈操作 %s: %s", op_name, msg)

    elif verdict == "sensitive":
        logger.warning("内核研判: 敏感 — %s", tr.get("reason"))
        analysis = deep_analyze(ks, tr, llm_caller=llm_caller)
        judgment["analysis"] = analysis
        escalate_to_king(
            title=f"[内核告警] {tr.get('reason', '异常')}",
            body=analysis,
            priority="important",
        )

    # 写入缓存（供聊天接口查询）
    try:
        JUDGMENT_CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
        JUDGMENT_CACHE_FILE.write_text(json.dumps(judgment, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as e:
        logger.error("write judgment cache: %s", e)

    return judgment


def get_latest_judgment() -> Optional[Dict]:
    """读取最近一次研判结果（供聊天接口使用）。"""
    return _read_json(JUDGMENT_CACHE_FILE)
