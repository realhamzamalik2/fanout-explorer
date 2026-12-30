import json

import httpx
import pytest

from fanout_explorer.coverage import check_page, seen_by_chatbot
from fanout_explorer.fetch import USER_AGENT, Fetcher, FetchError
from fanout_explorer.passages import read_page

HTML = """<html><head><title>Hiking in Seoul</title></head><body><nav>Home Login</nav><article>
<h1>Hiking in Seoul</h1><p>Seoul has mountains inside the city and many people walk them on
weekends. This guide lists easy routes and says how to get to each one from the centre.</p>
<h2>Ansan by subway</h2><p>Ansan is the easiest trail. Take subway line 3 to Dongnimmun station and
walk ten minutes. The Jarak-gil path is flat, has a wooden deck and takes about two hours.</p>
<h2>What to pack in winter</h2><p>In January the paths are icy. Pack crampons, gloves, a warm hat
and water. Check the weather before you leave and turn back when the rock is frozen.</p>
<h2>References</h2><p>Some book about Bukhansan safety rules and permits.</p>
</article></body></html>"""


def test_page_becomes_passages_with_headings():
    page = read_page(HTML, "https://x.test")
    assert page.title == "Hiking in Seoul"
    assert "Ansan by subway" in page.headings
    assert all("permits" not in passage.text for passage in page.passages)


def test_statuses():
    page = read_page(HTML, "https://x.test")
    report = check_page(
        page, ["Ansan trail subway station", "hiking permit price Bukhansan", "겨울 산행 준비물"]
    )
    assert [match.status for match in report.matches] == ["answered", "missing", "language"]
    assert report.matches[0].heading == "Ansan by subway"
    assert "price" in report.matches[1].absent
    assert "Korean" in report.matches[2].note
    assert report.score == 33


def test_long_sub_query_may_use_two_passages():
    page = read_page(HTML, "https://x.test")
    query = "Ansan trail subway Dongnimmun Jarak-gil winter January crampons gloves pack"
    assert check_page(page, [query]).matches[0].status == "answered"


def test_empty_page():
    page = read_page("<html><body><div id=app></div></body></html>", "https://x.test")
    assert "JavaScript" in page.note
    assert check_page(page, ["anything here"]).matches[0].status == "missing"


def test_seen_by_chatbot():
    sources = ["https://www.x.test/guide/?utm=1", "https://y.test/a"]
    assert seen_by_chatbot("https://x.test/guide", sources) == "page"
    assert seen_by_chatbot("y.test/b", sources) == "site"
    assert seen_by_chatbot("https://z.test", sources) == ""


def fetcher(handler, **options):
    return Fetcher(delay=0, transport=httpx.MockTransport(handler), check_public=False, **options)


def test_fetch_respects_robots_and_names_itself():
    agents = []

    def handler(request):
        agents.append(request.headers["user-agent"])
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /private")
        return httpx.Response(200, html=HTML)

    source = fetcher(handler)
    assert "Ansan" in source.get("https://x.test/guide")
    with pytest.raises(FetchError, match="robots.txt"):
        source.get("https://x.test/private/page")
    assert set(agents) == {USER_AGENT}


def test_fetch_limit_and_errors():
    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        if request.url.path == "/file":
            return httpx.Response(200, headers={"content-type": "application/pdf"}, content=b"x")
        return httpx.Response(200, html=HTML)

    source = fetcher(handler, max_pages=2)
    source.get("https://x.test/1")
    with pytest.raises(FetchError, match="not a web page"):
        source.get("https://x.test/file")
    with pytest.raises(FetchError, match="limit of 2"):
        source.get("https://x.test/3")


def test_private_addresses_are_refused():
    for url in ("http://127.0.0.1:8322/", "http://localhost/x", "http://192.168.0.1/"):
        with pytest.raises(FetchError, match="public"):
            Fetcher(delay=0).get(url)


def test_redirect_to_a_private_address_is_refused():
    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(302, headers={"location": "http://127.0.0.1/secret"})

    source = Fetcher(delay=0, transport=httpx.MockTransport(handler))
    with pytest.raises(FetchError, match="public"):
        source.get("http://93.184.216.34/")


def test_snapshot(tmp_path):
    file = tmp_path / "pages.json"
    file.write_text(json.dumps({"pages": {"https://x.test/": {"html": HTML}}}))
    source = Fetcher(snapshot=file)
    assert "Ansan" in source.get("https://x.test/")
    with pytest.raises(FetchError):
        source.get("https://other.test/")


@pytest.mark.parametrize("header", ["text/html", "text/html; charset=euc-kr"])
def test_korean_page_in_an_older_encoding(header):
    body = '<html><head><meta charset="euc-kr"><title>서울 등산</title></head></html>'

    def answer(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(200, headers={"content-type": header}, content=body.encode("cp949"))

    fetcher = Fetcher(delay=0, check_public=False, transport=httpx.MockTransport(answer))
    assert "서울 등산" in fetcher.get("https://x.test/a")
