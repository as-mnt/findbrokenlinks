from __future__ import annotations

import asyncio
import functools
import socket
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
import uvicorn
from starlette.applications import Starlette
from starlette.responses import HTMLResponse, PlainTextResponse, RedirectResponse, Response
from starlette.routing import Route


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# ----- routes ----- #

INDEX_HTML = """
<!doctype html>
<html><head><title>Home</title></head><body>
<h1>Home</h1>
<a href="/ok">ok</a>
<a href="/missing">missing</a>
<a href="/redirect-home">redirect-home</a>
<a href="/redirect-chain">redirect-chain</a>
<a href="/soft404-pattern">soft404</a>
<img src="/img-broken.png" alt="broken">
<img src="/img-ok.png" alt="ok">
<a href="https://nonexistent-host.invalid/">external dead</a>
</body></html>
"""

OK_HTML = "<html><head><title>OK</title></head><body><h1>OK</h1></body></html>"

SOFT404_HTML = (
    "<html><head><title>Страница не найдена</title></head>"
    "<body><h1>Страница не найдена</h1>"
    "<p>Запрашиваемая страница не найдена</p></body></html>"
)


async def index(_):
    return HTMLResponse(INDEX_HTML)


async def ok(_):
    return HTMLResponse(OK_HTML)


async def missing(_):
    return PlainTextResponse("nope", status_code=404)


async def redirect_home(_):
    return RedirectResponse("/", status_code=302)


_chain_steps = ["/r1", "/r2", "/r3", "/r4", "/ok"]


async def redirect_chain_entry(_):
    return RedirectResponse(_chain_steps[0], status_code=302)


def _make_chain_step(idx: int):
    async def step(_):
        return RedirectResponse(_chain_steps[idx + 1], status_code=302)

    return step


async def soft404_pattern(_):
    return HTMLResponse(SOFT404_HTML)


async def img_broken(_):
    return Response("not found", status_code=404)


async def img_ok(_):
    return Response(b"\x89PNG\r\n\x1a\n", media_type="image/png")


# Big "PDF" — 5 MB. Must NOT be downloaded by the crawler (binary content-type).
BIG_PDF = b"%PDF-1.4\n" + b"A" * (5 * 1024 * 1024)


async def big_pdf(_):
    return Response(BIG_PDF, media_type="application/pdf")


# Big HTML — 2 MB. Must be downloaded but capped by --max-body-bytes.
BIG_HTML = (
    b"<html><head><title>big</title></head><body>"
    + b"x" * (2 * 1024 * 1024)
    + b"</body></html>"
)


async def big_html(_):
    return Response(BIG_HTML, media_type="text/html")


# Cycle pages: /cycle-a links to /cycle-b which links back to /cycle-a.
CYCLE_A_HTML = (
    "<html><head><title>A</title></head><body>"
    "<h1>A</h1><a href='/cycle-b'>to B</a>"
    "</body></html>"
)
CYCLE_B_HTML = (
    "<html><head><title>B</title></head><body>"
    "<h1>B</h1><a href='/cycle-a'>to A</a>"
    "</body></html>"
)


async def cycle_a(_):
    return HTMLResponse(CYCLE_A_HTML)


async def cycle_b(_):
    return HTMLResponse(CYCLE_B_HTML)


# Self-loop: /selfloop links to itself.
SELFLOOP_HTML = (
    "<html><head><title>self</title></head><body>"
    "<a href='/selfloop'>self</a>"
    "</body></html>"
)


async def selfloop(_):
    return HTMLResponse(SELFLOOP_HTML)


# Redirect loop: /rloop-a → /rloop-b → /rloop-a → ...
async def rloop_a(_):
    return RedirectResponse("/rloop-b", status_code=302)


async def rloop_b(_):
    return RedirectResponse("/rloop-a", status_code=302)


# A JavaScript bundle that contains HTML-looking string literals inside its code.
# Naively parsing this body as HTML produces fake <a>/<img> findings — what was
# breaking the real poi.dvo.ru report (Drupal aggregated JS files).
JS_WITH_FAKE_TAGS = (
    "var t = function(link, png, src) {\n"
    "  var html = '<a href=\"/sites/default/files/js/'+link+'\">'+img+text+'</a>';\n"
    "  html += '<img src=\"/sites/all/modules/poi_toolkit/img/'+png+'.png\" />';\n"
    "  return html;\n"
    "};\n"
)


async def js_bundle(_):
    return Response(JS_WITH_FAKE_TAGS, media_type="text/javascript")


# Sitemap.xml referencing two internal URLs. The hostname is rebuilt at request
# time from the incoming request so the URLs match whatever address the test
# server is listening on (127.0.0.1:<port>).
async def sitemap_xml(request):
    base = f"{request.url.scheme}://{request.url.netloc}"
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        f"<url><loc>{base}/from-sitemap-ok</loc></url>"
        f"<url><loc>{base}/from-sitemap-404</loc></url>"
        "</urlset>"
    )
    return Response(xml, media_type="application/xml")


async def from_sitemap_ok(_):
    return HTMLResponse("<html><body><h1>seeded via sitemap</h1></body></html>")


async def from_sitemap_404(_):
    return PlainTextResponse("nope", status_code=404)


# Redirect from internal (127.0.0.1) to an "external" host (localhost). Both resolve to
# the same uvicorn instance, but scope.is_internal treats hostnames as distinct strings.
async def external_bait(request):
    port = request.url.port
    return RedirectResponse(f"http://localhost:{port}/external-content", status_code=302)


async def external_content(request):
    port = request.url.port
    html = (
        "<html><head><title>foreign</title></head><body>"
        f"<a href='http://localhost:{port}/foreign-link-1'>1</a>"
        f"<a href='http://localhost:{port}/foreign-link-2'>2</a>"
        "</body></html>"
    )
    return HTMLResponse(html)


# A "probe" route that returns the *same* body for any unknown URL — common soft-404 behavior.
async def catchall_soft404(_):
    return HTMLResponse(SOFT404_HTML)


def _make_app() -> Starlette:
    routes = [
        Route("/", index),
        Route("/ok", ok),
        Route("/missing", missing),
        Route("/redirect-home", redirect_home),
        Route("/redirect-chain", redirect_chain_entry),
        Route("/r1", _make_chain_step(0)),
        Route("/r2", _make_chain_step(1)),
        Route("/r3", _make_chain_step(2)),
        Route("/r4", _make_chain_step(3)),
        Route("/soft404-pattern", soft404_pattern),
        Route("/img-broken.png", img_broken),
        Route("/img-ok.png", img_ok),
        Route("/big.pdf", big_pdf),
        Route("/big.html", big_html),
        Route("/cycle-a", cycle_a),
        Route("/cycle-b", cycle_b),
        Route("/selfloop", selfloop),
        Route("/rloop-a", rloop_a),
        Route("/rloop-b", rloop_b),
        Route("/external-bait", external_bait),
        Route("/external-content", external_content),
        Route("/bundle.js", js_bundle),
        Route("/sitemap.xml", sitemap_xml),
        Route("/from-sitemap-ok", from_sitemap_ok),
        Route("/from-sitemap-404", from_sitemap_404),
    ]
    app = Starlette(routes=routes)

    # 404 handler — return the same body as soft404 to support probe-baseline test.
    async def not_found(_request, _exc):
        return HTMLResponse(SOFT404_HTML, status_code=404)

    app.add_exception_handler(404, not_found)
    return app


class _UvicornThread(threading.Thread):
    def __init__(self, app, port: int) -> None:
        super().__init__(daemon=True)
        config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
        self.server = uvicorn.Server(config)

    def run(self) -> None:
        asyncio.run(self.server.serve())


@pytest.fixture(scope="session")
def live_server():
    port = _free_port()
    thread = _UvicornThread(_make_app(), port)
    thread.start()
    # Wait until server is ready.
    import time
    import urllib.request

    deadline = time.monotonic() + 5.0
    base = f"http://127.0.0.1:{port}"
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(base + "/ok", timeout=0.2):
                break
        except Exception:
            time.sleep(0.05)
    else:
        raise RuntimeError("test server didn't start in time")
    yield base
    thread.server.should_exit = True
    thread.join(timeout=2)


@pytest.fixture
def serve_app():
    """Start ASGI apps on free ports: ``base = serve_app(app)``. Stopped at teardown."""
    import time
    import urllib.error
    import urllib.request

    threads: list[_UvicornThread] = []

    def start(app) -> str:
        port = _free_port()
        thread = _UvicornThread(app, port)
        thread.start()
        threads.append(thread)
        base = f"http://127.0.0.1:{port}"
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            try:
                with urllib.request.urlopen(base + "/", timeout=0.2):
                    return base
            except urllib.error.HTTPError:
                return base  # any HTTP answer means the server is up
            except Exception:
                time.sleep(0.05)
        raise RuntimeError("test server didn't start in time")

    yield start
    for thread in threads:
        thread.server.should_exit = True
        thread.join(timeout=2)


# ----- static fixture site (tests/fixtures/site) ----- #

FIXTURE_SITE = Path(__file__).parent / "fixtures" / "site"


class _QuietStaticHandler(SimpleHTTPRequestHandler):
    def log_message(self, format, *args):
        pass


@pytest.fixture(scope="session")
def fixture_site():
    """Serve tests/fixtures/site with the stdlib server, the same one CI and the
    GitHub Action self-test use (python -m http.server)."""
    handler = functools.partial(_QuietStaticHandler, directory=str(FIXTURE_SITE))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}/"
    server.shutdown()
    server.server_close()
