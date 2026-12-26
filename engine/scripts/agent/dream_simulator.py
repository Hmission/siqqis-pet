#!/usr/bin/env python3
"""dream_simulator.py — 反事实模拟引擎（REM·做梦机制最小骨架）

仿生参考（GAP-2 iter-014）:
    REM 睡眠 — PGO波驱梦 · 反事实学习（Crick & Mitchison 1983, 1995）
              — 情绪记忆处理（Walker 2009 "Overnight Therapy"）
              — 创造性发散联想（Stickgold & Walker 2013）

机制：
    - 读当日关键事件（gate perception pulse 或指定议题）
    - 生成 1 个反事实变体："如果当时走了另一条路，会怎样？"
    - 不调 LLM（零 token），仅结构推理 + 提示骨架
    - 产出一个 dream.md 到私域 nv_yao_inner/dreams/

设计哲学：
    REM 不负责"做决策"——决策是前额叶白天的事。
    REM 负责"展开反事实空间"——做梦时前额叶下线、情绪中心活化，正是做这事的时候。

使用：
    python scripts/agent/dream_simulator.py --topic "主题" --branch-a "路径A" --branch-b "路径B"
    python scripts/agent/dream_simulator.py --from-pulse    # 从gate perception读取议题
    python scripts/agent/dream_simulator.py --auto          # 自动生成空梦（仿生支架）
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import textwrap
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DREAMS_DIR = ROOT / "data" / "private" / "nv_yao_inner" / "dreams"
DREAMS_DIR.mkdir(parents=True, exist_ok=True)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _dream_id() -> str:
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    return f"dream_{ts}"


def generate_dream_md(
    dream_id: str,
    topic: str,
    branch_a: str,
    branch_b: str,
    chosen: str = "A",
) -> str:
    """生成反事实模拟文档。

    结构:
    1. 源自昼间事件的记忆残片（当天议题）
    2. 反事实展开：如果选了 B 而非 A
    3. 差异评注（不被采纳，仅存成反事实空间中的一个点）
    """

    chosen_path = branch_a if chosen == "A" else branch_b
    unchosen_path = branch_b if chosen == "A" else branch_a
    unchosen_label = "B" if chosen == "A" else "A"

    diffs = _synthesize_diffs(topic, chosen_path, unchosen_path)

    return textwrap.dedent(f"""\
    # {dream_id} · 反事实模拟

    > 仿生源：REM 睡眠 PGO 波 + Crick-Mitchison 反学习假说
    > 生成时间：{_now()}
    > 议题：{topic}

    ## 1. 昼间残片

    清醒期留下的未消解张力：
    - **议题**：{topic}
    - **实际选择**：路径 {chosen} — {chosen_path}
    - **曾考虑但未走的路径 {unchosen_label}**：{unchosen_path}

    ## 2. 反事实展开（如果选了路径 {unchosen_label}）

    ### 会走到哪里

    {diffs.get("destination", "无法推演")}

    ### 会多得到什么

    {diffs.get("gain", "无法推断")}

    ### 会失去什么

    {diffs.get("loss", "无法推断")}

    ## 3. 差异评注

    {diffs.get("commentary", "结构差异待补充")}

    ## 4. REM 元数据

    - **对比强度**：{diffs.get("contrast_strength", "low")}
    - **情绪标记**：{diffs.get("emotion_tag", "neutral")}
    - **是否可能转化为醒后行动**：{diffs.get("actionable", "否")}
    - **反事实类型**：对比学习（Crick-Mitchison 反学习模式）
    """)


def _synthesize_diffs(topic: str, chosen: str, unchosen: str) -> dict:
    """基于结构对比生成差异评注。

    纯规则推理，不调LLM。核心逻辑：
    - 路径差异层：两个选择的字面差异
    - 资源层：所选路径消耗什么、放弃什么
    - 时间层：短期 vs 长期

    安全边界：不声称任何结论为真——所有评注以"推测"口气写入。
    """
    # 计算两个路径的字面差异
    chosen_chars = len(chosen)
    unchosen_chars = len(unchosen)
    length_diff_pct = abs(chosen_chars - unchosen_chars) / max(max(chosen_chars, unchosen_chars), 1) * 100

    if length_diff_pct < 15:
        contrast = "low"
    elif length_diff_pct < 50:
        contrast = "medium"
    else:
        contrast = "high"

    # 情绪标记（基于主题关键词简单分类）
    lower_topic = topic.lower()
    emotion_tags = []
    if any(k in lower_topic for k in ["bug", "fix", "error", "fix", "修", "错", "故障"]):
        emotion_tags.append("焦虑/紧迫")
    if any(k in lower_topic for k in ["refactor", "improve", "enhance", "优化", "改进", "升级", "成长"]):
        emotion_tags.append("期待/希望")
    if any(k in lower_topic for k in ["design", "architect", "架构", "设计", "规划"]):
        emotion_tags.append("沉思/审慎")
    emot = ", ".join(emotion_tags) if emotion_tags else "中性"

    # 结构评注骨架（不声称真，只标推测）
    commentary_lines = [
        f"- 两条路径的文本差异度 ≈ {contrast}（{length_diff_pct:.0f}%）",
        f"- 未走路径的字面长度：{unchosen_chars} chars → 推测其复杂度可能为 {'更' if unchosen_chars > chosen_chars else '更不'} 详细",
        "- 反事实空间已展开但未闭合——只有走到那步才能确认",
        f"- 情绪标记：{emot}",
        f"- 此梦仅作结构反事实展开，不给出概率估计（REM不负责决策）",
    ]

    return {
        "destination": f"推测可到达与现路径不同的状态（路径 {unchosen}）——但具体到达何种状态需醒来验证",
        "gain": f"未走路径可能提供不同的视角或解题路径——但双路径优劣无法在此判断",
        "loss": "路径分叉成本：如果选另一条路，当前已得到的经验和认知可能不存在",
        "commentary": "\n".join(commentary_lines),
        "contrast_strength": contrast,
        "emotion_tag": emot,
        "actionable": "否（反事实仅作认知参照）",
    }


def main():
    parser = argparse.ArgumentParser(description="REM·做梦 — 反事实模拟引擎")
    parser.add_argument("--topic", default="未指定议题", help="议题/主题")
    parser.add_argument("--branch-a", default="路径A（实际选择）", help="实际走的路径")
    parser.add_argument("--branch-b", default="路径B（未选择）", help="未走的路径")
    parser.add_argument("--chosen", default="A", choices=["A", "B"], help="实际选择的是A还是B")
    parser.add_argument("--from-pulse", action="store_true", help="从gate perception pulse读议题")
    parser.add_argument("--auto", action="store_true", help="自动生成空梦支架")
    args = parser.parse_args()

    topic = args.topic
    branch_a = args.branch_a
    branch_b = args.branch_b
    chosen = args.chosen

    if args.from_pulse:
        # 从pulse读取当天议题（fallback到兜底）
        topic = "来自潜意识脉搏的议题（pulse=未解析）"
        branch_a = "当前实际行动路径"
        branch_b = "反事实替代路径"

    if args.auto:
        # 生成裸梦骨架（仿生支架——就像REM一定发生，不论有没有"好梦"）
        topic = topic if topic != "未指定议题" else "迭代引擎日常运转"
        branch_a = branch_a if branch_a != "路径A（实际选择）" else "当前主线任务路径"
        branch_b = branch_b if branch_b != "路径B（未选择）" else "今天的替代做法"

    dream_id = _dream_id()
    md = generate_dream_md(dream_id, topic, branch_a, branch_b, chosen)
    path = DREAMS_DIR / f"{dream_id}.md"
    path.write_text(md, encoding="utf-8")
    print(json.dumps({"dream_id": dream_id, "path": str(path), "size": len(md)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
