"""Which chatbots can be read, and what each link looks like."""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlsplit


@dataclass(frozen=True)
class Platform:
    key: str
    name: str
    hosts: tuple[str, ...]
    chat_path: str  # pattern of a link to one chat
    readable: bool = True
    hint: str = ""


PLATFORMS = (
    Platform(
        "chatgpt",
        "ChatGPT",
        ("chatgpt.com", "chat.openai.com"),
        r"^/(?:g/[^/]+/)?c/[\w-]+",
        hint="Use the normal chat link (chatgpt.com/c/...). Share links leave the searches out.",
    ),
    Platform("claude", "Claude", ("claude.ai",), r"^/(?:chat|share)/[\w-]+"),
    Platform(
        "perplexity",
        "Perplexity",
        ("perplexity.ai", "www.perplexity.ai"),
        r"^/(?:search|session|page)/[^/]+",
    ),
    Platform("grok", "Grok", ("grok.com",), r"^/(?:share|c|chat)/[\w-]+"),
    Platform("deepseek", "DeepSeek", ("chat.deepseek.com",), r"^/(?:share/[\w-]+|a/chat/s/[\w-]+)"),
    Platform(
        "gemini",
        "Gemini",
        ("gemini.google.com", "g.co", "share.gemini.google"),
        r"^/",
        readable=False,
        hint="Gemini does not show its searches in the chat, so there is nothing to read yet.",
    ),
    Platform(
        "copilot",
        "Copilot",
        ("copilot.microsoft.com",),
        r"^/",
        readable=False,
        hint="Copilot is not supported yet.",
    ),
    Platform(
        "google",
        "Google AI Mode",
        ("www.google.com", "google.com"),
        r"^/",
        readable=False,
        hint="Google AI Mode hides its sub-queries, so no tool can read them from the page.",
    ),
)
BY_KEY = {platform.key: platform for platform in PLATFORMS}


class LinkError(ValueError):
    """The link cannot be read. The message says what to do instead."""


def check_link(link: str, chosen: str = "") -> tuple[Platform, str]:
    """Return the platform and a clean link, or explain what is wrong with it."""
    link = link.strip()
    if not link:
        raise LinkError("Paste a chat link first.")
    if not re.match(r"^https?://", link, re.IGNORECASE):
        link = "https://" + link
    try:
        parts = urlsplit(link)
    except ValueError as error:
        raise LinkError("This is not a complete link. Copy it from the address bar.") from error
    host = (parts.hostname or "").lower()
    found = next((item for item in PLATFORMS if host in item.hosts), None)
    if found is None:
        names = ", ".join(item.name for item in PLATFORMS if item.readable)
        raise LinkError(f"This link is not from a chatbot I can read. Supported: {names}.")
    if chosen and chosen != found.key and chosen in BY_KEY:
        raise LinkError(f"This is a {found.name} link, but {BY_KEY[chosen].name} is selected.")
    if not found.readable:
        raise LinkError(found.hint)
    if found.key == "chatgpt" and parts.path.startswith("/share/"):
        raise LinkError(
            "ChatGPT share links leave the searches out. Open the chat yourself and paste the "
            "normal link from the address bar (chatgpt.com/c/...)."
        )
    if not re.match(found.chat_path, parts.path):
        raise LinkError(f"This opens {found.name}, but not one chat. Copy the link of the chat.")
    return found, f"https://{host}{parts.path}"
