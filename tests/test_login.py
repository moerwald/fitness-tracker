"""Specifications 0005 and 0010: the login and changing the password. The page's
part is in browser_tests/test_login.py."""

import hashlib
import io
import json
import os
import pty
import re
import select
import sqlite3
import subprocess
import sys
import threading
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr, redirect_stdout
from datetime import timedelta
from functools import partial
from pathlib import Path
from typing import Any

import pytest
from fastapi import APIRouter, FastAPI, WebSocket, WebSocketDisconnect
from fastapi.routing import iter_route_contexts
from fastapi.testclient import TestClient
from helpers import PASSPHRASE, Clock, add_exercise, assert_error, history, log
from httpx2 import Response

from fitness_tracker import db, passwords, set_password
from fitness_tracker.app import create_app
from fitness_tracker.db import MIGRATIONS

PROJECT = Path(__file__).parent.parent
NEW_PASSPHRASE = "Kurzhantel auf dem Balkon"
REAL_SCRYPT = passwords.SCRYPT  # before the fixture makes it cheap
WRONG = "Das Passwort ist falsch."
# The answers that may be stored by nothing but the page and its files.
PAGE = ("/", "/static")


@pytest.fixture
def app(db_path: Path, clock: Clock) -> FastAPI:
    app = create_app(db_path=db_path, clock=clock)
    with db.connect(db_path) as conn:
        passwords.set_password(conn, PASSPHRASE)
    return app


@pytest.fixture
def device(app: FastAPI) -> TestClient:
    """A browser that is not logged in."""
    return browser(app)


def browser(app: FastAPI, base_url: str = "http://127.0.0.1") -> TestClient:
    return TestClient(app, base_url=base_url)


def command(
    db_path: Path, entered: str, *args: str
) -> subprocess.CompletedProcess[str]:
    """The command for the password, as a script or the pipeline runs it. In this
    process, which is quicker. The tests with a terminal, another encoding or the
    real hash run it as a program of its own."""
    out, errors = io.StringIO(), io.StringIO()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr("sys.argv", ["set_password", "--stdin", *args])
        patch.setattr("sys.stdin", io.StringIO(f"{entered}\n"))
        patch.setenv("FITNESS_TRACKER_DB", str(db_path))
        code = 0
        with redirect_stdout(out), redirect_stderr(errors):
            try:
                set_password.main()
            except SystemExit as exit:
                print(exit.code, file=errors)
                code = 1
    return subprocess.CompletedProcess([], code, out.getvalue(), errors.getvalue())


def enter(client: TestClient, entered: object, **headers: str) -> Response:
    return client.post("/api/login", json={"password": entered}, headers=headers)


def logged_in(client: TestClient) -> TestClient:
    response = enter(client, PASSPHRASE)
    assert response.status_code == 204, response.text
    return client


def is_in(client: TestClient) -> bool:
    response = client.get("/api/exercises")
    assert response.status_code in (200, 401), response.text
    return response.status_code == 200


def wrong(client: TestClient, times: int = 1) -> Response:
    for _ in range(times):
        response = enter(client, "falsches Passwort")
    return response


def count_checks(monkeypatch: pytest.MonkeyPatch) -> list[None]:
    """One entry for each time a password is really checked."""
    checks: list[None] = []
    real = hashlib.scrypt

    def scrypt(*args: Any, **kwargs: Any) -> bytes:
        checks.append(None)
        return real(*args, **kwargs)

    monkeypatch.setattr(hashlib, "scrypt", scrypt)
    return checks


def rows(db_path: Path, query: str) -> list[Any]:
    with db.connect(db_path) as conn:
        return [tuple(row) for row in conn.execute(query).fetchall()]


# LOGIN-1


def requests_of(app: FastAPI) -> Iterator[tuple[str, str]]:
    """Every method and address that the app has, but the page and its files."""
    for route in iter_route_contexts(app.routes):
        path = route.path
        assert path is not None
        if path in PAGE:
            continue
        # A mount or a websocket would need its own check of the login.
        assert route.methods, f"{path}: a kind of route that no test knows"
        for method in route.methods:
            yield method, re.sub(r"\{[^}]*\}", "1", path)


def test_login_1_every_address_refuses_without_a_login(
    app: FastAPI, device: TestClient
) -> None:
    found = [r for r in requests_of(app) if r != ("POST", "/api/login")]

    assert ("GET", "/api/exercises") in found
    for method, path in found:
        response = device.request(method, path, json={})
        assert response.status_code == 401, (method, path, response.text)
        assert set(response.json()) == {"message", "password_missing"}


def test_login_1_a_feature_that_is_added_later_is_locked_too(
    app: FastAPI, device: TestClient
) -> None:
    router = APIRouter()
    reached: list[str] = []

    @router.get("/api/new-feature")
    def new_data() -> str:
        reached.append("get")
        return "geheim"

    @router.post("/export")
    def new_change() -> None:
        reached.append("post")

    app.include_router(router)

    assert device.get("/api/new-feature").status_code == 401
    assert device.post("/export").status_code == 401
    assert reached == []
    assert logged_in(device).get("/api/new-feature").json() == "geheim"


@pytest.mark.parametrize("with_login", [False, True])
def test_login_1_a_websocket_that_is_added_later_gets_nothing(
    app: FastAPI, with_login: bool
) -> None:
    """The login is checked for HTTP only, so there is no other way in."""
    reached: list[str] = []

    @app.websocket("/api/live")
    async def live(socket: WebSocket) -> None:
        reached.append("live")
        await socket.accept()
        await socket.send_text("geheim")
        await socket.close()

    device = logged_in(browser(app)) if with_login else browser(app)

    with (
        pytest.raises(WebSocketDisconnect),
        device.websocket_connect("/api/live", headers={"host": "127.0.0.1"}) as socket,
    ):
        socket.receive_text()

    assert reached == []


@pytest.mark.parametrize(
    "path",
    [
        "/api",
        "/api/",
        "/api/nichts",
        "/api/exercises/",
        "/api/login/",
        "//api/exercises",
        "/API/exercises",
        "/static",
        "/nichts",
    ],
)
def test_login_1_an_unknown_address_reveals_nothing(
    device: TestClient, path: str
) -> None:
    for method in ("GET", "POST", "PATCH", "OPTIONS", "HEAD"):
        response = device.request(method, path, follow_redirects=False)
        assert response.status_code == 401, (method, response.status_code)


def test_login_1_only_logging_in_is_open_at_its_address(device: TestClient) -> None:
    for method in ("GET", "PUT", "DELETE", "HEAD"):
        assert device.request(method, "/api/login").status_code == 401, method


def test_login_1_a_refused_request_gets_and_changes_no_data(app: FastAPI) -> None:
    owner = logged_in(browser(app))
    exercise = add_exercise(owner, "Latzug")
    log(owner, exercise, note="geheim")
    stranger = browser(app)
    stranger.cookies.set("fitness_session", "a" * 43)

    for response in (
        stranger.get(f"/api/exercises/{exercise['id']}/workouts"),
        stranger.get(f"/api/exercises/{exercise['id']}/template"),
        log(stranger, exercise, note="fremd"),
        stranger.delete(f"/api/exercises/{exercise['id']}"),
        stranger.post("/api/logout-all"),
    ):
        assert response.status_code == 401
        assert "geheim" not in response.text and "Latzug" not in response.text

    assert [w["note"] for w in history(owner, exercise)] == ["geheim"]


def test_login_1_the_page_without_data_is_open(device: TestClient) -> None:
    for path in ("/", "/static/app.js", "/static/style.css"):
        assert device.get(path).status_code == 200, path


# LOGIN-2


def test_login_2_the_right_password_shows_the_app(device: TestClient) -> None:
    assert enter(device, PASSPHRASE).status_code == 204
    assert is_in(device)


@pytest.mark.parametrize(
    "entered",
    [
        "falsches Passwort",
        PASSPHRASE.lower(),
        PASSPHRASE + " ",
        PASSPHRASE[:-1],
        "",
        "\ud800" * 20,
        "x" * 1_000_000,
    ],
)
def test_login_2_a_wrong_password_shows_a_message_and_no_data(
    device: TestClient, entered: str
) -> None:
    # json.dumps escapes a lone surrogate, which the client's json= cannot send.
    response = device.post(
        "/api/login",
        content=json.dumps({"password": entered}),
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code == 401
    assert response.json() == {"message": WRONG}
    assert "set-cookie" not in response.headers
    assert not is_in(device)


def test_login_2_a_huge_input_is_not_even_checked(
    device: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    checks = count_checks(monkeypatch)

    assert_error(enter(device, "x" * 1_000_000), WRONG, 401)

    assert checks == []


@pytest.mark.parametrize("body", [{}, {"password": 123456789012}, {"password": None}])
def test_login_2_a_request_without_a_password_logs_nobody_in(
    device: TestClient, body: dict[str, Any]
) -> None:
    response = device.post("/api/login", json=body)

    assert_error(response, "ungültig", 422)
    assert "set-cookie" not in response.headers


def test_login_2_the_same_characters_count_as_the_same_password(
    device: TestClient, db_path: Path
) -> None:
    parts, whole = "U\u0308bung \u00fcber alles", "\u00dcbung u\u0308ber alles"

    assert command(db_path, parts).returncode == 0
    assert enter(device, whole).status_code == 204
    assert command(db_path, whole).returncode == 0
    assert enter(device, parts).status_code == 204


# LOGIN-3


@pytest.mark.parametrize(
    ("later", "still_in"),
    [
        (timedelta(days=89), True),
        (timedelta(days=90), True),
        (timedelta(days=90, minutes=2), False),
        (timedelta(days=400), False),
    ],
)
def test_login_3_90_days_after_the_last_visit(
    device: TestClient, clock: Clock, later: timedelta, still_in: bool
) -> None:
    logged_in(device)
    clock.now += later

    assert is_in(device) is still_in


def test_login_3_each_visit_starts_the_90_days_again(
    device: TestClient, clock: Clock
) -> None:
    logged_in(device)
    for _ in range(5):
        clock.now += timedelta(days=89)
        assert is_in(device)


def test_login_3_a_visit_shortly_after_another_counts_too(
    device: TestClient, clock: Clock
) -> None:
    logged_in(device)
    # Visits in quick succession, then 90 days to the second after the last one.
    for seconds in (20, 20, 19):
        clock.now += timedelta(seconds=seconds)
        assert is_in(device)
    clock.now += timedelta(days=90)

    assert is_in(device)


def test_login_3_not_every_request_writes_to_the_database(
    device: TestClient, clock: Clock, db_path: Path
) -> None:
    logged_in(device)
    before = rows(db_path, "SELECT * FROM session")
    clock.now += timedelta(seconds=30)

    assert is_in(device)

    assert rows(db_path, "SELECT * FROM session") == before


def test_login_3_the_browser_keeps_the_cookie_as_long(
    device: TestClient, clock: Clock
) -> None:
    ninety_days = timedelta(days=90).total_seconds()
    first = enter(device, PASSPHRASE).headers["set-cookie"]
    clock.now += timedelta(days=30)
    later = device.get("/api/exercises").headers["set-cookie"]

    assert later.split(";")[0] == first.split(";")[0]  # the same session
    for cookie in (first, later):
        age = re.search(r"Max-Age=(\d+)", cookie)
        assert age and int(age[1]) >= ninety_days
        assert "HttpOnly" in cookie
        assert "SameSite=strict" in cookie
        assert "Path=/" in cookie
        assert "Secure" not in cookie  # over http, or the browser would drop it


def test_login_3_a_server_clock_that_was_ahead_keeps_no_session_longer(
    app: FastAPI, clock: Clock
) -> None:
    right = clock.now
    clock.now += timedelta(days=3650)
    used, unused = logged_in(browser(app)), logged_in(browser(app))
    clock.now = right

    assert is_in(used)  # a clock that is put right logs nobody out
    clock.now += timedelta(days=90, minutes=2)

    assert not is_in(unused)
    assert not is_in(used)


def test_login_3_still_logged_in_after_a_restart(
    device: TestClient, db_path: Path, clock: Clock
) -> None:
    logged_in(device)

    restarted = browser(create_app(db_path, clock))
    restarted.cookies = device.cookies

    assert is_in(restarted)


def test_login_3_the_database_does_not_hold_the_cookie(
    device: TestClient, db_path: Path
) -> None:
    logged_in(device)
    token = device.cookies["fitness_session"]

    assert len(token) >= 43  # 256 bits
    assert token.encode() not in db_path.read_bytes()


def test_login_3_expired_sessions_are_removed(
    app: FastAPI, clock: Clock, db_path: Path
) -> None:
    logged_in(browser(app))
    clock.now += timedelta(days=100)

    logged_in(browser(app))

    assert len(rows(db_path, "SELECT * FROM session")) == 1


def test_login_3_over_https_the_cookie_is_secure(app: FastAPI, clock: Clock) -> None:
    device = browser(app, "https://127.0.0.1")
    assert "Secure" in enter(device, PASSPHRASE).headers["set-cookie"]
    clock.now += timedelta(days=1)
    assert "Secure" in device.get("/api/exercises").headers["set-cookie"]
    assert "Secure" in device.post("/api/logout").headers["set-cookie"]


def test_login_3_the_cookie_is_secure_when_the_page_came_over_https(
    device: TestClient, clock: Clock
) -> None:
    """A proxy that ends HTTPS and does not say so."""
    response = enter(device, PASSPHRASE, Origin="https://127.0.0.1")
    token = response.headers["set-cookie"].split(";")[0].split("=")[1]
    assert "Secure" in response.headers["set-cookie"]

    clock.now += timedelta(days=1)
    again = device.get("/api/exercises", headers={"Cookie": f"fitness_session={token}"})
    assert "Secure" in again.headers["set-cookie"]


def test_login_3_a_forged_header_cannot_remove_secure(app: FastAPI) -> None:
    device = browser(app, "https://127.0.0.1")
    response = enter(
        device, PASSPHRASE, **{"X-Forwarded-Proto": "http", "Forwarded": "proto=http"}
    )

    assert "Secure" in response.headers["set-cookie"]


# LOGIN-4


@pytest.mark.parametrize("failures", [1, 4])
def test_login_4_fewer_than_5_wrong_passwords_cost_nothing(
    device: TestClient, failures: int
) -> None:
    assert wrong(device, failures).json() == {"message": WRONG}
    assert enter(device, PASSPHRASE).status_code == 204
    # The right password starts the count again.
    assert wrong(device, 4).json() == {"message": WRONG}
    assert enter(device, PASSPHRASE).status_code == 204


def test_login_4_after_5_wrong_passwords_nobody_can_log_in_for_a_minute(
    app: FastAPI, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    fifth = wrong(browser(app), 5)
    assert_error(fifth, "1 Minute", 401)
    checks = count_checks(monkeypatch)
    other = browser(app)

    for seconds, said in ((0, "1 Minute"), (15, "45 Sekunden"), (44, "1 Sekunde")):
        clock.now += timedelta(seconds=seconds)
        response = enter(other, PASSPHRASE)
        assert_error(response, said, 429)
        assert int(response.headers["retry-after"]) > 0
        assert "set-cookie" not in response.headers

    assert checks == []  # the password is not even checked
    clock.now += timedelta(seconds=1)
    assert enter(other, PASSPHRASE).status_code == 204


def test_login_4_the_waiting_time_doubles_up_to_an_hour(
    device: TestClient, clock: Clock
) -> None:
    wrong(device, 4)
    for minutes in (1, 2, 4, 8, 16, 32, 60, 60, 60):
        assert_error(wrong(device), f" {minutes} Minute", 401)
        clock.now += timedelta(minutes=minutes, seconds=-1)
        assert enter(device, PASSPHRASE).status_code == 429, minutes
        clock.now += timedelta(seconds=1)

    assert enter(device, PASSPHRASE).status_code == 204
    # The count starts again at 0.
    assert wrong(device, 4).json() == {"message": WRONG}
    assert_error(wrong(device), " 1 Minute", 401)


@pytest.mark.parametrize(("failures", "minutes"), [(5, 1), (8, 8), (11, 60), (14, 60)])
def test_login_4_a_server_clock_that_was_ahead_makes_nobody_wait_longer(
    app: FastAPI,
    clock: Clock,
    monkeypatch: pytest.MonkeyPatch,
    failures: int,
    minutes: int,
) -> None:
    clock.now += timedelta(days=3650)
    wrong(browser(app), 5)
    for _ in range(failures - 5):
        clock.now += timedelta(hours=1)
        wrong(browser(app))
    clock.now -= timedelta(days=3650)  # the clock is put right
    right = clock.now
    checks = count_checks(monkeypatch)

    def guess(number: int) -> Response:
        return enter(browser(app), f"geraten {number}")

    with ThreadPoolExecutor(20) as pool:
        answers = list(pool.map(guess, range(20)))

    # The waiting time is not skipped, and it is the one of that many failures.
    assert {answer.status_code for answer in answers} == {429}
    assert {answer.headers["retry-after"] for answer in answers} == {str(minutes * 60)}
    assert checks == []
    clock.now = right + timedelta(minutes=minutes, seconds=-1)
    assert enter(browser(app), PASSPHRASE).status_code == 429
    clock.now = right + timedelta(minutes=minutes)
    assert enter(browser(app), PASSPHRASE).status_code == 204


def test_login_4_logged_in_devices_are_not_affected(app: FastAPI) -> None:
    mine = logged_in(browser(app))

    wrong(browser(app), 6)

    assert is_in(mine)
    add_exercise(mine)


def test_login_4_a_restart_does_not_end_the_waiting_time(
    device: TestClient, db_path: Path, clock: Clock
) -> None:
    wrong(device, 5)

    restarted = browser(create_app(db_path, clock))

    assert enter(restarted, PASSPHRASE).status_code == 429


def test_login_4_100_guesses_at_once_get_5_checks(
    app: FastAPI, db_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A slow check, as the real one is: only then can guesses overtake each other.
    monkeypatch.setattr(passwords, "SCRYPT", REAL_SCRYPT)
    assert command(db_path, PASSPHRASE).returncode == 0
    checks = count_checks(monkeypatch)
    start = threading.Barrier(100)

    def guess(number: int) -> int:
        device = browser(app)
        start.wait()
        return enter(device, f"geraten {number}").status_code

    with ThreadPoolExecutor(100) as pool:
        answers = list(pool.map(guess, range(100)))

    assert len(checks) == 5
    assert sorted(answers) == [401] * 5 + [429] * 95


# LOGIN-5 and 6


def test_login_5_logging_out_ends_only_this_device(app: FastAPI) -> None:
    mine, other = logged_in(browser(app)), logged_in(browser(app))
    token = mine.cookies["fitness_session"]

    response = mine.post("/api/logout")

    assert response.status_code == 204
    assert "Max-Age=0" in response.headers["set-cookie"]
    assert "fitness_session" not in mine.cookies
    # Also with the old cookie, such as from a copy.
    mine.cookies.set("fitness_session", token)
    assert not is_in(mine)
    assert is_in(other)


def test_login_6_logging_out_everywhere_ends_every_device(app: FastAPI) -> None:
    mine, other = logged_in(browser(app)), logged_in(browser(app))

    response = mine.post("/api/logout-all")

    assert response.status_code == 204
    assert "Max-Age=0" in response.headers["set-cookie"]
    assert not is_in(mine)
    assert not is_in(other)
    assert is_in(logged_in(other))


# LOGIN-7


def test_login_7_nothing_is_saved_when_the_login_has_ended(
    device: TestClient, clock: Clock
) -> None:
    logged_in(device)
    exercise = add_exercise(device)
    clock.now += timedelta(days=91)

    assert log(device, exercise, form_id="ein-formular").status_code == 401

    logged_in(device)
    assert history(device, exercise) == []
    assert log(device, exercise, form_id="ein-formular").status_code == 201


# LOGIN-8


def test_login_8_a_new_password_replaces_the_old_and_logs_out_all(
    app: FastAPI, db_path: Path
) -> None:
    mine, other = logged_in(browser(app)), logged_in(browser(app))

    result = command(db_path, NEW_PASSPHRASE)

    assert result.returncode == 0, result.stderr
    assert not is_in(mine) and not is_in(other)
    assert enter(mine, PASSPHRASE).status_code == 401
    assert enter(mine, NEW_PASSPHRASE).status_code == 204


def test_login_8_the_command_ends_a_waiting_time(
    device: TestClient, db_path: Path
) -> None:
    wrong(device, 5)

    assert command(db_path, NEW_PASSPHRASE).returncode == 0

    assert wrong(device, 4).json() == {"message": WRONG}
    assert enter(device, NEW_PASSPHRASE).status_code == 204


@pytest.mark.parametrize(
    ("entered", "problem"),
    [
        ("elf Zeichen", "at least 12"),
        ("", "at least 12"),
        ("a\u0308" * 11, "at least 12"),  # 11 characters, typed as 22 parts
        ("x" * 1001, "at most 1000"),
    ],
)
def test_login_8_a_refused_password_changes_nothing(
    app: FastAPI, db_path: Path, entered: str, problem: str
) -> None:
    mine = logged_in(browser(app))

    result = command(db_path, entered)

    assert result.returncode == 1
    assert problem in result.stderr and "Nothing changed" in result.stderr
    assert is_in(mine)
    assert enter(browser(app), PASSPHRASE).status_code == 204


# How Python reads standard input depends on the locale of the server.
@pytest.mark.parametrize("reading", ["utf-8:strict", "utf-8:surrogateescape"])
def test_login_8_input_in_another_encoding_changes_nothing(
    app: FastAPI, db_path: Path, reading: str
) -> None:
    env = {"FITNESS_TRACKER_DB": str(db_path), "PYTHONIOENCODING": reading}
    result = subprocess.run(
        [sys.executable, "-m", "fitness_tracker.set_password", "--stdin"],
        input="Übung über Übung".encode("latin-1") + b"\n",
        capture_output=True,
        cwd=PROJECT,
        env={**os.environ, **env},
    )

    assert result.returncode == 1
    assert b"Nothing changed" in result.stderr
    assert b"Traceback" not in result.stderr
    assert enter(browser(app), PASSPHRASE).status_code == 204


def test_login_8_spaces_around_a_typed_password_are_part_of_it(
    device: TestClient, db_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    typed = "  zwölf Zeiche  "
    monkeypatch.setattr("getpass.getpass", lambda prompt: typed)
    monkeypatch.setattr("sys.argv", ["set_password"])
    monkeypatch.setenv("FITNESS_TRACKER_DB", str(db_path))

    set_password.main()

    assert enter(device, typed.strip()).status_code == 401
    assert enter(device, typed).status_code == 204


def test_login_8_12_characters_are_enough(device: TestClient, db_path: Path) -> None:
    assert command(db_path, "zwölf Zeiche").returncode == 0
    assert enter(device, "zwölf Zeiche").status_code == 204


@pytest.mark.parametrize(
    ("second", "changed"), [(NEW_PASSPHRASE, True), ("etwas ganz anderes", False)]
)
def test_login_8_it_asks_twice(
    app: FastAPI,
    db_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    second: str,
    changed: bool,
) -> None:
    mine = logged_in(browser(app))
    answers = iter([NEW_PASSPHRASE, second])
    monkeypatch.setattr("getpass.getpass", lambda prompt: next(answers))
    monkeypatch.setattr("sys.argv", ["set_password"])
    monkeypatch.setenv("FITNESS_TRACKER_DB", str(db_path))

    if changed:
        set_password.main()
    else:
        with pytest.raises(SystemExit, match="differ. Nothing changed"):
            set_password.main()

    assert is_in(mine) is not changed
    entered = NEW_PASSPHRASE if changed else PASSPHRASE
    assert enter(browser(app), entered).status_code == 204


# The child of fork() only calls exec.
@pytest.mark.filterwarnings("ignore:This process .* is multi-threaded")
def test_login_8_the_password_is_not_visible_while_typed(
    app: FastAPI, db_path: Path
) -> None:
    """In a terminal of its own, as on the server."""
    child, terminal = pty.fork()
    if child == 0:
        os.environ["FITNESS_TRACKER_DB"] = str(db_path)
        os.chdir(PROJECT)
        os.execv(
            sys.executable,
            [sys.executable, "-m", "fitness_tracker.set_password"],
        )
    seen = b""

    def read_until(text: bytes) -> None:
        nonlocal seen
        while text not in seen:
            assert select.select([terminal], [], [], 20)[0], seen
            seen += os.read(terminal, 1000)

    for prompt in (b"New password: ", b"The same again: "):
        read_until(prompt)
        os.write(terminal, NEW_PASSPHRASE.encode() + b"\n")
    read_until(b"The password is set")
    assert os.waitpid(child, 0)[1] == 0
    os.close(terminal)

    assert NEW_PASSPHRASE.encode() not in seen
    assert enter(browser(app), NEW_PASSPHRASE).status_code == 204


def test_login_8_without_a_terminal_it_does_not_show_what_is_typed(
    app: FastAPI, db_path: Path
) -> None:
    result = subprocess.run(
        [sys.executable, "-m", "fitness_tracker.set_password"],
        input=f"{NEW_PASSPHRASE}\n{NEW_PASSPHRASE}\n",
        capture_output=True,
        text=True,
        cwd=PROJECT,
        env={**os.environ, "FITNESS_TRACKER_DB": str(db_path)},
        start_new_session=True,  # no /dev/tty either
    )

    assert result.returncode == 1
    assert "Nothing changed" in result.stderr
    assert NEW_PASSPHRASE not in result.stdout + result.stderr
    assert enter(browser(app), PASSPHRASE).status_code == 204


def test_login_8_the_password_is_not_taken_from_the_command_line(
    app: FastAPI, db_path: Path
) -> None:
    result = command(db_path, NEW_PASSPHRASE, NEW_PASSPHRASE)

    assert result.returncode != 0
    assert NEW_PASSPHRASE not in result.stdout + result.stderr
    assert enter(browser(app), PASSPHRASE).status_code == 204


def test_login_8_the_password_is_in_no_file_log_or_answer(
    app: FastAPI,
    device: TestClient,
    db_path: Path,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    caplog.set_level("DEBUG")
    stored = rows(db_path, "SELECT password_hash FROM login")[0][0]
    answers = [
        enter(device, PASSPHRASE + " falsch"),
        device.post("/api/login", json={"password": [PASSPHRASE]}),
        device.post("/api/login", json={"password": PASSPHRASE, "x": 1}),
    ]

    def broken(*args: Any, **kwargs: Any) -> bytes:
        raise OSError("broken")

    monkeypatch.setattr(hashlib, "scrypt", broken)
    answers.append(enter(device, PASSPHRASE))

    assert answers[-1].status_code == 500
    for text in [caplog.text] + [answer.text for answer in answers]:
        assert PASSPHRASE not in text
        assert stored not in text
    assert PASSPHRASE.encode() not in db_path.read_bytes()


def test_login_8_the_command_stores_a_slow_hash(app: FastAPI, db_path: Path) -> None:
    """The real program, without what the tests make cheap."""
    result = subprocess.run(
        [sys.executable, "-m", "fitness_tracker.set_password", "--stdin"],
        input=f"{NEW_PASSPHRASE}\n",
        capture_output=True,
        text=True,
        cwd=PROJECT,
        env={**os.environ, "FITNESS_TRACKER_DB": str(db_path)},
    )

    assert result.returncode == 0, result.stderr
    [(stored,)] = rows(db_path, "SELECT password_hash FROM login")
    kind, n, r, p, salt, digest = stored.split("$")
    assert (kind, int(n), int(r), int(p)) == ("scrypt", 2**15, 8, 3)  # 32 MiB
    assert len(bytes.fromhex(salt)) == 16
    assert len(bytes.fromhex(digest)) == 32
    assert enter(browser(app), NEW_PASSPHRASE).status_code == 204


@pytest.mark.parametrize("state", ["busy", "no database", "no folder"])
def test_login_8_a_database_that_cannot_be_used_changes_nothing(
    app: FastAPI,
    db_path: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    state: str,
) -> None:
    (tmp_path / "file").write_text("not a database, and no folder either")
    path = {
        "busy": db_path,
        "no database": tmp_path / "file",
        "no folder": tmp_path / "file" / "test.db",
    }[state]
    # Not to wait 5 seconds for the busy one.
    monkeypatch.setattr(sqlite3, "connect", partial(sqlite3.connect, timeout=0.05))
    before = db_path.read_bytes()
    other = sqlite3.connect(db_path, isolation_level=None)
    if state == "busy":
        other.execute("BEGIN IMMEDIATE")

    result = command(path, NEW_PASSPHRASE)
    other.close()

    assert result.returncode == 1
    assert "cannot be used" in result.stderr and "Nothing changed" in result.stderr
    assert db_path.read_bytes() == before


def test_login_8_the_same_password_is_stored_differently_each_time(
    app: FastAPI, db_path: Path
) -> None:
    first = rows(db_path, "SELECT password_hash FROM login")
    assert command(db_path, PASSPHRASE).returncode == 0

    assert rows(db_path, "SELECT password_hash FROM login") != first


def test_login_8_the_old_password_cannot_slip_in_while_it_is_changed(
    app: FastAPI, device: TestClient, db_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = hashlib.scrypt

    def change_meanwhile(*args: Any, **kwargs: Any) -> bytes:
        monkeypatch.setattr(hashlib, "scrypt", real)
        assert command(db_path, NEW_PASSPHRASE).returncode == 0
        return real(*args, **kwargs)

    monkeypatch.setattr(hashlib, "scrypt", change_meanwhile)

    assert enter(device, PASSPHRASE).status_code == 401
    assert not is_in(device)


# LOGIN-9


def test_login_9_without_a_password_nobody_gets_in(db_path: Path, clock: Clock) -> None:
    device = browser(create_app(db_path, clock))

    for response in (
        device.get("/api/exercises"),
        enter(device, PASSPHRASE),
        enter(device, "irgendein Passwort"),
        device.post("/api/logout-all"),
    ):
        assert_error(response, "zuerst ein Passwort gesetzt werden", 401)
        assert response.json()["password_missing"] is True
        assert "set-cookie" not in response.headers


def test_login_9_a_session_is_worth_nothing_without_a_password(
    device: TestClient, db_path: Path
) -> None:
    logged_in(device)

    with db.connect(db_path) as conn:
        conn.execute("DELETE FROM login")

    assert not is_in(device)


def test_login_9_with_a_password_the_page_asks_for_it(device: TestClient) -> None:
    response = device.get("/api/exercises")

    assert response.json()["password_missing"] is False


# LOGIN-10


def test_login_10_data_of_the_version_without_login_is_kept(
    db_path: Path, clock: Clock
) -> None:
    """A database of schema version 2, before the login."""
    with sqlite3.connect(db_path) as conn:
        for migration in MIGRATIONS[:2]:
            for statement in migration:
                conn.execute(statement)
        conn.execute("INSERT INTO exercise VALUES (1, 'Latzug', 'latzug')")
        conn.execute("INSERT INTO workout VALUES (1, 1, '2026-10-05', 'alt', NULL)")
        conn.execute("INSERT INTO workout_set VALUES (1, 0, 62.5, 15)")
        conn.execute("INSERT INTO body_weight VALUES (1, '2026-10-05', 80.5)")
        conn.execute("PRAGMA user_version = 2")

    device = browser(create_app(db_path, clock))
    assert command(db_path, PASSPHRASE).returncode == 0
    logged_in(device)

    assert [w["note"] for w in history(device, {"id": 1})] == ["alt"]
    assert device.get("/api/body-weights").json()[0]["weight"] == 80.5


# LOGIN-11


@pytest.mark.parametrize("address", ["http://127.0.0.1:8000", "http://localhost"])
def test_login_11_the_own_computer_needs_the_login_too(
    app: FastAPI, address: str
) -> None:
    assert not is_in(browser(app, address))


# LOGIN-12


def test_login_12_no_answer_with_data_is_stored(app: FastAPI, clock: Clock) -> None:
    device = browser(app)
    answers = [
        device.get("/api/exercises"),
        enter(device, PASSPHRASE),
        device.get("/api/exercises"),
        device.get("/api/body-weights"),
        device.get("/api/nichts"),
        device.post("/api/exercises", json={}),
        device.post("/api/logout"),
        wrong(device, 6),
        browser(app, "http://example.com").get("/api/exercises"),
    ]

    for answer in answers:
        assert answer.headers["cache-control"] == "no-store", answer.url
        assert "access-control-allow-origin" not in answer.headers


OTHER_SITES: list[dict[str, str]] = [
    {"Sec-Fetch-Site": "cross-site", "Origin": "https://example.com"},
    # Another port or subdomain: SameSite=Strict lets the cookie pass there.
    {"Sec-Fetch-Site": "same-site", "Origin": "http://127.0.0.1:9999"},
    {"Origin": "http://127.0.0.1:9999"},
    {"Origin": "https://example.com"},
    {"Origin": "null"},
    {"Origin": "http://["},  # cannot be read
]


@pytest.mark.parametrize("headers", OTHER_SITES)
def test_login_12_another_website_cannot_change_anything(
    app: FastAPI, headers: dict[str, str]
) -> None:
    mine = logged_in(browser(app))
    exercise = add_exercise(mine, "Latzug")
    url = f"/api/exercises/{exercise['id']}"

    for response in (
        mine.post("/api/exercises", json={"name": "fremd"}, headers=headers),
        mine.delete(url, headers=headers),
        mine.put(url, json={"name": "fremd"}, headers=headers),
        mine.post("/api/logout-all", headers=headers),
    ):
        assert_error(response, "ungültig", 403)

    assert [e["name"] for e in mine.get("/api/exercises").json()] == ["Latzug"]


@pytest.mark.parametrize("headers", OTHER_SITES)
def test_login_12_another_website_cannot_try_passwords(
    app: FastAPI, headers: dict[str, str]
) -> None:
    device = browser(app)
    for _ in range(6):
        response = enter(device, "geraten", **headers)
        assert response.status_code == 403
    response = enter(device, PASSPHRASE, **headers)

    assert response.status_code == 403
    assert "set-cookie" not in response.headers
    # Nothing was counted.
    assert enter(device, PASSPHRASE).status_code == 204


@pytest.mark.parametrize(
    "content_type",
    ["text/plain", "application/x-www-form-urlencoded", "multipart/form-data", None],
)
def test_login_12_a_form_of_another_website_cannot_log_in(
    device: TestClient, content_type: str | None
) -> None:
    """What a browser sends for another website without asking the app first."""
    response = device.post(
        "/api/login",
        content=json.dumps({"password": PASSPHRASE}).encode(),
        headers={"Content-Type": content_type} if content_type else {},
    )

    assert response.status_code == 422
    assert "set-cookie" not in response.headers


@pytest.mark.parametrize(
    "headers",
    [
        {"Sec-Fetch-Site": "same-origin", "Origin": "http://127.0.0.1"},
        {"Origin": "http://127.0.0.1"},
        # A browser that hides the origin, because of "no-referrer".
        {"Sec-Fetch-Site": "same-origin", "Origin": "null"},
    ],
)
def test_login_12_the_app_itself_can_still_change_data(
    device: TestClient, headers: dict[str, str]
) -> None:
    assert enter(device, PASSPHRASE, **headers).status_code == 204
    response = device.post("/api/exercises", json={"name": "A"}, headers=headers)

    assert response.status_code == 201


# Specification 0010. LOGIN-16: "Passwort ändern"

OLD_WRONG = "Das alte Passwort ist falsch."
A_WRONG_ONE = "falsches Passwort"


def change_password(
    client: TestClient,
    new: object = NEW_PASSPHRASE,
    old: object = PASSPHRASE,
    **headers: str,
) -> Response:
    # json.dumps escapes a lone surrogate, which the client's json= cannot send.
    return client.post(
        "/api/password",
        content=json.dumps({"old_password": old, "new_password": new}),
        headers={"Content-Type": "application/json", **headers},
    )


def stored_login(db_path: Path) -> list[Any]:
    """The password and who is logged in."""
    return rows(db_path, "SELECT password_hash FROM login") + rows(
        db_path, "SELECT token_hash FROM session ORDER BY token_hash"
    )


def test_login_16_only_the_new_password_works_and_other_devices_are_logged_out(
    app: FastAPI,
) -> None:
    mine, other = logged_in(browser(app)), logged_in(browser(app))

    response = change_password(mine)

    assert response.status_code == 204, response.text
    assert not is_in(other)
    assert enter(browser(app), PASSPHRASE).status_code == 401
    assert enter(browser(app), NEW_PASSPHRASE).status_code == 204


def test_login_16_this_device_keeps_its_cookie_and_all_others_end(
    app: FastAPI, db_path: Path
) -> None:
    mine = logged_in(browser(app))
    others = [logged_in(browser(app)) for _ in range(3)]
    cookie = mine.cookies["fitness_session"]

    response = change_password(mine)

    # No new cookie: nothing can be lost on the way, and other tabs keep working.
    assert "set-cookie" not in response.headers
    assert mine.cookies["fitness_session"] == cookie
    add_exercise(mine)
    assert [is_in(other) for other in others] == [False] * 3
    assert len(rows(db_path, "SELECT * FROM session")) == 1


@pytest.mark.parametrize("origin", ["http://127.0.0.1", "https://127.0.0.1"])
def test_login_16_a_secure_device_stays_secure_after_the_change(
    device: TestClient, clock: Clock, origin: str
) -> None:
    """A proxy ends HTTPS and does not say so: only the Origin tells."""
    first = enter(device, PASSPHRASE, Origin="https://127.0.0.1")
    # Sent by hand: the client keeps a Secure cookie to https.
    cookie = {"Cookie": first.headers["set-cookie"].split(";")[0]}
    assert change_password(device, Origin=origin, **cookie).status_code == 204
    clock.now += timedelta(days=1)

    # A GET sends no Origin: only the stored session knows.
    renewed = device.get("/api/exercises", headers=cookie)

    assert "Secure" in renewed.headers["set-cookie"]


def test_login_16_a_wrong_old_password_changes_nothing(
    app: FastAPI, db_path: Path
) -> None:
    mine = logged_in(browser(app))
    logged_in(browser(app))
    before = stored_login(db_path)

    response = change_password(mine, old=A_WRONG_ONE)

    # Not 401: the page would take this device for logged out.
    assert response.status_code == 422
    assert response.json() == {"message": OLD_WRONG}
    assert "set-cookie" not in response.headers
    assert stored_login(db_path) == before
    assert is_in(mine)


@pytest.mark.parametrize(
    ("new", "problem"),
    [
        ("elf Zeichen", "mindestens 12 Zeichen"),
        ("", "mindestens 12 Zeichen"),
        ("a\u0308" * 11, "mindestens 12 Zeichen"),  # 11, typed as 22 parts
        ("x" * 1001, "höchstens 1000 Zeichen"),
        ("x" * 1_000_000, "höchstens 1000 Zeichen"),
        ("\ud800" * 20, "ungültige Zeichen"),
        (123456789012, "ungültig"),
        (None, "ungültig"),
    ],
)
def test_login_16_a_refused_new_password_changes_nothing(
    app: FastAPI,
    db_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    new: object,
    problem: str,
) -> None:
    mine = logged_in(browser(app))
    before = stored_login(db_path)
    checks = count_checks(monkeypatch)

    # With a wrong old password too: the new one is looked at first.
    for old in (PASSPHRASE, A_WRONG_ONE):
        assert_error(change_password(mine, new=new, old=old), problem, 422)

    assert checks == []
    assert stored_login(db_path) == before


@pytest.mark.parametrize(
    ("new", "entered"),
    [
        ("zwölf Zeiche", "zwölf Zeiche"),
        ("x" * 1000, "x" * 1000),
        # The same characters, as another keyboard puts them together.
        ("U\u0308bung \u00fcber alles", "\u00dcbung u\u0308ber alles"),
    ],
)
def test_login_16_the_new_password_is_read_as_by_the_command(
    app: FastAPI, new: str, entered: str
) -> None:
    assert change_password(logged_in(browser(app)), new=new).status_code == 204

    assert enter(browser(app), entered).status_code == 204


def test_login_16_without_a_login_nothing_is_changed_or_counted(
    app: FastAPI, clock: Clock
) -> None:
    ended = logged_in(browser(app))
    clock.now += timedelta(days=91)

    for device in (ended, browser(app)):
        for old in [PASSPHRASE] + [A_WRONG_ONE] * 6:
            assert change_password(device, old=old).status_code == 401

    assert enter(browser(app), PASSPHRASE).status_code == 204


@pytest.mark.parametrize("headers", OTHER_SITES)
def test_login_16_another_website_cannot_change_the_password(
    app: FastAPI, db_path: Path, headers: dict[str, str]
) -> None:
    mine = logged_in(browser(app))
    before = stored_login(db_path)

    for old in [PASSPHRASE] + [A_WRONG_ONE] * 6:
        assert change_password(mine, old=old, **headers).status_code == 403

    assert stored_login(db_path) == before
    assert enter(browser(app), PASSPHRASE).status_code == 204  # nothing counted


def test_login_16_the_command_changes_the_password_meanwhile(
    app: FastAPI, db_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mine = logged_in(browser(app))
    real = hashlib.scrypt
    third = "ein drittes Passwort"

    def change_meanwhile(*args: Any, **kwargs: Any) -> bytes:
        monkeypatch.setattr(hashlib, "scrypt", real)
        assert command(db_path, third).returncode == 0
        return real(*args, **kwargs)

    monkeypatch.setattr(hashlib, "scrypt", change_meanwhile)

    assert change_password(mine).status_code == 401  # it logged out all devices
    assert enter(browser(app), NEW_PASSPHRASE).status_code == 401
    assert enter(browser(app), third).status_code == 204


def test_login_16_only_the_password_that_was_checked_is_replaced(
    app: FastAPI, db_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mine = logged_in(browser(app))
    real = hashlib.scrypt
    other_hash = passwords.hash_password("ein drittes Passwort")

    def change_meanwhile(*args: Any, **kwargs: Any) -> bytes:
        monkeypatch.setattr(hashlib, "scrypt", real)
        with db.connect(db_path) as conn:
            conn.execute("UPDATE login SET password_hash = ?", (other_hash,))
        return real(*args, **kwargs)

    monkeypatch.setattr(hashlib, "scrypt", change_meanwhile)

    assert_error(change_password(mine), OLD_WRONG, 422)
    assert rows(db_path, "SELECT password_hash FROM login") == [(other_hash,)]
    assert is_in(mine)


def test_login_16_a_device_that_was_logged_out_meanwhile_changes_nothing(
    app: FastAPI, db_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Such as by "Überall abmelden" on another device."""
    mine = logged_in(browser(app))
    real = hashlib.scrypt

    def log_out_meanwhile(*args: Any, **kwargs: Any) -> bytes:
        monkeypatch.setattr(hashlib, "scrypt", real)
        with db.connect(db_path) as conn:
            conn.execute("DELETE FROM session")
        return real(*args, **kwargs)

    monkeypatch.setattr(hashlib, "scrypt", log_out_meanwhile)

    assert change_password(mine).status_code == 401
    assert rows(db_path, "SELECT * FROM session") == []
    assert enter(browser(app), PASSPHRASE).status_code == 204


def test_login_16_a_change_that_fails_half_way_changes_nothing(
    app: FastAPI, db_path: Path
) -> None:
    mine = logged_in(browser(app))
    logged_in(browser(app))
    before = stored_login(db_path)

    # Ending the other logins, which comes last, fails.
    with db.connect(db_path) as conn:
        conn.execute(
            "CREATE TRIGGER broken BEFORE DELETE ON session"
            " BEGIN SELECT RAISE(ABORT, 'broken'); END"
        )

    assert change_password(mine).status_code == 500
    assert stored_login(db_path) == before


def test_login_16_many_changes_at_once_leave_one_password_and_one_device(
    app: FastAPI, db_path: Path, clock: Clock
) -> None:
    mine = logged_in(browser(app))
    logged_in(browser(app))
    start = threading.Barrier(20)

    def change(number: int) -> Response:
        device = browser(app)
        device.cookies.set("fitness_session", mine.cookies["fitness_session"])
        start.wait()
        return change_password(device, new=f"neues Passwort {number}")

    with ThreadPoolExecutor(20) as pool:
        answers = list(pool.map(change, range(20)))

    [winner] = [number for number in range(20) if answers[number].status_code == 204]
    assert {answer.status_code for answer in answers} <= {204, 401, 422, 429}
    assert len(rows(db_path, "SELECT * FROM session")) == 1
    # Those that checked after the change were wrong, and may have to wait.
    clock.now += timedelta(hours=1)
    assert enter(browser(app), f"neues Passwort {winner}").status_code == 204


def test_login_16_no_password_is_in_a_file_log_or_answer(
    app: FastAPI,
    db_path: Path,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    caplog.set_level("DEBUG")
    mine = logged_in(browser(app))
    answers = [
        change_password(mine, old=PASSPHRASE + " falsch"),
        change_password(mine, new="kurzes Wort"),
        change_password(mine, new=[NEW_PASSPHRASE]),
        change_password(mine, old=[PASSPHRASE]),
        change_password(mine),
    ]
    real = hashlib.scrypt

    def broken(*args: Any, **kwargs: Any) -> bytes:
        raise OSError("broken")

    monkeypatch.setattr(hashlib, "scrypt", broken)
    answers.append(change_password(mine, old=NEW_PASSPHRASE, new=PASSPHRASE))
    monkeypatch.setattr(hashlib, "scrypt", real)

    assert [a.status_code for a in answers] == [422, 422, 422, 422, 204, 500]
    for text in [caplog.text] + [answer.text for answer in answers]:
        for secret in (PASSPHRASE, NEW_PASSPHRASE, "kurzes Wort", "scrypt$"):
            assert secret not in text
    for secret in (PASSPHRASE, NEW_PASSPHRASE):
        assert secret.encode() not in db_path.read_bytes()


# LOGIN-17: wrong old passwords


def wrong_change(client: TestClient, times: int = 1) -> Response:
    for _ in range(times):
        response = change_password(client, old=A_WRONG_ONE)
    return response


@pytest.mark.parametrize(("logins", "changes"), [(0, 5), (5, 0), (3, 2), (1, 4)])
def test_login_17_login_and_change_share_the_count_and_the_waiting_time(
    app: FastAPI,
    db_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    logins: int,
    changes: int,
) -> None:
    mine = logged_in(browser(app))
    before = stored_login(db_path)
    if logins:
        wrong(browser(app), logins)
    if changes:
        fifth = wrong_change(mine, changes)
        if not logins:
            assert_error(fifth, "1 Minute", 422)
    checks = count_checks(monkeypatch)

    response = change_password(mine)

    assert_error(response, "Bitte noch 1 Minute warten", 429)
    assert int(response.headers["retry-after"]) == 60
    assert enter(browser(app), PASSPHRASE).status_code == 429
    assert checks == []
    assert stored_login(db_path) == before
    assert is_in(mine)  # this device stays logged in
    add_exercise(mine)


def test_login_17_the_waiting_time_doubles_and_a_right_old_password_ends_the_count(
    app: FastAPI, db_path: Path, clock: Clock
) -> None:
    mine = logged_in(browser(app))
    wrong_change(mine, 5)
    restarted = browser(create_app(db_path, clock))
    assert enter(restarted, PASSPHRASE).status_code == 429  # also after a restart
    clock.now += timedelta(minutes=1)
    assert_error(wrong_change(mine), "2 Minuten", 422)
    clock.now += timedelta(minutes=2)

    assert change_password(mine).status_code == 204

    assert wrong(browser(app), 4).json() == {"message": WRONG}
    assert enter(browser(app), NEW_PASSPHRASE).status_code == 204


@pytest.mark.parametrize("new", ["zu kurz", "", "x" * 1001])
def test_login_17_an_error_in_the_new_password_does_not_count(
    app: FastAPI, new: str
) -> None:
    mine = logged_in(browser(app))

    for _ in range(6):
        assert change_password(mine, new=new, old=A_WRONG_ONE).status_code == 422

    assert wrong(browser(app), 4).json() == {"message": WRONG}
    assert enter(browser(app), PASSPHRASE).status_code == 204


def test_login_17_an_empty_password_does_not_count(app: FastAPI, db_path: Path) -> None:
    mine = logged_in(browser(app))

    for _ in range(6):
        assert enter(browser(app), "").status_code == 401
        assert_error(change_password(mine, old=""), OLD_WRONG, 422)

    assert rows(db_path, "SELECT failures, blocked_until FROM login") == [(0, 0)]
    assert change_password(mine).status_code == 204


def test_login_17_100_guesses_at_once_get_5_checks(
    app: FastAPI, db_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A slow check, as the real one is: only then can guesses overtake each other.
    monkeypatch.setattr(passwords, "SCRYPT", REAL_SCRYPT)
    assert command(db_path, PASSPHRASE).returncode == 0
    mine = logged_in(browser(app))
    checks = count_checks(monkeypatch)
    start = threading.Barrier(100)

    def guess(number: int) -> int:
        device = browser(app)
        device.cookies = mine.cookies
        start.wait()
        return change_password(device, old=f"geraten {number}").status_code

    with ThreadPoolExecutor(100) as pool:
        answers = list(pool.map(guess, range(100)))

    # 5 attempts are checked: the old password, and the new one, which the server
    # has when the same change arrives a second time (LOGIN-18).
    assert len(checks) == 2 * 5
    assert sorted(answers) == [422] * 5 + [429] * 95
    assert enter(browser(app), PASSPHRASE).status_code == 429
    assert is_in(mine)


# LOGIN-18: the answer got lost, and the same request arrives again


def test_login_18_a_repeated_change_is_answered_alike_and_changes_nothing(
    app: FastAPI, db_path: Path
) -> None:
    mine = logged_in(browser(app))
    assert change_password(mine).status_code == 204
    other = browser(app)
    assert enter(other, NEW_PASSPHRASE).status_code == 204
    before = stored_login(db_path)

    response = change_password(mine)

    assert response.status_code == 204, response.text
    assert "set-cookie" not in response.headers
    assert stored_login(db_path) == before  # nobody is logged out
    assert is_in(mine) and is_in(other)


def test_login_18_a_repeated_change_has_to_wait_like_any_attempt(
    app: FastAPI, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    mine = logged_in(browser(app))
    assert change_password(mine).status_code == 204
    wrong(browser(app), 5)
    checks = count_checks(monkeypatch)

    assert_error(change_password(mine), "Bitte noch 1 Minute warten", 429)

    assert checks == []


@pytest.mark.parametrize("wrong_before", [0, 4])
def test_login_18_a_repeated_change_ends_the_count_like_a_right_password(
    app: FastAPI, db_path: Path, wrong_before: int
) -> None:
    mine = logged_in(browser(app))
    assert change_password(mine).status_code == 204
    if wrong_before:
        wrong(browser(app), wrong_before)  # the repeat is the 5th attempt

    assert change_password(mine).status_code == 204

    assert rows(db_path, "SELECT failures, blocked_until FROM login") == [(0, 0)]


def test_login_18_a_wrong_old_password_with_another_new_one_counts(
    app: FastAPI, db_path: Path
) -> None:
    mine = logged_in(browser(app))
    assert change_password(mine).status_code == 204

    # The old password of before, with a new one that is not the stored one.
    for _ in range(5):
        response = change_password(mine, new="ein drittes Passwort")

    assert_error(response, OLD_WRONG, 422)
    assert rows(db_path, "SELECT failures FROM login") == [(5,)]
    assert change_password(mine).status_code == 429


def test_login_18_the_same_change_twice_at_once_gets_the_same_answer(
    app: FastAPI, db_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mine = logged_in(browser(app))
    logged_in(browser(app))
    real = hashlib.scrypt
    # Both have checked the old password before either stores the new one.
    both = threading.Barrier(2, timeout=10)
    seen = threading.local()

    def meet(*args: Any, **kwargs: Any) -> bytes:
        result = real(*args, **kwargs)
        if not getattr(seen, "checked", False):
            seen.checked = True
            both.wait()
        return result

    def change() -> Response:
        device = browser(app)
        device.cookies.set("fitness_session", mine.cookies["fitness_session"])
        return change_password(device)

    monkeypatch.setattr(hashlib, "scrypt", meet)
    with ThreadPoolExecutor(2) as pool:
        answers = [pool.submit(change) for _ in range(2)]

    assert [answer.result().status_code for answer in answers] == [204, 204]
    assert len(rows(db_path, "SELECT * FROM session")) == 1
    assert is_in(mine)
    assert enter(browser(app), NEW_PASSPHRASE).status_code == 204
