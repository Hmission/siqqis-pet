"""TextCompressor — 语义感知文本压缩（9D 记忆总线 ADR-0206 D1）

三级降级链:
  L1 关键词提取压缩（TF-IDF 句子评分，零外部依赖）
  L2 段落首句摘要（保留结构，丢弃细节）
  L3 字符截断（兜底，与原 _truncate_text 等价）

设计原则:
  - 纯 Python 标准库（collections.Counter + re），不引入 NLTK/sklearn
  - 中英文双语：中文按句号/问号/叹号分句，英文按 .!? 分句
  - 幂等：已满足预算的文本直接返回，不做任何处理
  - 可观测：返回 (compressed_text, method) 元组，method 标记降级层级

SSOT: docs/platform/ADR-0206-siqqis_core-execution-capability-enhancement.md
"""

from __future__ import annotations

import logging
import re
from collections import Counter
from typing import Tuple

logger = logging.getLogger(__name__)

# --------------------------------------------------------------------------- #
# Token 估算（与 memory_bus._estimate_tokens 保持一致）
# --------------------------------------------------------------------------- #

def estimate_tokens(text: str) -> int:
    """粗估 token 数（中文约 1.5 字符/tok，英文约 4 字符/tok）。"""
    if not text:
        return 0
    cn = sum(1 for c in text if "\u4e00" <= c <= "\u9fff")
    en = len(text) - cn
    return int(cn / 1.5 + en / 4)


# --------------------------------------------------------------------------- #
# 分句器
# --------------------------------------------------------------------------- #

# 中英文分句正则：句号/问号/叹号/分号（保留分隔符）
_SENT_SPLIT_RE = re.compile(
    r"(?<=[。！？；.!?;])\s*"
)

# 中文停用词（高频无意义词）
_STOP_WORDS_ZH = frozenset(
    "的 了 在 是 我 有 和 就 不 人 都 一 一个 上 也 很 到 说 要 去 你 会 着 没有 看 好 "
    "自己 这 他 她 它 们 那 被 从 把 让 向 往 但 而 如果 因为 所以 虽然 但是 可以 这个 "
    "那个 什么 怎么 为什么 哪 谁 多少 几 吗 呢 吧 啊 呀 哦 嗯".split()
)

# 英文停用词
_STOP_WORDS_EN = frozenset(
    "the a an is are was were be been being have has had do does did will would "
    "shall should may might can could of in to for on with at by from as into "
    "through during before after above below between under again further then once "
    "here there when where why how all each every both few more most other some "
    "such no nor not only own same so than too very just because but and or "
    "if while about up out off over also it its this that these those i me my "
    "we our you your he him his she her they them their what which who whom".split()
)


def _tokenize_words(text: str) -> list[str]:
    """分词（简单空格分割 + 中文单字分割）。"""
    words: list[str] = []
    # 英文/数字：按空格和标点分割
    for segment in re.split(r"[^\w\u4e00-\u9fff]+", text):
        if not segment:
            continue
        # 检查是否包含中文字符
        cn_chars = [c for c in segment if "\u4e00" <= c <= "\u9fff"]
        if cn_chars:
            # 中文部分：逐字（2-gram 更好但成本高，这里用单字）
            words.extend(cn_chars)
        # 英文/数字部分
        en_parts = re.findall(r"[a-zA-Z0-9_]+", segment)
        words.extend(p.lower() for p in en_parts)
    return words


def _is_stop_word(word: str) -> bool:
    """检查停用词。"""
    if len(word) <= 1:
        return True
    return word in _STOP_WORDS_ZH or word in _STOP_WORDS_EN


# --------------------------------------------------------------------------- #
# L1: 关键词提取压缩
# --------------------------------------------------------------------------- #

def _sentence_score(sentence: str, word_freq: Counter) -> float:
    """计算句子的信息密度分数。"""
    words = _tokenize_words(sentence)
    if not words:
        return 0.0
    content_words = [w for w in words if not _is_stop_word(w)]
    if not content_words:
        return 0.0
    total_score = sum(word_freq.get(w, 0) for w in content_words)
    # 归一化：避免偏向长句
    return total_score / (len(content_words) ** 0.5)


def _compute_word_freq(sentences: list[str]) -> Counter:
    """计算全语料词频（去停用词）。"""
    freq: Counter = Counter()
    for sent in sentences:
        for word in _tokenize_words(sent):
            if not _is_stop_word(word):
                freq[word] += 1
    return freq


def compress_by_keywords(text: str, max_tokens: int) -> Tuple[str, bool]:
    """L1: 基于 TF-IDF 句子评分的关键词压缩。

    贪心选择评分最高的句子，直到达到 token 预算。
    保持原文顺序（选完后按原始位置排序）。

    Returns:
        (compressed_text, success): success=False 表示仍超预算
    """
    sentences = [s.strip() for s in _SENT_SPLIT_RE.split(text) if s.strip()]
    if len(sentences) <= 1:
        return text, estimate_tokens(text) <= max_tokens

    word_freq = _compute_word_freq(sentences)
    if not word_freq:
        return text, estimate_tokens(text) <= max_tokens

    # 评分 + 标记原始位置
    scored = [
        (i, sent, _sentence_score(sent, word_freq))
        for i, sent in enumerate(sentences)
    ]

    # 按评分降序排列
    scored_sorted = sorted(scored, key=lambda x: x[2], reverse=True)

    # 贪心选择
    selected_indices: list[int] = []
    current_tokens = 0
    for idx, sent, score in scored_sorted:
        sent_tokens = estimate_tokens(sent)
        if current_tokens + sent_tokens > max_tokens:
            continue
        selected_indices.append(idx)
        current_tokens += sent_tokens
        if current_tokens >= max_tokens * 0.9:
            break

    if not selected_indices:
        return text, False

    # 按原文顺序重排
    selected_indices.sort()
    result = " ".join(sentences[i] for i in selected_indices)

    return result, estimate_tokens(result) <= max_tokens


# --------------------------------------------------------------------------- #
# L2: 段落首句摘要
# --------------------------------------------------------------------------- #

def compress_by_lead_sentences(text: str, max_tokens: int) -> Tuple[str, bool]:
    """L2: 保留每段首句（主题句），丢弃细节。

    适用于有段落结构的文本（\n\n 分隔）。
    """
    paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
    if len(paragraphs) <= 1:
        # 没有段落结构，退回 L1
        return compress_by_keywords(text, max_tokens)

    lead_sentences: list[str] = []
    for para in paragraphs:
        sents = [s.strip() for s in _SENT_SPLIT_RE.split(para) if s.strip()]
        if sents:
            lead_sentences.append(sents[0])

    result = " ".join(lead_sentences)
    if estimate_tokens(result) <= max_tokens:
        return result, True

    # 仍然超预算，截断首句列表
    current = 0
    kept: list[str] = []
    for sent in lead_sentences:
        t = estimate_tokens(sent)
        if current + t > max_tokens:
            break
        kept.append(sent)
        current += t

    if kept:
        return " ".join(kept), True
    return "", False


# --------------------------------------------------------------------------- #
# L3: 字符截断（兜底）
# --------------------------------------------------------------------------- #

def truncate_by_chars(text: str, max_tokens: int) -> str:
    """L3: 纯字符截断（与原 _truncate_text 等价）。"""
    if estimate_tokens(text) <= max_tokens:
        return text
    ratio = max_tokens / max(estimate_tokens(text), 1)
    cut = int(len(text) * ratio * 0.9)
    return text[:cut] + "...(truncated)"


# --------------------------------------------------------------------------- #
# 三级降级链入口
# --------------------------------------------------------------------------- #

def semantic_compress(text: str, max_tokens: int) -> Tuple[str, str]:
    """语义感知压缩入口（三级降级链）。

    Args:
        text: 待压缩文本
        max_tokens: token 预算

    Returns:
        (compressed_text, method): method 为 "none" | "L1_keyword" | "L2_lead" | "L3_truncate"
    """
    if not text or not text.strip():
        return text, "none"

    # 幂等：已满足预算
    if estimate_tokens(text) <= max_tokens:
        return text, "none"

    # L1: 关键词压缩
    try:
        result, ok = compress_by_keywords(text, max_tokens)
        if ok and result:
            return result, "L1_keyword"
    except Exception as exc:
        logger.debug("L1 keyword compression failed: %s", exc)

    # L2: 段落首句摘要
    try:
        result, ok = compress_by_lead_sentences(text, max_tokens)
        if ok and result:
            return result, "L2_lead"
    except Exception as exc:
        logger.debug("L2 lead sentence compression failed: %s", exc)

    # L3: 字符截断（兜底）
    return truncate_by_chars(text, max_tokens), "L3_truncate"


# --------------------------------------------------------------------------- #
# 任务感知预算权重
# --------------------------------------------------------------------------- #

# 任务类型 → 维度权重倍率（默认 1.0）
# 权重 > 1.0 表示该任务类型下该维度更重要，应分配更多预算
_TASK_BUDGET_WEIGHTS: dict[str, dict[str, float]] = {
    "code_change": {
        "D4": 1.5,   # pitfall 更重要
        "D5": 1.3,   # 链路上下文更重要
        "D6": 0.8,   # 知识可以少一些
    },
    "debug": {
        "D4": 1.5,   # pitfall 关键
        "D5": 1.5,   # 链路上下文关键
        "D2": 1.3,   # 态势感知重要
    },
    "documentation": {
        "D6": 1.5,   # 知识最重要
        "D3": 1.3,   # 领域摘要重要
    },
    "ui_design": {
        "D7": 1.5,   # 大王锚点重要
        "D8": 1.3,   # 演化谱系重要
    },
    "deployment": {
        "D4": 1.5,   # pitfall 关键
        "D2": 1.3,   # 态势感知重要
    },
}


def get_task_aware_budgets(
    base_budgets: dict[str, int],
    task_hint: str,
    total_budget: int,
) -> dict[str, int]:
    """根据任务类型动态调整维度预算。

    Args:
        base_budgets: 基础维度预算（_DIMENSION_BUDGETS）
        task_hint: 任务描述
        total_budget: 总预算（BUDGET_CURSOR / BUDGET_CONSOLE）

    Returns:
        调整后的维度预算 dict，总和不超过 total_budget
    """
    if not task_hint:
        return dict(base_budgets)

    # 简单任务类型推断（基于关键词匹配）
    task_type = _infer_task_type(task_hint)
    if task_type not in _TASK_BUDGET_WEIGHTS:
        return dict(base_budgets)

    weights = _TASK_BUDGET_WEIGHTS[task_type]

    # 应用权重
    adjusted: dict[str, int] = {}
    for dim, base in base_budgets.items():
        w = weights.get(dim, 1.0)
        adjusted[dim] = int(base * w)

    # 归一化：确保总和不超过 total_budget
    raw_total = sum(adjusted.values())
    if raw_total > total_budget:
        scale = total_budget / raw_total
        adjusted = {dim: max(40, int(v * scale)) for dim, v in adjusted.items()}

    return adjusted


def _infer_task_type(task_hint: str) -> str:
    """从 task_hint 推断任务类型。"""
    hint_lower = task_hint.lower()

    if any(kw in hint_lower for kw in ["代码", "修改", "实现", "添加", "重构", "code", "implement", "refactor"]):
        return "code_change"
    if any(kw in hint_lower for kw in ["排查", "debug", "bug", "修复", "fix", "troubleshoot"]):
        return "debug"
    if any(kw in hint_lower for kw in ["文档", "doc", "readme", "adr", "ssot", "说明"]):
        return "documentation"
    if any(kw in hint_lower for kw in ["ui", "界面", "组件", "样式", "css", "前端", "frontend"]):
        return "ui_design"
    if any(kw in hint_lower for kw in ["部署", "deploy", "发布", "release", "nginx", "docker"]):
        return "deployment"

    return "general"
