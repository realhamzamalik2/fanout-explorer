"""Translate what each chatbot sends to its own web page into one common shape.

Every reader takes the JSON that the site itself loads for a chat. No reader makes requests.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterator
from typing import Any

from .insight import explain
from .model import RANK, Chat, Message, Source, SubQuery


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


def _source(
    message: Message, url: Any, title: Any = "", status: str = "found", queries: Any = ()
) -> None:
    """Add a page once. Later mentions can raise its status or name more sub-queries."""
    if not isinstance(url, str) or not url.startswith(("http://", "https://")):
        return
    url = re.sub(r"[?&]utm_source=(?:chatgpt|openai)(?:\.com)?(?=#|$)", "", url)
    url = re.sub(r"#\d+$", "", url)  # DeepSeek numbers the parts of a page
    page = next((item for item in message.sources if item.url == url), None)
    if page is None:
        page = Source(url)
        message.sources.append(page)
    page.title = page.title or (" ".join(title.split()) if isinstance(title, str) else "")
    if RANK[status] > RANK[page.status]:
        page.status = status
    for query in queries:
        query = re.sub(r"\s+", " ", query).strip() if isinstance(query, str) else ""
        if query and query not in page.queries:
            page.queries.append(query)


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
        for reference in meta.get("content_references") or []:
            if re.match(r"grouped_webpages|webpage|url|sources_footnote", str(reference["type"])):
                for node in _walk(reference):
                    _source(current, node.get("url"), node.get("title"), "cited")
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
        listed: list[Any] = []  # the numbered pages, so that [2] in the answer is the second
        answer = ""
        for node in _walk(entry.get("blocks") or []):
            if isinstance(node.get("web_result_block"), dict):
                listed = node["web_result_block"].get("web_results") or listed
            if str(node.get("intended_usage")).startswith("ask_text"):
                answer += str((node.get("markdown_block") or {}).get("answer") or "")
            payload = node.get("queries_payload") or node.get("search_web_content")
            if isinstance(payload, dict) and payload.get("queries"):
                step += 1
                for query in payload["queries"]:
                    _add(message, query.get("query") if isinstance(query, dict) else query, step)
            if "url" in node and ("snippet" in node or "name" in node):
                _source(message, node["url"], node.get("name"))
        for number in sorted({int(found) for found in re.findall(r"\[(\d{1,3})\]", answer)}):
            if 0 < number <= len(listed):
                page = listed[number - 1]
                _source(message, page.get("url"), page.get("name"), "cited")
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
        asked: dict[Any, str] = {}  # search number: its sub-query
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
                    asked[card.get("toolUsageCardId")] = query
                if tool == "browsePage" and isinstance(call, dict):
                    _source(current, (call.get("args") or {}).get("url"), "", "opened")
        for node in _walk(response):
            result = node.get("toolResult")
            if isinstance(result, dict) and isinstance(result.get("webSearch"), dict):
                query = asked.get(result.get("toolCallId"))
                for page in result["webSearch"].get("webpages") or []:
                    _source(current, page.get("url"), page.get("title"), "found", [query])
            if isinstance(node.get("renderCitation"), dict):
                _source(current, node["renderCitation"].get("url"), "", "cited")
            for page in node.get("results") or node.get("webSearchResults") or []:
                if isinstance(page, dict):
                    _source(current, page.get("url"), page.get("title"))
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
        opened: dict[Any, Any] = {}  # fragment number: the page it opened
        for fragment in fragments:
            queries = fragment.get("queries") or []
            if queries:
                step += 1
            for query in queries:
                _add(current, query.get("query") if isinstance(query, dict) else query, step)
            texts = [query.get("query") if isinstance(query, dict) else query for query in queries]
            for result in fragment.get("results") or []:
                places = result.get("query_indexes") or []
                led = [texts[place] for place in places if 0 <= place < len(texts)]
                _source(current, result.get("url"), result.get("title"), "found", led)
            if fragment.get("type") == "TOOL_OPEN" and isinstance(fragment.get("result"), dict):
                page = opened[fragment.get("id")] = fragment["result"]
                _source(current, page.get("url"), page.get("title"), "opened")
        for fragment in fragments:
            if fragment.get("type") != "RESPONSE":
                continue
            for reference in fragment.get("references") or []:
                page = opened.get(reference.get("id")) or {}
                for url in reference.get("urls") or [page.get("url")]:
                    _source(current, url, "", "cited")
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
    except (LookupError, AttributeError, TypeError, ValueError, RecursionError) as error:
        raise ReadError(f"The {platform} data has a layout I do not know yet.") from error
    chat.url = url
    if not any(message.text or message.searches for message in chat.messages):
        raise ReadError("No messages found. Is the chat empty, or are you signed out?")
    explain(chat)
    return chat
