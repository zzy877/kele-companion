"""轻量文本工具：中文/英文混排的关键词检索与相似度，纯标准库。"""

from __future__ import annotations

import re
from collections import Counter

STOPWORDS = {
    "的", "了", "是", "我", "你", "他", "她", "它", "我们", "你们", "他们",
    "在", "有", "和", "与", "就", "都", "也", "还", "又", "被", "把", "给",
    "对", "从", "到", "而", "并", "但", "很", "太", "更", "最", "一个", "这个",
    "那个", "什么", "怎么", "如果", "因为", "所以", "然后", "可以", "自己",
    "a", "an", "the", "is", "are", "was", "were", "be", "to", "of", "and",
    "or", "in", "on", "at", "for", "with", "it", "this", "that", "i", "you",
}

_CJK = r"\u4e00-\u9fff"
_TOKEN_RE = re.compile(rf"[{_CJK}]+|[A-Za-z][A-Za-z0-9_'-]*|\d+(?:\.\d+)?")
_SPACE_RE = re.compile(r"\s+")


def tokenize(text: str) -> list[str]:
    """中文切二元字组 + 英文数字按词，够用且无需分词库。"""
    tokens: list[str] = []
    for chunk in _TOKEN_RE.findall(text or ""):
        if chunk and chunk[0].isascii():
            tokens.append(chunk.lower())
        else:
            if len(chunk) == 1:
                tokens.append(chunk)
            else:
                tokens.extend(chunk[i:i + 2] for i in range(len(chunk) - 1))
    return [t for t in tokens if t not in STOPWORDS]


def keywords(text: str, limit: int = 12) -> list[str]:
    counts = Counter(tokenize(text))
    return [tok for tok, _ in counts.most_common(limit)]


def similarity(a: str, b: str) -> float:
    """带权重的 Jaccard 相似度，用于记忆去重。"""
    sa, sb = set(tokenize(a)), set(tokenize(b))
    if not sa or not sb:
        return 0.0
    inter = len(sa & sb)
    union = len(sa | sb)
    if not union:
        return 0.0
    jaccard = inter / union
    containment = inter / min(len(sa), len(sb))
    return round(max(jaccard, containment * 0.9), 4)


def normalize(text: str) -> str:
    text = _SPACE_RE.sub(" ", (text or "").strip().lower())
    return text.strip("。，！？、,.!?;；:：\"'` ")


def norm_key(mem_type: str, content: str) -> str:
    """归一化指纹：把"叫/的名字是"这类等价说法压成同一个键，用于强去重。"""
    text = normalize(content)
    for noise in ("。", "，", "、", "！", "？", ".", ",", "!", "?", "；", ";"):
        text = text.replace(noise, "")
    # 只规范句首的主语和姓名说法，不能删掉事实内部的字。
    # 例如「吉他」「他的朋友」「我的朋友」都包含有意义的「他/我」。
    text = re.sub(r"^(?:用户|对方|本人|我|他|她)(?:的)?", "", text)
    if mem_type == "profile":
        text = re.sub(r"^(?:的名字是|的名字叫|名字是|名字叫|叫做|叫)", "", text)
    # 11 点、22 岁、哈哈等有意义的重复不能被压成 1 点、2 岁、哈。
    text = re.sub(r"([嗯哦啊])\1+", r"\1", text)
    return f"{mem_type}::{text}"[:200]


def dedup_key(mem_type: str, content: str) -> str:
    return f"{mem_type}::{normalize(content)}"[:300]


def clip(text: str, limit: int = 120, ellipsis: str = "…") -> str:
    text = _SPACE_RE.sub(" ", (text or "").strip())
    if len(text) <= limit:
        return text
    return text[:limit].rstrip() + ellipsis


def strip_markdown_noise(text: str) -> str:
    """去掉明显的 markdown 标记，聊天场景用不上。"""
    text = re.sub(r"^\s*[-*+]\s+", "", text, flags=re.MULTILINE)
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    text = re.sub(r"`(.+?)`", r"\1", text)
    return text.strip()


__all__ = [
    "tokenize", "keywords", "similarity", "normalize",
    "dedup_key", "norm_key", "clip", "strip_markdown_noise",
]
