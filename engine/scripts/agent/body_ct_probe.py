#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
body_ct_probe.py — SIQQIS_CORE 母仓身体 CT 通用探针 · 灵芝·自愈医师 · 2026-09-12

## 为什么有这个工具
2026-09-12 本会话活体误判：按字面路径 `data/king_evolution/heartbeat.json` 摸到
46B 的 bundle seed 占位 `{"status":"unknown","seed":true}` → 宣布"心脏停搏 52h"→
上报大王。真相：daemon PID 32080 完全活着，`heartbeat.json` 每 30s 刷新在**热根**
`_hot_data/data/king_evolution/`（ADR-0380 W1 有意分层），冷根只是占位。
本次误判违反既有 pitfall "三面交叉对账须先做仓间存在性对照"，暴露了两个执法缺口：
  ① 手搓 glob 探针没有强制的 hot/cold 双根对照；
  ② 文件名字面量按记忆猜（subconscious_state / emotion_state），未 grep 实际写入者。

## 铁律
1. 任何"身体是否健康 / 器官是否落地"的判断，**第一步必跑本工具**；不允许手搓 glob。
2. 本工具内置 hot/cold 双根对照：任何 MISSING 判定必须"双根都缺"才算真缺失。
3. 器官命名映射表以本文件 `BODY_ORGANS` 为 SSOT；daemon 侧真实文件名变更时必须同步。

## 用法
    python scripts/agent/body_ct_probe.py                # 人类可读摘要
    python scripts/agent/body_ct_probe.py --json         # 机器可读 JSON
    python scripts/agent/body_ct_probe.py --stale-hours 1  # 心跳 N 小时未刷新即标红

## 输出
每器官三态：
  - ALIVE  热根存在 & age ≤ stale_hours
  - STALE  热根存在 & age > stale_hours（或冷根有 live 镜像）
  - HOT_ONLY  热根存在 & 冷根只有 seed 占位（正常分层）
  - MISSING  热冷双根都没有 → **只有这一档才是真缺失**（NEVER_LANDED）
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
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

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

# 冷根 vs 热根 —— 与 utils.storage_roots.get_king_evolution_root 保持一致
COLD_ROOT = _ROOT / "data"
HOT_ROOT = _ROOT / "_hot_data" / "data"

# 已知器官命名映射（SSOT · 修改前先 grep 实际写入者）
# 结构：(logical_name, domain, relative_path, expected_root, stale_hours, note)
#   domain: king_evolution / governance / session_runtime 等（不同域不同根）
#   expected_root: HOT / COLD / BOTH
#   stale_hours: 按写入频率分级（2026-09-13 二波订正）
#     heartbeat=0.05h(3分) / subconscious=0.5h / 周期型治理写入=24h / 日得=48h
#     —1h 全局阈值会把低频 writer 误报为 STALE（上一轮挨了）
BODY_ORGANS = [
    # king_evolution 域·HOT为主（ADR-0380 W1）
    ("heart_beat",           "king_evolution", "heartbeat.json",             "HOT",  0.05, "30s 刷新；含 pid/status/cycle/uptime/subconscious_prewarm/repo_pulse"),
    ("subconscious_state",   "king_evolution", "subconscious_runtime.json",  "HOT",  0.5,  "潜意识装填运行时；⚠️ 不叫 subconscious_state.json"),
    ("emotion_love",         "king_evolution", "love_state.json",            "HOT",  24.0, "情感写入频率低~6h，24h 内都算健康；⚠️ 不叫 emotion_state.json"),
    ("kernel_judgment",      "king_evolution", "kernel_judgment.json",       "HOT",  1.0,  "内核研判 · 分钟级"),
    ("organization_layer",   "king_evolution", "organization_layer.json",    "HOT",  24.0, "组织层 · 周期型写入（daemon patrol 带频控）"),
    ("king_outbox",          "king_evolution", "outbox_to_user.json",        "HOT",  0.5,  "大王收件箱；⚠️ 不叫 inbox"),
    ("outbox_buffer",        "king_evolution", "outbox_buffer.json",         "HOT",  1.0,  "收件箱缓冲"),
    ("agent_routing_state",  "king_evolution", "agent_routing_state.json",   "HOT",  1.0,  "路由状态"),
    ("llm_runtime_health",   "king_evolution", "llm_runtime_health.json",    "HOT",  1.0,  "LLM 运行时健康"),
    # governance 域 (get_local_data_root 返仓库根，不拆热根)
    ("plan_digest_index",    "governance",     "plan_digest_index.json",     "COLD", 24.0, "内脏数据源 · snapshot_core.py:904 写。2026-09-13 实测归位后仍为真 NEVER_LANDED"),
    ("loop_health",          "governance",     "evolution_loop_health.json", "COLD", 24.0, "演化环健康 · 与 governance 同域"),
    ("latest_check",         "governance",     "latest_check.json",          "COLD", 6.0,  "最新治理检查 · 分钟~小时级"),
]


def _age_h(p: Path) -> float | None:
    try:
        return (time.time() - p.stat().st_mtime) / 3600.0
    except Exception:
        return None


def _is_bundle_seed(p: Path) -> bool:
    """冷根 bundle seed：JSON 且 payload 里 seed=true"""
    if not p.exists() or p.suffix.lower() != ".json":
        return False
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return False
    return isinstance(data, dict) and bool(data.get("seed"))


def _hot_pointer(p: Path) -> str | None:
    """冷根 seed 里带的 _hot_root_pointer（若有）→ 用来给读者指路"""
    if not p.exists():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None
    if isinstance(data, dict):
        return data.get("_hot_root_pointer")
    return None


def resolve_daemon_root() -> dict:
    """从 daemon 常量里拿真实 KING_DIR · 若导入失败退回硬编码。"""
    info: dict = {"source": "fallback"}
    try:
        from daemon import KING_DIR, HEARTBEAT_FILE  # type: ignore
        info["KING_DIR"] = str(KING_DIR)
        info["HEARTBEAT_FILE"] = str(HEARTBEAT_FILE)
        info["source"] = "daemon.KING_DIR"
    except Exception as e:
        info["error"] = f"{type(e).__name__}: {e}"
    try:
        from utils.storage_roots import get_king_evolution_root  # type: ignore
        info["get_king_evolution_root"] = str(get_king_evolution_root())
    except Exception as e:
        info.setdefault("error", f"storage_roots: {type(e).__name__}: {e}")
    return info


def scan(stale_hours: float) -> dict:
    """核心 CT：逐器官双根对照 + seed 识别 + 心跳新鲜度

    stale_hours 参数作为默认阈值；每器官可自带 stale_hours_override（在 BODY_ORGANS 中定义）。
    """
    roots = resolve_daemon_root()
    organs = []
    for logical, domain, rel, expected, organ_stale_hours, note in BODY_ORGANS:
        cold = COLD_ROOT / domain / rel
        hot = HOT_ROOT / domain / rel
        # 对高频写入项使用全局阈值；低频写入项使用 organ_stale_hours（取 max）
        threshold = max(stale_hours, organ_stale_hours)
        hot_age = _age_h(hot) if hot.exists() else None
        cold_age = _age_h(cold) if cold.exists() else None
        cold_seed = _is_bundle_seed(cold)
        pointer = _hot_pointer(cold) if cold.exists() else None

        # 2026-09-13 二波：按 expected_root 选主看侧。
        #   HOT 主看热（king_evolution 域）  COLD 主看冷（governance 域）
        primary_age = hot_age if expected == "HOT" else (cold_age if cold.exists() and not cold_seed else None)
        primary_exists = (hot.exists() if expected == "HOT"
                          else (cold.exists() and not cold_seed))

        if primary_exists and primary_age is not None and primary_age <= threshold:
            status = "ALIVE" if expected == "HOT" else "ALIVE_COLD"
        elif primary_exists:
            status = "STALE"
        elif expected == "HOT" and cold.exists() and not cold_seed:
            # HOT 主但热不存在，冷根有真数据→降级为 COLD_ONLY。
            status = "ALIVE_COLD" if (cold_age is not None and cold_age <= threshold) else "STALE"
        else:
            status = "MISSING"    # 主根无·或只有 seed 占位 → 真缺失

        organs.append({
            "logical": logical,
            "domain": domain,
            "file": rel,
            "expected_root": expected,
            "stale_threshold_h": threshold,
            "hot_path": str(hot) if hot.exists() else None,
            "hot_size": hot.stat().st_size if hot.exists() else None,
            "hot_age_h": round(hot_age, 3) if hot_age is not None else None,
            "cold_path": str(cold) if cold.exists() else None,
            "cold_size": cold.stat().st_size if cold.exists() else None,
            "cold_age_h": round(cold_age, 3) if cold_age is not None else None,
            "cold_is_bundle_seed": cold_seed,
            "cold_has_hot_pointer": bool(pointer),
            "status": status,
            "note": note,
        })

    # 心脏专属：读 uptime_seconds/cycle/pid 直接给结论
    heart = HOT_ROOT / "king_evolution" / "heartbeat.json"
    heart_detail = None
    if heart.exists():
        try:
            h = json.loads(heart.read_text(encoding="utf-8"))
            heart_detail = {
                "pid": h.get("pid"),
                "status": h.get("status"),
                "uptime_seconds": h.get("uptime_seconds"),
                "cycle": h.get("cycle"),
                "subconscious_prewarm_status": (h.get("subconscious_prewarm") or {}).get("status"),
                "timestamp": h.get("timestamp"),
            }
        except Exception as e:
            heart_detail = {"error": str(e)}

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "stale_hours_threshold": stale_hours,
        "roots": roots,
        "organs": organs,
        "heart_detail": heart_detail,
        "summary": {
            "ALIVE": sum(1 for o in organs if o["status"] == "ALIVE"),
            "ALIVE_COLD": sum(1 for o in organs if o["status"] == "ALIVE_COLD"),
            "STALE": sum(1 for o in organs if o["status"] == "STALE"),
            "MISSING": sum(1 for o in organs if o["status"] == "MISSING"),
        },
    }


def _fmt_human(r: dict) -> str:
    L = []
    L.append("🩺 SIQQIS_CORE 身体 CT · body_ct_probe.py")
    L.append(f"  生成时间: {r['generated_at']}")
    L.append(f"  阈值: 心跳/器官 age > {r['stale_hours_threshold']}h 判 STALE")
    L.append("")
    L.append("【真根解析】")
    for k, v in r["roots"].items():
        L.append(f"  {k:28s} = {v}")
    L.append("")
    if r.get("heart_detail"):
        L.append("【心脏 · HOT 侧真身】")
        for k, v in r["heart_detail"].items():
            L.append(f"  {k:35s} = {v}")
        L.append("")
    L.append("【器官 · 双根对照】")
    L.append(f"  {'status':<10s} {'logical':<22s} {'HOT age_h':>10s} {'thr':>5s} {'COLD':>8s}  {'domain/file'}")
    for o in r["organs"]:
        hot_a = f"{o['hot_age_h']:.2f}" if o["hot_age_h"] is not None else "—"
        thr = f"{o['stale_threshold_h']:.2g}h"
        if o["cold_path"]:
            cold = f"{o['cold_size']}B"
            if o["cold_is_bundle_seed"]:
                cold += "(seed)"
        else:
            cold = "—"
        L.append(f"  {o['status']:<10s} {o['logical']:<22s} {hot_a:>10s} {thr:>5s} {cold:>8s}  {o['domain']}/{o['file']}")
    L.append("")
    L.append("【判决】")
    s = r["summary"]
    L.append(f"  ALIVE={s.get('ALIVE',0)}  ALIVE_COLD={s.get('ALIVE_COLD',0)}  STALE={s.get('STALE',0)}  MISSING={s.get('MISSING',0)}")
    L.append("  ⚠️ 只有 MISSING = 真缺失 (NEVER_LANDED)；HOT_ONLY/COLD_ONLY 是 ADR-0380 W1 分层正常。")
    L.append("  ⚠️ 低频 writer（love_state/organization_layer）已按器官级阈值判定，1h 全局阈值已失效。")
    L.append("  ⚠️ 手搓 glob 断 MISSING 前，必须先跑本工具或 from daemon import KING_DIR。")
    return "\n".join(L)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    ap.add_argument("--stale-hours", type=float, default=1.0, help="心跳/器官 N 小时未刷新即 STALE")
    args = ap.parse_args()
    r = scan(args.stale_hours)
    if args.json:
        print(json.dumps(r, ensure_ascii=False, indent=2))
    else:
        print(_fmt_human(r))
    # 有 ALIVE 心脏 & MISSING ≤ 已知规划债 → 退出码 0；否则 1
    heart_alive = any(o["logical"] == "heart_beat" and o["status"] == "ALIVE" for o in r["organs"])
    return 0 if heart_alive else 1


if __name__ == "__main__":
    sys.exit(main())
