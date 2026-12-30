"""Does a page answer a sub-query? A calibrated word match, not a guess.

Chatbots often pack many topics into one search ("trails subway winter duration official").
A short sub-query must be answered by one passage. A longer one may use the best two or three.
The weights come from benchmarks/calibrate.py, which removes the paragraphs that hold the
answers and checks that the score drops.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from urllib.parse import unquote, urlsplit

from .insight import LANGUAGES, language
from .lang import HANGUL, WORD, terms
from .passages import Page, Passage

WEIGHTS = (11.39, -6.56)  # weight for the share of words found, offset
ANSWERED = 0.65
MISSING = 0.35
# Words that say where to look, not what the page should say.
HINTS = set(
    [
        "official",
        "sit",
        "gov",
        "pdf",
        "www",
        "com",
        "kr",
        "reddit",
        "wikipedia",
        "best",
        "top",
        "near",
        "good",
        "공식",
        "안내",
        "공지",
        "추천",
        "홈페이지",
        "사이트",
    ]
)


@dataclass
class Match:
    query: str
    status: str  # answered, weak, missing, language
    score: float
    passage: str = ""
    heading: str = ""
    found: list[str] = field(default_factory=list)
    absent: list[str] = field(default_factory=list)
    note: str = ""


@dataclass
class PageReport:
    url: str
    title: str
    words: int
    language: str
    matches: list[Match]
    note: str = ""

    @property
    def answered(self) -> int:
        return sum(match.status == "answered" for match in self.matches)

    @property
    def score(self) -> int:
        """Answered counts 1, weak counts a half."""
        if not self.matches:
            return 0
        weak = sum(match.status == "weak" for match in self.matches)
        return round(100 * (self.answered + weak / 2) / len(self.matches))

    def as_dict(self) -> dict:
        return {**asdict(self), "answered": self.answered, "score": self.score}


class Lookup:
    """Word lookup for one passage, read together with its heading and the page title."""

    def __init__(self, passage: Passage, title: str = ""):
        self.text = f"{title}. {passage.with_heading}"
        self.terms = set(terms(self.text))
        self.korean = [word for word in self.terms if HANGUL.search(word) and len(word) >= 2]

    def has(self, word: str) -> bool:
        if word in self.terms:
            return True
        if len(word) < 2 or not HANGUL.search(word):
            return False
        # Korean joins words: "겨울" sits inside "겨울철", and the other way round.
        if word in self.text:
            return True
        return any(word.startswith(term) and len(term) >= 0.6 * len(word) for term in self.korean)


def passages_allowed(words: int) -> int:
    return 1 if words <= 8 else 2 if words <= 16 else 3


def pick(words: list[str], lookups: list[Lookup]) -> tuple[list[int], set[str]]:
    """The passages that together hold the most words, best first."""
    hits = [{word for word in words if lookup.has(word)} for lookup in lookups]
    chosen: list[int] = []
    covered: set[str] = set()
    for _ in range(passages_allowed(len(words))):
        best = max(range(len(hits)), key=lambda i: len(hits[i] - covered))
        if not hits[best] - covered:
            break
        chosen.append(best)
        covered |= hits[best]
    return chosen, covered


def chance(share: float) -> float:
    """Chance (0 to 1) that the page answers, from the share of words found."""
    return 1 / (1 + math.exp(-(WEIGHTS[0] * share + WEIGHTS[1])))


def content_words(query: str) -> dict[str, str]:
    """Stem of each word that matters, with the word as it was written."""
    found: dict[str, str] = {}
    for word in WORD.findall(query):
        for stem in terms(word):
            if stem not in HINTS:
                found.setdefault(stem, word)
    return found


def _status(score: float) -> str:
    return "answered" if score >= ANSWERED else "weak" if score >= MISSING else "missing"


def check_page(page: Page, queries: list[str]) -> PageReport:
    """Score every sub-query against one page."""
    body = " ".join(passage.text for passage in page.passages)[:6000]
    page_language = language(body) if body else "en"
    report = PageReport(page.url, page.title, page.words, page_language, [], page.note)
    lookups = [Lookup(passage, page.title) for passage in page.passages]
    for query in queries:
        written = content_words(query)
        words = list(written)
        if not lookups or not words:
            report.matches.append(Match(query, "missing", 0.0, absent=list(written.values())))
            continue
        chosen, covered = pick(words, lookups)
        score = chance(len(covered) / len(words))
        match = Match(
            query,
            _status(score),
            round(score, 3),
            found=[written[word] for word in words if word in covered],
            absent=[written[word] for word in words if word not in covered],
        )
        if chosen:
            first = page.passages[chosen[0]]
            # The title and heading count for the score, but a passage is only worth showing
            # when its own text holds some of the words.
            own = Lookup(Passage(first.text))
            if match.status != "missing" or sum(own.has(word) for word in words) >= 2:
                match.passage, match.heading = first.text[:400], first.heading
        asked = language(query)
        if asked != page_language and match.status != "answered":
            match.status = "language"
            match.note = (
                f"The chatbot searched in {LANGUAGES[asked]}. "
                f"This page is in {LANGUAGES[page_language]}."
            )
        report.matches.append(match)
    return report


def seen_by_chatbot(url: str, sources: list[str]) -> str:
    """'page' when the chatbot was shown this page, 'site' for another page of the same site."""

    def split(link: str) -> tuple[str, str]:
        parts = urlsplit(link if "://" in link else "https://" + link)
        return (parts.hostname or "").removeprefix("www."), unquote(parts.path).rstrip("/")

    target = split(url)
    pairs = [split(source) for source in sources]
    if target in pairs:
        return "page"
    return "site" if any(host == target[0] for host, _ in pairs) else ""
