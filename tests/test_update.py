"""Parts of an update that need no Docker (0007, part 3).
ci/update_test.py tests updates from end to end."""

import json
import os
import socket
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from fitness_tracker import db, files, update, update_data

OLD = update.Version("app:id-old", "sha256:old", 1, at="2026-12-01T00:00:00+00:00")
NEW = update.Version("app:id-new", "sha256:new", 2, "sha256:" + "a" * 64)


@pytest.fixture(autouse=True)
def folders(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(update, "PROJECT", tmp_path)
    monkeypatch.setattr(update, "STATE", tmp_path / "state")
    return tmp_path


def test_host_20_a_new_env_file_is_readable_whatever_the_umask_is(
    folders: Path,
) -> None:
    before = os.umask(0o077)  # as in the unit of the night
    try:
        update.set_image("app:id-1")
    finally:
        os.umask(before)

    assert (folders / ".env").stat().st_mode & 0o777 == 0o644


def test_host_20_the_env_file_keeps_its_rights(folders: Path) -> None:
    env = folders / ".env"
    env.write_text("FITNESS_TRACKER_HOST=a\n")
    env.chmod(0o600)

    update.set_image("app:id-1")

    assert env.stat().st_mode & 0o777 == 0o600
    assert env.read_text() == "FITNESS_TRACKER_HOST=a\nFITNESS_TRACKER_IMAGE=app:id-1\n"


def test_host_22_an_unchanged_env_file_is_not_written(folders: Path) -> None:
    update.set_image("app:id-1")
    written = (folders / ".env").stat().st_ino

    update.set_image("app:id-1")

    assert (folders / ".env").stat().st_ino == written


@pytest.mark.skipif(sys.platform == "win32", reason="rights of files")
def test_host_22_the_rest_of_a_cut_off_write_does_not_stop_the_next(
    folders: Path,
) -> None:
    (folders / "state").mkdir()
    for name in ("state/update.json.new", ".env.new"):
        (folders / name).write_text("half")
        (folders / name).chmod(0o666)

    update.save_phase({}, "trial")
    update.set_image("app:id-1")

    state, env = folders / "state/update.json", folders / ".env"
    assert json.loads(state.read_text()) == {"phase": "trial"}
    assert env.read_text() == "FITNESS_TRACKER_IMAGE=app:id-1\n"
    assert state.stat().st_mode & 0o777 == 0o600
    assert env.stat().st_mode & 0o777 == 0o644


@contextmanager
def app(answer: bytes, forever: bytes = b"") -> Iterator[str]:
    """An app that answers with `answer`, then sends `forever` again and again."""
    server = socket.create_server(("127.0.0.1", 0))
    stop = threading.Event()

    def serve() -> None:
        while not stop.is_set():
            try:
                connection, _ = server.accept()
                with connection:
                    connection.recv(65536)
                    connection.sendall(answer)
                    # Not for ever, so that a missing limit fails the test.
                    end = time.monotonic() + 8
                    while forever and time.monotonic() < end and not stop.wait(0.05):
                        connection.sendall(forever)
            except OSError:
                pass

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.getsockname()[1]}"
    finally:
        stop.set()
        server.close()


OK = b"HTTP/1.0 200 OK\r\n\r\n"


@pytest.mark.parametrize("start", [OK, b"HTTP/1.0 200 OK\r\nX: "])
def test_host_22_a_slow_answer_ends(
    monkeypatch: pytest.MonkeyPatch, start: bytes
) -> None:
    monkeypatch.setattr(update, "ATTEMPT_SECONDS", 1)
    began = time.monotonic()

    with app(start, forever=b"x") as url:
        problem = update.problem_of(url)

    assert problem.startswith("no usable answer")
    assert time.monotonic() - began < 4


def test_host_22_a_huge_answer_is_not_read(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(update, "ANSWER_BYTES", 1000)

    with app(OK + b"Fitness-Tracker" + b" " * 2000) as url:
        problem = update.problem_of(url)

    assert problem == "no usable answer (ValueError)"


def test_host_22_any_strange_answer_is_a_problem(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def strange(url: str, cookie: str = "") -> tuple[int, str]:
        raise RecursionError  # such as JSON nested very deeply

    monkeypatch.setattr(update, "_get", strange)

    assert update.problem_of("http://127.0.0.1:1") == (
        "no usable answer (RecursionError)"
    )


def test_host_22_text_of_an_image_cannot_steer_the_terminal(
    capsys: pytest.CaptureFixture[str],
) -> None:
    update.say("log: \x1b]0;title\x07 \x1b[2J Körper\n\tnext")

    assert capsys.readouterr().out == "log: ?]0;title? ?[2J Körper\n\tnext\n"


class Docker:
    """In place of the commands of an update, which it notes."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, compared: str = "same") -> None:
        self.calls: list[str] = []
        self.compared = compared
        for name in ("compose", "data_step", "prepare_kept", "remove_trial"):
            monkeypatch.setattr(update, name, getattr(self, name))
        monkeypatch.setattr(update, "own_fault", lambda *a, **b: None)

    def compose(self, *args: str, image: str = "") -> str:
        self.calls.append(" ".join(args))
        return "container"

    def data_step(self, image: str, *args: str) -> str:
        self.calls.append(args[0])
        return {"room": "ok", "compare": self.compared}.get(args[0], "")

    def prepare_kept(self, image: str) -> None:
        pass

    def remove_trial(self) -> None:
        pass


def test_host_22_an_unexpected_error_of_the_check_is_a_bad_version(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    docker = Docker(monkeypatch)
    monkeypatch.setattr(update, "wait_until_it_answers", lambda *a: "")

    def check(*_: Any) -> str:
        raise KeyError("something")

    monkeypatch.setattr(update, "try_out", check)

    with pytest.raises(update.Failed):
        update.switch(OLD, NEW)

    assert "restore" in docker.calls
    assert update._read("bad.json") == [NEW.digest]
    assert update._read("update.json") is None


@pytest.mark.parametrize(
    ("compared", "back"),
    [
        ("same", True),
        ("the database is damaged", True),
        ("the database cannot be read (DatabaseError)", True),
        ("the database has schema 9, expected 1 to 2", True),
        ("the table workout or one of its columns is gone", True),
        ("the rows of the table workout have changed", False),
    ],
)
def test_host_22_only_saved_rows_keep_a_version_that_does_not_answer(
    monkeypatch: pytest.MonkeyPatch, compared: str, back: bool
) -> None:
    docker = Docker(monkeypatch, compared)
    # The new version does not answer, the old one does.
    problems = iter(["the page answers 500", ""])
    monkeypatch.setattr(update, "wait_until_it_answers", lambda *a: next(problems))
    state = {"old": asdict(OLD), "new": asdict(NEW), "kept": "k", "phase": "accepted"}
    update._save("update.json", state)

    with pytest.raises(update.Failed):
        update.finish(state)

    assert ("restore" in docker.calls) == back
    assert update._read("bad.json") == ([NEW.digest] if back else None)


def test_host_23_the_same_image_under_another_digest_keeps_its_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    Docker(monkeypatch)
    update.record(OLD, None)
    labels = {update.BUILD_LABEL: "1", update.SERVER_LABEL: "1"}
    image = {"Id": OLD.id, "Config": {"Labels": labels}}
    monkeypatch.setattr(update, "current", lambda: OLD)
    monkeypatch.setattr(update, "newest", lambda: NEW.digest)
    monkeypatch.setattr(update, "verify", lambda ref: None)
    monkeypatch.setattr(update, "docker", lambda *a, **b: "")
    monkeypatch.setattr(update, "inspect", lambda ref: image)
    monkeypatch.setattr(update, "server_version", lambda: 1)

    update.look_and_install(by_hand=False)

    assert update._read("installed.json")["current"]["at"] == OLD.at


@pytest.mark.parametrize("revision", ["\x1b[2J", "abc", "g" * 40, "a" * 41])
def test_host_23_only_a_commit_is_taken_as_revision(
    monkeypatch: pytest.MonkeyPatch, revision: str
) -> None:
    labels = {update.BUILD_LABEL: "2", update.SERVER_LABEL: "1"}
    labels[update.REVISION_LABEL] = revision
    image = {"Id": NEW.id, "Config": {"Labels": labels}}
    taken: list[update.Version] = []
    monkeypatch.setattr(update, "current", lambda: OLD)
    monkeypatch.setattr(update, "newest", lambda: NEW.digest)
    monkeypatch.setattr(update, "verify", lambda ref: None)
    monkeypatch.setattr(update, "docker", lambda *a, **b: "")
    monkeypatch.setattr(update, "inspect", lambda ref: image)
    monkeypatch.setattr(update, "server_version", lambda: 1)
    monkeypatch.setattr(update, "switch", lambda old, new: taken.append(new))

    update.look_and_install(by_hand=False)

    assert [x.revision for x in taken] == [""]


# update_data.py runs in the old image, so it has copies of its own.


class Named(Exception):
    """The name of the kept copy is known now."""


def test_host_24_the_data_steps_delete_what_an_update_names(
    folders: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    names: list[str] = []

    def data_step(image: str, *args: str) -> str:
        if args[0] == "keep":
            names.append(args[1])
            raise Named
        return "ok"

    Docker(monkeypatch)
    monkeypatch.setattr(update, "data_step", data_step)
    with pytest.raises(Named):
        update.switch(OLD, NEW)
    kept = folders / names[0]
    kept.touch()
    monkeypatch.setattr(update_data, "FOLDER", folders)

    # Older than "in a day from now".
    update_data.clean(folders / "fitness-tracker.db", -1)

    assert not kept.exists()


def test_host_22_the_data_steps_use_the_same_time_stamp() -> None:
    stamp = files.time_stamp()

    read = datetime.strptime(stamp, update_data.STAMP)

    assert read.strftime(update_data.STAMP) == stamp


def test_host_22_going_back_removes_every_side_file(folders: Path) -> None:
    database, kept = folders / "app.db", folders / "kept.db"
    for path in (database, kept):
        db.migrate(path)
    sides = [database.with_name(database.name + x) for x in db.SIDE_FILES]
    for side in sides:
        side.touch()

    update_data.restore(database, kept)

    assert not [x for x in sides if x.exists()]
