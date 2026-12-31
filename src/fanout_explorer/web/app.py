"""The local web app. It listens on this computer only and keeps nothing on disk."""

from __future__ import annotations

import threading
import webbrowser
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .. import __version__, export
from ..coverage import Match, PageReport, check_page, seen_by_chatbot
from ..fetch import Fetcher, FetchError
from ..model import chat_from_dict
from ..passages import read_page
from ..paste import read_text
from ..platforms import PLATFORMS, LinkError, check_link
from ..readers import ReadError, read_chat

HERE = Path(__file__).parent
ADDON_NEEDED = "0.2.1"  # the oldest add-on that works with this version of the app
app = FastAPI(title="Fan-Out Explorer", version=__version__, docs_url=None, redoc_url=None)
# Refuse other host names, so a website cannot reach this app through a DNS trick.
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
HEADERS = {
    # Only this app's own files may run or load, and no other site may show the app in a frame.
    "Content-Security-Policy": "default-src 'self'; img-src 'self' data:; object-src 'none'; "
    "base-uri 'none'; form-action 'self'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-cache",  # always ask for the newest file
}


@app.middleware("http")
async def own_page_only(request: Request, call_next) -> Response:
    """Refuse requests that another website sends through the user's browser."""
    origin = request.headers.get("origin")
    if origin is not None and origin != f"http://{request.headers.get('host')}":
        return Response("Only the Fan-Out Explorer page can use this.", 403)
    answer = await call_next(request)
    answer.headers.update(HEADERS)
    return answer


app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")


class Link(BaseModel):
    link: str
    platform: str = ""


class Captured(BaseModel):
    platform: str
    url: str = ""
    data: dict[str, Any]


class Pasted(BaseModel):
    text: str = Field(max_length=30_000_000)
    platform: str = ""
    question: str = ""


class PageRequest(BaseModel):
    urls: list[str]
    queries: list[str]
    sources: list[str] = Field(default=[], max_length=5000)


class ExportRequest(BaseModel):
    chat: dict[str, Any]
    pages: list[dict[str, Any]] = []


def fetcher() -> Fetcher:
    return Fetcher(snapshot=getattr(app.state, "snapshot", None))


@app.get("/")
def home() -> HTMLResponse:
    page = (HERE / "templates" / "index.html").read_text(encoding="utf-8")
    # The version in the address makes the browser load the new script and style after an update.
    return HTMLResponse(page.replace("{version}", __version__))


@app.get("/api/info")
def info() -> dict:
    return {
        "version": __version__,
        "addon_needed": ADDON_NEEDED,
        "addon": str(HERE.parent / "addon"),
        "platforms": [
            {"key": p.key, "name": p.name, "hosts": p.hosts, "readable": p.readable, "hint": p.hint}
            for p in PLATFORMS
        ],
    }


@app.post("/api/link")
def link(request: Link) -> dict:
    try:
        platform, url = check_link(request.link, request.platform)
    except LinkError as error:
        raise HTTPException(422, str(error)) from error
    return {"platform": platform.key, "name": platform.name, "url": url}


@app.post("/api/read")
def read(request: Captured) -> dict:
    try:
        return read_chat(request.data, request.platform, request.url).as_dict()
    except ReadError as error:
        raise HTTPException(422, str(error)) from error


@app.post("/api/paste")
def paste(request: Pasted) -> dict:
    try:
        return read_text(request.text, request.platform, request.question).as_dict()
    except ReadError as error:
        raise HTTPException(422, str(error)) from error


@app.post("/api/pages")
def pages(request: PageRequest) -> dict:
    if not request.queries:
        raise HTTPException(422, "This chat has no sub-queries to check.")
    urls = list(dict.fromkeys(url.strip() for url in request.urls if url.strip()))
    if not urls:
        raise HTTPException(422, "Add at least one page address.")
    if len(urls) > 5:
        raise HTTPException(422, f"Check up to 5 pages at a time. You added {len(urls)}.")
    if len(request.queries) > 300:
        raise HTTPException(422, "This chat has more than 300 sub-queries, too many to check.")
    source, found = fetcher(), []
    try:
        for url in urls:
            try:
                report = check_page(read_page(source.get(url), url), request.queries)
            except FetchError as error:
                found.append({"url": url, "error": str(error)})
                continue
            found.append({**report.as_dict(), "seen": seen_by_chatbot(url, request.sources)})
    finally:
        source.close()
    return {"pages": found}


@app.post("/api/export/{kind}")
def save(kind: str, request: ExportRequest) -> Response:
    writers = {
        "csv": (export.to_csv, "text/csv; charset=utf-8"),
        "pages": (export.to_pages_csv, "text/csv; charset=utf-8"),
        "json": (export.to_json, "application/json"),
        "html": (export.to_html, "text/html; charset=utf-8"),
    }
    if kind not in writers:
        raise HTTPException(404, "Unknown format.")
    try:
        chat = chat_from_dict(request.chat)
        reports = []
        for item in request.pages:
            if "error" in item:
                continue
            fields = {key: item[key] for key in PageReport.__dataclass_fields__ if key in item}
            fields["matches"] = [Match(**match) for match in item["matches"]]
            reports.append(PageReport(**fields))
        write, media = writers[kind]
        content = write(chat, reports)
    except (KeyError, TypeError, ValueError, AttributeError, IndexError) as error:
        raise HTTPException(422, "The result to save is not complete.") from error
    name = "pages-found.csv" if kind == "pages" else f"sub-queries.{kind}"
    return Response(
        content,
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


def serve(port: int, open_browser: bool = True) -> None:
    import uvicorn

    address = f"http://127.0.0.1:{port}"
    print(f"Fan-Out Explorer is running at {address}  (Ctrl+C to stop)")
    if open_browser:
        threading.Timer(1.0, webbrowser.open, args=(address,)).start()
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
