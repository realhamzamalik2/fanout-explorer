"""What did the chatbot change? Compare each sub-query with what the user typed."""

from __future__ import annotations

import re

from .lang import HANGUL, WORD, detect, terms
from .model import Chat

YEAR = re.compile(r"(?<![A-Za-z0-9])(?:19|20)\d{2}(?![A-Za-z0-9])")
KANA = re.compile(r"[\u3040-\u30ff]")
JAPANESE_KANJI = re.compile(r"[薬覧価売円気実続総広検選]")
HAN = re.compile(r"[\u4e00-\u9fff]")
LANGUAGES = {"en": "English", "ko": "Korean", "ja": "Japanese", "zh": "Chinese"}
INTENTS = (
    ("comparison", r"\b(vs|versus|compar\w*|alternatives?|difference)\b|비교|차이|대안|对比|比較"),
    ("reviews", r"\b(reviews?|tested|testing|ratings?|reddit|opinions?)\b|후기|리뷰|평가|评测"),
    ("price", r"\b(prices?|pricing|costs?|cheap\w*|budget|deals?)\b|가격|비용|저렴|최저가|价格"),
    ("best list", r"\b(best|top|recommend\w*)\b|추천|순위|推荐|おすすめ"),
    ("how-to", r"\b(how to|guide|tutorial|steps)\b|방법|가이드|教程"),
)


def language(text: str) -> str:
    """'en', 'ko', 'ja' or 'zh' for short search text."""
    if detect(text) == "ko":
        return "ko"
    han, words = len(HAN.findall(text)), len(re.findall(r"[A-Za-z]+", text))
    if han + len(KANA.findall(text)) < max(2, words):
        return "en"  # an English text that only names a few things in other scripts
    return "ja" if KANA.search(text) or JAPANESE_KANJI.search(text) else "zh"


def _words(text: str) -> list[str]:
    """Words as written, without the ones that carry no meaning."""
    found = []
    for word in WORD.findall(text) + re.findall(r"[\u3040-\u30ff\u4e00-\u9fff]+", text):
        if terms(word) or not WORD.fullmatch(word):
            found.append(word)
    return found


def _key(word: str) -> str:
    return (terms(word) or [word.lower()])[0]


def _typed_inside(word: str, typed: set[str], typed_text: str) -> bool:
    """Asian languages join words, so "안전" was typed when the message says "안전한가요"."""
    if len(word) < 2 or not (HAN.search(word) or HANGUL.search(word)):
        return False
    if word in typed_text:
        return True
    return any(
        len(part) >= 2 and word.startswith(part) and len(part) >= 0.6 * len(word) for part in typed
    )


def explain(chat: Chat) -> None:
    """Fill in language, added words and tags for every sub-query."""
    typed: set[str] = set()
    typed_text = ""
    for message in chat.messages:
        typed |= {_key(word) for word in _words(message.text)}
        typed_text += " " + message.text
        asked = language(message.text)
        for query in message.searches:
            query.language = language(query.text)
            switched = query.language != asked
            seen: set[str] = set()
            query.added = []
            for word in _words(query.text):
                key = _key(word)
                if (
                    key not in typed
                    and key not in seen
                    and not _typed_inside(key, typed, typed_text)
                ):
                    seen.add(key)
                    query.added.append(word)
            tags = []
            if set(YEAR.findall(query.text)) - set(YEAR.findall(message.text)):
                tags.append("year")
            if switched:
                tags.append(LANGUAGES[query.language])
            for name, pattern in INTENTS:
                in_query = re.search(pattern, query.text, re.IGNORECASE)
                if in_query and not re.search(pattern, message.text, re.IGNORECASE):
                    tags.append(name)
            query.tags = tags
