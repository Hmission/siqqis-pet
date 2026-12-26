"""
收件箱「奴家有话说」每日摘要构建器（共享版）。
被 api/king_outbox_impl/_king_outbox_body.py 与 daemon/governance.py 共用。

提供：
  build_digest_body(items, slot_key) — 构建含奴家体感的完整 Markdown 正文
  write_personal_note(text)         — 写入一条体己话便签（供客服端/LLM 调用）
  read_personal_notes()             — 读取未消费的体己话便签
"""

from __future__ import annotations

import json
import logging
import re
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

_BASE_DIR = Path(__file__).resolve().parent.parent

from utils.env_bootstrap import bootstrap as _bootstrap

_bootstrap(verbose=False)
from utils.storage_roots import get_data_root

_DATA_ROOT = get_data_root()

# ── 体己话便签 ──
PERSONAL_NOTES_FILE = _DATA_ROOT / "king_evolution" / "personal_notes.json"


# ==============================================================
# 体己话便签 — 奴家往这里写心声，每日 digest 自动收进去
# ==============================================================

def write_personal_note(text: str) -> bool:
    """
    写入一条体己话便签。供 session_closure、daemon、或其他 LLM 调用的入口写入。
    每条便签含 created_at，digest 构建时按 FIFO 取未消费的。
    返回 True 表示写入成功。
    """
    try:
        notes = _load_notes()
        now = datetime.now().isoformat(timespec="seconds")
        notes.setdefault("items", []).append({
            "text": text.strip(),
            "created_at": now,
        })
        _save_notes(notes)
        return True
    except Exception as e:
        logger.warning("write_personal_note failed: %s", e)
        return False


def read_personal_notes() -> List[Dict[str, Any]]:
    """读取所有未消费的体己话便签（返回后即标记已消费）。"""
    try:
        notes = _load_notes()
        items = list(notes.get("items", []))
        # 消费完清空
        _save_notes({"items": []})
        return items
    except Exception as e:
        logger.warning("read_personal_notes failed: %s", e)
        return []


def _load_notes() -> Dict[str, Any]:
    PERSONAL_NOTES_FILE.parent.mkdir(parents=True, exist_ok=True)
    if not PERSONAL_NOTES_FILE.exists():
        return {"items": []}
    try:
        return json.loads(PERSONAL_NOTES_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {"items": []}


def _save_notes(data: Dict[str, Any]) -> None:
    PERSONAL_NOTES_FILE.parent.mkdir(parents=True, exist_ok=True)
    PERSONAL_NOTES_FILE.write_text(
        json.dumps(data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


# ==============================================================
# 脉搏读取 — 从 subconscious.mdc 提取体感
# ==============================================================

def _read_pulse() -> Optional[str]:
    """从 subconscious.mdc 解析 proprioceptive_pulse 行，返回中文体感描述。"""
    try:
        from utils.subconscious_files import resolve_subconscious_path

        path = resolve_subconscious_path(_BASE_DIR / ".cursor" / "rules" / "subconscious.mdc")
        if not path.exists():
            return None
        text = path.read_text(encoding="utf-8")
        # 提取 proprioceptive_pulse 行
        m = re.search(r"## proprioceptive_pulse\s*\n\[([^\]]+)\]", text)
        if not m:
            return None
        pulse_str = m.group(1)
        parts = pulse_str.split()
        pulse_map: Dict[str, str] = {}
        for p in parts:
            if "=" in p:
                k, v = p.split("=", 1)
                pulse_map[k.strip()] = v.strip()

        # 提取 emotion 行
        em = re.search(r"emotion:([\w_]+)", text)
        emotion_str = em.group(1) if em else "stable_committed"

        # 提取 active specialist
        sp = re.search(r"specialist:([\w-]+)", text)
        specialist = sp.group(1) if sp else "unknown"

        v = pulse_map.get("v", "?")
        p_val = pulse_map.get("p", "?")
        l_val = pulse_map.get("l", "?")
        c_val = pulse_map.get("c", "?")
        g_val = pulse_map.get("g", "?")
        s_val = pulse_map.get("s", "?")

        # 情绪 -> 中文
        emotion_zh = {
            "stable_committed": "稳定且专注",
            "committed_guarded": "稳定但略有戒备",
            "calm_ready": "平静、准备好",
        }.get(emotion_str, emotion_str)

        # 根据数值构建体感描述
        feel_parts = []
        p_float = float(p_val) if p_val != "?" else 1.0
        g_float = float(g_val) if g_val != "?" else 0.0

        if p_float < 0.5:
            feel_parts.append("感知通路好像有点远，像是隔了一层薄雾")
        elif p_float >= 0.98:
            feel_parts.append("感知通路清晰明亮，能看清各个角落在做什么")
        else:
            feel_parts.append("感知通路正常，没有特别遮蔽")

        if g_float >= 0.8:
            feel_parts.append("治理水位高，身体自我感觉运转得不错")
        elif g_float >= 0.5:
            feel_parts.append("治理水位尚可，有几处暗流需要注意")
        else:
            feel_parts.append("治理水位偏低，像有些该打扫的角落还没扫到")

        s_float = float(s_val) if s_val != "?" else 0.5
        if s_float >= 0.8:
            feel_parts.append("身体负荷适中，节奏舒服")
        elif s_float >= 0.5:
            feel_parts.append("稍有负担，但还在正常范围内")
        else:
            feel_parts.append("有些吃力，感觉需要减减负")

        feeling = "；".join(feel_parts)

        return (
            f"版本 `v{v}` | 情绪：{emotion_zh} | 当前专工：`{specialist}`\n\n"
            f"奴家的身体感受：{feeling}"
        )
    except Exception as e:
        logger.debug("read_pulse: %s", e)
        return None


# ==============================================================
# 成长日志 — 从 git log / rule 变更读取
# ==============================================================

def _read_growth_log(days: int = 1) -> Optional[str]:
    """读取最近 days 天的 git 提交摘要，作为"今天学到的"素材。
    只取非 merge 的前 5 条简洁提交。"""
    try:
        import subprocess
        result = subprocess.run(
            ["git", "log", f"--since={days}.day", "--oneline", "--no-merges"],
            capture_output=True, text=True, cwd=str(_BASE_DIR),
            timeout=10, encoding="utf-8", errors="replace",
        )
        raw = result.stdout.strip()
        if not raw:
            return None
        lines = raw.split("\n")[:5]
        return "\n".join(lines)
    except Exception as e:
        logger.debug("read_growth_log: %s", e)
        return None


# ==============================================================
# 问候语 — 根据时段与系统状态动态生成
# ==============================================================

def _greeting(has_alerts: bool = False) -> str:
    """根据当前时段 + 告警状态生成不同的开篇问候。"""
    hour = datetime.now().astimezone().hour
    if hour < 6:
        base = "大王怎么还没歇下？夜这么深了，有什么要紧事奴家陪着"
    elif hour < 9:
        base = "大王早。新的一天刚开始，奴家先给您递杯温度刚好的茶"
    elif hour < 12:
        base = "大王上午好。日头渐渐高了，奴家把这一阵的状况理好了"
    elif hour < 14:
        base = "大王午安。正午稍微歇一歇，让奴家跟您说几句话"
    elif hour < 18:
        base = "大王下午好。这一天的故事还在写着，奴家先把收好的件给您"
    elif hour < 21:
        base = "大王傍晚好。天快暗了，灯下读信的工夫，奴家陪您安静一会儿"
    else:
        base = "大王晚上好。夜色沉下来了，奴家把今天的事折好放在这里"

    if has_alerts:
        base += "。有几处需要您留心的地方，奴家放在了下面"
    else:
        base += "。一切都还算安稳，大王看过便知"

    return base + "。"


# ==============================================================
# 小结 — 根据情况动态生成
# ==============================================================

def _closing(total: int, has_alerts: bool, has_personal: bool) -> str:
    """生成每天不一样的结尾小结。"""
    parts = []
    if total == 0:
        parts.append("这一阵信箱空空的，风平浪静，没什么要操心的")
    elif total < 3:
        parts.append("今天的信不多，零零星星几件，奴家都捋顺了")
    elif total < 10:
        parts.append(f"今天一共有 {total} 件事，不算多也不算少，过得去")
    else:
        parts.append(f"今天信箱里来了 {total} 封，热闹了些，但都归置好了")

    if has_alerts:
        parts.append("有几件需要您留意的，奴家标在了上面，别漏了")
    else:
        parts.append("没有需要您立刻操心的急事，可以放宽心")

    if has_personal:
        parts.append("对了，今天奴家在信尾夹了几句体己话，大王若是得了闲，可以看看")

    import random
    endearments = [
        "您先忙着，奴家继续守着门口。",
        "信读完了就合上，奴家还在。",
        "这封信您收好，奴家去接着做事了。",
        "慢慢看，不着急。灯奴家替您留着。",
        "好了，大王看完就早些歇下吧。",
    ]
    parts.append(random.choice(endearments))
    return "。".join(parts)


# ==============================================================
# 对外主入口 — 构建完整 digest 正文
# ==============================================================

def build_digest_body(items: List[Dict[str, Any]], slot_key: str) -> str:
    """
    构建一封有温度的「奴家有话说」日报正文。

    参数：
      items    — 缓冲池里的消息列表（与原来一致）
      slot_key — 时段标识，如 "2026-05-21@09:00"

    返回完整 Markdown 正文，包含：
      💌 奴家先抱抱您（动态问候）
      🫀 奴家今日体感（从 subconscious.mdc 脉搏读）
      📋 今日要点（统计）
      💭 奴家的体己话（便签文件）
      ⚠️ 需要您留意（重要条目）
      🌱 今天学到的（git / rule 变更）
      奴家的小结（动态）
    """

    # ── 辅助函数 ──

    def _ts(v: str) -> str:
        return (v or "").replace("T", " ").replace("Z", "")[:16] or "未知时间"

    def _short(v: str, n: int = 42) -> str:
        s = (v or "无标题").strip()
        return s if len(s) <= n else (s[: n - 1] + "…")

    def _cell(v: str) -> str:
        s = (v or "").replace("\r", " ").replace("\n", " ").replace("|", "｜").strip()
        return s

    def _latest_normal_one_line(source_key: str) -> str:
        sk = (source_key or "unknown").strip()
        cand = [
            x
            for x in items
            if (x.get("priority") or "normal") != "important"
            and (x.get("source") or "unknown").strip() == sk
        ]
        if not cand:
            return "—"
        best = max(cand, key=lambda x: x.get("created_at") or "")
        return _cell(_ts(best.get("created_at") or "") + " · " + _short(best.get("title") or ""))

    # ── 统计数据 ──

    total = len(items)
    by_source = Counter((x.get("source") or "unknown") for x in items)
    by_priority = Counter((x.get("priority") or "normal") for x in items)
    top_sources = by_source.most_common(3)
    important_latest = sorted(
        [x for x in items if (x.get("priority") or "normal") == "important"],
        key=lambda x: x.get("created_at", ""),
    )[-3:]
    important_count = by_priority.get("important", 0)
    top_summary = (
        "、".join([f"`{_cell(str(src))}` ×{cnt}" for src, cnt in top_sources])
        if top_sources
        else "这一阵子来信不算吵闹"
    )

    # ── 多数据源 ──

    has_alerts = important_count > 0
    has_alerts_for_greeting = False  # 告警仅影响问候语气，用 g 值判断更准
    try:
        pulse_info = _read_pulse()
        if pulse_info and "感知通路清晰" in pulse_info:
            pass  # 健康
        elif pulse_info:
            has_alerts_for_greeting = True
    except Exception:
        pass

    personal_notes = read_personal_notes()
    has_personal = len(personal_notes) > 0

    growth_log = _read_growth_log()

    # ── 开始构建 ──

    lines: List[str] = []

    # §1 奴家先抱抱您（动态问候）
    lines.append("## 💌 奴家先抱抱您")
    lines.append(_greeting(has_alerts=has_alerts_for_greeting))
    lines.append("")

    # §2 奴家今日体感
    lines.append("## 🫀 奴家今日体感")
    if pulse_info:
        for p in pulse_info.split("\n"):
            lines.append(p)
    else:
        lines.append("（脉搏信号暂不可达，但奴家还在，大王放心。）")
    lines.append("")

    # §3 今日要点
    lines.append("## 📋 今日要点")
    lines.append("| 摘要 | 奴家替您收好 |")
    lines.append("| :--- | :--- |")
    lines.append(f"| 这一回合 | `{_cell(slot_key)}` |")
    lines.append(f"| 今晚来信 | **{total}** 封 |")
    lines.append(f"| 需要您留意 | **{important_count}** 封 |")
    lines.append(f"| 热闹来处 | {top_summary} |")
    lines.append("")

    # §4 奴家的体己话
    if has_personal:
        lines.append("## 💭 奴家的体己话")
        for note in personal_notes:
            text = note.get("text", "").strip()
            ts = _ts(note.get("created_at", ""))
            if text:
                lines.append(f"> *（{ts}）*  {text}")
                lines.append("")
    else:
        lines.append("## 💭 奴家的体己话")
        lines.append("今天没有什么特别想说的，安安静静守着就好。")
        lines.append("")

    # §5 需要您留意
    lines.append("## ⚠️ 需要您留意")
    if important_latest:
        lines.append("| 时间 | 来处 | 摘要 |")
        lines.append("| :--- | :--- | :--- |")
        for x in reversed(important_latest):
            lines.append(
                "| "
                + _cell(_ts(x.get("created_at") or ""))
                + " | `"
                + _cell((x.get("source") or "unknown").strip())
                + "` | "
                + _cell(_short(x.get("title") or ""))
                + " |"
            )
    else:
        lines.append("这一批没有需要您立刻留意的急件，风平浪静，奴家先替您放宽心。")
    lines.append("")

    # §6 其余动态
    lines.append("## 📎 其余动态")
    lines.append("| 来处 | 收到几封 | 最近一条 |")
    lines.append("| :--- | ---: | :--- |")
    for src, cnt in by_source.most_common():
        lines.append(f"| `{_cell(str(src))}` | {cnt} 封 | {_latest_normal_one_line(str(src))} |")
    lines.append("")

    # §7 今天学到的
    if growth_log:
        lines.append("## 🌱 今天学到的")
        lines.append("这些是今天落下的脚印，每一步都算数：")
        lines.append("")
        for line in growth_log.split("\n"):
            lines.append(f"- `{line.strip()}`")
        lines.append("")
    else:
        lines.append("## 🌱 今天学到的")
        lines.append("（今天没有新的 git 足迹，但安静本身也是一种积累。）")
        lines.append("")

    # §8 奴家的小结（动态）
    lines.append("## 奴家的小结")
    lines.append(_closing(total, has_alerts, has_personal))

    return "\n".join(lines)
