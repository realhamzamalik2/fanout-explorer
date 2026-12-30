"""Translate what each chatbot sends to its own web page into one common shape.

Every reader takes the JSON that the site itself loads for a chat. No reader makes requests.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterator
from typing import Any

from .insight import explain
from .model import Chat, Message, Source, SubQuery


class ReadError(ValueError):
    """The data does not look like a chat from this platform."""


def _walk(node: Any) -> Iterator[dict]:
    """Every dictionary inside a nested structure, in reading order."""
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from _walk(value)
    elif isinstance(node, list):
        for value in node:
            yield from _walk(value)


def _add(message: Message, text: Any, step: int = 1, agent: str = "", where: str = "web") -> None:
    if not isinstance(text, str):
        return
    text = re.sub(r"\s+", " ", text).strip()
    known = any(q.text == text and q.where == where for q in message.searches)
    if text and not known:
        message.searches.append(SubQuery(text, step, agent, where))


def _source(message: Message, url: Any, title: Any = "") -> None:
    if not isinstance(url, str) or not url.startswith("http"):
        return
    url = re.sub(r"[?&]utm_source=chatgpt\.com$", "", url)
    if all(item.url != url for item in message.sources):
        message.sources.append(Source(url, title if isinstance(title, str) else ""))


# ChatGPT -------------------------------------------------------------------------------------


def _chatgpt_messages(data: dict) -> list[dict]:
    if isinstance(data.get("messages"), list):
        return [item for item in data["messages"] if isinstance(item, dict)]
    mapping = data.get("mapping")
    if not isinstance(mapping, dict):
        raise ReadError("No messages found in the ChatGPT data.")
    # Older layout: a tree. Follow the branch that is on screen, from its end to the start.
    path, node = [], data.get("current_node")
    while node in mapping and len(path) <= len(mapping):
        path.append(mapping[node].get("message"))
        node = mapping[node].get("parent")
    if not path:
        path = [item.get("message") for item in reversed(mapping.values())]
    return [item for item in reversed(path) if item]


def read_chatgpt(data: dict) -> Chat:
    chat = Chat("chatgpt", data.get("title") or "")
    current: Message | None = None
    step = 0
    for item in _chatgpt_messages(data):
        role = (item.get("author") or {}).get("role")
        meta = item.get("metadata") or {}
        content = item.get("content") or {}
        if role == "user" and not meta.get("is_visually_hidden_from_conversation"):
            parts = [part for part in content.get("parts") or [] if isinstance(part, str)]
            # The "Web search" button writes its own name in front of what the user typed.
            typed = re.sub(r"^@?Web search\s+", "", " ".join(parts).strip())
            current = Message(len(chat.messages) + 1, typed)
            chat.messages.append(current)
            step = 0
            continue
        if current is None:
            continue
        queries = (meta.get("search_model_queries") or {}).get("queries") or []
        if queries:
            step += 1
        for query in queries:
            _add(current, query, step)
        for group in meta.get("search_result_groups") or []:
            for entry in (group or {}).get("entries") or []:
                _source(current, entry.get("url"), entry.get("title"))
    if (data.get("page_info") or {}).get("has_previous_page"):
        chat.warnings.append(
            "This chat is long and ChatGPT sent only its latest part. Earlier messages are missing."
        )
    return chat


# Perplexity ----------------------------------------------------------------------------------


def read_perplexity(data: dict) -> Chat:
    entries = data.get("entries")
    if not isinstance(entries, list):
        raise ReadError("No entries found in the Perplexity data.")
    chat = Chat("perplexity")
    for entry in entries:
        title = entry.get("thread_title")
        chat.title = chat.title or (title if isinstance(title, str) else "")
        message = Message(len(chat.messages) + 1, entry.get("query_str") or "")
        step = 0
        for node in _walk(entry.get("blocks") or []):
            payload = node.get("queries_payload") or node.get("search_web_content")
            if isinstance(payload, dict) and payload.get("queries"):
                step += 1
                for query in payload["queries"]:
                    _add(message, query.get("query") if isinstance(query, dict) else query, step)
            if "url" in node and ("snippet" in node or "name" in node):
                _source(message, node["url"], node.get("name"))
        chat.messages.append(message)
    return chat


# Grok ----------------------------------------------------------------------------------------


def _grok_text(response: dict) -> str:
    pieces = [((c.get("text") or {}).get("text") or "") for c in response.get("inputChunks") or []]
    return (response.get("message") or "".join(pieces)).strip()


def read_grok(data: dict) -> Chat:
    responses = data.get("responses")
    if not isinstance(responses, list):
        raise ReadError("No responses found in the Grok data.")
    chat = Chat("grok", (data.get("conversation") or {}).get("title") or "")
    current: Message | None = None
    for response in responses:
        if str(response.get("sender")).lower() == "human":
            current = Message(len(chat.messages) + 1, _grok_text(response))
            chat.messages.append(current)
            continue
        if current is None:
            continue
        steps: dict[tuple, int] = {}
        for node in _walk(response):
            card = node.get("toolUsageCard")
            if not isinstance(card, dict):
                continue
            meta = node.get("metadata") or {}
            agent = meta.get("rolloutId") or ""
            key = (agent, meta.get("stepId"))
            for tool, call in card.items():
                query = ((call.get("args") or {}) if isinstance(call, dict) else {}).get("query")
                if query and "search" in tool.lower():
                    if key not in steps:
                        steps[key] = 1 + sum(1 for known in steps if known[0] == agent)
                    where = "X" if tool.lower().startswith("x") else "web"
                    _add(current, query, steps[key], agent, where)
        for node in _walk(response):
            for result in node.get("results") or node.get("webSearchResults") or []:
                if isinstance(result, dict):
                    _source(current, result.get("url"), result.get("title"))
    return chat


# DeepSeek ------------------------------------------------------------------------------------


def read_deepseek(data: dict) -> Chat:
    body = (data.get("data") or {}).get("biz_data") or data
    messages = body.get("messages") or body.get("chat_messages")
    if not isinstance(messages, list):
        raise ReadError("No messages found in the DeepSeek data.")
    title = body.get("title") or (body.get("chat_session") or {}).get("title") or ""
    chat = Chat("deepseek", title)
    current: Message | None = None
    for item in messages:
        fragments = item.get("fragments") or []
        if str(item.get("role")).upper() == "USER":
            text = " ".join(str(f.get("content") or "") for f in fragments) or item.get("content")
            current = Message(len(chat.messages) + 1, (text or "").strip())
            chat.messages.append(current)
            continue
        if current is None:
            continue
        step = 0
        for fragment in fragments:
            queries = fragment.get("queries") or []
            if queries:
                step += 1
            for query in queries:
                _add(current, query.get("query") if isinstance(query, dict) else query, step)
            for result in fragment.get("results") or []:
                _source(current, result.get("url"), result.get("title"))
    return chat


# Claude --------------------------------------------------------------------------------------


def read_claude(data: dict) -> Chat:
    """Claude lists its searches on the page, so the add-on sends the visible rows."""
    rows = data.get("rows")
    if not isinstance(rows, list):
        raise ReadError("No messages found on the Claude page.")
    chat = Chat("claude", data.get("title") or "")
    current: Message | None = None
    for row in rows:
        if row.get("role") == "user":
            current = Message(len(chat.messages) + 1, (row.get("text") or "").strip())
            chat.messages.append(current)
        elif current is not None:
            for number, query in enumerate(row.get("queries") or [], start=1):
                _add(current, query, number)
            for source in row.get("sources") or []:
                _source(current, source.get("url"), source.get("title"))
    expected = data.get("expected")
    if isinstance(expected, int) and expected > len(rows):
        chat.warnings.append(f"Only {len(rows)} of {expected} messages could be read.")
    if chat.messages and not chat.total:
        chat.warnings.append(
            "No searches were found on this Claude page. If Claude did search, check that its "
            "language is English, or paste the searches by hand."
        )
        chat.details = str(data.get("details") or "")
    return chat


READERS: dict[str, Callable[[dict], Chat]] = {
    "chatgpt": read_chatgpt,
    "claude": read_claude,
    "perplexity": read_perplexity,
    "grok": read_grok,
    "deepseek": read_deepseek,
}


def guess_platform(data: dict) -> str:
    """Tell which chatbot a saved file came from."""
    if "entries" in data:
        return "perplexity"
    if "responses" in data:
        return "grok"
    if "rows" in data:
        return "claude"
    if "mapping" in data or "page_info" in data or "conversation_id" in data:
        return "chatgpt"
    if "biz_data" in json.dumps(data)[:400] or "chat_messages" in data:
        return "deepseek"
    raise ReadError("I do not recognise this file. Save the chat data from a supported chatbot.")


def read_chat(data: Any, platform: str = "", url: str = "") -> Chat:
    """Read one chat and explain each sub-query."""
    if not isinstance(data, dict):
        raise ReadError("The chat data is empty or not in the expected form.")
    platform = platform or guess_platform(data)
    if platform not in READERS:
        raise ReadError(f"Unknown platform: {platform}")
    try:
        chat = READERS[platform](data)
    except ReadError:
        raise
    except (AttributeError, TypeError, KeyError, ValueError, RecursionError) as error:
        raise ReadError(f"The {platform} data has a layout I do not know yet.") from error
    chat.url = url
    if not any(message.text or message.searches for message in chat.messages):
        raise ReadError("No messages found. Is the chat empty, or are you signed out?")
    explain(chat)
    return chat
