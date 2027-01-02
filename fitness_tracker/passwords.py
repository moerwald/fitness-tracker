"""The one password (0005): how it is hashed, what a new one needs, and counting
the wrong guesses (LOGIN-4)."""

import hashlib
import hmac
import math
import secrets
import sqlite3
import unicodedata

from fitness_tracker.dependencies import Connect
from fitness_tracker.errors import ApiError, Error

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

NOT_SET_UP = "Auf dem Server muss zuerst ein Passwort gesetzt werden."
WRONG = "Das Passwort ist falsch."
TOO_MANY = "Zu viele falsche Passwörter."


class Refusal(Error):
    # The page then says so instead of asking for a password (LOGIN-9).
    password_missing: bool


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


def matches(password: str, stored: str) -> bool:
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


def password_missing(conn: sqlite3.Connection) -> bool:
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
    if len(password) <= MAX_LENGTH and matches(password, stored):
        return stored, False
    if new_password is None or not matches(new_password, stored):
        wait = blocked_until - now
        after = f" {TOO_MANY} Bitte {_wait(wait)} warten." if wait > 0 else ""
        raise ApiError(wrong + after, status)
    return stored, True
