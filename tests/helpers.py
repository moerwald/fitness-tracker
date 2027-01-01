from datetime import UTC, datetime
from typing import Any

from fastapi.testclient import TestClient
from httpx2 import Response

TODAY = "2026-12-30"

type Set = dict[str, object]


class Clock:
    def __init__(self) -> None:
        # Wednesday noon UTC, so UTC and Berlin agree on the day.
        self.now = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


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
    response = client.get(f"/api/exercises/{exercise['id']}/workouts")
    assert response.status_code == 200, response.text
    workouts: list[dict[str, Any]] = response.json()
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
