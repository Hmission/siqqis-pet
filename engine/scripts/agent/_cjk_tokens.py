"""共享 CJK 分词器（W11）。

从 qoder_memory_bridge._extract_topic_words 抽出，单源复用：
CJK 连续段拆单字＋双字滑窗，ASCII 按词切，停用词过滤。
bridge（D4 冲突检测）与 nine_d_memory_store（检索 query 切词）共用，不引 jieba。
"""
from __future__ import annotations


def _is_cjk(ch: str) -> bool:
    return '\u4e00' <= ch <= '\u9fff' or '\u3400' <= ch <= '\u4dbf'


def cjk_query_terms(text: str) -> tuple[list[str], list[str]]:
    """检索判据：CJK 连续段按非重叠二字项切分，ASCII 按词切分。"""
    cjk_terms: list[str] = []
    ascii_words: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if _is_cjk(ch):
            start = i
            while i < n and _is_cjk(text[i]):
                i += 1
            segment = text[start:i]
            cjk_terms.extend(segment[j:j + 2] for j in range(0, len(segment), 2))
        elif ch.isascii() and ch.isalnum():
            start = i
            while i < n and text[i].isascii() and text[i].isalnum():
                i += 1
            ascii_words.append(text[start:i].lower())
        else:
            i += 1
    return cjk_terms, ascii_words



def cjk_topic_words(text: str, stopwords: frozenset | set = frozenset()) -> list[str]:
    """提取话题词：CJK 单字＋双字滑窗，ASCII 词，停用词过滤。"""
    words: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if _is_cjk(ch):
            start = i
            while i < n and _is_cjk(text[i]):
                i += 1
            segment = text[start:i]
            for j in range(len(segment)):
                if segment[j] not in stopwords:
                    words.append(segment[j])
                if j + 1 < len(segment):
                    bigram = segment[j:j + 2]
                    if not any(c in stopwords for c in bigram):
                        words.append(bigram)
        elif ch.isalpha():
            start = i
            while i < n and text[i].isalpha():
                i += 1
            word = text[start:i].lower()
            if word not in stopwords:
                words.append(word)
        else:
            i += 1
    return words
