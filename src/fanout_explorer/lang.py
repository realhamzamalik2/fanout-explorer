"""Small language helpers for English and Korean."""

from __future__ import annotations

import re

HANGUL = re.compile(r"[가-힣]")
WORD = re.compile(r"[A-Za-z0-9]+(?:['.][A-Za-z0-9]+)*|[가-힣]+")

STOP_EN = set(
    [
        "a",
        "an",
        "the",
        "and",
        "or",
        "of",
        "to",
        "in",
        "on",
        "at",
        "for",
        "from",
        "by",
        "with",
        "as",
        "is",
        "are",
        "was",
        "were",
        "be",
        "been",
        "being",
        "do",
        "does",
        "did",
        "how",
        "what",
        "which",
        "who",
        "whom",
        "whose",
        "when",
        "where",
        "why",
        "can",
        "could",
        "should",
        "would",
        "will",
        "may",
        "might",
        "must",
        "it",
        "its",
        "this",
        "that",
        "these",
        "those",
        "there",
        "their",
        "they",
        "he",
        "she",
        "his",
        "her",
        "him",
        "you",
        "your",
        "i",
        "my",
        "me",
        "we",
        "our",
        "us",
        "if",
        "than",
        "then",
        "so",
        "not",
        "no",
        "any",
        "some",
        "all",
        "more",
        "most",
        "much",
        "many",
        "about",
        "into",
        "over",
        "under",
        "between",
        "after",
        "before",
        "during",
        "while",
        "also",
        "have",
        "has",
        "had",
        "get",
        "s",
        "t",
        "vs",
        "versus",
    ]
)
STOP_KO = set(
    [
        "무엇",
        "무엇인가요",
        "어떤",
        "어떻게",
        "언제",
        "어디",
        "누구",
        "왜",
        "얼마",
        "얼마나",
        "몇",
        "하나요",
        "있나요",
        "되나요",
        "인가요",
        "이란",
        "있는",
        "하는",
        "되는",
        "해야",
        "대한",
        "위한",
        "위해",
        "및",
        "등",
        "그",
        "이",
        "저",
        "것",
        "수",
        "때",
        "중",
        "더",
        "가장",
        "해야",
        "하나",
        "좋은",
        "좋나요",
        "무슨",
        "어느",
        "뭔가요",
        "뭐가",
        "할까요",
        "될까요",
        "있을까요",
    ]
)
# Longest first, so that "에서는" is removed before "는".
PARTICLES = sorted(
    [
        "에서는",
        "으로는",
        "에게서",
        "이라고",
        "라고",
        "에서",
        "에게",
        "으로",
        "까지",
        "부터",
        "보다",
        "처럼",
        "마다",
        "이나",
        "이란",
        "란",
        "에는",
        "와는",
        "과는",
        "은",
        "는",
        "이",
        "가",
        "을",
        "를",
        "의",
        "에",
        "로",
        "와",
        "과",
        "도",
        "만",
        "나",
    ],
    key=len,
    reverse=True,
)


def detect(text: str) -> str:
    """'ko' when at least a fifth of the letters are Hangul, otherwise 'en'."""
    hangul = len(HANGUL.findall(text))
    latin = len(re.findall(r"[A-Za-z]", text))
    return "ko" if hangul and hangul >= 0.2 * (hangul + latin) else "en"


def _stem_en(word: str) -> str:
    """hiking, hikes and hike all become hik. Simple on purpose."""
    word = word.lower().removesuffix("'s")
    for ending, swap in (("ies", "y"), ("sses", "ss"), ("ing", ""), ("ed", ""), ("s", "")):
        if word.endswith(ending) and len(word) - len(ending) >= 3 and not word.endswith("ss"):
            word = word[: -len(ending)] + swap
            if ending in ("ing", "ed") and word[-1] == word[-2] and word[-1] not in "ls":
                word = word[:-1]
            break
    return word[:-1] if len(word) >= 4 and word.endswith("e") else word


def _stem_ko(word: str) -> str:
    for particle in PARTICLES:
        if word.endswith(particle) and len(word) - len(particle) >= 2:
            return word[: -len(particle)]
    return word


def terms(text: str) -> list[str]:
    """Content words, lightly stemmed. Korean words lose their particle."""
    found = []
    for word in WORD.findall(text):
        if HANGUL.match(word):
            stem = _stem_ko(word)
            if word not in STOP_KO and stem not in STOP_KO:
                found.append(stem)
        elif word.lower() not in STOP_EN:
            found.append(_stem_en(word))
    return found


def size(text: str) -> int:
    """Rough length in words. Three Hangul syllables count as one word."""
    latin = len(re.findall(r"[A-Za-z0-9]+", text))
    return latin + round(len(HANGUL.findall(text)) / 3)


def sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?。])\s+(?=[\"'“‘(A-Z0-9가-힣])", text.strip())
    return [part for part in parts if part]
