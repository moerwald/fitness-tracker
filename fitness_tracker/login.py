"""The login with one password (0005, ADR 0006): what needs it, the password, the
sessions, and the routes to log in, log out and change the password (0010)."""

import hashlib
import hmac
import math
import secrets
import sqlite3
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from urllib.parse import urlsplit

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from fitness_tracker.dependencies import Connect, Database, Now
from fitness_tracker.errors import INVALID_REQUEST, ApiError, Error, read
from fitness_tracker.validation import InputModel

LOGIN_PATH = "/api/login"
COOKIE = "fitness_session"

# A device stays logged in this long after its last visit (LOGIN-3).
SESSION_SECONDS = 90 * 24 * 3600
# The last visit is stored only when the stored one is this old, so that not
# every request writes. A session lasts as much longer, never shorter.
TOUCH_SECONDS = 60

# In characters. The upper limit keeps a huge input from costing anything.
MIN_LENGTH = 12
MAX_LENGTH = 1000

# LOGIN-4.
FREE_FAILURES = 5
FIRST_WAIT = 60
LONGEST_WAIT = 3600

# scrypt with n, r, p as OWASP suggests for 32 MiB of memory: about 0.2 seconds
# for one check. At most FREE_FAILURES checks run at the same time.
SCRYPT = (2**15, 8, 3)

NOT_LOGGED_IN = "Bitte melde dich an."
NOT_SET_UP = "Auf dem Server muss zuerst ein Passwort gesetzt werden."
WRONG = "Das Passwort ist falsch."
OLD_WRONG = "Das alte Passwort ist falsch."
TOO_MANY = "Zu viele falsche Passwörter."


class Refusal(Error):
    # The page then says so instead of asking for a password (LOGIN-9).
    password_missing: bool


@dataclass
class Session:
    token_hash: str
    secure: bool
    renew: bool  # the cookie in the browser gets a new end


# The password.


def normalised(password: str) -> str:
    """The same characters, however a keyboard has put them together."""
    return unicodedata.normalize("NFC", password)


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(
        # A lone surrogate from JSON is just a wrong password, not a crash.
        normalised(password).encode("utf-8", "surrogatepass"),
        salt=salt,
        n=n,
        r=r,
        p=p,
        # OpenSSL stops at 32 MiB unless it is told more.
        maxmem=2 * 128 * n * r,
        dklen=32,
    )


def hash_password(password: str) -> str:
    """With a random salt. The parameters are stored next to the hash."""
    salt = secrets.token_bytes(16)
    n, r, p = SCRYPT
    digest = _scrypt(password, salt, n, r, p)
    return f"scrypt${n}${r}${p}${salt.hex()}${digest.hex()}"


def _matches(password: str, stored: str) -> bool:
    _, n, r, p, salt, digest = stored.split("$")
    entered = _scrypt(password, bytes.fromhex(salt), int(n), int(r), int(p))
    return hmac.compare_digest(entered, bytes.fromhex(digest))


class RefusedPassword(ValueError):
    """Why a new password is refused: in English for the command on the server,
    in German for the page."""

    def __init__(self, english: str, german: str) -> None:
        super().__init__(english)
        self.german = german


def check_new_password(password: str) -> None:
    """Raises RefusedPassword, for the command and for the app."""
    length = len(normalised(password))
    if length < MIN_LENGTH:
        raise RefusedPassword(
            f"The password needs at least {MIN_LENGTH} characters.",
            f"Das neue Passwort braucht mindestens {MIN_LENGTH} Zeichen.",
        )
    if max(length, len(password)) > MAX_LENGTH:
        raise RefusedPassword(
            f"The password may have at most {MAX_LENGTH} characters.",
            f"Das neue Passwort darf höchstens {MAX_LENGTH} Zeichen haben.",
        )
    try:
        password.encode("utf-8")
    except UnicodeEncodeError:
        raise RefusedPassword(
            "The password is not valid UTF-8.",
            "Das neue Passwort enthält ungültige Zeichen.",
        ) from None


def set_password(conn: sqlite3.Connection, password: str) -> None:
    """Also logs out all devices and ends a waiting time (LOGIN-8). A password
    that is refused changes nothing and raises a ValueError."""
    check_new_password(password)
    conn.execute(
        "INSERT OR REPLACE INTO login (id, password_hash) VALUES (1, ?)",
        (hash_password(password),),
    )
    conn.execute("DELETE FROM session")


def _password_missing(conn: sqlite3.Connection) -> bool:
    return not conn.execute("SELECT 1 FROM login").fetchall()


def _wait(seconds: float) -> str:
    whole = math.ceil(seconds)
    if whole < 60:
        return f"{whole} Sekunde{'' if whole == 1 else 'n'}"
    minutes = math.ceil(whole / 60)
    return f"{minutes} Minute{'' if minutes == 1 else 'n'}"


# In SQL: the waiting time after so many wrong passwords in a row.
_DELAY_AFTER = "min(:first * (1 << max(0, min({} - :free, 16))), :longest)"
_DELAY = _DELAY_AFTER.format("failures")
_NEXT_DELAY = _DELAY_AFTER.format("failures + 1")


def _count_attempt(connect: Connect, now: float) -> tuple[str, float]:
    """Counts the attempt as a wrong one before the password is checked, so that
    many requests at the same moment get no more checks than one after another
    (LOGIN-4). Returns the stored hash and until when the next attempt has to
    wait. Raises if this one has to wait or no password is set."""
    values = {
        "now": now,
        "free": FREE_FAILURES,
        "first": FIRST_WAIT,
        "longest": LONGEST_WAIT,
    }
    with connect() as conn:
        # The server's clock was ahead when the waiting time began: it lasts no
        # longer than it was meant to, counted from now. It only gets shorter.
        conn.execute(
            f"UPDATE login SET blocked_until = :now + {_DELAY}"
            f" WHERE blocked_until > :now + {_DELAY}",
            values,
        )
        # One statement: no other request can come between reading and counting.
        rows = conn.execute(
            f"""
            UPDATE login SET
                failures = failures + 1,
                blocked_until = CASE WHEN failures + 1 < :free THEN 0
                    ELSE :now + {_NEXT_DELAY}
                END
            WHERE blocked_until <= :now
            RETURNING password_hash, blocked_until
            """,
            values,
        ).fetchall()
        if rows:
            return rows[0]["password_hash"], rows[0]["blocked_until"]
        blocked = conn.execute("SELECT blocked_until FROM login").fetchall()
    if not blocked:
        raise ApiError(Refusal(message=NOT_SET_UP, password_missing=True), 401)
    seconds = blocked[0]["blocked_until"] - now
    raise ApiError(
        f"{TOO_MANY} Bitte noch {_wait(seconds)} warten.",
        429,
        {"Retry-After": str(math.ceil(seconds))},
    )


def check_password(
    connect: Connect,
    password: str,
    now: float,
    wrong: str = WRONG,
    status: int = 401,
    new_password: str | None = None,
) -> tuple[str, bool]:
    """The stored hash, if the password is right. Otherwise an ApiError, with
    `wrong` and `status` for a wrong one.

    With `new_password`, a wrong password is also accepted if the new one is the
    stored one: a change that is sent twice. Then the second value is True."""
    # Nothing is typed by mistake, so it is no attempt.
    if not password:
        raise ApiError(wrong, status)
    stored, blocked_until = _count_attempt(connect, now)
    # Outside the transaction: a check takes a while. The length is checked
    # first, so that a huge input costs nothing.
    if len(password) <= MAX_LENGTH and _matches(password, stored):
        return stored, False
    if new_password is None or not _matches(new_password, stored):
        wait = blocked_until - now
        after = f" {TOO_MANY} Bitte {_wait(wait)} warten." if wait > 0 else ""
        raise ApiError(wrong + after, status)
    return stored, True


# The sessions.


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_session(
    conn: sqlite3.Connection, now: float, secure: bool, password_hash: str
) -> str | None:
    """The value for the cookie: 256 random bits. None if the password has been
    changed since it was checked: the old one must not log in anymore."""
    token = secrets.token_urlsafe(32)
    conn.execute(
        "DELETE FROM session WHERE last_seen < ?",
        (now - SESSION_SECONDS - TOUCH_SECONDS,),
    )
    cursor = conn.execute(
        "INSERT INTO session (token_hash, last_seen, secure)"
        " SELECT ?, ?, ? FROM login WHERE password_hash = ?",
        (_digest(token), now, secure, password_hash),
    )
    if not cursor.rowcount:
        return None
    # Only a right password ends the count.
    conn.execute("UPDATE login SET failures = 0, blocked_until = 0")
    return token


def _visit(conn: sqlite3.Connection, token: str, now: float) -> Session | None:
    token_hash = _digest(token)
    query = (
        # Without a password nobody gets in (LOGIN-9).
        "SELECT last_seen, secure, (SELECT max(last_seen) FROM session) AS newest"
        " FROM session, login WHERE token_hash = ?"
    )
    rows = conn.execute(query, (token_hash,)).fetchall()
    if rows and rows[0]["newest"] > now:
        # The server's clock was ahead. No session, also not an unused one, lasts
        # longer than 90 days from now.
        conn.execute("UPDATE session SET last_seen = ? WHERE last_seen > ?", (now, now))
        rows = conn.execute(query, (token_hash,)).fetchall()
    if not rows:
        return None
    age = now - rows[0]["last_seen"]
    if age > SESSION_SECONDS + TOUCH_SECONDS:
        return None
    renew = age >= TOUCH_SECONDS
    if renew:
        conn.execute(
            "UPDATE session SET last_seen = ? WHERE token_hash = ?", (now, token_hash)
        )
    return Session(token_hash, bool(rows[0]["secure"]), renew)


# What needs the login.


def _public(request: Request) -> bool:
    """The page and its files, which hold no data."""
    path: str = request.scope["path"]
    return path == "/" or path.startswith("/static/")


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
    if _public(request):
        return None
    if _from_another_site(request):
        return JSONResponse(Error(message=INVALID_REQUEST).model_dump(), 403)
    if request.scope["path"] == LOGIN_PATH and request.method == "POST":
        return None
    connect: Connect = request.app.state.connect
    clock = request.app.state.clock
    token = request.cookies.get(COOKIE)
    with connect() as conn:
        session = _visit(conn, token, clock().timestamp()) if token else None
        if session:
            request.state.session = session
            return None
        missing = _password_missing(conn)
    message = NOT_SET_UP if missing else NOT_LOGGED_IN
    body = Refusal(message=message, password_missing=missing)
    return JSONResponse(body.model_dump(), 401)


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


# The cookie.


def _over_https(request: Request) -> bool:
    """The name of the server's address is only reached over HTTPS (HOST-3):
    Tailscale Serve passes it on, and the app itself sees HTTP, from an address
    of Docker that uvicorn does not trust for X-Forwarded-Proto. Otherwise the
    scheme is https when the app gets HTTPS itself or from a trusted proxy. The
    browser's Origin says how the page was opened, whatever a proxy does.
    Forging any of these only makes the cookie stricter."""
    origin = request.headers.get("origin", "")
    return (
        request.url.hostname == request.app.state.public_host
        or request.url.scheme == "https"
        or origin.startswith("https://")
    )


def _set_cookie(response: Response, token: str, secure: bool) -> None:
    response.set_cookie(
        COOKIE,
        token,
        max_age=SESSION_SECONDS + TOUCH_SECONDS,
        path="/",
        secure=secure,
        httponly=True,
        samesite="strict",
    )


def renew_cookie(request: Request, response: Response) -> None:
    """After a visit that was stored: the browser keeps the cookie 90 days from
    now on. Not after logging out, which removes it."""
    session: Session | None = getattr(request.state, "session", None)
    if session and session.renew and "set-cookie" not in response.headers:
        token = request.cookies[COOKIE]
        _set_cookie(response, token, session.secure or _over_https(request))


# The routes.

router = APIRouter(default_response_class=JSONResponse)


class LoginInput(InputModel):
    password: str


def _log_in(request: Request, connect: Connect, password: str, now: datetime) -> str:
    stored, _ = check_password(connect, password, now.timestamp())
    with connect() as conn:
        secure = _over_https(request)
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
    _set_cookie(response, token, _over_https(request))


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
            if not _matches(entered.new_password, stored):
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


def _remove_cookie(request: Request, response: Response) -> None:
    secure = request.state.session.secure or _over_https(request)
    response.delete_cookie(
        COOKIE, path="/", secure=secure, httponly=True, samesite="strict"
    )


@router.post("/api/logout", status_code=204)
def log_out(request: Request, response: Response, database: Database) -> None:
    with database() as conn:
        token_hash = request.state.session.token_hash
        conn.execute("DELETE FROM session WHERE token_hash = ?", (token_hash,))
    _remove_cookie(request, response)


@router.post("/api/logout-all", status_code=204)
def log_out_everywhere(
    request: Request, response: Response, database: Database
) -> None:
    with database() as conn:
        conn.execute("DELETE FROM session")
    _remove_cookie(request, response)
