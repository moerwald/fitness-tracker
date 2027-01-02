"""Specification 0007, part 1: the app on a server. The server itself is tested
by ci/server_test.py and ci/container.py."""

import os
import socket
import sqlite3
import stat
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from helpers import PASSPHRASE, Clock, add_exercise, history, log, log_in
from httpx2 import Client, Response, TransportError

from fitness_tracker import db, passwords, sessions
from fitness_tracker.app import create_app

PROJECT = Path(__file__).parent.parent
ADDRESS = "fitness.tail1234.ts.net"  # the example of the specification
SETTING = "FITNESS_TRACKER_HOST"
WRONG_PHRASE = "falsches Passwort"
OTHER_NAMES = [
    "example.com",
    "other.tail1234.ts.net",
    "tail1234.ts.net",
    "fitness",
    f"{ADDRESS}.example.com",
    f"evil.{ADDRESS}",
    ADDRESS.replace(".", "x", 1),  # a dot in the setting is only a dot
    "100.64.0.1",
    "192.168.1.10",
    "",
]


@pytest.fixture(autouse=True)
def no_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(SETTING, raising=False)


@pytest.fixture
def server(db_path: Path, clock: Clock, monkeypatch: pytest.MonkeyPatch) -> FastAPI:
    """The app as on the server: its address is set, and it gets plain HTTP."""
    monkeypatch.setenv(SETTING, ADDRESS)
    app = create_app(db_path=db_path, clock=clock)
    with db.connect(db_path) as conn:
        passwords.set_password(conn, PASSPHRASE)
    return app


def through_serve(app: FastAPI, origin: bool = True) -> TestClient:
    """A browser at the address, with the headers that Tailscale Serve sends to
    the app (addProxyForwardedHeaders in its ipn/ipnlocal/serve.go): it keeps
    Host and adds X-Forwarded-*, over plain HTTP."""
    headers = {
        "X-Forwarded-Host": ADDRESS,
        "X-Forwarded-Proto": "https",
        "X-Forwarded-For": "100.64.0.2",
    }
    if origin:
        headers |= {"Origin": f"https://{ADDRESS}", "Sec-Fetch-Site": "same-origin"}
    return TestClient(app, base_url=f"http://{ADDRESS}", headers=headers)


def log_in_at(device: TestClient) -> Response:
    return device.post("/api/login", json={"password": PASSPHRASE})


@pytest.mark.parametrize("host", [ADDRESS, "127.0.0.1", "127.0.0.1:8000", "localhost"])
def test_host_3_answers_under_its_address_and_on_the_server(
    server: FastAPI, host: str
) -> None:
    device = TestClient(server, base_url="http://127.0.0.1")

    assert device.get("/", headers={"Host": host}).status_code == 200


@pytest.mark.parametrize("host", OTHER_NAMES)
def test_host_3_does_not_answer_under_other_names(server: FastAPI, host: str) -> None:
    device = TestClient(server, base_url="http://127.0.0.1")

    for path in ("/", "/static/app.js", "/api/exercises"):
        assert device.get(path, headers={"Host": host}).status_code == 400, path
    body = {"password": PASSPHRASE}
    response = device.post("/api/login", json=body, headers={"Host": host})
    assert response.status_code == 400
    assert not response.cookies


def test_host_3_login_is_still_needed_at_the_address(server: FastAPI) -> None:
    device = through_serve(server)

    assert device.get("/api/exercises").status_code == 401
    wrong = device.post("/api/login", json={"password": WRONG_PHRASE})
    assert wrong.status_code == 401
    assert device.get("/api/exercises").status_code == 401


# Also without an Origin, and as when a proxy says nothing about HTTPS.
@pytest.mark.parametrize("headers", ["of a browser through Serve", "none"])
def test_host_3_cookie_of_a_login_at_the_address_is_sent_only_over_https(
    server: FastAPI, headers: str
) -> None:
    device = (
        through_serve(server)
        if headers != "none"
        else TestClient(server, base_url=f"http://{ADDRESS}")
    )

    response = log_in_at(device)

    assert response.status_code == 204, response.text
    attributes = response.headers["set-cookie"].lower().split("; ")
    assert "secure" in attributes
    assert "httponly" in attributes
    assert "samesite=strict" in attributes
    # A browser at https:// sends it back, one at http:// does not.
    token = response.cookies[sessions.COOKIE]
    assert (
        device.get(f"https://{ADDRESS}/api/exercises").request.headers["cookie"]
        == f"{sessions.COOKIE}={token}"
    )
    assert "cookie" not in device.get("/api/exercises").request.headers


@pytest.mark.parametrize("sec_fetch_site", [True, False])
def test_host_3_changes_work_at_the_address_but_not_from_other_websites(
    server: FastAPI, sec_fetch_site: bool
) -> None:
    device = through_serve(server)
    token = log_in_at(device).cookies[sessions.COOKIE]
    # The browser sends the Secure cookie over HTTPS, which ends at Serve.
    device.headers["Cookie"] = f"{sessions.COOKIE}={token}"
    if not sec_fetch_site:  # a browser that only sends Origin
        del device.headers["Sec-Fetch-Site"]

    saved = device.post("/api/exercises", json={"name": "Latzug"})
    assert saved.status_code == 201, saved.text

    foreign = {"Origin": "https://other.tail1234.ts.net"}
    if sec_fetch_site:
        foreign["Sec-Fetch-Site"] = "same-site"
    refused = device.post("/api/exercises", json={"name": "Rudern"}, headers=foreign)
    assert refused.status_code == 403
    assert [e["name"] for e in device.get("/api/exercises").json()] == ["Latzug"]


@pytest.mark.parametrize(
    "value",
    [
        "*",
        "*.tail1234.ts.net",
        f"https://{ADDRESS}",
        f"{ADDRESS}:443",
        f"{ADDRESS}/",
        f"{ADDRESS}.",
        f" {ADDRESS}",
        f"{ADDRESS},example.com",
        f"{ADDRESS} example.com",
        f"{ADDRESS}\n",
        "fitness",
        "100.64.0.1",
        ".*",
        "-a.example.com",
        "fitnéss.tail1234.ts.net",
        " ",
    ],
)
def test_host_3_a_wrong_address_stops_the_start(
    db_path: Path, monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv(SETTING, value)

    with pytest.raises(ValueError, match=SETTING):
        create_app(db_path)

    assert not db_path.exists()


def test_host_3_capitals_in_the_address_are_the_same_name(
    db_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(SETTING, "Fitness.Tail1234.TS.net")
    device = TestClient(create_app(db_path), base_url=f"http://{ADDRESS}")

    assert device.get("/").status_code == 200


@pytest.mark.parametrize("value", [None, ""])
def test_host_10_own_computer_works_without_an_address(
    db_path: Path, clock: Clock, monkeypatch: pytest.MonkeyPatch, value: str | None
) -> None:
    if value is not None:  # compose.yaml passes it empty
        monkeypatch.setenv(SETTING, value)
    app = create_app(db_path, clock)
    with db.connect(db_path) as conn:
        passwords.set_password(conn, PASSPHRASE)
    for host in ("127.0.0.1:8000", "localhost:8000"):
        device = TestClient(app, base_url=f"http://{host}")
        response = log_in_at(device)

        assert response.status_code == 204, response.text
        # Over plain HTTP the browser would drop a Secure cookie.
        assert "secure" not in response.headers["set-cookie"].lower()
        assert device.get("/api/exercises").status_code == 200
    for host in (ADDRESS, "example.com", "192.168.1.10:8000"):
        assert TestClient(app, base_url=f"http://{host}").get("/").status_code == 400, (
            host
        )


def test_host_4_data_and_login_are_there_after_a_restart(
    server: FastAPI, db_path: Path, clock: Clock
) -> None:
    device = through_serve(server)
    cookie = f"{sessions.COOKIE}={log_in_at(device).cookies[sessions.COOKIE]}"
    device.headers["Cookie"] = cookie
    exercise = add_exercise(device)
    log(device, exercise, note="bleibt")

    again = through_serve(create_app(db_path, clock))
    again.headers["Cookie"] = cookie

    assert history(again, exercise)[0]["note"] == "bleibt"


def mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


@pytest.fixture
def open_umask() -> Iterator[None]:
    """A server where new files can be read by everyone."""
    old = os.umask(0o022)
    yield
    os.umask(old)


@pytest.mark.usefixtures("open_umask")
def test_host_8_a_new_database_is_not_readable_for_others(
    db_path: Path, clock: Clock
) -> None:
    app = create_app(db_path, clock)
    client = TestClient(app, base_url="http://127.0.0.1")
    log_in(client, db_path)
    add_exercise(client)

    assert mode(db_path) == 0o600


@pytest.mark.usefixtures("open_umask")
def test_host_8_side_files_are_not_readable_for_others(db_path: Path) -> None:
    create_app(db_path)
    journal = db_path.with_name(db_path.name + "-journal")

    # The journal exists while a change is being written.
    with db.connect(db_path) as conn:
        conn.execute("INSERT INTO exercise (name, name_key) VALUES ('x', 'x')")

        assert mode(journal) == 0o600


def test_host_8_existing_files_are_closed_for_others(db_path: Path) -> None:
    create_app(db_path)
    with sqlite3.connect(db_path) as conn:
        conn.execute("INSERT INTO exercise (name, name_key) VALUES ('x', 'x')")
    # Left behind by a version of the app before this rule, also after a crash.
    # An empty journal or WAL file changes nothing for SQLite.
    files = [db_path.with_name(db_path.name + end) for end in ("-wal", "-shm")]
    journal = db_path.with_name(db_path.name + "-journal")
    for file in (*files, journal):
        file.touch()
    for file in (db_path, journal, *files):
        file.chmod(0o644)

    create_app(db_path)

    for file in (db_path, journal, *files):
        assert not file.exists() or mode(file) == 0o600, file.name
    assert mode(db_path) == 0o600
    with sqlite3.connect(db_path) as conn:
        assert conn.execute("SELECT name FROM exercise").fetchall() == [("x",)]


@pytest.mark.usefixtures("open_umask")
def test_host_8_the_password_command_creates_a_private_database(db_path: Path) -> None:
    subprocess.run(
        [sys.executable, "-m", "fitness_tracker.set_password", "--stdin"],
        input=f"{PASSPHRASE}\n",
        env={**os.environ, "FITNESS_TRACKER_DB": str(db_path)},
        cwd=PROJECT,
        text=True,
        check=True,
        capture_output=True,
    )

    assert mode(db_path) == 0o600


def test_host_10_a_database_of_another_user_does_not_stop_the_start(
    db_path: Path,
    clock: Clock,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    create_app(db_path, clock)
    db_path.chmod(0o666)  # another user's file that the app may write

    def refused(*_args: object, **_kwargs: object) -> None:
        raise PermissionError(1, "Operation not permitted", str(db_path))

    # Only its owner may change the rights, and the tests have one user.
    monkeypatch.setattr(Path, "chmod", refused)

    client = TestClient(create_app(db_path, clock), base_url="http://127.0.0.1")
    log_in(client, db_path)

    assert add_exercise(client)["name"] == "Latzug"
    assert "Others may be able to read the database" in caplog.text
    assert str(db_path.parent) not in caplog.text


def test_host_8_logs_hold_no_password_cookie_or_workout(
    db_path: Path, tmp_path: Path
) -> None:
    """A real server, started as the container starts it, so that everything it
    writes is seen."""
    db.migrate(db_path)
    with db.connect(db_path) as conn:
        passwords.set_password(conn, PASSPHRASE)
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    output = tmp_path / "server.log"
    command = [sys.executable, "-m", "uvicorn", "--factory"]
    command += ["fitness_tracker.app:create_app", "--port", str(port)]
    environment = {**os.environ, "FITNESS_TRACKER_DB": str(db_path), SETTING: ADDRESS}
    with output.open("w") as log_file:
        process = subprocess.Popen(
            command, env=environment, cwd=PROJECT, stdout=log_file, stderr=log_file
        )
        try:
            with Client(
                base_url=f"http://127.0.0.1:{port}",
                headers={"Host": ADDRESS},
                trust_env=False,
            ) as device:
                wait_for(device)
                device.post("/api/login", json={"password": WRONG_PHRASE})
                response = device.post("/api/login", json={"password": PASSPHRASE})
                token = response.cookies[sessions.COOKIE]
                device.headers["Cookie"] = f"{sessions.COOKIE}={token}"
                exercise = device.post("/api/exercises", json={"name": "Geheimzug"})
                workouts = f"/api/exercises/{exercise.json()['id']}/workouts"
                body = {
                    "date": "2026-01-02",
                    "note": "Knie zwickt",
                    "sets": [{"weight": 62.75, "reps": 13}],
                }
                assert device.post(workouts, json=body).status_code == 201
                body["date"] = "kein Datum"
                assert device.post(workouts, json=body).status_code == 422
                device.get(workouts)
                device.post("/api/logout", content=b"Knie zwickt")
        finally:
            process.terminate()
            process.wait(timeout=10)

    written = output.read_text()
    assert "/api/login" in written  # the requests are logged at all
    for secret in (
        PASSPHRASE,
        WRONG_PHRASE,
        token,
        "Knie",
        "Geheimzug",
        "62.75",
    ):
        assert secret not in written


def wait_for(device: Client) -> None:
    deadline = time.monotonic() + 20
    while True:
        try:
            if device.get("/").status_code == 200:
                return
        except TransportError:
            pass
        assert time.monotonic() < deadline, "the server did not start"
        time.sleep(0.1)
