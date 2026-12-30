"""Hostile links, pages, files and websites must end in a clear message, never in a crash."""

import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import httpx
import pytest
from fastapi.testclient import TestClient

from fanout_explorer import fetch
from fanout_explorer.fetch import Fetcher, FetchError
from fanout_explorer.web.app import app

client = TestClient(app, base_url="http://127.0.0.1:8322")


@pytest.mark.parametrize(
    "url",
    [
        "http://127.1/",
        "http://2130706433/",
        "http://[::1]/",
        "http://[::ffff:127.0.0.1]/",
        "http://192.168.0.1/",
        "http://169.254.169.254/latest/meta-data/",
        "file:///etc/passwd",
        "javascript:alert(1)",
        "http://[::1",
        "http://a..b/",
        "http://" + "a" * 300 + ".com",
        "http://example.com:abc/",
        "http://\x00/",
    ],
)
def test_bad_page_address_is_refused(url):
    with pytest.raises(FetchError):
        Fetcher(delay=0).get(url)


def test_robots_redirect_cannot_lead_inside(monkeypatch):
    asked = []

    def answer(request):
        asked.append(str(request.url))
        return httpx.Response(302, headers={"location": "http://192.168.0.1/admin"})

    real = fetch._is_public
    monkeypatch.setattr(fetch, "_is_public", lambda host: host == "shop.example" or real(host))
    with pytest.raises(FetchError, match="Only public"):
        Fetcher(delay=0, transport=httpx.MockTransport(answer)).get("https://shop.example/")
    assert asked == ["https://shop.example/robots.txt"]


def test_name_that_changes_its_address_is_caught(monkeypatch):
    asked = []

    class Private(BaseHTTPRequestHandler):
        def do_GET(self):
            asked.append(self.path)

    server = HTTPServer(("127.0.0.1", 0), Private)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(fetch, "getproxies", dict)
    monkeypatch.setattr(fetch, "_is_public", lambda host: True)  # the first look was fooled
    for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(FetchError, match="Only public"):
        Fetcher(delay=0).get(f"http://127.0.0.1:{server.server_port}/")
    server.shutdown()
    assert asked == []


def test_other_websites_cannot_use_the_app():
    body = {"link": "https://grok.com/share/x"}
    assert client.post("/api/link", json=body).status_code == 200
    own = {"origin": "http://127.0.0.1:8322"}
    assert client.post("/api/link", json=body, headers=own).status_code == 200
    for origin in ("https://evil.example", "null", "http://127.0.0.1:9999"):
        assert client.post("/api/link", json=body, headers={"origin": origin}).status_code == 403
    assert client.get("/", headers={"host": "evil.example"}).status_code == 400
    assert "frame-ancestors 'none'" in client.get("/").headers["content-security-policy"]


@pytest.mark.parametrize("link", ["http://[::1", "https://chatgpt.com@evil.com/c/x", "' OR 1=1 --"])
def test_bad_chat_link_gets_a_message(link):
    assert client.post("/api/link", json={"link": link}).status_code == 422


@pytest.mark.parametrize(
    "text",
    [
        '{"a":' * 100_000 + "1" + "}" * 100_000,
        '{"mapping":' + "[" * 5000 + "]" * 5000 + "}",
        '{"chat":{"platform":"x","messages":[{"number":"<script>","text":"a"}]}}',
    ],
)
def test_broken_chat_file_gets_a_message(text):
    assert client.post("/api/paste", json={"text": text}).status_code == 422


def test_report_never_carries_code_from_a_chat():
    evil = "<script>alert(1)</script>"
    chat = {
        "platform": evil,
        "title": evil,
        "messages": [{"number": 1, "text": evil, "searches": [{"text": evil, "tags": [evil]}]}],
    }
    page = client.post("/api/export/html", json={"chat": chat}).text
    assert "<script" not in page and "&lt;script&gt;" in page
    chat["messages"][0]["number"] = evil
    assert client.post("/api/export/html", json={"chat": chat}).status_code == 422
