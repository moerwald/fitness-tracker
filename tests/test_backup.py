"""Specification 0007, part 2: the backup. The way through a real storage, with
age and the image, is tested by ci/backup_test.py (HOST-17), the setup on a
server by ci/server_test.py."""

import functools
import http.server
import json
import os
import signal
import sqlite3
import stat
import sys
import tempfile
import threading
import time
from collections.abc import Iterator
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from helpers import PASSPHRASE, Clock, add_exercise, history, log

from fitness_tracker import backup, database_file, db, passwords, s3
from fitness_tracker.app import create_app
from fitness_tracker.time_limit import time_limit

OTHER_PHRASE = "Kniebeuge am Morgen 34"


def a_version() -> s3.Version:
    return s3.Version("bucket", "name", "1", 1, datetime(2027, 1, 1, tzinfo=UTC))


def names(path: Path) -> list[str]:
    with closing(sqlite3.connect(path)) as conn:
        return [x for (x,) in conn.execute("SELECT name FROM exercise ORDER BY id")]


def insert(path: Path, name: str) -> None:
    with db.connect(path) as conn:
        conn.execute(
            "INSERT INTO exercise (name, name_key) VALUES (?, ?)", (name, name)
        )


def database(path: Path, *exercises: str, phrase: str = PASSPHRASE) -> Path:
    db.migrate(path)
    with db.connect(path) as conn:
        passwords.set_password(conn, phrase)
    for name in exercises:
        insert(path, name)
    return path


def copy_of(data: bytes, folder: Path) -> Path:
    file = folder / "copy.db"
    file.write_bytes(data)
    return file


def contents(path: Path) -> list[str]:
    with closing(sqlite3.connect(path)) as conn:
        return list(conn.iterdump())


def kept_files(path: Path) -> list[Path]:
    return sorted(path.parent.glob(f"{path.name}.before-restore-*"))


# HOST-12: make a backup.


def test_host_12_the_copy_has_all_that_was_saved_also_while_the_app_saves(
    tmp_path: Path,
) -> None:
    path = database(tmp_path / "app.db", "before")
    with closing(sqlite3.connect(path, isolation_level=None)) as saving:
        saving.execute("BEGIN IMMEDIATE")
        saving.execute("INSERT INTO exercise (name, name_key) VALUES ('half', 'half')")

        data = database_file.snapshot(path)

        saving.execute("COMMIT")
    assert names(copy_of(data, tmp_path)) == ["before"]


def test_host_12_the_copy_also_has_what_is_only_in_a_write_ahead_log(
    tmp_path: Path,
) -> None:
    """A plain copy of the file would miss it."""
    path = database(tmp_path / "app.db")
    with closing(sqlite3.connect(path, isolation_level=None)) as app:
        app.execute("PRAGMA journal_mode = WAL")
        app.execute("PRAGMA wal_autocheckpoint = 0")
        app.execute("INSERT INTO exercise (name, name_key) VALUES ('new', 'new')")

        with closing(sqlite3.connect(":memory:")) as copy:
            copy.deserialize(plain(database_file.snapshot(path)))
            found = copy.execute("SELECT name FROM exercise").fetchall()

    assert found == [("new",)]


def plain(data: bytes) -> bytes:
    """A database of a write-ahead log, marked so that memory can open it."""
    return data[:18] + b"\x01\x01" + data[20:]


def test_host_12_no_database_is_not_an_empty_backup(tmp_path: Path) -> None:
    with pytest.raises(database_file.Refused, match="no database"):
        database_file.snapshot(tmp_path / "app.db")
    assert not (tmp_path / "app.db").exists()


def sound(tmp_path: Path) -> bytes:
    return database_file.snapshot(database(tmp_path / "sound.db", "Latzug"))


def broken(data: bytes, what: str) -> bytes:
    if what == "cut off":
        return data[: len(data) // 2]
    if what == "other bytes":
        return b"x" * 8192
    if what == "empty":
        return b""
    with closing(sqlite3.connect(":memory:", isolation_level=None)) as conn:
        conn.deserialize(data)
        if what == "no schema version":
            conn.execute("PRAGMA user_version = 0")
        else:  # a newer schema
            conn.execute(f"PRAGMA user_version = {len(db.MIGRATIONS) + 1}")
        return conn.serialize()


DAMAGE = ("cut off", "other bytes", "empty", "no schema version", "newer schema")


@pytest.mark.parametrize("what", DAMAGE)
def test_host_12_an_incomplete_copy_is_not_sent(tmp_path: Path, what: str) -> None:
    data = broken(sound(tmp_path), what)

    with pytest.raises(database_file.Refused), database_file.checked(data):
        pass


def test_host_12_the_check_finds_a_damaged_page(tmp_path: Path) -> None:
    path = database(tmp_path / "app.db")
    with db.connect(path) as conn:
        conn.executemany(
            "INSERT INTO exercise (name, name_key) VALUES (?, ?)",
            [(f"{i:0200}", f"{i:0200}") for i in range(300)],
        )
    data = bytearray(database_file.snapshot(path))
    data[-4096:] = bytes(4096)

    with pytest.raises(database_file.Refused), database_file.checked(bytes(data)):
        pass


# HOST-14: how long they are kept.


@functools.cache
def app_data(*entries: str) -> bytes:
    """The database of an app with these things in it."""
    statements = {
        "an exercise": "INSERT INTO exercise VALUES (1, 'Latzug', 'latzug')",
        "a workout": "INSERT INTO workout VALUES (1, 1, '2027-01-01', '', NULL)",
        "a body weight": "INSERT INTO body_weight VALUES (1, '2027-01-01', 80)",
    }
    with tempfile.TemporaryDirectory() as folder:
        path = database(Path(folder) / "app.db")
        with db.connect(path) as conn:
            conn.execute("PRAGMA foreign_keys = OFF")
            for entry in entries:
                conn.execute(statements[entry])
        return database_file.snapshot(path)


class Shelf(s3.Storage):
    """A storage in memory that locks like the buckets of README."""

    def __init__(self, daily_days: int = 30, monthly_days: int = 366) -> None:
        super().__init__("http://127.0.0.1:1", "id", "key")
        self.days = {"daily": daily_days, "monthly": monthly_days}
        self.files: list[tuple[str, str, datetime | None]] = []
        self.uploaded: list[datetime] = []
        self.moment = datetime(2027, 1, 1, tzinfo=UTC)

    def put(self, bucket: str, name: str, data: bytes) -> str:
        days = self.days[bucket]
        until = self.moment + timedelta(days=days) if days else None
        self.files.append((bucket, name, until))
        self.uploaded.append(self.moment)
        return str(len(self.files) - 1)

    def versions(self, bucket: str, prefix: str) -> list[s3.Version]:
        return [
            s3.Version(b, name, str(number), 1, self.uploaded[number])
            for number, (b, name, _) in enumerate(self.files)
            if b == bucket and name.startswith(prefix)
        ]

    def locked_until(self, bucket: str, name: str, version_id: str) -> datetime | None:
        return self.files[int(version_id)][2]

    def night(self, *when: int, data: bytes | None = None) -> None:
        self.moment = datetime(*when, tzinfo=UTC)  # type: ignore[misc, arg-type]
        config = backup.Config("", "daily", "monthly", "id", "key")
        backup.make_backup(config, self, data or app_data("a body weight"), self.moment)

    def stored(self, bucket: str) -> list[str]:
        """The days of the backups."""
        start = len("fitness-tracker-")
        return [name[start : start + 10] for b, name, _ in self.files if b == bucket]


@pytest.fixture
def unencrypted(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(backup, "encrypt", lambda data, _key: data)


@pytest.mark.usefixtures("unencrypted")
def test_host_14_one_backup_for_each_day_and_one_for_each_month() -> None:
    shelf = Shelf()

    for when in ((2027, 1, 30), (2027, 1, 31), (2027, 2, 1), (2027, 2, 2)):
        shelf.night(*when, 1, 15)
    shelf.night(2027, 2, 2, 18, 0)  # by hand

    assert shelf.stored("daily") == [
        "2027-01-30",
        "2027-01-31",
        "2027-02-01",
        "2027-02-02",
        "2027-02-02",
    ]
    assert shelf.stored("monthly") == ["2027-01-30", "2027-02-01"]
    assert len({name for _, name, _ in shelf.files}) == 5


@pytest.mark.usefixtures("unencrypted")
def test_host_14_a_failed_night_at_the_start_of_a_month_is_made_up() -> None:
    shelf = Shelf()
    shelf.night(2027, 2, 28, 1, 15)

    # No backup on 1 and 2 March.
    shelf.night(2027, 3, 3, 1, 15)
    shelf.night(2027, 3, 4, 1, 15)

    assert shelf.stored("monthly") == ["2027-02-28", "2027-03-03"]


@pytest.mark.usefixtures("unencrypted")
@pytest.mark.parametrize("days", [(0, 366), (30, 0), (7, 366), (30, 30)])
def test_host_14_a_bucket_that_does_not_lock_long_enough_is_a_failure(
    days: tuple[int, int],
) -> None:
    shelf = Shelf(*days)

    with pytest.raises(backup.BackupError, match="NOT locked"):
        shelf.night(2027, 1, 1, 1, 15)


@pytest.mark.usefixtures("unencrypted")
def test_host_14_an_unlocked_monthly_file_does_not_count_for_its_month() -> None:
    shelf = Shelf(30, 0)
    with pytest.raises(backup.BackupError):
        shelf.night(2027, 1, 1, 1, 15)
    shelf.days["monthly"] = 366  # the bucket is set right

    shelf.night(2027, 1, 2, 1, 15)

    assert shelf.stored("monthly") == ["2027-01-01", "2027-01-02"]


@pytest.mark.usefixtures("unencrypted")
@pytest.mark.parametrize("entries", [(), ("an exercise",)])
def test_host_14_an_empty_backup_is_not_the_one_of_a_month(
    entries: tuple[str, ...], capsys: pytest.CaptureFixture[str]
) -> None:
    shelf = Shelf()

    shelf.night(2027, 1, 1, 1, 15, data=app_data(*entries))

    assert shelf.stored("daily") == ["2027-01-01"]
    assert shelf.stored("monthly") == []
    assert "no workout and no body weight" in capsys.readouterr().out


@pytest.mark.usefixtures("unencrypted")
@pytest.mark.parametrize("entries", [("a body weight",), ("an exercise", "a workout")])
def test_host_14_a_workout_or_a_body_weight_is_enough_for_the_month(
    entries: tuple[str, ...],
) -> None:
    shelf = Shelf()

    shelf.night(2027, 1, 1, 1, 15, data=app_data(*entries))

    assert shelf.stored("monthly") == ["2027-01-01"]


@pytest.mark.usefixtures("unencrypted")
def test_host_14_the_next_backup_with_data_makes_up_the_one_of_the_month() -> None:
    shelf = Shelf()
    shelf.night(2027, 1, 1, 1, 15, data=app_data())

    shelf.night(2027, 1, 2, 1, 15)

    assert shelf.stored("monthly") == ["2027-01-02"]


@pytest.mark.usefixtures("unencrypted")
def test_host_14_a_file_uploaded_early_under_the_name_of_a_month_does_not_count() -> (
    None
):
    shelf = Shelf()
    # Uploaded in January, named for March, and locked long enough.
    shelf.moment = datetime(2027, 1, 20, tzinfo=UTC)
    shelf.put("monthly", "fitness-tracker-2027-03-01T000000Z.db.age", b"")

    shelf.night(2027, 3, 1, 1, 15)

    assert shelf.stored("monthly") == ["2027-03-01", "2027-03-01"]


class Late(Shelf):
    """The storage notes each upload a minute after the backup began."""

    def put(self, bucket: str, name: str, data: bytes) -> str:
        number = super().put(bucket, name, data)
        self.uploaded[-1] += timedelta(minutes=1)
        return number


@pytest.mark.usefixtures("unencrypted")
def test_host_14_a_backup_across_midnight_is_not_the_one_of_the_new_month() -> None:
    shelf = Late()

    shelf.night(2027, 1, 31, 23, 59, 30)  # noted by the storage on 1 February
    shelf.night(2027, 2, 1, 1, 15)
    shelf.night(2027, 2, 2, 1, 15)

    assert shelf.stored("monthly") == ["2027-01-31", "2027-02-01"]


def test_host_14_the_command_cannot_delete() -> None:
    assert not [name for name in dir(s3.Storage) if "delete" in name or "hide" in name]
    assert "DELETE" not in Path(s3.__file__).read_text(encoding="utf-8")


# HOST-15: message, and a storage that cannot be reached.


class Service(http.server.ThreadingHTTPServer):
    def __init__(self, answers: list[int]) -> None:
        self.answers = answers
        self.requests: list[tuple[str, str, bytes]] = []
        super().__init__(("127.0.0.1", 0), Answer)
        self.url = f"http://127.0.0.1:{self.server_address[1]}"


class Answer(http.server.BaseHTTPRequestHandler):
    server: Service

    def do_GET(self) -> None:
        body = self.rfile.read(int(self.headers.get("content-length") or 0))
        self.server.requests.append((self.command, self.path, body))
        status = self.server.answers.pop(0) if self.server.answers else 200
        self.send_response(status)
        self.send_header("location", "/elsewhere")
        self.end_headers()

    do_PUT = do_POST = do_GET

    def log_message(self, format: str, *args: object) -> None:
        pass


@pytest.fixture
def service() -> Iterator[Service]:
    with Service([]) as server:
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        yield server
        server.shutdown()
        thread.join()


@pytest.fixture
def waits(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    waited: list[float] = []
    monkeypatch.setattr(time, "sleep", waited.append)
    return waited


def test_host_15_the_storage_is_tried_again_a_few_times(
    service: Service, waits: list[float]
) -> None:
    service.answers = [503, 500, 429]
    storage = s3.Storage(service.url, "id", "key")

    storage.get(a_version())

    assert len(service.requests) == 4
    assert len(waits) == 3


def test_host_15_and_then_it_gives_up(service: Service, waits: list[float]) -> None:
    service.answers = [503] * 10
    storage = s3.Storage(service.url, "id", "key")

    with pytest.raises(s3.StorageError, match="503"):
        storage.get(a_version())

    assert len(service.requests) == 4


def test_host_15_no_connection_is_tried_again(waits: list[float]) -> None:
    storage = s3.Storage("http://127.0.0.1:1", "id", "key")

    with pytest.raises(s3.StorageError, match="cannot be reached"):
        storage.versions("bucket", "")

    assert len(waits) == 3


def test_host_15_a_refusal_is_not_tried_again(
    service: Service, waits: list[float]
) -> None:
    service.answers = [403]

    with pytest.raises(s3.StorageError, match="403"):
        s3.Storage(service.url, "id", "key").put("bucket", "name", b"data")

    assert len(service.requests) == 1


def test_host_15_the_ok_holds_no_data(service: Service) -> None:
    assert backup.ping(f"{service.url}/ping")

    assert service.requests == [("GET", "/ping", b"")]


@pytest.mark.parametrize("answers", [[404], [302], [500] * 4])
def test_host_15_a_ping_that_fails_does_not_show_its_address(
    service: Service,
    waits: list[float],
    capsys: pytest.CaptureFixture[str],
    answers: list[int],
) -> None:
    service.answers = list(answers)

    assert not backup.ping(f"{service.url}/very-private-path")

    assert "private" not in capsys.readouterr().out
    # A redirect is not followed, to not give the address away.
    assert {path for _, path, _ in service.requests} == {"/very-private-path"}


@pytest.mark.parametrize("url", ["very-private", "http://[very-private", "x:private"])
def test_host_15_a_broken_ping_address_is_not_shown(
    url: str, waits: list[float], capsys: pytest.CaptureFixture[str]
) -> None:
    assert not backup.ping(url)

    assert "private" not in capsys.readouterr().out


def configured(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, url: str) -> None:
    monkeypatch.setenv(backup.CONFIG_SETTING, str(tmp_path / "etc" / "backup.json"))
    backup.save_config(
        backup.Config(
            "http://127.0.0.1:1",
            "daily",
            "monthly",
            "id",
            "key",
            "age1",
            f"{url}/ok",
            f"{url}/failed",
        )
    )


@pytest.mark.skipif(not hasattr(signal, "SIGALRM"), reason="only on a server")
def test_host_15_a_backup_that_hangs_ends_and_reports_failed(
    service: Service, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    configured(tmp_path, monkeypatch, service.url)
    monkeypatch.setattr(backup, "LIMIT_SECONDS", 1)
    monkeypatch.setattr(backup, "snapshot", lambda _docker: time.sleep(30))
    started = time.monotonic()

    with pytest.raises(SystemExit) as end:
        backup.now(False)

    assert end.value.code == 1
    assert time.monotonic() - started < 10
    assert service.requests == [("GET", "/failed", b"")]


def test_host_15_an_unexpected_error_reports_failed_without_its_text(
    service: Service,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    configured(tmp_path, monkeypatch, service.url)

    def explode(_docker: bool) -> bytes:
        raise ValueError("very-private")

    monkeypatch.setattr(backup, "snapshot", explode)

    with pytest.raises(SystemExit):
        backup.now(False)

    assert service.requests == [("GET", "/failed", b"")]
    assert "private" not in capsys.readouterr().out


def test_host_15_without_configuration_it_says_so_and_sends_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(backup.CONFIG_SETTING, str(tmp_path / "backup.json"))

    with pytest.raises(SystemExit) as end:
        backup.now(False)

    assert "NO BACKUP is configured" in str(end.value.code)


@pytest.mark.skipif(sys.platform == "win32", reason="rights of files")
def test_host_13_only_the_owner_can_read_the_configuration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    configured(tmp_path, monkeypatch, "http://127.0.0.1:1")
    file = tmp_path / "etc" / "backup.json"

    assert stat.S_IMODE(file.stat().st_mode) == 0o600
    assert stat.S_IMODE(file.parent.stat().st_mode) == 0o700
    assert json.loads(file.read_text())["application_key"] == "key"


@pytest.mark.skipif(sys.platform == "win32", reason="Windows cannot sync a folder")
def test_host_13_the_configuration_is_on_the_disk_when_saved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    synced: list[int] = []
    fsync = os.fsync

    def note(handle: int) -> None:
        synced.append(os.fstat(handle).st_ino)
        fsync(handle)

    monkeypatch.setattr(os, "fsync", note)

    configured(tmp_path, monkeypatch, "http://127.0.0.1:1")

    file = tmp_path / "etc" / "backup.json"
    assert synced == [file.stat().st_ino, file.parent.stat().st_ino]


@pytest.mark.parametrize("hidden", [False, True], ids=["visible", "hidden"])
def test_host_16_input_that_is_not_utf_8_changes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, hidden: bool
) -> None:
    configured(tmp_path, monkeypatch, "http://127.0.0.1:1")
    file = tmp_path / "etc" / "backup.json"
    before = file.read_bytes()
    # As Python passes on bytes that are not UTF-8. Enter keeps a stored value.
    wrong = "\udcff"
    monkeypatch.setattr("builtins.input", lambda _prompt: "" if hidden else wrong)
    monkeypatch.setattr("getpass.getpass", lambda _prompt: wrong)
    monkeypatch.setattr(sys, "argv", ["backup", "configure"])

    with pytest.raises(SystemExit) as end:
        backup.main()

    assert end.value.code == "The input is not valid UTF-8. Nothing changed."
    assert file.read_bytes() == before


@pytest.mark.skipif(not hasattr(signal, "SIGALRM"), reason="only on a server")
def test_host_15_the_time_limit_puts_the_earlier_handler_back() -> None:
    def earlier(*_: object) -> None:
        pass

    original = signal.signal(signal.SIGALRM, earlier)
    try:
        with time_limit(60, TimeoutError):
            pass

        assert signal.getsignal(signal.SIGALRM) is earlier
    finally:
        signal.signal(signal.SIGALRM, original)


def test_host_14_an_empty_backup_is_a_success(
    service: Service, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    configured(tmp_path, monkeypatch, service.url)
    shelf = Shelf()
    shelf.moment = datetime.now(UTC)
    monkeypatch.setattr(backup.Config, "storage", lambda _config: shelf)
    monkeypatch.setattr(backup, "encrypt", lambda data, _key: data)
    monkeypatch.setattr(backup, "snapshot", lambda _docker: app_data())

    backup.now(False)

    assert service.requests == [("GET", "/ok", b"")]


# HOST-16: put a backup back.


@pytest.fixture
def old_backup(tmp_path: Path) -> bytes:
    return database_file.snapshot(database(tmp_path / "old.db", "from the backup"))


def test_host_16_the_app_has_the_data_of_the_backup(
    tmp_path: Path, clock: Clock
) -> None:
    source = tmp_path / "source.db"
    with logged_in(source, clock, PASSPHRASE) as client:
        exercise = add_exercise(client)
        assert log(client, exercise, note="aus der Sicherung").status_code == 201
        wanted = history(client, exercise)
        data = database_file.snapshot(source)

        # Also a device that was logged in when the backup was made.
        database_file.replace(source, data)

        assert client.get("/api/exercises").status_code == 401
    target = tmp_path / "target.db"
    with logged_in(target, clock, OTHER_PHRASE) as client:
        add_exercise(client, "Rudern")

        database_file.replace(target, data)

        # All devices have to log in again, and the password is the backup's.
        assert client.get("/api/exercises").status_code == 401
        old = client.post("/api/login", json={"password": OTHER_PHRASE})
        assert old.status_code == 401
        new = client.post("/api/login", json={"password": PASSPHRASE})
        assert new.status_code == 204
        assert client.get("/api/exercises").json() == [exercise]
        assert history(client, exercise) == wanted


def logged_in(path: Path, clock: Clock, phrase: str) -> TestClient:
    app = create_app(db_path=path, clock=clock)
    with db.connect(path) as conn:
        passwords.set_password(conn, phrase)
    client = TestClient(app, base_url="http://127.0.0.1")
    assert client.post("/api/login", json={"password": phrase}).status_code == 204
    return client


def test_host_16_counted_wrong_passwords_of_the_backup_do_not_come_back(
    tmp_path: Path,
) -> None:
    source = database(tmp_path / "source.db")
    with db.connect(source) as conn:
        conn.execute("UPDATE login SET failures = 9, blocked_until = 9999999999")
    target = database(tmp_path / "target.db")

    database_file.replace(target, database_file.snapshot(source))

    with db.connect(target) as conn:
        row = conn.execute("SELECT failures, blocked_until FROM login").fetchone()
    assert tuple(row) == (0, 0)


def test_host_16_the_data_that_was_there_is_kept_as_a_file(
    tmp_path: Path, old_backup: bytes
) -> None:
    target = database(tmp_path / "app.db", "only here", phrase=OTHER_PHRASE)
    before = contents(target)

    kept = database_file.replace(target, old_backup)

    assert kept is not None and kept_files(target) == [kept]
    assert contents(kept) == before
    assert names(target) == ["from the backup"]
    if sys.platform != "win32":
        assert stat.S_IMODE(kept.stat().st_mode) == 0o600
        assert stat.S_IMODE(target.stat().st_mode) == 0o600

    # And it can be put back in turn.
    database_file.replace(target, kept.read_bytes())

    assert names(target) == ["only here"]
    assert len(kept_files(target)) == 2


def test_host_16_into_a_place_without_data(tmp_path: Path, old_backup: bytes) -> None:
    target = tmp_path / "new" / "app.db"

    assert database_file.replace(target, old_backup) is None

    assert names(target) == ["from the backup"]
    assert list(target.parent.iterdir()) == [target]


@pytest.mark.parametrize("what", DAMAGE)
def test_host_16_damaged_or_newer_data_changes_nothing(
    tmp_path: Path, old_backup: bytes, what: str
) -> None:
    target = database(tmp_path / "app.db", "only here")
    before = target.read_bytes(), sorted(tmp_path.iterdir())

    with pytest.raises(database_file.Refused) as refused:
        database_file.replace(target, broken(old_backup, what))

    assert (target.read_bytes(), sorted(tmp_path.iterdir())) == before
    if what == "newer schema":
        assert "newer version of the app" in str(refused.value)


def test_host_16_a_backup_with_an_older_schema_is_brought_up_to_date(
    tmp_path: Path,
) -> None:
    older = tmp_path / "older.db"
    with closing(sqlite3.connect(older, isolation_level=None)) as conn:
        for statement in db.MIGRATIONS[0]:
            conn.execute(statement)
        conn.execute("PRAGMA user_version = 1")
        conn.execute("INSERT INTO exercise (name, name_key) VALUES ('alt', 'alt')")
    target = database(tmp_path / "app.db", "only here")

    database_file.replace(target, older.read_bytes())

    assert names(target) == ["alt"]
    with db.connect(target) as conn:
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        conn.execute("SELECT * FROM body_weight, session").fetchall()
    assert version == len(db.MIGRATIONS)


def test_host_16_a_damaged_database_is_kept_as_it_is_and_replaced(
    tmp_path: Path, old_backup: bytes
) -> None:
    target = tmp_path / "app.db"
    target.write_bytes(b"not a database any more" * 500)
    (tmp_path / "app.db-journal").write_bytes(b"its journal")

    kept = database_file.replace(target, old_backup)

    assert kept is not None
    assert kept.read_bytes() == b"not a database any more" * 500
    assert names(target) == ["from the backup"]
    assert not (tmp_path / "app.db-journal").exists()


def test_host_16_nothing_can_be_saved_between_keeping_and_replacing(
    tmp_path: Path, old_backup: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = database(tmp_path / "app.db")
    write = database_file._write
    tried: list[str] = []

    def save_meanwhile(file: Path, data: bytes) -> None:
        try:
            with closing(sqlite3.connect(target, timeout=0)) as other, other:
                other.execute("INSERT INTO exercise (name, name_key) VALUES (1, 1)")
        except sqlite3.OperationalError as error:
            tried.append(str(error))
        write(file, data)

    monkeypatch.setattr(database_file, "_write", save_meanwhile)

    database_file.replace(target, old_backup)

    assert tried == ["database is locked"]
    assert names(target) == ["from the backup"]


class Stopped(BaseException):
    """As if the program had been stopped at this point."""


@pytest.mark.parametrize("point", ["fsync", "replace"])
def test_host_16_an_interruption_leaves_the_data_and_no_readable_rest(
    tmp_path: Path, old_backup: bytes, monkeypatch: pytest.MonkeyPatch, point: str
) -> None:
    target = database(tmp_path / "app.db", "only here")
    before = contents(target)

    def stop(*_: object) -> None:
        raise Stopped

    with monkeypatch.context() as patch:
        patch.setattr(os, point, stop)
        with pytest.raises(Stopped):
            database_file.replace(target, old_backup)

    assert contents(target) == before
    # The next backup removes the half written file, and so does a restore.
    database_file.snapshot(target)
    assert {x.name for x in tmp_path.glob("app.db*")} == {"app.db"}


@pytest.mark.skipif(sys.platform == "win32", reason="rights of files")
def test_host_8_a_left_over_file_does_not_open_the_database_to_others(
    tmp_path: Path,
) -> None:
    left = tmp_path / f"app.db{database_file.UNFINISHED}"
    left.write_bytes(b"half")
    left.chmod(0o666)

    database_file._write(tmp_path / "app.db", b"whole")

    assert (tmp_path / "app.db").read_bytes() == b"whole"
    assert stat.S_IMODE((tmp_path / "app.db").stat().st_mode) == 0o600


def test_host_16_half_a_transfer_is_not_used(tmp_path: Path, old_backup: bytes) -> None:
    stream = database_file.framed(old_backup)

    for piece in (stream[:-1], stream[:10], b""):
        with pytest.raises(SystemExit, match="not arrive completely"):
            database_file._unframed(piece)
    assert database_file._unframed(stream) == old_backup


def test_host_16_the_commands_take_no_key_as_an_argument(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sys, "argv", ["backup", "restore", "very-private"])

    with pytest.raises(SystemExit) as end:
        backup.main()

    assert "very-private" not in str(end.value.code)


# HOST-13.


@pytest.mark.parametrize(
    ("typed", "message"),
    [
        ("AGE-SECRET-KEY-1QQQ", "SECRET key"),
        ("age-secret-key-1qqq", "SECRET key"),
        ("age1pq1qqqq", "post-quantum"),
        ("ssh-ed25519 AAAA", "starts with age1"),
    ],
)
def test_host_13_only_a_public_key_of_age_is_taken(typed: str, message: str) -> None:
    with pytest.raises(SystemExit, match=message):
        backup._public_key(typed)


# HOST-14: the region.


def test_host_14_only_the_region_eu_of_backblaze() -> None:
    eu = "s3.eu-central-003.backblazeb2.com"

    assert backup._endpoint(eu) == f"https://{eu}"
    assert s3.Storage(f"https://{eu}", "id", "key").region == "eu-central-003"
    for wrong in ("s3.us-west-004.backblazeb2.com", "http://example.com", f"{eu}/x"):
        with pytest.raises(SystemExit):
            backup._endpoint(wrong)


def test_host_15_stored_but_not_reported_ends_with_an_error(
    service: Service,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    configured(tmp_path, monkeypatch, service.url)
    monkeypatch.setattr(backup, "snapshot", lambda _docker: b"data")
    monkeypatch.setattr(backup, "make_backup", lambda *_: None)
    service.answers = [404]

    with pytest.raises(SystemExit) as end:
        backup.now(False)

    assert "does not know it" in str(end.value.code)
    assert "The backup is done" not in capsys.readouterr().out


# HOST-14 and HOST-16: what the storage answers.


def page(entries: str, more: str = "") -> bytes:
    return f"<ListVersionsResult>{entries}{more}</ListVersionsResult>".encode()


def entry(
    name: str, size: str = "1", uploaded: str = "2027-01-01T01:15:00.000Z"
) -> str:
    return (
        f"<Version><Key>{name}</Key><VersionId>{name}</VersionId>"
        f"<Size>{size}</Size><LastModified>{uploaded}</LastModified></Version>"
    )


def answering(
    monkeypatch: pytest.MonkeyPatch, *answers: bytes
) -> tuple[s3.Storage, list[dict[str, str]]]:
    """A storage that gives these answers, and what it was asked."""
    storage = s3.Storage("http://127.0.0.1:1", "id", "key")
    asked: list[dict[str, str]] = []
    waiting = list(answers)

    def call(*args: object) -> tuple[None, bytes]:
        asked.append(args[3])  # type: ignore[arg-type]
        return None, waiting.pop(0)

    monkeypatch.setattr(storage, "_call", call)
    return storage, asked


def test_host_16_the_list_goes_on_over_several_pages(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def more(marker: str) -> str:
        return (
            "<IsTruncated>true</IsTruncated>"
            f"<NextKeyMarker>{marker}</NextKeyMarker>"
            f"<NextVersionIdMarker>v{marker}</NextVersionIdMarker>"
        )

    storage, asked = answering(
        monkeypatch,
        page(entry("a"), more("a")),
        page(entry("b"), more("b")),
        page(entry("c")),
    )

    assert [x.name for x in storage.versions("bucket", "p")] == ["a", "b", "c"]
    assert [x.get("key-marker") for x in asked] == [None, "a", "b"]
    assert [x.get("version-id-marker") for x in asked] == [None, "va", "vb"]


@pytest.mark.parametrize(
    "answers",
    [
        [b"<html><body>Sign in"],
        [b"<html><body>Sign in</body></html>"],
        [b""],
        [b'<?xml version="1.0" encoding="nothing"?><ListVersionsResult/>'],
        [page(entry("a", size="many"))],
        [page(entry("a", size=""))],
        [page(entry("a", uploaded="yesterday"))],
        [page(entry("a", uploaded="2027-01-01T01:15:00"))],
        [page("", "<IsTruncated>true</IsTruncated>")] * 3,
    ],
)
def test_host_16_an_answer_that_cannot_be_read_is_an_error_of_the_storage(
    monkeypatch: pytest.MonkeyPatch, answers: list[bytes]
) -> None:
    storage, _ = answering(monkeypatch, *answers)

    with pytest.raises(s3.StorageError, match="cannot be read"):
        storage.versions("bucket", "")


@pytest.mark.parametrize(
    "answer",
    [
        b"no XML",
        b"<Retention><RetainUntilDate>soon</RetainUntilDate></Retention>",
        b"<Retention><RetainUntilDate>2999-01-01</RetainUntilDate></Retention>",
    ],
)
def test_host_14_a_lock_that_cannot_be_read_is_an_error_of_the_storage(
    monkeypatch: pytest.MonkeyPatch, answer: bytes
) -> None:
    storage, _ = answering(monkeypatch, answer)

    with pytest.raises(s3.StorageError, match="cannot be read"):
        storage.locked_until("bucket", "name", "1")


class Unsure(Shelf):
    """Answers the question about the lock of some files with another error."""

    def __init__(self, *unsure: int) -> None:
        super().__init__()
        self.unsure = unsure

    def locked_until(self, bucket: str, name: str, version_id: str) -> datetime | None:
        if int(version_id) in self.unsure:
            raise s3.StorageError("The storage refused: 400 SomethingElse")
        return super().locked_until(bucket, name, version_id)


@pytest.mark.usefixtures("unencrypted")
def test_host_14_a_file_with_an_unknown_lock_does_not_stop_the_month() -> None:
    shelf = Unsure()
    shelf.night(2027, 1, 1, 1, 15)
    shelf.unsure = (1,)  # the monthly file of that night

    shelf.night(2027, 1, 2, 1, 15)

    # It was not taken for a locked one: the month got another file.
    assert shelf.stored("monthly") == ["2027-01-01", "2027-01-02"]


@pytest.mark.usefixtures("unencrypted")
def test_host_14_a_new_file_with_an_unknown_lock_is_a_failure() -> None:
    shelf = Unsure(0)

    with pytest.raises(s3.StorageError):
        shelf.night(2027, 1, 1, 1, 15)


def test_host_16_the_list_goes_by_the_time_of_the_upload(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def version(name: str, *uploaded: int) -> s3.Version:
        when = datetime(*uploaded, tzinfo=UTC)  # type: ignore[misc, arg-type]
        return s3.Version("daily", name, name, 1, when)

    real = version("fitness-tracker-2026-12-21T011500Z.db.age", 2026, 12, 21, 1, 16)
    # Uploaded later, with a name that looks older, or newer, or like nothing.
    older = version("fitness-tracker-2026-12-19T011500Z.db.age", 2026, 12, 30, 22, 0)
    newer = version("fitness-tracker-2099-01-01T011500Z.db.age", 2026, 12, 20, 1, 15)
    odd = version("fitness-tracker-\nX", 2026, 12, 19, 1, 15)
    files = {"daily": [newer, real, odd, older], "monthly": []}
    storage = s3.Storage("http://127.0.0.1:1", "id", "key")
    monkeypatch.setattr(storage, "versions", lambda bucket, _: files[bucket])

    found = backup.stored(backup.Config("", "daily", "monthly", "id", "k"), storage)
    backup.show(found)

    assert [x for _, x in found] == [older, real, newer, odd]
    lines = capsys.readouterr().out.splitlines()
    numbered = [line for line in lines if ")  " in line]
    assert [line.split()[1] for line in numbered] == [
        "2026-12-30",
        "2026-12-21",
        "2026-12-20",
        "2026-12-19",
    ]
    warned = [lines[i - 1] for i, line in enumerate(lines) if "WARNING" in line]
    assert warned == [numbered[0], numbered[2], numbered[3]]
    assert "X" not in lines  # the name cannot start a line of its own


@pytest.mark.parametrize("answer", ["no", "", "y"])
def test_host_16_only_yes_replaces_the_data(
    tmp_path: Path, old_backup: bytes, monkeypatch: pytest.MonkeyPatch, answer: str
) -> None:
    configured(tmp_path, monkeypatch, "http://127.0.0.1:1")
    shelf = Shelf()
    shelf.put("daily", "fitness-tracker-2027-01-01T000000Z.db.age", b"")
    monkeypatch.setattr(shelf, "get", lambda _version: b"encrypted")
    typed = ["1", answer]
    put: list[bytes] = []
    monkeypatch.setattr(backup.Config, "storage", lambda _config: shelf)
    monkeypatch.setattr(backup, "_age_program", lambda: "age")
    monkeypatch.setattr(backup, "decrypt", lambda *_: old_backup)
    monkeypatch.setattr(backup, "_input", lambda _prompt: typed.pop(0))
    monkeypatch.setattr(backup, "_hidden", lambda _prompt: "AGE-SECRET-KEY-1X")
    monkeypatch.setattr(backup, "put_into_app", lambda data, _: put.append(data))

    with pytest.raises(SystemExit, match="Nothing changed"):
        backup.restore(False)

    assert not put and not typed


# HOST-12 and HOST-16: only a database of this app.


def test_host_12_the_check_finds_what_is_only_reported_as_a_row(
    tmp_path: Path,
) -> None:
    """integrity_check runs through and answers with what is wrong."""
    path = database(tmp_path / "app.db")
    with db.connect(path) as conn:
        conn.execute("INSERT INTO exercise (name, name_key) VALUES ('x', 'zzzzmarker')")
    data = database_file.snapshot(path)
    # In the table or in its index, so that the two no longer agree.
    damaged = data.replace(b"zzzzmarker", b"zzzzmarkes", 1)

    refused = pytest.raises(database_file.Refused, match="integrity check")
    with refused, database_file.checked(damaged):
        pass


def changed(data: bytes, *statements: str) -> bytes:
    with closing(sqlite3.connect(":memory:", isolation_level=None)) as conn:
        conn.deserialize(data)
        for statement in statements:
            conn.execute(statement)
        return conn.serialize()


BACK_AGAIN = (
    "CREATE TRIGGER back AFTER DELETE ON session BEGIN "
    "INSERT INTO session VALUES (old.token_hash, old.last_seen, old.secure); END"
)


@pytest.mark.parametrize(
    "statements",
    [
        (BACK_AGAIN,),
        ("CREATE VIEW more AS SELECT * FROM login",),
        ("CREATE TABLE more (x)",),
        ("CREATE INDEX more ON session (last_seen)",),
        ("DROP INDEX workout_history",),
        ("ALTER TABLE session ADD COLUMN more",),
        ("DROP TABLE session", "CREATE VIEW session AS SELECT 1 AS token_hash"),
        # Under a name that only SQLite itself may give.
        (
            "CREATE TABLE more (x)",
            "PRAGMA writable_schema = ON",
            "UPDATE sqlite_master SET name = 'sqlite_more', tbl_name = 'sqlite_more',"
            " sql = 'CREATE TABLE sqlite_more (x)' WHERE name = 'more'",
        ),
    ],
)
def test_host_16_data_with_another_schema_changes_nothing(
    tmp_path: Path, old_backup: bytes, statements: tuple[str, ...]
) -> None:
    target = database(tmp_path / "app.db", "only here")
    before = target.read_bytes(), sorted(tmp_path.iterdir())

    with pytest.raises(database_file.Refused, match="not one of this app"):
        database_file.replace(target, changed(old_backup, *statements))

    assert (target.read_bytes(), sorted(tmp_path.iterdir())) == before


@pytest.mark.parametrize("first", range(1, len(db.MIGRATIONS) + 1))
def test_host_12_a_database_of_every_age_passes(
    tmp_path: Path, first: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Created by an older version, then migrated by each later one."""
    path = tmp_path / "app.db"
    everything = db.MIGRATIONS
    for number in range(first, len(everything) + 1):
        with monkeypatch.context() as patch:
            patch.setattr(db, "MIGRATIONS", everything[:number])
            db.migrate(path)
            with database_file.checked(database_file.snapshot(path)):
                pass
    with database_file.checked(path.read_bytes()):
        pass


def test_host_12_the_statistics_of_sqlite_pass_and_schema_is_not_trusted(
    tmp_path: Path,
) -> None:
    data = changed(sound(tmp_path), "ANALYZE")

    with database_file.checked(data) as conn:
        assert conn.execute("PRAGMA trusted_schema").fetchone() == (0,)
        assert conn.execute("SELECT count(*) FROM sqlite_stat1").fetchone()[0]


@pytest.mark.parametrize("empty_file", [False, True])
def test_host_16_old_side_files_cannot_destroy_the_restored_data(
    tmp_path: Path, old_backup: bytes, empty_file: bool
) -> None:
    other = database(tmp_path / "other" / "app.db")
    with closing(sqlite3.connect(other, isolation_level=None)) as conn:
        conn.execute("PRAGMA cache_size = 1")
        conn.execute("BEGIN IMMEDIATE")
        conn.executemany(
            "INSERT INTO exercise (name, name_key) VALUES (?, ?)",
            [(f"{i:0300}", f"{i:0300}") for i in range(500)],
        )
        # As left behind when the program was stopped while it saved.
        journal = other.with_name("app.db-journal").read_bytes()
        conn.execute("ROLLBACK")
    target = tmp_path / "app.db"
    rests = {"-journal": journal, "-wal": b"old log", "-shm": b"old index"}
    for suffix, data in rests.items():
        target.with_name(target.name + suffix).write_bytes(data)
    if empty_file:
        target.write_bytes(b"")

    kept = database_file.replace(target, old_backup)

    assert not [x for x in rests if target.with_name(target.name + x).exists()]
    assert names(target) == ["from the backup"]
    assert kept is not None
    assert {x.read_bytes() for x in kept_files(target)} == set(rests.values())
