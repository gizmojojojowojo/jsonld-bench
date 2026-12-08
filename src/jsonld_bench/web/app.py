"""Web app: a page for people, a JSON API, and the MCP server for agents, in one process.

    uvicorn jsonld_bench.web.app:app --host 0.0.0.0 --port 8000

Routes
    GET  /            the checker page
    POST /api/check   {"url"?, "html"?, "jsonld"?, "category"?} -> check result
    GET  /api/example a ready-made example (fictional page + flawed markup)
    GET  /healthz     liveness probe
    POST /mcp         MCP over streamable HTTP (add as a custom connector in Claude)
"""

from __future__ import annotations

import contextlib
import json
import os
import time
from collections import defaultdict, deque
from importlib import resources

import anyio
from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, Response
from starlette.routing import Route
from starlette.types import ASGIApp, Receive, Scope, Send

from .. import __version__
from ..checker import CheckError, check_markup
from ..fetching import FetchError
from ..mcp_server import server as mcp_server

MAX_BODY_BYTES = 12_000_000  # room for 10 MB of pasted HTML plus markup
RATE_LIMIT = int(os.environ.get("JSONLD_BENCH_RATE_LIMIT", "30"))  # checks per client per minute
STATIC = resources.files("jsonld_bench.web").joinpath("static")


class RateLimiter:
    """Sliding one-minute window per client. In memory: fine for a single small instance."""

    def __init__(self, per_minute: int):
        self.per_minute = per_minute
        self.hits: dict[str, deque[float]] = defaultdict(deque)

    def allow(self, client: str) -> bool:
        now = time.monotonic()
        window = self.hits[client]
        while window and now - window[0] > 60:
            window.popleft()
        if len(window) >= self.per_minute:
            return False
        window.append(now)
        if len(self.hits) > 10_000:  # forget idle clients
            for key in [k for k, v in self.hits.items() if not v][:5_000]:
                del self.hits[key]
        return True


limiter = RateLimiter(RATE_LIMIT)


def client_id(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()  # set by Render's proxy
    return request.client.host if request.client else "unknown"


class LimitMiddleware:
    """Reject oversized bodies, and rate-limit the endpoints that fetch pages."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["method"] == "POST":
            request = Request(scope)
            length = request.headers.get("content-length")
            if length and length.isdigit() and int(length) > MAX_BODY_BYTES:
                await JSONResponse({"error": "That request is larger than 12 MB."}, status_code=413)(
                    scope, receive, send
                )
                return
            if scope["path"] in ("/api/check", "/mcp") and not limiter.allow(client_id(request)):
                await JSONResponse(
                    {"error": f"Too many checks. The limit is {RATE_LIMIT} a minute, so try again shortly."},
                    status_code=429,
                    headers={"Retry-After": "60"},
                )(scope, receive, send)
                return
        await self.app(scope, receive, send)


async def index(request: Request) -> Response:
    return HTMLResponse(STATIC.joinpath("index.html").read_text(encoding="utf-8"))


async def example(request: Request) -> Response:
    return JSONResponse(json.loads(STATIC.joinpath("example.json").read_text(encoding="utf-8")))


async def healthz(request: Request) -> Response:
    return JSONResponse({"ok": True, "version": __version__})


async def api_check(request: Request) -> Response:
    try:
        body = await request.json()
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JSONResponse({"error": "Send a JSON body."}, status_code=400)
    if not isinstance(body, dict):
        return JSONResponse({"error": "Send a JSON object."}, status_code=400)
    fields = {k: body.get(k) or None for k in ("url", "html", "jsonld", "category")}
    if any(v is not None and not isinstance(v, str) for v in fields.values()):
        return JSONResponse({"error": "url, html, jsonld and category must be strings."}, status_code=400)
    try:
        result = await anyio.to_thread.run_sync(lambda: check_markup(**fields))
    except CheckError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except FetchError as exc:
        return JSONResponse({"error": str(exc), "fetch_failed": True}, status_code=422)
    return JSONResponse(result)


def _transport_security() -> TransportSecuritySettings:
    """Allow the public hostname (Render sets RENDER_EXTERNAL_HOSTNAME) plus localhost."""
    hosts = ["127.0.0.1:*", "localhost:*", "[::1]:*", "127.0.0.1", "localhost", "testserver"]
    origins = ["http://127.0.0.1:*", "http://localhost:*"]
    extra = [os.environ.get("RENDER_EXTERNAL_HOSTNAME", "")]
    extra += os.environ.get("JSONLD_BENCH_ALLOWED_HOSTS", "").split(",")
    for host in filter(None, (h.strip() for h in extra)):
        hosts.append(host)
        origins.append(f"https://{host}")
    return TransportSecuritySettings(enable_dns_rebinding_protection=True, allowed_hosts=hosts, allowed_origins=origins)


def create_app() -> Starlette:
    mcp_app = mcp_server.streamable_http_app(
        streamable_http_path="/mcp",
        stateless_http=True,
        json_response=True,
        transport_security=_transport_security(),
        max_request_body_size=MAX_BODY_BYTES,
        host="0.0.0.0",
    )

    session_manager = mcp_server.session_manager  # the one bound to mcp_app's routes

    @contextlib.asynccontextmanager
    async def lifespan(app: Starlette):
        async with session_manager.run():
            yield

    routes = [
        Route("/", index),
        Route("/api/check", api_check, methods=["POST"]),
        Route("/api/example", example),
        Route("/healthz", healthz),
        *mcp_app.routes,
    ]
    return Starlette(routes=routes, middleware=[Middleware(LimitMiddleware)], lifespan=lifespan)


app = create_app()
