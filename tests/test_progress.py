"""Specification 0002: the values behind the progress chart."""

from datetime import UTC, datetime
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


def progress(client: TestClient, exercise: dict[str, Any]) -> dict[str, Any]:
    response = client.get(f"/api/exercises/{exercise['id']}/progress")
    assert response.status_code == 200, response.text
    result: dict[str, Any] = response.json()
    return result


def values(client: TestClient, exercise: dict[str, Any]) -> list[tuple[Any, ...]]:
    return [
        (p["date"], p["top_weight"], p["volume"], p["max_reps"])
        for p in progress(client, exercise)["points"]
    ]


def days_in(client: TestClient, exercise: dict[str, Any], flag: str) -> list[str]:
    return [p["date"] for p in progress(client, exercise)["points"] if p[flag]]


def test_progress_3_all_sets_of_a_day_make_one_point(client: TestClient) -> None:
    exercise = add_exercise(client)
    log(client, exercise, "2026-10-05", sets((40, 15), (60, 10)))
    log(client, exercise, "2026-10-05", sets((50, 12)))

    assert values(client, exercise) == [("2026-10-05", 60, 1800, 15)]


def test_progress_3_each_day_of_this_exercise_has_its_own_point(
    client: TestClient,
) -> None:
    exercise = add_exercise(client)
    other = add_exercise(client, "Rudern")
    log(client, exercise, "2026-10-06", sets((62.5, 8)))
    log(client, exercise, "2026-10-05", sets((0, 20), (40, 2)))
    log(client, other, "2026-10-05", sets((100, 30)))
    log(client, other, "2026-10-07", sets((100, 30)))

    assert values(client, exercise) == [
        ("2026-10-05", 40, 80, 20),
        ("2026-10-06", 62.5, 500, 8),
    ]


def test_progress_5_exercise_with_only_0_kg_is_without_weight(
    client: TestClient,
) -> None:
    exercise = add_exercise(client, "Klimmzug")
    log(client, exercise, "2026-10-05", sets((0, 8), (0, 6)))
    log(client, exercise, TODAY, sets((0, 9)))

    assert progress(client, exercise)["without_weight"] is True


def test_progress_5_one_set_with_weight_at_any_time_is_enough(
    client: TestClient,
) -> None:
    exercise = add_exercise(client, "Klimmzug")
    log(client, exercise, "2020-01-01", sets((0, 8), (2.5, 6)))
    log(client, exercise, TODAY, sets((0, 9)))

    assert progress(client, exercise)["without_weight"] is False


def test_progress_6_three_months_count_their_first_day(client: TestClient) -> None:
    exercise = add_exercise(client)
    for day in ("2026-09-29", "2026-09-30", "2026-10-01", "2026-12-30"):
        log(client, exercise, day)

    assert days_in(client, exercise, "in_3_months") == [
        "2026-09-30",
        "2026-10-01",
        "2026-12-30",
    ]


def test_progress_6_one_year_counts_its_first_day(client: TestClient) -> None:
    exercise = add_exercise(client)
    for day in ("2025-12-29", "2025-12-30", "2026-09-29"):
        log(client, exercise, day)

    assert days_in(client, exercise, "in_1_year") == ["2025-12-30", "2026-09-29"]
    # "Alles" shows every day, so every day has a point.
    assert len(progress(client, exercise)["points"]) == 3


@pytest.mark.parametrize(
    ("utc", "in_range"),
    [
        (datetime(2026, 12, 29, 22, 59, tzinfo=UTC), ["2026-09-29"]),  # 29.12.
        (datetime(2026, 12, 29, 23, 0, tzinfo=UTC), []),  # 30.12. in Berlin
    ],
)
def test_progress_6_counts_back_from_today_in_berlin(
    client: TestClient, clock: Clock, utc: datetime, in_range: list[str]
) -> None:
    exercise = add_exercise(client)
    log(client, exercise, "2026-09-29")
    clock.now = utc

    assert days_in(client, exercise, "in_3_months") == in_range


@pytest.mark.parametrize(
    ("today", "flag", "first_day", "day_before"),
    [
        (
            datetime(2026, 5, 31, 12, tzinfo=UTC),
            "in_3_months",
            "2026-02-28",
            "2026-02-27",
        ),
        (
            datetime(2028, 2, 29, 12, tzinfo=UTC),
            "in_1_year",
            "2027-02-28",
            "2027-02-27",
        ),
    ],
)
def test_progress_6_range_starts_on_the_last_day_of_a_short_month(
    client: TestClient,
    clock: Clock,
    today: datetime,
    flag: str,
    first_day: str,
    day_before: str,
) -> None:
    clock.now = today
    exercise = add_exercise(client)
    log(client, exercise, day_before)
    log(client, exercise, first_day)

    assert days_in(client, exercise, flag) == [first_day]


def test_progress_9_oldest_day_comes_first(client: TestClient) -> None:
    exercise = add_exercise(client)
    for day in ("2026-10-05", "2025-01-02", "2026-12-30", "2026-03-04"):
        log(client, exercise, day)

    assert [p["date"] for p in progress(client, exercise)["points"]] == [
        "2025-01-02",
        "2026-03-04",
        "2026-10-05",
        "2026-12-30",
    ]


def test_progress_10_exercise_without_workout_has_no_point(
    client: TestClient,
) -> None:
    assert progress(client, add_exercise(client))["points"] == []


def test_progress_10_values_of_a_deleted_exercise_give_a_german_error(
    client: TestClient,
) -> None:
    assert_error(client.get("/api/exercises/99/progress"), "Übung", 404)


def test_progress_11_added_changed_and_deleted_workouts_show_at_once(
    client: TestClient,
) -> None:
    exercise = add_exercise(client)
    assert values(client, exercise) == []

    workout = log(client, exercise, "2026-10-05", sets((40, 10))).json()
    assert values(client, exercise) == [("2026-10-05", 40, 400, 10)]

    changed = {"date": "2026-10-06", "sets": sets((45, 10))}
    assert change(client, exercise, workout["id"], changed).is_success
    assert values(client, exercise) == [("2026-10-06", 45, 450, 10)]

    assert delete(client, exercise, workout["id"]).is_success
    assert values(client, exercise) == []
