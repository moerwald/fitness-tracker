import logging
import os
import re
from collections.abc import Callable
from datetime import UTC, datetime
from functools import partial
from pathlib import Path

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.middleware.base import RequestResponseEndpoint

from fitness_tracker import (
    body_weight,
    calendar_days,
    db,
    exercises,
    login,
    progress,
    workouts,
)
from fitness_tracker.errors import INVALID_REQUEST, ApiError, Error

STATIC = Path(__file__).parent / "static"

# Requests for other host names are refused, against DNS rebinding. On a server
# the setting adds the one name of its address (HOST-3).
LOCAL_HOSTS = ("127.0.0.1", "localhost")
HOST_SETTING = "FITNESS_TRACKER_HOST"
# One full DNS name such as fitness.tail1234.ts.net: no wildcard, no port, no
# scheme and no IP address (the last part starts with a letter).
DNS_LABEL = "[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?"
DNS_NAME = re.compile(rf"({DNS_LABEL}\.)+(?=[a-z]){DNS_LABEL}")

# 'unsafe-eval' is needed by Alpine.js.
SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; script-src 'self' 'unsafe-eval';"
    " style-src 'self'; img-src data:; connect-src 'self'; base-uri 'none';"
    " form-action 'self'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}

HTTP_MESSAGES = {
    404: "Nicht gefunden.",
    405: "Diese Aktion ist nicht möglich.",
}


def utc_now() -> datetime:
    return datetime.now(UTC)


def _public_host() -> str:
    """The name from the setting, or "" without one. A wrong value stops the
    start: to guess would lock the user out or open the app to other names."""
    value = os.environ.get(HOST_SETTING, "")
    name = value.lower()
    if value and not (value.isascii() and DNS_NAME.fullmatch(name)):
        raise ValueError(
            f"{HOST_SETTING} is {value!r}. It must be one full host name such as"
            " fitness.tail1234.ts.net, without https://, port, path or wildcard."
        )
    return name


def _error(
    message: str, status: int, headers: dict[str, str] | None = None
) -> JSONResponse:
    return JSONResponse(Error(message=message).model_dump(), status, headers)


def create_app(
    db_path: Path | str | None = None, clock: Callable[[], datetime] = utc_now
) -> FastAPI:
    public_host = _public_host()
    hosts = "|".join(map(re.escape, filter(None, (*LOCAL_HOSTS, public_host))))
    allowed_host = re.compile(f"({hosts})(:[0-9]+)?")
    path = Path(db_path) if db_path else db.path_from_env()
    db.migrate(path)
    # The generated API docs are English and load scripts from other servers.
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    # For the dependencies in dependencies.py.
    app.state.connect = partial(db.connect, path)
    app.state.clock = clock
    # For the cookie in login.py.
    app.state.public_host = public_host
    app.add_middleware(login.OnlyHttp)

    @app.middleware("http")
    async def protect(request: Request, call_next: RequestResponseEndpoint) -> Response:
        response: Response
        if not allowed_host.fullmatch(request.headers.get("host", "")):
            response = _error(INVALID_REQUEST, 400)
        else:
            try:
                # In a thread: it reads the database.
                refusal = await run_in_threadpool(login.refuse, request)
                response = refusal or await call_next(request)
                login.renew_cookie(request, response)
            except Exception:
                # Handled here, so that this answer gets the headers too.
                logging.getLogger("uvicorn.error").exception("Request failed")
                response = _error("Fehler auf dem Server.", 500)
        response.headers.update(SECURITY_HEADERS)
        # The page consists of several files. The browser has to ask if they are
        # still current, so that a new file never meets an old one. Everything
        # else holds data and is not stored (LOGIN-12).
        url_path = request.scope["path"]
        page_file = url_path == "/" or url_path.startswith("/static/")
        response.headers["Cache-Control"] = "no-cache" if page_file else "no-store"
        return response

    @app.exception_handler(ApiError)
    def api_error(request: Request, error: ApiError) -> JSONResponse:
        return JSONResponse(error.body.model_dump(), error.status, error.headers)

    @app.exception_handler(RequestValidationError)
    def invalid_request(
        request: Request, error: RequestValidationError
    ) -> JSONResponse:
        return _error(INVALID_REQUEST, 422)

    @app.exception_handler(HTTPException)
    def http_error(request: Request, error: HTTPException) -> JSONResponse:
        message = HTTP_MESSAGES.get(error.status_code, INVALID_REQUEST)
        headers = dict(error.headers) if error.headers else None
        return _error(message, error.status_code, headers)

    app.include_router(login.router)
    app.include_router(exercises.router)
    app.include_router(workouts.router)
    app.include_router(progress.router)
    app.include_router(body_weight.router)
    app.include_router(calendar_days.router)

    @app.get("/")
    def page() -> FileResponse:
        return FileResponse(STATIC / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app
