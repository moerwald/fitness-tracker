from datetime import UTC, datetime
from functools import cache
from pathlib import Path
from typing import Any, cast

from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx2 import Response

from fitness_tracker import db, passwords, sessions

TODAY = "2026-12-30"

type Set = dict[str, object]


class Clock:
    def __init__(self) -> None:
        # Wednesday noon UTC, so UTC and Berlin agree on the day.
        self.now = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


# The password of the tests.
PASSPHRASE = "Hantelbank im Keller 12"


@cache
def _stored_hash() -> str:
    """Computed once: one check takes a while."""
    return passwords.hash_password(PASSPHRASE)


def log_in(client: TestClient, db_path: Path) -> None:
    """For the tests of the other features: a password, and this client is logged
    in. Before each request its last visit is set to now, so that a test can move
    the clock by years. The login itself is tested in test_login.py."""
    clock = cast(FastAPI, client.app).state.clock
    with db.connect(db_path) as conn:
        conn.execute(
            "INSERT OR IGNORE INTO login (id, password_hash) VALUES (1, ?)",
            (_stored_hash(),),
        )
        token = sessions.create_session(
            conn, clock().timestamp(), False, _stored_hash()
        )
    assert token is not None
    client.cookies.set(sessions.COOKIE, token)

    def visited_just_now(_request: object) -> None:
        with db.connect(db_path) as conn:
            conn.execute("UPDATE session SET last_seen = ?", (clock().timestamp(),))

    client.event_hooks = {"request": [visited_just_now]}


def sets(*pairs: tuple[object, object]) -> list[Set]:
    return [{"weight": weight, "reps": reps} for weight, reps in pairs]


def add_exercise(client: TestClient, name: str = "Latzug") -> dict[str, Any]:
    response = client.post("/api/exercises", json={"name": name})
    assert response.status_code == 201, response.text
    exercise: dict[str, Any] = response.json()
    return exercise


def log(
    client: TestClient,
    exercise: dict[str, Any],
    date: object = TODAY,
    workout_sets: list[Set] | None = None,
    **extra: object,
) -> Response:
    body = {
        "date": date,
        "sets": sets((40, 15)) if workout_sets is None else workout_sets,
        **extra,
    }
    return client.post(f"/api/exercises/{exercise['id']}/workouts", json=body)


def history(client: TestClient, exercise: dict[str, Any]) -> list[dict[str, Any]]:
    """All workouts, not only the first step (TRAINING-22)."""
    url = f"/api/exercises/{exercise['id']}/workouts?limit=100000"
    response = client.get(url)
    assert response.status_code == 200, response.text
    workouts: list[dict[str, Any]] = response.json()["workouts"]
    return workouts


def change(
    client: TestClient,
    exercise: dict[str, Any],
    workout: int,
    body: dict[str, Any],
    seen: dict[str, Any] | None = None,
) -> Response:
    """A change by a page that has shown `seen`, by default what is stored."""
    seen = seen or stored(client, exercise, workout)
    return client.put(f"/api/workouts/{workout}", json={**body, "shown": seen})


def delete(
    client: TestClient,
    exercise: dict[str, Any],
    workout: int,
    seen: dict[str, Any] | None = None,
) -> Response:
    seen = seen or stored(client, exercise, workout)
    body = {"shown": seen}
    return client.request("DELETE", f"/api/workouts/{workout}", json=body)


def stored(
    client: TestClient, exercise: dict[str, Any], workout: int
) -> dict[str, Any]:
    return next(w for w in history(client, exercise) if w["id"] == workout)


def names(client: TestClient) -> list[str]:
    return [exercise["name"] for exercise in client.get("/api/exercises").json()]


def assert_error(response: Response, keyword: str, status: int | None = None) -> None:
    """The request was refused with a German message that names the reason."""
    if status is None:
        assert 400 <= response.status_code < 500, response.text
    else:
        assert response.status_code == status, response.text
    body = response.json()
    assert "detail" not in body
    assert keyword in body["message"]
