"""The one shape every chatbot is translated into."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field


def _text(value: object) -> str:
    """Chat data comes from outside. Anything that is not text or a number becomes empty."""
    return str(value) if isinstance(value, (str, int, float)) else ""


@dataclass
class SubQuery:
    text: str
    step: int = 1  # which round of searching inside the message
    agent: str = ""  # Grok can search with several agents at once
    where: str = "web"
    language: str = ""
    added: list[str] = field(default_factory=list)  # words the user never typed
    tags: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.text, self.agent, self.where = _text(self.text), _text(self.agent), _text(self.where)
        self.step, self.language = int(self.step), _text(self.language)
        self.added = [_text(word) for word in self.added]
        self.tags = [_text(tag) for tag in self.tags]


RANK = {"found": 0, "opened": 1, "cited": 2}


@dataclass
class Source:
    """A page the chatbot met while answering."""

    url: str
    title: str = ""
    status: str = "found"  # found in the results, opened, or cited in the answer
    queries: list[str] = field(default_factory=list)  # the sub-queries that led to it, when known

    def __post_init__(self) -> None:
        self.url, self.title = _text(self.url).strip(), " ".join(_text(self.title).split())
        if not self.url.lower().startswith(("http://", "https://")):
            raise ValueError("A page address must start with http or https.")
        self.status = self.status if self.status in RANK else "found"
        self.queries = [_text(query) for query in self.queries]

    @property
    def site(self) -> str:
        host = re.match(r"https?://(?:[^/@]*@)?([^/:?#]*)", self.url, re.IGNORECASE)
        return host.group(1).lower().removeprefix("www.") if host else ""


@dataclass
class Message:
    number: int
    text: str
    searches: list[SubQuery] = field(default_factory=list)
    sources: list[Source] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.number, self.text = int(self.number), _text(self.text)

    @property
    def silent(self) -> str:
        """What to say when there is no search under this message."""
        if self.searches:
            return ""
        if self.sources:
            return "The answer lists web sources, but no search could be read."
        return "No search found. The chatbot probably answered from memory."


@dataclass
class Chat:
    platform: str
    title: str = ""
    url: str = ""
    messages: list[Message] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    details: str = ""  # what the add-on saw when it found no searches, for a bug report

    def __post_init__(self) -> None:
        self.platform, self.title, self.url = map(_text, (self.platform, self.title, self.url))

    @property
    def total(self) -> int:
        return sum(len(message.searches) for message in self.messages)

    def as_dict(self) -> dict:
        data = {**asdict(self), "total": self.total}
        for item, message in zip(data["messages"], self.messages, strict=True):
            item["silent"] = message.silent
            for source, page in zip(item["sources"], message.sources, strict=True):
                source["site"] = page.site
        return data


def chat_from_dict(data: dict) -> Chat:
    """Rebuild a chat that was saved with as_dict()."""
    messages = [
        Message(
            number=item["number"],
            text=item["text"],
            searches=[SubQuery(**query) for query in item.get("searches", [])],
            sources=[
                Source(**{key: value for key, value in source.items() if key != "site"})
                for source in item.get("sources", [])
            ],
        )
        for item in data.get("messages", [])
    ]
    return Chat(
        platform=data["platform"],
        title=data.get("title", ""),
        url=data.get("url", ""),
        messages=messages,
        warnings=list(data.get("warnings", [])),
        details=str(data.get("details") or ""),
    )
