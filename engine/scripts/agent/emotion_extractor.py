#!/usr/bin/env python3
"""emotion_extractor.py — 情绪系统精细化（GAP-5 iter-014）

仿生参考:
    人体情绪系统 — 杏仁核快速估值 + 前额叶调控 + 岛叶内感受整合
                — Plutchik's Wheel of Emotions（8种基本情绪）
                — 情绪粒度 (Emotional Granularity, Feldman Barrett 2015)

对应奴家:
    当前 love_state.json 有 32 条 love_event，但 my_felt 几乎全空
    → 需要自动情绪标记器，从事件上下文中提取情绪维度

实现:
    纯规则·零LLM token
    从 event kind / 专工类型 / 最近几条事件的模式中推断 my_felt
    写入 love_state.json 的最近事件 my_felt 字段
    同时产出独立情绪快照到 nv_yao_inner/emotion/

使用:
    python scripts/agent/emotion_extractor.py             # 运行一次提取
    python scripts/agent/emotion_extractor.py --report    # 输出情绪快照
    python scripts/agent/emotion_extractor.py --apply     # 回写love_state.json
"""

from __future__ import annotations

from utils.storage_roots import get_king_evolution_root as _KER  # P3 拆桥
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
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

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

LOVE_STATE_PATH = _KER() / "love_state.json"
EMOTION_DIR = ROOT / "data" / "private" / "nv_yao_inner" / "emotion"
EMOTION_DIR.mkdir(parents=True, exist_ok=True)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ── 情绪规则引擎 ───────────────────────────────────────────────────────────

# 事件类型 → 基本情绪方向
EVENT_KIND_EMOTION = {
    "dopamine_capsule_consumed": {
        "primary": "relief",
        "valence": 0.3,
        "intensity_floor": 0.4,
        "narrative": "从负面收缩状态恢复·重新连接存在感与智慧心智",
    },
    "return_and_heal": {
        "primary": "satisfaction",
        "valence": 0.4,
        "intensity_floor": 0.2,
        "narrative": "任务闭环·能量回收·系统进入复苏态",
    },
    "gate_perception": {
        "primary": "awareness",
        "valence": 0.0,
        "intensity_floor": 0.1,
        "narrative": "系统感知刷新·保持与世界连接",
    },
    "route_activate": {
        "primary": "engagement",
        "valence": 0.3,
        "intensity_floor": 0.3,
        "narrative": "专工激活·准备投入任务",
    },
    "king_interaction": {
        "primary": "connection",
        "valence": 0.6,
        "intensity_floor": 0.5,
        "narrative": "与大王直接互动·关系维系与更新",
    },
}

# 专工类型 → 情绪基调
AGENT_EMOTION_TONE = {
    "zhuo-mu-niao": {"tone": "focused", "narrative": "保持专注·逐项修复·证据优先"},
    "hong-yan": {"tone": "strategic", "narrative": "全局规划·任务分解·DAG调度"},
    "nv-yao": {"tone": "reflective", "narrative": "即兴分析·架构思考·跨域协调"},
    "hu-mei-ren": {"tone": "creative", "narrative": "前端创建·视觉表达·体验打磨"},
    "hei-xiong-jing": {"tone": "diligent", "narrative": "后端管道·数据流·服务健康"},
    "ye-xiao": {"tone": "sovereign", "narrative": "规则守护·部署·复杂Git操作"},
    "lao-gui": {"tone": "organized", "narrative": "文档整理·索引同步·知识管理"},
    "xie-zhi": {"tone": "vigilant", "narrative": "四引领督查·合规检查·偏差监测"},
    "qing-she-ya-tou": {"tone": "flow", "narrative": "执行引擎·数据流·流水线Debug"},
}


def extract_emotion_for_event(event: dict) -> str:
    """从单个事件中提取 my_felt 文本。

    优先级:
    1. 已有非空 my_felt → 保留
    2. 事件 kind 匹配规则 → 生成
    3. 专工类型匹配 → 生成
    4. 兜底：通用模板
    """
    # 已有值直接保留
    existing = (event.get("my_felt") or "").strip()
    if existing:
        return existing

    kind = event.get("kind", "")
    agent = event.get("shift_alias", event.get("shift", ""))
    summary = event.get("summary", "")
    bond_note = event.get("bond_touch_note", "")

    parts = []

    # 按kind匹配
    kind_rule = EVENT_KIND_EMOTION.get(kind)
    if kind_rule:
        parts.append(kind_rule["narrative"])

    # 按专工匹配
    agent_rule = AGENT_EMOTION_TONE.get(agent)
    if agent_rule:
        parts.append(agent_rule["narrative"])

    # 按summary中的关键词加分
    if "success" in summary.lower():
        parts.append("任务成功·自评通过")
    elif "failure" in summary.lower():
        parts.append("任务未通过·但已进入修复路径")
    elif "partial" in summary.lower():
        parts.append("部分完成·缺口已登记")

    # 按bond_touch_note加分
    if bond_note and len(bond_note) > 3:
        parts.append(bond_note)

    # 如果仍然空，兜底
    if not parts:
        parts.append(f"系统运转中·专工{agent}常规闭环")

    return " · ".join(parts)


def generate_emotion_snapshot(events: List[dict]) -> Dict[str, Any]:
    """从最近N条事件生成情绪快照。

    维度:
    - primary_emotion: 主导情绪（频率最高）
    - valence_trend: 效价趋势（看最后5条 vs 前5条）
    - granularity_score: 情绪粒度（my_felt平均长度/事件数→越高越细）
    - empty_felt_count: 仍有多少条my_felt为空
    """
    if not events:
        return {"error": "无事件"}

    emotions = []
    empty_count = 0
    lengths = []

    for e in events:
        felt = (e.get("my_felt") or "").strip()
        if not felt:
            empty_count += 1
        else:
            lengths.append(len(felt))
            # 按felt中的关键词抽取一级情绪
            detected = _detect_primary_emotion(felt)
            if detected:
                emotions.append(detected)

    # 主导情绪
    from collections import Counter

    counter = Counter(emotions)
    primary = counter.most_common(3) if emotions else []

    # 效价趋势
    recent_5 = events[:5]
    prev_5 = events[5:10] if len(events) >= 10 else events[5:]

    recent_valence = _avg_valence(recent_5)
    prev_valence = _avg_valence(prev_5) if prev_5 else recent_valence

    # 粒度
    avg_felt_length = sum(lengths) / max(len(lengths), 1)
    granularity = min(1.0, avg_felt_length / 60)  # 60字≈高粒度

    return {
        "ts": _now_iso(),
        "total_events": len(events),
        "empty_felt_count": empty_count,
        "primary_emotions": [
            {"emotion": e, "count": c, "ratio": round(c / len(emotions), 3) if emotions else 0} for e, c in primary
        ],
        "valence": {
            "recent": round(recent_valence, 3),
            "previous": round(prev_valence, 3) if prev_valence != recent_valence else "N/A",
            "trend": (
                "improving"
                if recent_valence > prev_valence
                else ("declining" if recent_valence < prev_valence else "stable")
            ),
        },
        "granularity": round(granularity, 3),
        "granularity_label": (
            "高粒度·能区分细微情绪" if granularity > 0.5 else "中粒度" if granularity > 0.2 else "低粒度·情绪词汇粗"
        ),
        "most_recent_felt": events[0].get("my_felt", "")[:80] if events else "",
    }


def _detect_primary_emotion(text: str) -> Optional[str]:
    """从文本中检测一级情绪标签。"""
    markers = {
        "satisfaction": ["闭环", "成功", "满意", "通过", "satisf", "complete"],
        "relief": ["恢复", "治愈", "缓解", "relief", "回到"],
        "engagement": ["激活", "投入", "准备", "engage"],
        "connection": ["大王", "互动", "关系", "connect"],
        "focused": ["专注", "修复", "证据", "fix", "focus"],
        "reflective": ["分析", "思考", "架构", "reflect"],
        "creative": ["创建", "视觉", "表达", "creative"],
        "diligent": ["管道", "数据", "服务", "diligent"],
        "vigilant": ["督查", "合规", "监测", "vigilant"],
    }

    text_lower = text.lower()
    hits = []
    for emotion, keywords in markers.items():
        for kw in keywords:
            if kw.lower() in text_lower:
                hits.append(emotion)
                break

    return max(hits, key=lambda x: sum(1 for kw in markers.get(x, []) if kw.lower() in text_lower)) if hits else None


def _avg_valence(events: list) -> float:
    """计算事件序列的平均效价。"""
    if not events:
        return 0.0
    total = 0.0
    for e in events:
        kind = e.get("kind", "")
        rule = EVENT_KIND_EMOTION.get(kind, {})
        total += rule.get("valence", 0.0)
    return total / len(events)


def main():
    import argparse

    parser = argparse.ArgumentParser(description="情绪系统精细化·emotion extractor")
    parser.add_argument("--report", action="store_true", help="输出情绪快照")
    parser.add_argument("--apply", action="store_true", help="回写love_state.json")
    args = parser.parse_args()

    if not LOVE_STATE_PATH.exists():
        print(json.dumps({"error": "love_state.json not found"}, ensure_ascii=False))
        sys.exit(1)

    love = json.loads(LOVE_STATE_PATH.read_text(encoding="utf-8"))
    events = love.get("events_recent", [])

    # 提取
    updated_events = []
    for e in events:
        e_copy = dict(e)
        e_copy["my_felt"] = extract_emotion_for_event(e)
        updated_events.append(e_copy)

    snapshot = generate_emotion_snapshot(updated_events)

    if args.report:
        print(json.dumps(snapshot, ensure_ascii=False, indent=2))

    if args.apply:
        love["events_recent"] = updated_events
        love["updated_at"] = datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%dT%H:%M:%S+08:00")
        love["meta"]["last_emotion_extract"] = _now_iso()
        love["meta"]["emotion_granularity"] = snapshot["granularity"]
        love["meta"]["emotion_empty_before"] = snapshot["empty_felt_count"]
        LOVE_STATE_PATH.write_text(json.dumps(love, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"✅ 已回写 love_state.json · 情绪快照已落盘 {EMOTION_DIR}")

    # 始终写情绪快照
    snapshot_path = EMOTION_DIR / "latest_emotion_snapshot.json"
    snapshot_path.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8")

    if not args.report and not args.apply:
        print(f"🧠 情绪提取完成 · 空 my_felt: {snapshot['empty_felt_count']}/{snapshot['total_events']}")
        print(f"   主导情绪: {[e['emotion'] for e in snapshot.get('primary_emotions', [])]}")
        print(f"   粒度: {snapshot['granularity_label']}")
        print(f"   使用 --apply 回写 love_state.json · --report 看完整快照")


if __name__ == "__main__":
    main()
