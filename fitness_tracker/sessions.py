"""The login of each device (0005): the sessions in the database, and the cookie
that holds their secret."""

import hashlib
import secrets
import sqlite3
from dataclasses import dataclass

from fastapi import Request, Response

COOKIE = "fitness_session"

# A device stays logged in this long after its last visit (LOGIN-3).
SESSION_SECONDS = 90 * 24 * 3600
# The last visit is stored only when the stored one is this old, so that not
# every request writes. A session lasts as much longer, never shorter.
TOUCH_SECONDS = 60


@dataclass
class Session:
    token_hash: str
    secure: bool
    renew: bool  # the cookie in the browser gets a new end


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


def visit(conn: sqlite3.Connection, token: str, now: float) -> Session | None:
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


# The cookie.


def over_https(request: Request) -> bool:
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


def set_cookie(response: Response, token: str, secure: bool) -> None:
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
        set_cookie(response, token, session.secure or over_https(request))


def remove_cookie(request: Request, response: Response) -> None:
    secure = request.state.session.secure or over_https(request)
    response.delete_cookie(
        COOKIE, path="/", secure=secure, httponly=True, samesite="strict"
    )
