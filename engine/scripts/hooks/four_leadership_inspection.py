# -*- coding: utf-8 -*-
"""
#GT four_leadership_inspection | 四引领督查 return hook（GT07 声明必有实体）| ADR-0384 E6
  SSOT: docs/platform/GOVERNANCE_IRON_RULES_GT_SSOT.md · .cursor/skills/xie-zhi/SKILL.md
        docs/platform/waves/WAVE_68_GOVERNANCE_TELEMETRY_AND_RETURN_CLOSURE.md（宣称本 hook 自动触发）
  铁律: GT07 声明必须有实体（獬豸 SKILL 与 WAVE-68 都宣称本 hook，实体此前不存在）
        GT02 无数据不得常量顶替（判不了的引领记 na + 指名缺什么生产者）
        GT01 健康态必须留痕（无偏差也写一条 clean，没异常≠没记录）
  入口: agent_router return（DEFERRED 阶段，注册于 scripts/hooks/__init__.py）
        → 出口: data/governance/supervision_alerts.jsonl 每轮一条 + return 输出 four_leadership 摘要
  测试: tests/governance/test_discipline_enforcement.py::TestFourLeadershipInspection

四引领判据（全机器可算、零 LLM、零遍历，性能敏感）：
  政治引领·把方向 —— 声明 vs 实际：return 的 findings/decisions 提到的仓内路径是否真在变更集
  思想引领·管大局 —— 是否先全局再局部：本轮面包屑里有没有 cognitive_map（无则告警"未做认知校准就动手"）
  组织引领·强体系 —— 是否越界：changed_files 是否超出 route 时声明的 return_scope_paths
  作风引领·保落实 —— 改后是否自验 / partial 是否复盘：validation|auto_test 是否有结果、partial 是否有 decisions
"""
from __future__ import annotations

import calendar
import json
import logging
import re
import time
from pathlib import Path

logger = logging.getLogger(__name__)

BASE = Path(__file__).resolve().parent.parent.parent
ALERTS_FILE = BASE / "data" / "governance" / "supervision_alerts.jsonl"
BREADCRUMB_FILE = BASE / "data" / "thinking_breadcrumbs.jsonl"

_re_path = re.compile(
    r"(?:scripts|tests|utils|config|docs|services|daemon|siqqis_core|\.qoder|\.cursor|\.githooks|\.github)"
    r"/[A-Za-z0-9_.\-/]+\.(?:py|json|md|yml|yaml|js|ts|tsx|sql)"
)

# 面包屑回看窗口（秒）：只看本轮，避免把历史 cognitive_map 当本轮校准
BREADCRUMB_WINDOW_S = 6 * 3600


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _append_alert(record: dict) -> bool:
    """写督查告警流。GT01：写失败必须出声，不得静默。"""
    try:
        ALERTS_FILE.parent.mkdir(parents=True, exist_ok=True)
        with ALERTS_FILE.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
        return True
    except OSError as e:
        logger.warning("four_leadership_inspection: 告警流写入失败 %s（督查面会缺一条）", e)
        return False


def _has_recent_cognitive_map(duration_s: float) -> bool | None:
    """思想引领判据：本轮是否有 cognitive_map 面包屑。

    返回 None 表示不可测（面包屑文件缺失/不可解析），不得折叠成 False（GT02）。
    """
    if not BREADCRUMB_FILE.exists():
        return None
    window = max(int(duration_s or 0) + 120, 600)
    window = min(window, BREADCRUMB_WINDOW_S)
    cutoff = time.time() - window
    try:
        with BREADCRUMB_FILE.open("r", encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if row.get("tool") != "cognitive_map":
                    continue
                ts = str(row.get("ts") or row.get("timestamp") or "")
                try:
                    # 面包屑时间戳是 **UTC** ISO（...Z），必须用 calendar.timegm 解析；
                    # 用 time.mktime 会按**本地时间**解析，在 UTC+8 偏 8 小时 → 本轮明明做了
                    # cognitive_map 却被判「未做认知校准」（假告警）。与 search-depth-guard 同源做法。
                    epoch = calendar.timegm(time.strptime(ts[:19], "%Y-%m-%dT%H:%M:%S"))
                except (ValueError, TypeError):
                    # 时间不可解析时不排除（宁可宽松，不可假告警）
                    return True
                if epoch >= cutoff:
                    return True
        return False
    except OSError as e:
        logger.warning("four_leadership_inspection: 面包屑读取失败 %s", e)
        return None


def four_leadership_inspection_hook(ctx: dict) -> dict | None:
    """四引领督查主入口（DEFERRED hook，fail-open）。"""
    try:
        trace = ctx.get("trace") if isinstance(ctx.get("trace"), dict) else {}
        status = str(ctx.get("status") or "unknown")
        duration = float(ctx.get("duration") or 0)
        changed = ctx.get("changed_files")
        changed_set = {str(c).replace("\\", "/") for c in changed} if isinstance(changed, (list, tuple, set)) else None
        hook_results = ctx.get("hook_results") or {}

        checks: dict[str, dict] = {}

        # ── 政治引领·把方向：声明 vs 实际 ──
        claims_text = " ".join(
            str(x) for x in ([trace.get("summary") or ""] + list(trace.get("findings") or [])
                             + list(trace.get("decisions") or [])) if x
        )
        if claims_text.strip() and changed_set is not None:
            mentioned = set(_re_path.findall(claims_text))
            missing = sorted(m for m in mentioned if m not in changed_set) if mentioned else []
            checks["political"] = {
                "verdict": "warn" if missing else "pass",
                "detail": (f"声明提到 {len(missing)} 个路径不在变更集: {', '.join(missing[:3])}"
                           if missing else "声明与变更集一致"),
            }
        else:
            checks["political"] = {
                "verdict": "na",
                "detail": "缺声明文本或变更集（fast 回归路径不带 changed_files），不可判",
            }

        # ── 思想引领·管大局：先全局再局部 ──
        cog = _has_recent_cognitive_map(duration)
        if cog is None:
            checks["thought"] = {"verdict": "na", "detail": "面包屑不可读，不可判（不折叠成未执行）"}
        elif cog:
            checks["thought"] = {"verdict": "pass", "detail": "本轮有 cognitive_map 认知校准"}
        else:
            checks["thought"] = {"verdict": "warn", "detail": "本轮无 cognitive_map 面包屑：未做认知校准就动手"}

        # ── 组织引领·强体系：越界检测 ──
        scope_paths = ctx.get("return_scope_paths")
        if changed_set and isinstance(scope_paths, (list, tuple, set)) and scope_paths:
            scope_norm = {str(s).replace("\\", "/") for s in scope_paths}
            outside = sorted(c for c in changed_set if not any(c == s or c.startswith(s.rstrip("/") + "/")
                                                              or s.startswith(c) for s in scope_norm))
            checks["organizational"] = {
                "verdict": "warn" if outside else "pass",
                "detail": (f"改动越出路由声明范围 {len(outside)} 个: {', '.join(outside[:3])}"
                           if outside else "改动在路由声明范围内"),
            }
        else:
            checks["organizational"] = {
                "verdict": "na",
                "detail": "缺 return_scope_paths 或变更集，不可判越界（不默认合规）",
            }

        # ── 作风引领·保落实：改后自验 + partial 复盘 ──
        validated = bool(hook_results.get("validation") or hook_results.get("auto_test"))
        has_decisions = bool(trace.get("decisions"))
        if status == "partial" and not has_decisions:
            checks["workstyle"] = {"verdict": "warn", "detail": "partial 收口但无 decisions/复盘记录"}
        elif changed_set and not validated:
            checks["workstyle"] = {"verdict": "warn", "detail": "有改动但本轮无 validation/auto_test 结果"}
        elif changed_set is None and not validated:
            checks["workstyle"] = {"verdict": "na", "detail": "无变更集且无验证结果，不可判"}
        else:
            checks["workstyle"] = {"verdict": "pass", "detail": "自验/复盘留痕齐"}

        warns = [k for k, v in checks.items() if v["verdict"] == "warn"]
        record = {
            "ts": _now(),
            "source": "four_leadership_inspection",
            "agent_id": ctx.get("agent_id", "unknown"),
            "trace_id": ctx.get("trace_id", "unknown"),
            "session_id": ctx.get("session_id", "unknown"),
            "status": status,
            "overall": "warn" if warns else "clean",
            "warn_domains": warns,
            "checks": checks,
            "observed_at": _now(),
        }
        _append_alert(record)  # GT01：clean 也留痕

        if warns:
            return {
                "four_leadership": {
                    "overall": "warn",
                    "warn_domains": warns,
                    "detail": {k: checks[k]["detail"] for k in warns},
                    "recommendation": "建议路由獬豸(xie-zhi)复核偏差，或按 GT 铁律自查后补证据",
                }
            }
        return {"four_leadership": {"overall": "clean", "checked": list(checks.keys())}}
    except Exception as e:  # fail-open：督查自身不得阻断回归，但要出声（GT01）
        logger.warning("four_leadership_inspection_hook: %s", e)
        return None
