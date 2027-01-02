"""What the app and the routers share about HTTP."""

from datetime import datetime

from fastapi import APIRouter, Response
from fastapi.responses import JSONResponse


def feature_router() -> APIRouter:
    """The router of a feature."""
    # JSONResponse: FastAPI's default writes some numbers differently (1e-7).
    return APIRouter(default_response_class=JSONResponse)


def send_server_time(response: Response, now: datetime) -> None:
    """In milliseconds since 1970, so that the page does not have to trust the
    clock of the phone."""
    response.headers["X-Server-Time"] = str(int(now.timestamp() * 1000))


def is_page_file(path: str) -> bool:
    """The page and its files, which hold no data.

    True also opens the path without a login, because `login.refuse()` uses this:
    never extend it only for caching."""
    return path == "/" or path.startswith("/static/")
