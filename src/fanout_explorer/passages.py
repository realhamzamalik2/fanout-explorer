"""Turn a web page into passages: short pieces of main text that keep their heading."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from lxml import etree, html

from .lang import sentences, size

TARGET = 110  # words per passage
MIN_TAIL = 25  # a shorter leftover joins the passage before it
BACK_MATTER = re.compile(
    r"^(references|notes|footnotes|citations|sources|external links|see also|further reading|"
    r"bibliography|각주|참고 ?문헌|참고 ?자료|외부 ?링크|같이 ?보기|출처)\W*$",
    re.IGNORECASE,
)


@dataclass
class Passage:
    text: str
    heading: str = ""
    index: int = 0

    @property
    def with_heading(self) -> str:
        return f"{self.heading}. {self.text}" if self.heading else self.text


@dataclass
class Page:
    url: str
    title: str = ""
    passages: list[Passage] = field(default_factory=list)
    headings: list[str] = field(default_factory=list)
    words: int = 0
    note: str = ""


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"\[(?:\d+|edit|편집)\]", "", text or "")).strip()


def _plain(node) -> str:
    return _clean(" ".join(node.itertext()))


def pack(blocks: list[tuple[str, str]], target: int = TARGET) -> list[Passage]:
    """Join (heading, paragraph) blocks into passages. A passage never crosses a heading."""
    passages: list[Passage] = []
    current: list[str] = []
    heading = ""

    def flush() -> None:
        if not current:
            return
        text = " ".join(current)
        tail = size(text) < MIN_TAIL
        if tail and passages and passages[-1].heading == heading:
            passages[-1].text += " " + text
        else:
            passages.append(Passage(text, heading))
        current.clear()

    for block_heading, text in blocks:
        if block_heading != heading:
            flush()
            heading = block_heading
        pieces = sentences(text) if size(text) > target * 1.4 else [text]
        for piece in pieces:
            if current and size(" ".join(current)) + size(piece) > target * 1.2:
                flush()
            current.append(piece)
    flush()
    for number, passage in enumerate(passages):
        passage.index = number
    return passages


def _blocks_trafilatura(source: str, url: str) -> list[tuple[str, str]]:
    import trafilatura

    xml = trafilatura.extract(
        source,
        url=url,
        output_format="xml",
        include_tables=True,
        include_comments=False,
        favor_recall=True,
        deduplicate=False,
    )
    if not xml:
        return []
    main = etree.fromstring(xml.encode()).find("main")
    blocks: list[tuple[str, str]] = []
    heading = ""
    for node in main if main is not None else []:
        if node.tag == "head":
            heading = _plain(node)
        elif node.tag == "list":
            items = [_plain(item) for item in node.iter("item")]
            blocks.append((heading, "; ".join(item for item in items if item)))
        elif node.tag == "table":
            rows = [
                " | ".join(_plain(cell) for cell in row.iter("cell")) for row in node.iter("row")
            ]
            blocks.append((heading, "; ".join(row for row in rows if row.strip(" |"))))
        else:
            blocks.append((heading, _plain(node)))
    return [(head, text) for head, text in blocks if text]


SKIP = {"script", "style", "noscript", "template", "svg", "nav", "footer", "header", "form",
        "aside", "button", "iframe", "dialog"}  # fmt: skip


def _blocks_simple(source: str) -> list[tuple[str, str]]:
    """Plain reading of every heading, paragraph and list item, for pages without an article."""
    tree = html.fromstring(source)
    root = next(iter(tree.xpath("//main|//*[@role='main']")), None)
    root = root if root is not None else tree.find("body")
    if root is None:
        return []
    for bad in root.xpath(".//*"):
        if bad.tag in SKIP and bad.getparent() is not None and bad.tag != "header":
            bad.drop_tree()
    blocks: list[tuple[str, str]] = []
    heading = ""
    for node in root.iter("h1", "h2", "h3", "h4", "p", "li", "td", "dd", "dt", "figcaption"):
        text = _plain(node)
        if not text:
            continue
        if node.tag in ("h1", "h2", "h3", "h4"):
            heading = text
        elif not any(child.tag in ("p", "li") for child in node.iterdescendants()):
            blocks.append((heading, text))
    return blocks


def read_page(source: str, url: str) -> Page:
    """Extract the main content of an HTML page and split it into passages."""
    page = Page(url=url)
    if not source.strip():
        page.note = "The page is empty."
        return page
    tree = html.fromstring(
        source.encode("utf-8", "replace"), parser=html.HTMLParser(encoding="utf-8")
    )
    title = tree.find(".//title")
    page.title = _clean(title.text_content()) if title is not None else ""
    blocks = _blocks_trafilatura(source, url)
    kept = sum(size(text) for _, text in blocks)
    simple = _blocks_simple(source)
    plain = sum(size(text) for _, text in simple)
    fewer_headings = 3 * len({head for head, _ in blocks}) < len({head for head, _ in simple})
    if kept < 0.35 * plain or fewer_headings:
        blocks = simple
    blocks = [(head, text) for head, text in blocks if not BACK_MATTER.match(head)]
    page.passages = pack(blocks)
    page.words = sum(size(passage.text) for passage in page.passages)
    page.headings = list(dict.fromkeys(p.heading for p in page.passages if p.heading))
    if page.words < 40:
        page.note = "Very little text found. The page may need JavaScript to show its content."
    return page
