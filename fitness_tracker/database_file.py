"""The database file as a whole, for the backup (0007). It runs where the app
runs, in its container or with uv:

    python -m fitness_tracker.database_file snapshot     # a copy to stdout
    python -m fitness_tracker.database_file replace      # from stdin
    python -m fitness_tracker.database_file put-back FILE  # a kept file

fitness_tracker.backup calls the first two. A copy is made with the backup
function of SQLite, never by copying the file, and it stays in memory: no
readable file is left behind, also if this is interrupted. The only files
written are the database and the data that is kept before it is replaced.
"""

import hashlib
import os
import sqlite3
import sys
from collections import Counter
from collections.abc import Iterator
from contextlib import closing, contextmanager, suppress
from datetime import UTC, datetime
from pathlib import Path

from fitness_tracker import db

KEPT = ".before-restore-"
# While a kept file or a new database is written. Removed by the next run.
UNFINISHED = ".unfinished"
# How long to wait for the app to finish saving.
BUSY_SECONDS = 30
# SQLite's codes for "damaged" and "not a database". Others, such as "busy",
# say nothing about the file.
DAMAGED = (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB)
# What SQLite itself adds if somebody runs ANALYZE. Nothing else may differ from
# the schema of the app.
STATISTICS = {
    ("table", name, name, f"CREATE TABLE {name}({columns})")
    for name, columns in (
        ("sqlite_stat1", "tbl,idx,stat"),
        ("sqlite_stat4", "tbl,idx,neq,nlt,ndlt,sample"),
    )
}
# The files SQLite puts next to a database. Left from another one, SQLite would
# apply them to a new database and destroy it.
SIDE_FILES = ("-journal", "-wal", "-shm")


class Refused(Exception):
    """Why the data cannot be used. Nothing was changed."""


def _memory() -> sqlite3.Connection:
    return sqlite3.connect(":memory:", isolation_level=None)


def _open(path: Path) -> sqlite3.Connection:
    """An existing database only: a new, empty one must never be backed up."""
    uri = f"{path.resolve().as_uri()}?mode=rw"
    return sqlite3.connect(uri, uri=True, isolation_level=None, timeout=BUSY_SECONDS)


def _copy(source: sqlite3.Connection) -> bytes:
    """All of it at one moment, also while the app saves."""
    with closing(_memory()) as copy:
        source.backup(copy)
        return copy.serialize()


def snapshot(path: Path) -> bytes:
    remove_unfinished(path)
    if not path.is_file():
        raise Refused(f"There is no database at {path}.")
    try:
        with closing(_open(path)) as live:
            return _copy(live)
    except sqlite3.Error as error:
        raise Refused(f"The database cannot be read: {error}.") from None


def _schema(conn: sqlite3.Connection) -> Counter[tuple[object, ...]]:
    """All tables, indexes, triggers and views, with the text that made them."""
    return Counter(
        conn.execute("SELECT type, name, tbl_name, sql FROM sqlite_master").fetchall()
    )


def _of_the_app(conn: sqlite3.Connection, version: int) -> bool:
    """Whether the schema is the one the migrations make. A forged database could
    otherwise bring a trigger that undoes what a restore does."""
    with closing(_memory()) as fresh:
        for statements in db.MIGRATIONS[:version]:
            for statement in statements:
                fresh.execute(statement)
        expected = _schema(fresh)
    found = _schema(conn)
    return not expected - found and set(found - expected) <= STATISTICS


@contextmanager
def checked(data: bytes) -> Iterator[sqlite3.Connection]:
    """A database in memory from these bytes, if it is a complete and sound one
    of this app, of this or an older version."""
    unreadable = "The data is damaged or not a database."
    # MemoryError: what SQLite answers to no data at all.
    errors = (sqlite3.Error, ValueError, OverflowError, MemoryError)
    with closing(_memory()) as conn:
        try:
            conn.deserialize(data)
            # Nothing in the schema of the data may call functions.
            conn.execute("PRAGMA trusted_schema = OFF")
            version = conn.execute("PRAGMA user_version").fetchone()[0]
        except errors:
            raise Refused(unreadable) from None
        if version < 1:
            raise Refused("This is not a database of this app (no schema version).")
        if version > len(db.MIGRATIONS):
            raise Refused(
                f"This backup is from a newer version of the app (schema {version},"
                f" this app knows {len(db.MIGRATIONS)}). Update the app first."
            )
        try:
            # Before the integrity check, which evaluates parts of the schema.
            ours = _of_the_app(conn, version)
            sound = ours and (
                conn.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
            )
        except errors:
            raise Refused(unreadable) from None
        if not ours:
            raise Refused(
                "The database is not one of this app: a table, index, trigger or"
                " view was added, removed or changed."
            )
        if not sound:
            raise Refused("The database is damaged (integrity check).")
        yield conn


def has_entries(data: bytes) -> bool:
    """Whether somebody has logged a workout or a body weight. Exercises alone
    do not count (HOST-14)."""
    with checked(data) as conn:
        tables = {name for (name,) in conn.execute("SELECT name FROM sqlite_master")}
        return any(
            conn.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone()
            for table in ("workout", "body_weight")
            if table in tables
        )


def remove_unfinished(path: Path) -> None:
    for file in path.parent.glob(f"{path.name}*{UNFINISHED}"):
        file.unlink(missing_ok=True)


def _write(target: Path, data: bytes) -> None:
    """All or nothing, and only for the user of the app (HOST-8)."""
    unfinished = target.with_name(target.name + UNFINISHED)
    handle = os.open(unfinished, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with open(handle, "wb") as file:
        file.write(data)
        file.flush()
        os.fsync(file.fileno())
    os.replace(unfinished, target)


def _kept_name(path: Path) -> Path:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S.%fZ")
    return path.with_name(f"{path.name}{KEPT}{stamp}")


def _set_aside(path: Path, kept: Path) -> list[Path]:
    """Keeps and removes the side files of the database at `path`."""
    moved = []
    for suffix in SIDE_FILES:
        file = path.with_name(path.name + suffix)
        with suppress(FileNotFoundError):
            target = kept.with_name(kept.name + suffix)
            _write(target, file.read_bytes())
            file.unlink()
            moved.append(target)
    return moved


def replace(path: Path, data: bytes) -> Path | None:
    """Puts the database in `data` in place of the one at `path`, and returns
    where the old one is kept. All devices have to log in again (HOST-16). On
    any error and on any interruption the old data stays as it was."""
    with checked(data) as new:
        db.upgrade(new, "The backup")
        new.execute("DELETE FROM session")
        # The password is that of the backup. Wrong guesses that were counted
        # then are not counted again, as when the password is set.
        new.execute("UPDATE login SET failures = 0, blocked_until = 0")

        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        remove_unfinished(path)
        if not path.is_file() or path.stat().st_size == 0:
            rest = _set_aside(path, _kept_name(path))
            _write(path, new.serialize())
            return rest[0] if rest else None
        db.make_private(path)
        kept = _kept_name(path)
        try:
            with closing(_open(path)) as live:
                # From here until the end the app can neither read nor save, so
                # that nothing gets lost between keeping and replacing.
                live.execute("PRAGMA locking_mode = EXCLUSIVE")
                live.execute("BEGIN EXCLUSIVE")
                live.execute("COMMIT")
                _write(kept, _copy(live))
                # One transaction of SQLite: all or nothing.
                new.backup(live)
        except sqlite3.DatabaseError as error:
            if error.sqlite_errorcode & 0xFF not in DAMAGED:
                raise
            _replace_damaged(path, kept, new.serialize())
        return kept


def _replace_damaged(path: Path, kept: Path, data: bytes) -> None:
    """SQLite cannot read the old file, so it is kept byte for byte."""
    _write(kept, path.read_bytes())
    _set_aside(path, kept)
    _write(path, data)


def replace_and_report(path: Path, data: bytes) -> None:
    try:
        kept = replace(path, data)
    except Refused as error:
        sys.exit(f"{error} Nothing changed.")
    except (sqlite3.Error, OSError) as error:
        sys.exit(f"The database {path} cannot be replaced: {error}. Nothing changed.")
    if kept:
        print(f"The data that was there is kept in {kept}")
    print("Done. Log in on each device again, with the password of that backup.")


def framed(data: bytes) -> bytes:
    """With its checksum in front, so that half a transfer is never used."""
    return hashlib.sha256(data).hexdigest().encode() + b"\n" + data


def _unframed(stream: bytes) -> bytes:
    checksum, _, data = stream.partition(b"\n")
    if hashlib.sha256(data).hexdigest().encode() != checksum:
        sys.exit("The data did not arrive completely. Nothing changed.")
    return data


def main() -> None:
    path = db.path_from_env()
    match sys.argv[1:]:
        case ["snapshot"]:
            try:
                data = snapshot(path)
            except Refused as error:
                sys.exit(str(error))
            sys.stdout.buffer.write(data)
        case ["replace"]:
            replace_and_report(path, _unframed(sys.stdin.buffer.read()))
        case ["put-back", file]:
            try:
                data = Path(file).read_bytes()
            except OSError as error:
                sys.exit(f"{file} cannot be read: {error.strerror}. Nothing changed.")
            replace_and_report(path, data)
        case _:
            sys.exit(__doc__)


if __name__ == "__main__":
    main()
