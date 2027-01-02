"""The login with one password (0005, ADR 0006): what needs it, and the routes to
log in, log out and change the password (0010). The password is in passwords.py,
the sessions and the cookie are in sessions.py."""

from datetime import datetime
from typing import Any
from urllib.parse import urlsplit

from fastapi import Request, Response
from starlette.types import ASGIApp, Receive, Scope, Send

from fitness_tracker.dependencies import Connect, Database, Now
from fitness_tracker.errors import INVALID_REQUEST, ApiError, error_response, read
from fitness_tracker.passwords import (
    NOT_SET_UP,
    WRONG,
    Refusal,
    RefusedPassword,
    check_new_password,
    check_password,
    hash_password,
    matches,
    password_missing,
)
from fitness_tracker.routing import feature_router, is_page_file
from fitness_tracker.sessions import (
    COOKIE,
    create_session,
    over_https,
    remove_cookie,
    set_cookie,
    visit,
)
from fitness_tracker.validation import InputModel

LOGIN_PATH = "/api/login"

NOT_LOGGED_IN = "Bitte melde dich an."
OLD_WRONG = "Das alte Passwort ist falsch."


# What needs the login.


def _from_another_site(request: Request) -> bool:
    """Whether a browser says that another website sends this change. Its cookie
    is not sent anyway (SameSite), but another port or subdomain counts as the
    same site there."""
    if request.method in ("GET", "HEAD"):
        return False
    site = request.headers.get("sec-fetch-site")
    if site is not None:
        return site not in ("same-origin", "none")
    # Older browsers. Programs send neither header, and have no cookie to misuse.
    origin = request.headers.get("origin")
    if origin is None:
        return False
    try:
        host = urlsplit(origin).netloc
    except ValueError:  # such as "http://["
        return True
    return host != request.headers.get("host")


def refuse(request: Request) -> Response | None:
    """The one place that locks the app: everything but the page needs a login,
    also what is added later and addresses that do not exist. None: go on."""
    if is_page_file(request.scope["path"]):
        return None
    if _from_another_site(request):
        return error_response(INVALID_REQUEST, 403)
    if request.scope["path"] == LOGIN_PATH and request.method == "POST":
        return None
    connect: Connect = request.app.state.connect
    clock = request.app.state.clock
    token = request.cookies.get(COOKIE)
    with connect() as conn:
        session = visit(conn, token, clock().timestamp()) if token else None
        if session:
            request.state.session = session
            return None
        missing = password_missing(conn)
    message = NOT_SET_UP if missing else NOT_LOGGED_IN
    body = Refusal(message=message, password_missing=missing)
    return error_response(body, 401)


class OnlyHttp:
    """refuse() sees HTTP requests only. Everything else, such as a WebSocket, is
    refused here, also a route that is added later (LOGIN-1)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] in ("http", "lifespan"):
            await self.app(scope, receive, send)
        elif scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})


# The routes.

router = feature_router()


class LoginInput(InputModel):
    password: str


def _log_in(request: Request, connect: Connect, password: str, now: datetime) -> str:
    stored, _ = check_password(connect, password, now.timestamp())
    with connect() as conn:
        secure = over_https(request)
        token = create_session(conn, now.timestamp(), secure, stored)
    if token is None:
        raise ApiError(WRONG, 401)
    return token


@router.post(LOGIN_PATH, status_code=204)
def log_in(
    request: Request,
    response: Response,
    body: dict[Any, Any],
    database: Database,
    now: Now,
) -> None:
    password = read(LoginInput, body).password
    token = _log_in(request, database, password, now)
    set_cookie(response, token, over_https(request))


class PasswordInput(InputModel):
    old_password: str
    new_password: str


def _change_password(
    connect: Connect, entered: PasswordInput, own: str, now: float
) -> None:
    """LOGIN-16. `own`: the token hash of this device, which stays logged in."""
    # First: an error in the new password does not count (LOGIN-17).
    try:
        check_new_password(entered.new_password)
    except RefusedPassword as refused:
        raise ApiError(refused.german) from None
    # 422 and not 401, which would tell the page that the login has ended.
    checked, repeated = check_password(
        connect, entered.old_password, now, OLD_WRONG, 422, entered.new_password
    )
    # Outside the transaction: slow.
    new = "" if repeated else hash_password(entered.new_password)
    # One transaction: an error in it rolls everything back.
    with connect() as conn:
        # Ends the count of wrong passwords, as a login does. Written first: from
        # here on nobody else changes anything.
        [stored] = conn.execute(
            "UPDATE login SET failures = 0, blocked_until = 0 RETURNING password_hash"
        ).fetchone()
        # Logged out while the passwords were hashed?
        query = "SELECT 1 FROM session WHERE token_hash = ?"
        if not conn.execute(query, (own,)).fetchone():
            body = Refusal(message=NOT_LOGGED_IN, password_missing=False)
            raise ApiError(body, 401)
        if stored != checked:
            # Changed meanwhile. By this very request, sent twice at once?
            if not matches(entered.new_password, stored):
                raise ApiError(OLD_WRONG)
        elif not repeated:
            conn.execute("UPDATE login SET password_hash = ?", (new,))
            conn.execute("DELETE FROM session WHERE token_hash <> ?", (own,))


@router.post("/api/password", status_code=204)
def change_password(
    request: Request, body: dict[Any, Any], database: Database, now: Now
) -> None:
    entered = read(PasswordInput, body)
    own = request.state.session.token_hash
    _change_password(database, entered, own, now.timestamp())


@router.post("/api/logout", status_code=204)
def log_out(request: Request, response: Response, database: Database) -> None:
    with database() as conn:
        token_hash = request.state.session.token_hash
        conn.execute("DELETE FROM session WHERE token_hash = ?", (token_hash,))
    remove_cookie(request, response)


@router.post("/api/logout-all", status_code=204)
def log_out_everywhere(
    request: Request, response: Response, database: Database
) -> None:
    with database() as conn:
        conn.execute("DELETE FROM session")
    remove_cookie(request, response)
