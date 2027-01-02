import os
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from helpers import PASSPHRASE, Clock, add_exercise, assert_error, history, log

INVALID = "Anfrage ist ungültig"


@pytest.mark.parametrize(
    ("request_args", "status", "keyword"),
    [
        (("POST", "/api/exercises", b"{kaputt"), 422, INVALID),
        (("POST", "/api/exercises", b"[1, 2]"), 422, INVALID),
        (("POST", "/api/exercises", b""), 422, INVALID),
        (("POST", "/api/exercises", b"\xff\xfe"), None, INVALID),
        (("POST", "/api/exercises", b'{"name": "\\ud800"}'), 422, "Namen"),
        (("POST", "/api/exercises", b'{"name": ' + b"9" * 5000 + b"}"), None, INVALID),
        (("POST", "/api/exercises", b"[" * 100_000), None, INVALID),
        (("DELETE", "/api/workouts/abc", None), 422, INVALID),
        (("DELETE", "/api/workouts/99999999999999999999", None), 422, INVALID),
        (("GET", "/api/nichts", None), 404, "Nicht gefunden"),
        (("GET", "/static/nichts.js", None), 404, "Nicht gefunden"),
        (("PATCH", "/api/exercises", None), 405, "nicht möglich"),
    ],
)
def test_training_15_framework_errors_are_german(
    client: TestClient,
    request_args: tuple[str, str, bytes | None],
    status: int | None,
    keyword: str,
) -> None:
    method, url, content = request_args

    response = client.request(
        method, url, content=content, headers={"Content-Type": "application/json"}
    )

    assert_error(response, keyword, status)


@pytest.mark.parametrize(
    ("utc", "berlin_day", "next_day"),
    [
        # Winter time, UTC+1
        (datetime(2026, 12, 30, 22, 59), "2026-12-30", "2026-12-31"),
        (datetime(2026, 12, 30, 23, 0), "2026-12-31", "2027-01-01"),
        # Summer time, UTC+2
        (datetime(2026, 6, 30, 21, 59), "2026-06-30", "2026-07-01"),
        (datetime(2026, 6, 30, 22, 0), "2026-07-01", "2026-07-02"),
    ],
)
@pytest.mark.parametrize("server_zone", ["UTC", "Pacific/Kiritimati", "US/Hawaii"])
def test_training_16_today_is_the_day_in_berlin(
    client: TestClient,
    clock: Clock,
    monkeypatch: pytest.MonkeyPatch,
    server_zone: str,
    utc: datetime,
    berlin_day: str,
    next_day: str,
) -> None:
    monkeypatch.setenv("TZ", server_zone)
    time.tzset()
    try:
        clock.now = utc.replace(tzinfo=UTC)
        exercise = add_exercise(client)

        template = client.get(f"/api/exercises/{exercise['id']}/template").json()

        assert template["date"] == berlin_day
        assert log(client, exercise, date=berlin_day).status_code == 201
        assert_error(log(client, exercise, date=next_day), "Zukunft")
        assert len(history(client, exercise)) == 1
    finally:
        monkeypatch.undo()
        time.tzset()


def test_training_17_workout_typed_before_midnight_can_be_saved_after_it(
    client: TestClient, clock: Clock
) -> None:
    exercise = add_exercise(client)
    url = f"/api/exercises/{exercise['id']}/template"
    clock.now = datetime(2026, 12, 30, 22, 55, tzinfo=UTC)  # 23:55 in Berlin
    started = client.get(url).json()["date"]

    clock.now = datetime(2026, 12, 30, 23, 5, tzinfo=UTC)

    assert log(client, exercise, date=started).status_code == 201
    assert history(client, exercise)[0]["date"] == "2026-12-30"
    assert client.get(url).json()["date"] == "2026-12-31"


def test_training_16_works_without_a_time_zone_database(tmp_path: Path) -> None:
    script = """
import sys, zoneinfo
from datetime import UTC, datetime
from fastapi.testclient import TestClient
from fitness_tracker import db
from fitness_tracker.app import create_app
from fitness_tracker.passwords import set_password

assert zoneinfo.TZPATH == ()
clock = lambda: datetime(2026, 6, 30, 22, tzinfo=UTC)
app = create_app(sys.argv[1], clock)
client = TestClient(app, base_url="http://127.0.0.1")
with db.connect(sys.argv[1]) as conn:
    set_password(conn, sys.argv[2])
login = client.post("/api/login", json={"password": sys.argv[2]})
assert login.status_code == 204, login.text
exercise = client.post("/api/exercises", json={"name": "Latzug"}).json()
print(client.get(f"/api/exercises/{exercise['id']}/template").json()["date"])
"""
    result = subprocess.run(
        [sys.executable, "-c", script, str(tmp_path / "tz.db"), PASSPHRASE],
        env={**os.environ, "PYTHONTZPATH": ""},
        cwd=Path(__file__).parent.parent,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "2026-07-01"
