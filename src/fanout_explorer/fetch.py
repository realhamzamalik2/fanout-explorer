"""Polite page downloads: robots.txt, a clear User-Agent, a delay and a page limit."""

from __future__ import annotations

import ipaddress
import json
import re
import socket
import time
from pathlib import Path
from urllib.parse import urljoin, urlsplit
from urllib.request import getproxies
from urllib.robotparser import RobotFileParser

import httpx

from . import __version__

AGENT = "FanOutExplorer"
USER_AGENT = f"{AGENT}/{__version__} (+https://github.com/realhamzamalik2/fanout-explorer)"
MAX_PAGES = 10
MAX_BYTES = 5_000_000
MAX_SECONDS = 60  # for one page, so that a very slow server cannot hold the app


class FetchError(RuntimeError):
    """The page could not be read. The message is written for the user."""


def _global(address: str) -> bool:
    found = ipaddress.ip_address(address.split("%")[0])
    found = getattr(found, "ipv4_mapped", None) or found
    return found.is_global and not found.is_multicast


def _is_public(host: str) -> bool:
    try:
        found = {item[4][0] for item in socket.getaddrinfo(host, None)}
    except OSError:
        return True  # let the request itself report the unknown host
    return all(_global(address) for address in found)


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
        # A name can change its address after the first check. Look again once connected, before
        # anything is sent. Behind a proxy the connected address is the proxy, so skip it there.
        self._watch = {"trace": self._connected} if check_public and not getproxies() else {}

    @staticmethod
    def _connected(event: str, info: dict) -> None:
        if event == "connection.connect_tcp.complete":
            address = info["return_value"].get_extra_info("server_addr")
            if address and not _global(address[0]):
                info["return_value"].close()
                raise FetchError("Only public web pages can be checked.")

    def _check_host(self, url: str) -> str:
        parts = urlsplit(url)
        host = parts.hostname or ""
        web = parts.scheme in ("http", "https") and host and not re.search(r"\s", host)
        if not web or (self.check_public and not _is_public(host)):
            raise FetchError("Only public web pages can be checked.")
        return host

    def _read(self, answer: httpx.Response, limit: int = MAX_BYTES) -> bytes:
        body, start = bytearray(), time.monotonic()
        for block in answer.iter_bytes():
            body += block
            if len(body) > limit:
                break
            if time.monotonic() - start > MAX_SECONDS:
                raise FetchError("This page took too long to load.")
        return bytes(body)

    def _robots_lines(self, url: str) -> list[str]:
        """The rules of a site. Every redirect is checked like a page, so it cannot lead inside."""
        for _ in range(6):
            self._check_host(url)
            with self._client.stream("GET", url, extensions=self._watch) as answer:
                if answer.is_redirect:
                    url = urljoin(url, answer.headers.get("location", ""))
                    continue
                if answer.status_code >= 500:
                    name = urlsplit(url).netloc
                    raise FetchError(f"{name} did not answer its robots.txt. Try later.")
                if answer.status_code != 200:
                    return []
                return self._read(answer, 500_000).decode("utf-8", "replace").splitlines()
        return []

    def _allowed(self, url: str) -> bool:
        parts = urlsplit(url)
        root = f"{parts.scheme}://{parts.netloc}"
        if root not in self._robots:
            parser: RobotFileParser | None = RobotFileParser()
            try:
                parser.parse(self._robots_lines(f"{root}/robots.txt"))
            except httpx.HTTPError as error:
                raise FetchError(f"Could not reach {parts.netloc}: {error}") from error
            self._robots[root] = parser
        parser = self._robots[root]
        return parser is None or parser.can_fetch(AGENT, url)

    def get(self, url: str) -> str:
        """Return the HTML of one page."""
        try:
            return self._get(url)
        except (httpx.InvalidURL, ValueError) as error:  # a broken address, such as http://[::1
            raise FetchError("This page address is not valid.") from error

    def _get(self, url: str) -> str:
        url = url.strip()
        if not re.match(r"[a-z][a-z0-9+.-]*://", url, re.IGNORECASE):
            url = "https://" + url
        if not url.lower().startswith(("http://", "https://")):
            raise FetchError("Only addresses that start with http or https can be checked.")
        if self.replay:
            if url not in self.saved:
                raise FetchError(f"{url} is not in the snapshot.")
            return self.saved[url]["html"]
        for _ in range(6):
            host = self._check_host(url)
            if self.count >= self.max_pages:
                raise FetchError(f"Stopped at the limit of {self.max_pages} pages per run.")
            if not self._allowed(url):
                raise FetchError(f"{host} does not allow this page to be read (robots.txt).")
            wait = self.delay - (time.monotonic() - self._last)
            if self._last and wait > 0:
                time.sleep(wait)
            try:
                with self._client.stream("GET", url, extensions=self._watch) as answer:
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
                    return _decode(self._read(answer), answer.charset_encoding)
            except httpx.HTTPError as error:
                raise FetchError(f"Could not read {host}: {error}") from error
        raise FetchError("Too many redirects.")

    def close(self) -> None:
        self._client.close()
