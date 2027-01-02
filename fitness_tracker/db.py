import logging
import os
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager, suppress
from pathlib import Path

DEFAULT_PATH = Path(__file__).resolve().parent.parent / "data" / "fitness-tracker.db"

# The files SQLite puts next to a database. Left from another one, SQLite would
# apply them to a new database and destroy it.
SIDE_FILES = ("-journal", "-wal", "-shm")

# One entry per schema version. Never edit a released entry, append a new one.
MIGRATIONS = [
    (
        """
        CREATE TABLE exercise (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            -- Caseless form of the name: SQLite NOCASE ignores only ASCII case.
            name_key TEXT NOT NULL UNIQUE
        )
        """,
        # AUTOINCREMENT: a higher workout id always means "logged later".
        """
        CREATE TABLE workout (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            exercise_id INTEGER NOT NULL REFERENCES exercise (id) ON DELETE CASCADE,
            day TEXT NOT NULL,
            note TEXT NOT NULL,
            -- ID of the form that created it: a repeated request adds nothing.
            form_id TEXT UNIQUE
        )
        """,
        "CREATE INDEX workout_history ON workout (exercise_id, day, id)",
        """
        CREATE TABLE workout_set (
            workout_id INTEGER NOT NULL REFERENCES workout (id) ON DELETE CASCADE,
            position INTEGER NOT NULL,
            weight REAL NOT NULL CHECK (weight >= 0),
            reps INTEGER NOT NULL CHECK (reps >= 1),
            PRIMARY KEY (workout_id, position)
        )
        """,
    ),
    (
        # AUTOINCREMENT: the id of a deleted value is never given to a new one. A
        # value that is changed or replaced keeps its id.
        """
        CREATE TABLE body_weight (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            day TEXT NOT NULL UNIQUE,
            weight REAL NOT NULL CHECK (weight > 0)
        )
        """,
    ),
    (
        # The one password (0005), and how many wrong ones came in a row. Times
        # are seconds since 1970.
        """
        CREATE TABLE login (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            password_hash TEXT NOT NULL,
            failures INTEGER NOT NULL DEFAULT 0,
            blocked_until REAL NOT NULL DEFAULT 0
        )
        """,
        # One row for each device that is logged in. Only a hash of the cookie's
        # value is stored. `secure`: the login came over HTTPS.
        """
        CREATE TABLE session (
            token_hash TEXT PRIMARY KEY,
            last_seen REAL NOT NULL,
            secure INTEGER NOT NULL
        )
        """,
    ),
]


def path_from_env() -> Path:
    return Path(os.environ.get("FITNESS_TRACKER_DB") or DEFAULT_PATH)


def make_private(path: Path) -> None:
    """Only the user of the app can read the database (HOST-8), also a file that
    exists already. SQLite gives a new side file the rights of the database."""
    # O_EXCL: an existing file is not opened, because closing it would drop the
    # locks that SQLite holds on it in this process.
    with suppress(FileExistsError):
        os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
    for suffix in ("", *SIDE_FILES):
        file = path.with_name(path.name + suffix)
        with suppress(FileNotFoundError):
            if file.stat().st_mode & 0o077:
                try:
                    file.chmod(0o600)
                except PermissionError:
                    # Another user's file that the app may write: still usable
                    # (HOST-10). No path in the log, it can name the user.
                    logging.getLogger("uvicorn.error").warning(
                        "Others may be able to read the database. Its rights cannot"
                        " be changed, because it belongs to another user."
                    )


def start_writing(conn: sqlite3.Connection) -> None:
    """Takes the write lock now: nobody else writes between what the transaction
    reads next and what it saves."""
    conn.execute("BEGIN IMMEDIATE")


def schema_version(conn: sqlite3.Connection) -> int:
    """How many entries of MIGRATIONS the database has had."""
    version: int = conn.execute("PRAGMA user_version").fetchone()[0]
    return version


def upgrade(conn: sqlite3.Connection, name: str) -> None:
    """Brings an open database to the schema of this version, also a backup that
    is put back. `conn` must be in autocommit mode (isolation_level=None)."""
    start_writing(conn)
    version = schema_version(conn)
    if version > len(MIGRATIONS):
        raise RuntimeError(f"{name} has schema version {version}, too new")
    for number, statements in enumerate(MIGRATIONS[version:], version + 1):
        for statement in statements:
            conn.execute(statement)
        conn.execute(f"PRAGMA user_version = {number}")
    conn.execute("COMMIT")


def migrate(path: Path) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    make_private(path)
    # Closing without COMMIT rolls back, so a failed migration changes nothing.
    with closing(sqlite3.connect(path, isolation_level=None)) as conn:
        upgrade(conn, str(path))


@contextmanager
def connect(path: Path) -> Iterator[sqlite3.Connection]:
    """One transaction: committed at the end, rolled back on an exception."""
    with closing(sqlite3.connect(path)) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        with conn:
            yield conn
