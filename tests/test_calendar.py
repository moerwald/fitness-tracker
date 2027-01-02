"""Specification 0011: the days and workouts behind the calendar."""

from typing import Any

import pytest
from fastapi.testclient import TestClient
from helpers import (
    TODAY,
    Clock,
    add_exercise,
    assert_error,
    change,
    delete,
    log,
    sets,
)


def days(client: TestClient) -> list[str]:
    response = client.get("/api/workout-days")
    assert response.status_code == 200, response.text
    result: list[str] = response.json()
    return result


def of_day(client: TestClient, day: str) -> list[dict[str, Any]]:
    response = client.get(f"/api/workout-days/{day}")
    assert response.status_code == 200, response.text
    result: list[dict[str, Any]] = response.json()
    return result


def names_of(client: TestClient, day: str) -> list[str]:
    return [workout["exercise"] for workout in of_day(client, day)]


def test_calendar_2_a_day_with_several_workouts_is_listed_once(
    client: TestClient,
) -> None:
    latzug = add_exercise(client)
    rudern = add_exercise(client, "Rudern")
    log(client, latzug, "2026-10-05")
    log(client, latzug, "2026-10-05")
    log(client, rudern, "2026-10-05")
    log(client, rudern, "2025-03-01")

    assert days(client) == ["2025-03-01", "2026-10-05"]


def test_calendar_2_body_weight_makes_no_dot(client: TestClient) -> None:
    body = {"date": "2026-10-05", "weight": 80}
    assert client.post("/api/body-weights", json=body).is_success

    assert days(client) == []


def test_calendar_3_today_is_told_by_the_server(
    client: TestClient, clock: Clock
) -> None:
    response = client.get("/api/workout-days")

    assert response.headers["X-Server-Time"] == str(int(clock.now.timestamp() * 1000))


def test_calendar_4_all_exercises_with_sets_and_note_logged_first_first(
    client: TestClient,
) -> None:
    latzug = add_exercise(client)
    squat = add_exercise(client, "Kniebeuge")
    # The names are not in the order of the alphabet, and neither are the weights.
    first = log(client, latzug, "2026-10-05", sets((40, 15), (50, 15))).json()
    second = log(client, squat, "2026-10-05", sets((80, 5)), note="tief\nlangsam")
    third = log(client, latzug, "2026-10-05", sets((30, 12))).json()
    log(client, latzug, "2026-10-06")

    workouts = of_day(client, "2026-10-05")

    assert [w["id"] for w in workouts] == [
        first["id"],
        second.json()["id"],
        third["id"],
    ]
    assert [(w["exercise_id"], w["exercise"]) for w in workouts] == [
        (latzug["id"], "Latzug"),
        (squat["id"], "Kniebeuge"),
        (latzug["id"], "Latzug"),
    ]
    assert [w["sets"] for w in workouts] == [
        sets((40, 15), (50, 15)),
        sets((80, 5)),
        sets((30, 12)),
    ]
    assert [w["note"] for w in workouts] == ["", "tief\nlangsam", ""]


def test_calendar_5_day_without_a_workout_has_an_empty_list(
    client: TestClient,
) -> None:
    log(client, add_exercise(client), "2026-10-05")

    assert of_day(client, "2026-10-06") == []
    assert of_day(client, TODAY) == []


def test_calendar_7_changes_of_workouts_and_exercises_show_at_once(
    client: TestClient,
) -> None:
    latzug = add_exercise(client)
    rudern = add_exercise(client, "Rudern")
    workout = log(client, latzug, "2026-10-05").json()["id"]
    log(client, rudern, "2026-10-07")
    assert days(client) == ["2026-10-05", "2026-10-07"]

    moved = {"date": "2026-10-06", "sets": sets((45, 10))}
    assert change(client, latzug, workout, moved).is_success
    assert days(client) == ["2026-10-06", "2026-10-07"]
    assert of_day(client, "2026-10-05") == []
    assert of_day(client, "2026-10-06")[0]["sets"] == sets((45, 10))

    url = f"/api/exercises/{latzug['id']}"
    assert client.put(url, json={"name": "Latziehen"}).is_success
    assert names_of(client, "2026-10-06") == ["Latziehen"]

    assert delete(client, latzug, workout).is_success
    assert days(client) == ["2026-10-07"]
    assert of_day(client, "2026-10-06") == []

    assert client.delete(f"/api/exercises/{rudern['id']}").is_success
    assert days(client) == []
    assert of_day(client, "2026-10-07") == []


@pytest.mark.parametrize(
    "day", ["2026-02-30", "30.02.2026", "2027-02-29", "2026-13-01", "20261005", "x"]
)
def test_calendar_8_a_day_that_does_not_exist_gives_a_german_error(
    client: TestClient, day: str
) -> None:
    assert_error(client.get(f"/api/workout-days/{day}"), "gültiges Datum")


@pytest.mark.parametrize("url", ["/api/workout-days", "/api/workout-days/2026-10-05"])
def test_calendar_9_without_a_login_no_days_and_no_workouts(
    client: TestClient, url: str
) -> None:
    log(client, add_exercise(client), "2026-10-05")
    client.cookies.clear()

    response = client.get(url)

    assert_error(response, "melde dich an", 401)
    assert "2026-10-05" not in response.text
