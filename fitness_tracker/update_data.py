"""The data steps of an update (0007, part 3). fitness_tracker.update pipes this
file into "python -" in a container of the version that ran before the update, so
it uses the standard library only and imports nothing of the app. The app is
stopped while it changes the database.

    keep NAME            a consistent copy of the database, next to it
    restore NAME         the database is that copy again; sessions stay
    compare NAME KNOWN   is all data of the copy still there, unchanged?
    session-add HASH     a login for the check of a new version
    session-remove HASH
    clean DAYS           delete copies of updates that are older
"""

import os
import sqlite3
import sys
import time
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

KEPT = ".before-update-"
STAMP = "%Y%m%dT%H%M%S.%fZ"


def write(target: Path, data: bytes) -> None:
    """All or nothing, also when the power goes (HOST-22)."""
    unfinished = target.with_name(target.name + ".unfinished")
    handle = os.open(unfinished, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with open(handle, "wb") as file:
        file.write(data)
        file.flush()
        os.fsync(file.fileno())
    os.replace(unfinished, target)
    folder = os.open(target.parent, os.O_RDONLY)
    try:
        os.fsync(folder)
    finally:
        os.close(folder)


def open_existing(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"{path.as_uri()}?mode=rw", uri=True, timeout=30)


def keep(database: Path, kept: Path) -> None:
    with (
        closing(open_existing(database)) as live,
        closing(sqlite3.connect(":memory:")) as copy,
    ):
        live.backup(copy)
        write(kept, copy.serialize())


def restore(database: Path, kept: Path) -> None:
    data = kept.read_bytes()
    # First: SQLite would apply a journal of the new version to the old data.
    for suffix in ("-journal", "-wal", "-shm"):
        database.with_name(database.name + suffix).unlink(missing_ok=True)
    write(database, data)


def columns(conn: sqlite3.Connection, table: str) -> list[str]:
    return [row[1] for row in conn.execute(f'PRAGMA table_info("{table}")')]


def rows(conn: sqlite3.Connection, table: str, names: list[str]) -> list[str]:
    selected = ", ".join(f'"{name}"' for name in names)
    return sorted(map(repr, conn.execute(f'SELECT {selected} FROM "{table}"')))


def difference(
    before: sqlite3.Connection, after: sqlite3.Connection, known: int
) -> str:
    """Why the data after is not the data before, or "". Only names of tables:
    never a value."""
    if after.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        return "the database is damaged"
    old = before.execute("PRAGMA user_version").fetchone()[0]
    new = after.execute("PRAGMA user_version").fetchone()[0]
    # Newer than the server files know: its backup would refuse the database.
    if not old <= new <= known:
        return f"the database has schema {new}, expected {old} to {known}"
    query = "SELECT name FROM sqlite_master WHERE type = 'table'"
    for (table,) in before.execute(query).fetchall():
        # The app changes its logins by itself while it runs.
        if table.startswith("sqlite_") or table == "session":
            continue
        # Of the login only the password: wrong guesses are counted.
        names = ["password_hash"] if table == "login" else columns(before, table)
        if not set(names) <= set(columns(after, table)):
            return f"the table {table} or one of its columns is gone"
        if rows(before, table, names) != rows(after, table, names):
            return f"the rows of the table {table} have changed"
    return ""


def compare(database: Path, kept: Path, known: int) -> str:
    try:
        with (
            closing(open_existing(kept)) as before,
            closing(open_existing(database)) as after,
        ):
            return difference(before, after, known)
    except (sqlite3.Error, OSError) as error:
        return f"the database cannot be read ({type(error).__name__})"


def session(database: Path, sql: str, values: tuple[object, ...]) -> None:
    with closing(open_existing(database)) as conn, conn:
        conn.execute(sql, values)


def clean(database: Path, days: int) -> None:
    """By the time in the name, which a copy of the volume does not change."""
    oldest = datetime.now(UTC) - timedelta(days=days)
    for file in database.parent.glob(f"{database.name}{KEPT}*"):
        stamp = file.name.partition(KEPT)[2].split("_")[0]
        try:
            made = datetime.strptime(stamp.removesuffix(".unfinished"), STAMP)
        except ValueError:
            continue
        if made.replace(tzinfo=UTC) < oldest:
            file.unlink()
            print(f"Deleted the kept data of an update: {file.name}")


def main() -> None:
    database = Path(os.environ["FITNESS_TRACKER_DB"]).resolve()
    match sys.argv[1:]:
        case ["keep", name]:
            keep(database, database.parent / name)
        case ["restore", name]:
            restore(database, database.parent / name)
        case ["compare", name, known]:
            print(compare(database, database.parent / name, int(known)) or "same")
        case ["session-add", token_hash]:
            session(
                database,
                "INSERT INTO session (token_hash, last_seen, secure) VALUES (?, ?, 1)",
                (token_hash, time.time()),
            )
        case ["session-remove", token_hash]:
            session(database, "DELETE FROM session WHERE token_hash = ?", (token_hash,))
        case ["clean", days]:
            clean(database, int(days))
        case _:
            sys.exit(__doc__)


if __name__ == "__main__":
    main()
