"""The one shape every chatbot is translated into."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field


@dataclass
class SubQuery:
    text: str
    step: int = 1  # which round of searching inside the message
    agent: str = ""  # Grok can search with several agents at once
    where: str = "web"
    language: str = ""
    added: list[str] = field(default_factory=list)  # words the user never typed
    tags: list[str] = field(default_factory=list)


@dataclass
class Source:
    url: str
    title: str = ""


@dataclass
class Message:
    number: int
    text: str
    searches: list[SubQuery] = field(default_factory=list)
    sources: list[Source] = field(default_factory=list)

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

    @property
    def total(self) -> int:
        return sum(len(message.searches) for message in self.messages)

    def as_dict(self) -> dict:
        data = {**asdict(self), "total": self.total}
        for item, message in zip(data["messages"], self.messages, strict=True):
            item["silent"] = message.silent
        return data


def chat_from_dict(data: dict) -> Chat:
    """Rebuild a chat that was saved with as_dict()."""
    messages = [
        Message(
            number=item["number"],
            text=item["text"],
            searches=[SubQuery(**query) for query in item.get("searches", [])],
            sources=[Source(**source) for source in item.get("sources", [])],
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
