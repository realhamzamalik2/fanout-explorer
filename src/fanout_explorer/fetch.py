"""Polite page downloads: robots.txt, a clear User-Agent, a delay and a page limit."""

from __future__ import annotations

import ipaddress
import json
import re
import socket
import time
from pathlib import Path
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import httpx

from . import __version__

AGENT = "FanOutExplorer"
USER_AGENT = f"{AGENT}/{__version__} (+https://github.com/realhamzamalik2/fanout-explorer)"
MAX_PAGES = 10
MAX_BYTES = 5_000_000


class FetchError(RuntimeError):
    """The page could not be read. The message is written for the user."""


def _is_public(host: str) -> bool:
    try:
        found = {item[4][0] for item in socket.getaddrinfo(host, None)}
    except OSError:
        return True  # let the request itself report the unknown host
    return all(ipaddress.ip_address(address.split("%")[0]).is_global for address in found)


def _decode(body: bytes, named: str | None) -> str:
    """Use the encoding the server names, else the one in the page. Many Korean pages are EUC-KR."""
    if not named:
        found = re.search(rb"""<meta[^>]+charset=["']?\s*([\w-]+)""", body[:4096], re.IGNORECASE)
        named = found.group(1).decode("ascii", "ignore") if found else "utf-8"
    if named.lower() in ("euc-kr", "ks_c_5601-1987", "ksc5601"):
        named = "cp949"  # the wider set that browsers use for these names
    try:
        return body.decode(named, "replace")
    except LookupError:
        return body.decode("utf-8", "replace")


class Fetcher:
    """Downloads a handful of public pages, or replays a saved snapshot."""

    def __init__(
        self,
        delay: float = 1.0,
        max_pages: int = MAX_PAGES,
        snapshot: Path | None = None,
        transport: httpx.BaseTransport | None = None,
        check_public: bool = True,
    ):
        self.delay = delay
        self.max_pages = max_pages
        self.check_public = check_public
        self.saved: dict = {}
        if snapshot:
            self.saved = json.loads(Path(snapshot).read_text(encoding="utf-8"))["pages"]
        self.replay = snapshot is not None
        self.count = 0
        self._last = 0.0
        self._robots: dict[str, RobotFileParser | None] = {}
        self._client = httpx.Client(
            headers={"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml"},
            timeout=20,
            transport=transport,
        )

    def _allowed(self, url: str) -> bool:
        parts = urlsplit(url)
        root = f"{parts.scheme}://{parts.netloc}"
        if root not in self._robots:
            parser: RobotFileParser | None = RobotFileParser()
            try:
                answer = self._client.get(f"{root}/robots.txt", follow_redirects=True)
                if answer.status_code >= 500:
                    raise FetchError(f"{parts.netloc} did not answer its robots.txt. Try later.")
                parser.parse(answer.text.splitlines() if answer.status_code == 200 else [])
            except httpx.HTTPError as error:
                raise FetchError(f"Could not reach {parts.netloc}: {error}") from error
            self._robots[root] = parser
        parser = self._robots[root]
        return parser is None or parser.can_fetch(AGENT, url)

    def get(self, url: str) -> str:
        """Return the HTML of one page."""
        url = url.strip()
        if not url.lower().startswith(("http://", "https://")):
            url = "https://" + url
        if self.replay:
            if url not in self.saved:
                raise FetchError(f"{url} is not in the snapshot.")
            return self.saved[url]["html"]
        for _ in range(6):
            host = urlsplit(url).hostname or ""
            if not host or (self.check_public and not _is_public(host)):
                raise FetchError("Only public web pages can be checked.")
            if self.count >= self.max_pages:
                raise FetchError(f"Stopped at the limit of {self.max_pages} pages per run.")
            if not self._allowed(url):
                raise FetchError(f"{host} does not allow this page to be read (robots.txt).")
            wait = self.delay - (time.monotonic() - self._last)
            if self._last and wait > 0:
                time.sleep(wait)
            try:
                with self._client.stream("GET", url) as answer:
                    self._last = time.monotonic()
                    if answer.is_redirect:
                        url = urljoin(url, answer.headers.get("location", ""))
                        continue
                    self.count += 1
                    if answer.status_code != 200:
                        raise FetchError(f"{host} answered with status {answer.status_code}.")
                    kind = answer.headers.get("content-type", "")
                    if "html" not in kind:
                        raise FetchError(f"This is not a web page ({kind or 'unknown type'}).")
                    body = b""
                    for block in answer.iter_bytes():
                        body += block
                        if len(body) > MAX_BYTES:
                            break
                    return _decode(body, answer.charset_encoding)
            except httpx.HTTPError as error:
                raise FetchError(f"Could not read {host}: {error}") from error
        raise FetchError("Too many redirects.")

    def close(self) -> None:
        self._client.close()
