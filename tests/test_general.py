import os
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import pytest
from helpers import add_exercise, assert_error, history, log


@pytest.mark.parametrize(
    ("request_args", "status"),
    [
        (("POST", "/api/exercises", b"{kaputt"), 422),
        (("POST", "/api/exercises", b"[1, 2]"), 422),
        (("POST", "/api/exercises", b""), 422),
        (("POST", "/api/exercises", b"\xff\xfe"), None),
        (("POST", "/api/exercises", b'{"name": "\\ud800"}'), 422),
        (("POST", "/api/exercises", b'{"name": ' + b"9" * 5000 + b"}"), None),
        (("POST", "/api/exercises", b"[" * 100_000), None),
        (("DELETE", "/api/workouts/abc", None), 422),
        (("DELETE", "/api/workouts/99999999999999999999", None), 422),
        (("GET", "/api/nichts", None), 404),
        (("GET", "/static/nichts.js", None), 404),
        (("PATCH", "/api/exercises", None), 405),
    ],
)
def test_training_15_framework_errors_are_german(client, request_args, status):
    method, url, content = request_args

    response = client.request(
        method, url, content=content, headers={"Content-Type": "application/json"}
    )

    message = assert_error(response, status)
    for english in ("Not Found", "Field required", "Input should", "error"):
        assert english not in message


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
    client, clock, monkeypatch, server_zone, utc, berlin_day, next_day
):
    monkeypatch.setenv("TZ", server_zone)
    time.tzset()
    try:
        clock.now = utc.replace(tzinfo=UTC)
        exercise = add_exercise(client)

        template = client.get(f"/api/exercises/{exercise['id']}/template").json()

        assert template["date"] == berlin_day
        assert log(client, exercise, date=berlin_day).status_code == 201
        assert_error(log(client, exercise, date=next_day))
        assert len(history(client, exercise)) == 1
    finally:
        monkeypatch.undo()
        time.tzset()


def test_training_16_works_without_a_time_zone_database(tmp_path):
    script = """
import sys, zoneinfo
from datetime import UTC, datetime
from fastapi.testclient import TestClient
from fitness_tracker.app import create_app

assert zoneinfo.TZPATH == ()
clock = lambda: datetime(2026, 6, 30, 22, tzinfo=UTC)
client = TestClient(create_app(sys.argv[1], clock))
exercise = client.post("/api/exercises", json={"name": "Latzug"}).json()
print(client.get(f"/api/exercises/{exercise['id']}/template").json()["date"])
"""
    result = subprocess.run(
        [sys.executable, "-c", script, str(tmp_path / "tz.db")],
        env={**os.environ, "PYTHONTZPATH": ""},
        cwd=Path(__file__).parent.parent,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "2026-07-01"
