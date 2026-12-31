"""Save results as CSV, JSON or one self-contained HTML file."""

from __future__ import annotations

import csv
import io
import json
import re
from html import escape

from .coverage import PageReport
from .model import RANK, Chat
from .platforms import BY_KEY

STATUS = {
    "answered": "Answered",
    "weak": "Weak",
    "missing": "Missing",
    "language": "Other language",
}


def _safe(value: str) -> str:
    """Stop a spreadsheet from running a cell that starts like a formula."""
    return "'" + value if value[:1] in ("=", "+", "-", "@", "\t", "\r") else value


def to_csv(chat: Chat, pages: list[PageReport] | None = None) -> str:
    pages = pages or []
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(
        ["platform", "message", "user_message", "step", "agent", "searched", "sub_query"]
        + ["language", "added_words", "tags"]
        + [f"status: {page.url}" for page in pages]
    )
    status = [{match.query: match.status for match in page.matches} for page in pages]
    for message in chat.messages:
        for query in message.searches:
            cells = [chat.platform, message.number, message.text, query.step, query.agent]
            cells += [query.where, query.text, query.language, " ".join(query.added)]
            cells += [", ".join(query.tags)] + [found.get(query.text, "") for found in status]
            writer.writerow([_safe(cell) if isinstance(cell, str) else cell for cell in cells])
    return "\ufeff" + out.getvalue()  # the mark makes Excel show Korean correctly


def to_pages_csv(chat: Chat, pages: list[PageReport] | None = None) -> str:
    """One row per page the chatbot found, opened or cited."""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["platform", "message", "user_message", "status", "site", "title", "url"])
    for message in chat.messages:
        for page in message.sources:
            cells = [chat.platform, message.number, message.text, page.status, page.site]
            cells += [page.title, page.url]
            writer.writerow([_safe(cell) if isinstance(cell, str) else cell for cell in cells])
    return "\ufeff" + out.getvalue()


def to_json(chat: Chat, pages: list[PageReport] | None = None) -> str:
    data = {"chat": chat.as_dict(), "pages": [page.as_dict() for page in pages or []]}
    return json.dumps(data, ensure_ascii=False, indent=2)


CSS = """
:root{--ground:#141611;--sheet:#1c1f18;--edge:#363b2e;--text:#eceee4;--quiet:#a5ab97;
--lime:#b9d94c;--pink:#e280a3;--amber:#e8b84a;--blue:#8db8d8;color-scheme:dark}
body{margin:0;background:var(--ground);color:var(--text);
font:16px/1.55 system-ui,"Malgun Gothic",sans-serif}
main{max-width:980px;margin:0 auto;padding:40px 24px 80px}
h1{font-size:30px;line-height:1.2;margin:0 0 6px}
h2{font-size:19px;margin:36px 0 10px}p{margin:6px 0}.quiet{color:var(--quiet)}
ol,ul{margin:0;padding-left:24px}a{color:inherit}
summary{cursor:pointer;margin-top:8px}li{padding:5px 0}mark{background:none;color:var(--lime)}
.tag{color:var(--quiet);font-size:14px;margin-left:10px}.wrap{overflow-x:auto}
table{border-collapse:collapse;width:100%;margin-top:12px}th,td{text-align:left;padding:9px 12px;
border-bottom:1px solid var(--edge);vertical-align:top}th{color:var(--quiet);font-weight:600}
.answered{color:var(--lime)}.weak{color:var(--amber)}.missing{color:var(--pink)}.language{color:var(--blue)}
"""


def _highlight(text: str, added: list[str]) -> str:
    """Mark the words the user never typed."""
    pieces, rest = [], text
    for word in added:
        # A Latin word must match whole, so "car" is not marked inside "scary".
        edge = r"(?![A-Za-z0-9])" if word.isascii() else ""
        start = r"(?<![A-Za-z0-9])" if word.isascii() else ""
        hit = re.search(start + re.escape(word) + edge, rest)
        if hit:
            pieces += [escape(rest[: hit.start()]), f"<mark>{escape(word)}</mark>"]
            rest = rest[hit.end() :]
    return "".join(pieces) + escape(rest)


def to_html(chat: Chat, pages: list[PageReport] | None = None) -> str:
    name = BY_KEY[chat.platform].name if chat.platform in BY_KEY else chat.platform
    parts = [
        f"<h1>{escape(chat.title or 'Untitled chat')}</h1>",
        f"<p class=quiet>{escape(name)}, {len(chat.messages)} messages, {chat.total} sub-queries. "
        "Words in <mark>green</mark> were added by the chatbot.</p>",
    ]
    for message in chat.messages:
        parts.append(f"<h2>{message.number}. {escape(message.text[:300])}</h2>")
        if not message.searches:
            parts.append(f"<p class=quiet>{message.silent}</p>")
        else:
            parts.append("<ol>")
            for query in message.searches:
                tags = "".join(f"<span class=tag>{escape(tag)}</span>" for tag in query.tags)
                parts.append(f"<li>{_highlight(query.text, query.added)}{tags}</li>")
            parts.append("</ol>")
        if message.sources:
            ranked = sorted(message.sources, key=lambda page: -RANK[page.status])
            parts.append(f"<details><summary>Pages found: {len(ranked)}</summary><ul>")
            for page in ranked:
                link = f'<a href="{escape(page.url)}" rel="noreferrer">'
                parts.append(
                    f"<li>{link}{escape(page.title or page.url)}</a>"
                    f"<span class=tag>{escape(page.site)}, {page.status}</span></li>"
                )
            parts.append("</ul></details>")
    if pages:
        parts.append("<h2>Page check</h2><div class=wrap><table><tr><th>Sub-query</th>")
        parts += [
            f"<th>{escape(page.title or page.url)}<br>{int(page.score)}%</th>" for page in pages
        ]
        parts.append("</tr>")
        for row, match in enumerate(pages[0].matches):
            parts.append(f"<tr><td>{escape(match.query)}</td>")
            for page in pages:
                cell = page.matches[row]
                parts.append(
                    f"<td class={escape(cell.status, quote=True)}>{STATUS[cell.status]}</td>"
                )
            parts.append("</tr>")
        parts.append("</table></div>")
        parts.append(
            "<p class=quiet>The page check is an estimate. A page can cover a sub-query and still "
            "not be cited.</p>"
        )
    body = "\n".join(parts)
    return (
        "<!doctype html><html lang=en><meta charset=utf-8>"
        "<meta name=viewport content='width=device-width,initial-scale=1'>"
        f"<title>{escape(chat.title or 'Sub-queries')}</title><style>{CSS}</style>"
        f"<main>{body}</main></html>"
    )
