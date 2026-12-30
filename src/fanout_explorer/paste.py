"""Manual way in: a saved data file, or the searches typed or pasted one per line."""

from __future__ import annotations

import json
import re

from .insight import explain
from .model import Chat, Message, SubQuery
from .readers import ReadError, read_chat

PREFIX = re.compile(r"^(?:searched the web(?: for)?|searching(?: for)?|[-*•\d.)]+)\s*:?\s+", re.I)


def read_text(text: str, platform: str = "", question: str = "") -> Chat:
    text = text.strip().lstrip("\ufeff")
    if not text:
        raise ReadError("Paste the searches or the chat data first.")
    if text.startswith("{"):
        try:
            data = json.loads(text)
        except json.JSONDecodeError as error:
            raise ReadError("This looks like chat data, but part of it is missing.") from error
        if "chat" in data and "messages" in data["chat"]:
            from .model import chat_from_dict

            return chat_from_dict(data["chat"])
        return read_chat(data, platform)
    lines = [PREFIX.sub("", line.strip()).strip(" \"'“”") for line in text.splitlines()]
    lines = [line for line in dict.fromkeys(lines) if line and line.lower() != "searched the web"]
    message = Message(1, question.strip(), [SubQuery(line) for line in lines[:200]])
    chat = Chat(platform or "pasted", question.strip() or "Pasted searches", "", [message])
    explain(chat)
    return chat
