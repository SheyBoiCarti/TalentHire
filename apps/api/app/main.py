import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

from fastapi import FastAPI
from starlette.datastructures import Headers
from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app import config
from app.errors import error_response, install_error_handlers
from app.routers import ROUTERS

API_PREFIX = "/api/v1"
INTERNAL_HOSTS = frozenset({"api:8000", "api", "127.0.0.1:8000"})
FETCH_HEADERS = ("sec-fetch-site", "sec-fetch-mode", "sec-fetch-dest", "sec-fetch-user")
ORIGINAL_HEADERS = (
    "x-tv-original-host",
    "x-tv-original-origin",
    *("x-tv-original-" + name for name in FETCH_HEADERS),
)
UPLOAD_PATH = re.compile(r"/api/v1/vacancies/[^/]+/(?:uploads|uploads/[^/]+/\d+/replacement|applications/[^/]+/cv)")


class RequestBoundary:
    def __init__(self, app: ASGIApp, settings: config.Settings) -> None:
        self.app = app
        self.settings = settings

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        if not self.allowed(scope, headers):
            await error_response("request_forbidden", 403, "Request is not allowed")(
                scope, receive, send
            )
            return
        try:
            length = int(headers.get("content-length", "0"))
            if length < 0:
                raise ValueError
        except ValueError:
            await error_response("invalid_request", 400, "Invalid request")(scope, receive, send)
            return

        path = scope.get("path", "")
        is_upload = scope["method"] == "POST" and UPLOAD_PATH.fullmatch(path) is not None

        maximum = (201 * 1024 * 1024) if is_upload else self.settings.max_json_bytes
        if length > maximum:
            await error_response("request_too_large", 413, "Request body exceeds the size limit")(
                scope, receive, send
            )
            return

        mutation = scope["method"] not in {"GET", "HEAD", "OPTIONS"}
        content_type = headers.get("content-type", "").split(";", 1)[0].strip().lower()
        json_content = content_type == "application/json"
        multipart_content = content_type == "multipart/form-data"

        if is_upload:
            if not multipart_content:
                await error_response("invalid_request", 422, "Multipart form data required")(
                    scope, receive, send
                )
                return
        elif mutation and (length or "transfer-encoding" in headers) and not json_content:
            await error_response("unsupported_media_type", 415, "A JSON body is required")(
                scope, receive, send
            )
            return

        consumed = 0
        started = False

        async def bounded_receive() -> Message:
            nonlocal consumed
            message = await receive()
            if message["type"] == "http.request":
                body = message.get("body", b"")
                consumed += len(body)
                if consumed > maximum:
                    raise HTTPException(413)
                if not is_upload and body and mutation and not json_content:
                    raise HTTPException(415)
            return message

        async def tracked_send(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, bounded_receive, tracked_send)
        except HTTPException as exc:
            if started:
                raise
            codes = {
                413: ("request_too_large", "Request body exceeds the size limit"),
                415: ("unsupported_media_type", "A JSON body is required"),
                422: ("invalid_request", "Invalid request"),
            }
            code, msg = codes.get(exc.status_code, ("http_error", "Request failed"))
            await error_response(code, exc.status_code, msg)(scope, receive, send)
        except Exception:
            if started:
                raise
            await error_response("internal_error", 500, "An internal error occurred")(
                scope, receive, send
            )

    def allowed(self, scope: Scope, headers: Headers) -> bool:
        # Duplicate security headers and generic forwarded values are never trusted.
        guarded = {
            "host",
            "origin",
            *FETCH_HEADERS,
            "content-length",
            "content-type",
            "transfer-encoding",
            *ORIGINAL_HEADERS,
        }
        if any(len(headers.getlist(name)) > 1 for name in guarded):
            return False
        if any(name.lower().startswith(("x-forwarded-", "forwarded")) for name in headers):
            return False
        host = headers.get("host", "").lower()
        proxy = any(name in headers for name in ORIGINAL_HEADERS)
        if proxy:
            if host not in INTERNAL_HOSTS or "x-tv-original-host" not in headers:
                return False
            # Native Node fetch adds sec-fetch-mode:cors at transport dispatch. It
            # is not original browser metadata; all browser checks use x-tv-original-*.
            if (
                "origin" in headers
                or headers.get("sec-fetch-mode") not in {None, "cors"}
                or any(name in headers for name in FETCH_HEADERS if name != "sec-fetch-mode")
            ):
                return False
            host = headers["x-tv-original-host"].lower()
            origin = headers.get("x-tv-original-origin")
            fetch_site = headers.get("x-tv-original-sec-fetch-site")
            metadata = any("x-tv-original-" + name in headers for name in FETCH_HEADERS)
        else:
            origin = headers.get("origin")
            fetch_site = headers.get("sec-fetch-site")
            metadata = any(name in headers for name in FETCH_HEADERS)
            if host in INTERNAL_HOSTS:
                return (
                    scope["method"] == "GET"
                    and scope["path"] == API_PREFIX + "/health"
                    and origin is None
                    and not metadata
                )
        if scope["method"] not in {"GET", "HEAD", "OPTIONS"} and metadata and origin is None:
            return False
        allowed_hosts = {
            urlsplit(origin).netloc.lower() for origin in self.settings.browser_origins
        }
        if self.settings.app_env == "test":
            allowed_hosts.add("testserver")
        return (
            host in allowed_hosts
            and (origin is None or origin in self.settings.browser_origins)
            and fetch_site in {None, "same-origin", "same-site", "none"}
        )


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    with config.writer_lock(config.settings):
        yield


def create_app() -> FastAPI:
    app = FastAPI(title="TalentVector API", version="0.1.0", lifespan=lifespan)
    install_error_handlers(app)
    app.add_middleware(RequestBoundary, settings=config.settings)
    for router in ROUTERS:
        app.include_router(router, prefix=API_PREFIX)
    return app
