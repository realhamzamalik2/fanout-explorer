"""Command line: fanout web | read | check | addon"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__, export
from .coverage import PageReport, check_page
from .fetch import Fetcher, FetchError
from .model import Chat
from .paste import read_text
from .platforms import BY_KEY
from .readers import READERS, ReadError

PORT = 8322


def show(chat: Chat) -> None:
    name = BY_KEY[chat.platform].name if chat.platform in BY_KEY else "Pasted"
    print(f"{chat.title or 'Untitled chat'}  ({name})")
    print(f"{len(chat.messages)} messages, {chat.total} sub-queries")
    for message in chat.messages:
        print(f"\n{message.number}. {message.text[:100]}")
        if not message.searches:
            print(f"   {message.silent}")
        for query in message.searches:
            tags = f"   [{', '.join(query.tags)}]" if query.tags else ""
            print(f"   - {query.text}{tags}")
        if message.sources:
            print(f"   Pages found: {len(message.sources)}")
    for warning in chat.warnings:
        print(f"\nNote: {warning}")


def show_pages(pages: list[PageReport]) -> None:
    for page in pages:
        print(f"\n{page.url}\n  {page.score}% covered, {page.answered} of {len(page.matches)}")
        for match in page.matches:
            print(f"  {export.STATUS[match.status]:15}{match.query}")
        if page.note:
            print(f"  Note: {page.note}")


def save(path: Path, chat: Chat, pages: list[PageReport]) -> None:
    writers = {".csv": export.to_csv, ".json": export.to_json, ".html": export.to_html}
    if path.suffix not in writers:
        raise SystemExit("Use a file name that ends in .csv, .json or .html")
    path.write_text(writers[path.suffix](chat, pages), encoding="utf-8", newline="\n")
    print(f"\nSaved {path}")


def check_pages(
    urls: list[str], queries: list[str], snapshot: Path | None = None
) -> list[PageReport]:
    from .passages import read_page

    fetcher = Fetcher(snapshot=snapshot)
    try:
        return [check_page(read_page(fetcher.get(url), url), queries) for url in urls]
    finally:
        fetcher.close()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fanout", description="The real sub-queries behind an AI chat, message by message."
    )
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True)

    web = commands.add_parser("web", help="open the app in your browser")
    web.add_argument("--port", type=int, default=PORT, help=argparse.SUPPRESS)
    web.add_argument("--no-open", action="store_true", help="do not open a browser tab")

    for name, text in (("read", "read a saved chat"), ("check", "check pages against a chat")):
        command = commands.add_parser(name, help=text)
        command.add_argument("file", type=Path, help="chat data, a saved result, or plain lines")
        command.add_argument("--platform", choices=sorted(READERS), default="")
        command.add_argument("--question", default="", help="the user message, for plain lines")
        command.add_argument("-o", "--out", type=Path, help="save as .csv, .json or .html")
        if name == "check":
            command.add_argument("--page", nargs="+", required=True, metavar="URL")
            command.add_argument("--snapshot", type=Path, help="replay saved pages, no network")

    commands.add_parser("addon", help="show the folder of the Chrome add-on")
    return parser


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    args = build_parser().parse_args(argv)
    if args.command == "addon":
        print(Path(__file__).parent / "addon")
        return 0
    if args.command == "web":
        from .web.app import serve

        serve(args.port, open_browser=not args.no_open)
        return 0
    try:
        text = args.file.read_text(encoding="utf-8")
        chat = read_text(text, args.platform, args.question)
        show(chat)
        pages: list[PageReport] = []
        if args.command == "check":
            queries = list(dict.fromkeys(q.text for m in chat.messages for q in m.searches))
            pages = check_pages(args.page, queries, args.snapshot)
            show_pages(pages)
        if args.out:
            save(args.out, chat, pages)
    except (ReadError, FetchError, OSError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    return 0
