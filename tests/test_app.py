import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fanout_explorer import __version__, cli
from fanout_explorer.platforms import PLATFORMS, LinkError, check_link
from fanout_explorer.web.app import app

ROOT = Path(__file__).parent.parent
ADDON = ROOT / "src/fanout_explorer/addon"
client = TestClient(app, base_url="http://127.0.0.1:8322")


def chat():
    data = json.loads((ROOT / "examples/chatgpt-seoul-hiking.json").read_text(encoding="utf-8"))
    answer = client.post("/api/read", json={"platform": "chatgpt", "url": "u", "data": data})
    return answer.json()


@pytest.mark.parametrize(
    ("link", "key"),
    [
        ("https://chatgpt.com/c/6b34ece2-a11c-83e8", "chatgpt"),
        ("chatgpt.com/g/g-p-123/c/6b34ece2", "chatgpt"),
        ("https://claude.ai/share/1d796071-dae8?x=1", "claude"),
        ("https://www.perplexity.ai/search/a-vs-b-ze2r.MucTQ", "perplexity"),
        ("https://grok.com/share/c2hhcmQtMi1_5e95", "grok"),
        ("https://chat.deepseek.com/share/q0btkl", "deepseek"),
    ],
)
def test_links(link, key):
    platform, clean = check_link(link)
    assert platform.key == key
    assert "?" not in clean


@pytest.mark.parametrize(
    ("link", "chosen", "message"),
    [
        ("", "", "Paste a chat link"),
        ("https://example.com/x", "", "not from a chatbot"),
        ("https://chatgpt.com/share/6b34", "", "leave the searches out"),
        ("https://chatgpt.com/", "", "not one chat"),
        ("https://gemini.google.com/app/1", "", "does not show"),
        ("https://claude.ai/chat/1", "grok", "is a Claude link"),
        ("https://chatgpt.com.evil.test/c/1", "", "not from a chatbot"),
    ],
)
def test_link_problems_say_what_to_do(link, chosen, message):
    with pytest.raises(LinkError, match=message):
        check_link(link, chosen)


def test_read_and_export():
    result = chat()
    assert result["total"] == 5
    for kind, sign in (("csv", "sub_query"), ("json", '"total": 5'), ("html", "<mark>2026</mark>")):
        answer = client.post(f"/api/export/{kind}", json={"chat": result})
        assert answer.status_code == 200
        assert sign in answer.text


def test_export_escapes_html_and_formulas():
    result = chat()
    result["title"] = "<script>alert(1)</script>"
    result["messages"][0]["searches"][0]["text"] = "=HYPERLINK(1)"
    assert "<script>" not in client.post("/api/export/html", json={"chat": result}).text
    assert "'=HYPERLINK" in client.post("/api/export/csv", json={"chat": result}).text


def test_pages_found_are_saved():
    result = chat()
    page = result["messages"][0]["sources"][0]
    assert page["status"] == "found" and page["site"] == "english.visitseoul.net"
    table = client.post("/api/export/pages", json={"chat": result})
    assert "pages-found.csv" in table.headers["content-disposition"]
    assert table.text.count("\n") == 1 + sum(len(m["sources"]) for m in result["messages"])
    assert "Pages found: 5" in client.post("/api/export/html", json={"chat": result}).text
    page["url"] = "javascript:alert(1)"
    assert client.post("/api/export/html", json={"chat": result}).status_code == 422


def test_errors_are_readable():
    answer = client.post("/api/read", json={"platform": "grok", "data": {"x": 1}})
    assert answer.status_code == 422
    assert "Grok" in answer.json()["detail"]
    assert client.post("/api/pages", json={"urls": [], "queries": ["a"]}).status_code == 422


def test_other_host_names_are_refused():
    assert client.get("/", headers={"host": "evil.test"}).status_code == 400


def test_page_and_static_files():
    assert "Find sub-queries" in client.get("/").text
    assert client.get("/static/app.js").status_code == 200


def test_an_update_reaches_the_browser():
    page = client.get("/").text
    for file in ("app.js", "style.css"):
        assert f"/static/{file}?v={__version__}" in page
        assert client.get(f"/static/{file}").headers["cache-control"] == "no-cache"
    assert "{version}" not in page


def test_addon_covers_every_readable_platform():
    manifest = json.loads((ADDON / "manifest.json").read_text())
    allowed = " ".join(manifest["host_permissions"])
    background = (ADDON / "background.js").read_text()
    for platform in PLATFORMS:
        if platform.readable:
            assert any(f"https://{host}/" in allowed for host in platform.hosts)
            assert re.search(rf"\b{platform.key}: \{{", background)
    assert manifest["permissions"] == ["scripting"]
    for script in ("capture.js", "relay.js", "claude.js", "bridge.js"):
        assert (ADDON / script).is_file()


def test_command_line(tmp_path, capsys):
    out = tmp_path / "result.json"
    file = str(ROOT / "examples/chatgpt-seoul-hiking.json")
    assert cli.main(["read", file, "-o", str(out)]) == 0
    assert "4 messages, 5 sub-queries" in capsys.readouterr().out
    assert cli.main(["read", str(out)]) == 0  # a saved result opens again
    assert cli.main(["read", str(tmp_path / "nothing.json")]) == 1


def test_page_check_says_when_there_are_too_many_pages():
    urls = [f"https://x.test/{number}" for number in range(6)]
    answer = client.post("/api/pages", json={"urls": urls, "queries": ["cats"]})
    assert answer.status_code == 422 and "up to 5 pages" in answer.json()["detail"]


def test_addon_and_app_have_the_same_version():
    info = client.get("/api/info").json()
    manifest = json.loads((Path(info["addon"]) / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["version"] == info["version"]


def test_highlight_marks_whole_words_only():
    from fanout_explorer.export import _highlight

    assert _highlight("scary car", ["car"]) == "scary <mark>car</mark>"
