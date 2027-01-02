"""TRAINING-22 and 23: the history comes in steps of 10, and what is needed of it
in one answer."""

import sqlite3
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from helpers import TODAY, add_exercise, assert_error, change, delete, log, sets

from fitness_tracker import workouts

INVALID = "Anfrage ist ungültig"


def day(days_ago: int) -> str:
    return (date.fromisoformat(TODAY) - timedelta(days=days_ago)).isoformat()


def fill(client: TestClient, exercise: dict[str, Any], count: int) -> list[int]:
    """One workout a day, the oldest first. Their ids, the newest first."""
    ids = [
        log(client, exercise, date=day(ago)).json()["id"]
        for ago in reversed(range(count))
    ]
    return ids[::-1]


def answer(
    client: TestClient, exercise: dict[str, Any], **query: object
) -> dict[str, Any]:
    url = f"/api/exercises/{exercise['id']}/workouts"
    response = client.get(url, params=query)  # type: ignore[arg-type]
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def after(shown: list[dict[str, Any]]) -> dict[str, object]:
    """What the page asks with for the step after these workouts."""
    return {"before_day": shown[-1]["date"], "before_id": shown[-1]["id"]}


def ids(step: dict[str, Any]) -> list[int]:
    return [workout["id"] for workout in step["workouts"]]


@pytest.mark.parametrize("count", [0, 9, 10, 11, 25])
def test_training_22_only_the_newest_10_are_sent(
    client: TestClient, count: int
) -> None:
    exercise = add_exercise(client)
    logged = fill(client, exercise, count)

    step = answer(client, exercise)

    assert ids(step) == logged[:10]
    assert step["older"] == max(count - 10, 0)


def test_training_22_each_step_sends_only_the_next_10(client: TestClient) -> None:
    exercise = add_exercise(client)
    logged = fill(client, exercise, 25)

    first = answer(client, exercise)
    second = answer(client, exercise, **after(first["workouts"]))
    third = answer(client, exercise, **after(second["workouts"]))

    assert (ids(first), first["older"]) == (logged[:10], 15)
    assert (ids(second), second["older"]) == (logged[10:20], 5)
    assert (ids(third), third["older"]) == (logged[20:], 0)
    assert answer(client, exercise, **after(third["workouts"])) == {
        "workouts": [],
        "older": 0,
    }


def test_training_22_several_workouts_of_a_day_at_the_border_of_a_step(
    client: TestClient,
) -> None:
    exercise = add_exercise(client)
    oldest = [log(client, exercise, date=day(20)).json()["id"] for _ in range(3)]
    same = [log(client, exercise, date=day(10)).json()["id"] for _ in range(15)]

    first = answer(client, exercise)
    second = answer(client, exercise, **after(first["workouts"]))

    assert ids(first) + ids(second) == same[::-1] + oldest[::-1]
    assert (len(ids(first)), first["older"], second["older"]) == (10, 8, 0)


def test_training_22_a_step_counts_workouts_with_all_their_sets(
    client: TestClient,
) -> None:
    exercise = add_exercise(client)
    many = sets(*[(weight, 10) for weight in range(50)])
    for ago in range(12):
        log(client, exercise, date=day(ago), workout_sets=many)

    step = answer(client, exercise)

    assert len(step["workouts"]) == 10
    assert all(workout["sets"] == many for workout in step["workouts"])
    assert step["older"] == 2


def test_training_22_workout_added_elsewhere_between_two_steps(
    client: TestClient,
) -> None:
    exercise = add_exercise(client)
    logged = fill(client, exercise, 25)
    first = answer(client, exercise)

    log(client, exercise)  # newer than all that is shown
    second = answer(client, exercise, **after(first["workouts"]))

    # None of the first step again, and none left out.
    assert (ids(second), second["older"]) == (logged[10:20], 5)


def test_training_22_last_shown_workout_deleted_elsewhere(
    client: TestClient,
) -> None:
    exercise = add_exercise(client)
    logged = fill(client, exercise, 25)
    first = answer(client, exercise)

    assert delete(client, exercise, logged[9]).status_code == 204
    second = answer(client, exercise, **after(first["workouts"]))

    assert (ids(second), second["older"]) == (logged[10:20], 5)


def test_training_22_other_exercises_are_not_counted(client: TestClient) -> None:
    exercise, other = add_exercise(client), add_exercise(client, "Rudern")
    logged = fill(client, exercise, 11)
    fill(client, other, 12)

    step = answer(client, exercise)

    assert (ids(step), step["older"]) == (logged[:10], 1)


@pytest.mark.parametrize("more", [15, 25])
def test_training_23_the_answer_has_as_many_as_asked_for(
    client: TestClient, more: int
) -> None:
    exercise = add_exercise(client)
    logged = fill(client, exercise, 25)

    step = answer(client, exercise, limit=more)

    assert (ids(step), step["older"]) == (logged[:more], 25 - more)


def test_training_23_the_list_goes_down_to_the_named_workout(
    client: TestClient,
) -> None:
    exercise = add_exercise(client)
    logged = fill(client, exercise, 25)

    step = answer(client, exercise, down_to=logged[16])
    assert (ids(step), step["older"]) == (logged[:17], 8)

    # The oldest of several counts, whatever their order.
    step = answer(client, exercise, down_to=[logged[21], logged[12]])
    assert (ids(step), step["older"]) == (logged[:22], 3)

    # Never shorter than asked for.
    step = answer(client, exercise, down_to=logged[3], limit=20)
    assert (ids(step), step["older"]) == (logged[:20], 5)


def test_training_23_a_workout_with_an_old_date_is_in_the_list(
    client: TestClient,
) -> None:
    exercise = add_exercise(client)
    logged = fill(client, exercise, 20)
    old = log(client, exercise, date=day(100)).json()["id"]
    moved = logged[0]
    body = {"date": day(50), "sets": sets((40, 15))}
    assert change(client, exercise, moved, body).status_code == 200

    step = answer(client, exercise, down_to=old)

    assert ids(step) == [*logged[1:], moved, old]
    assert step["older"] == 0


def test_training_23_ids_of_no_workout_of_the_exercise_are_ignored(
    client: TestClient,
) -> None:
    exercise, other = add_exercise(client), add_exercise(client, "Rudern")
    foreign = log(client, other, date=day(500)).json()["id"]
    logged = fill(client, exercise, 25)
    assert delete(client, exercise, logged[24]).status_code == 204

    step = answer(client, exercise, down_to=[logged[24], foreign, 999_999])

    assert (ids(step), step["older"]) == (logged[:10], 14)


@pytest.mark.parametrize(
    "query",
    [
        "limit=0",
        "limit=-1",
        "limit=100001",
        f"limit={10**30}",
        "limit=zehn",
        "before_day=2026-12-01",
        "before_id=3",
        "before_day=2026-02-30&before_id=3",
        "before_day=gestern&before_id=3",
        "before_day=20261201&before_id=3",
        "before_day=2026-12-01&before_id=0",
        f"before_day=2026-12-01&before_id={2**63}",
        "down_to=0",
        f"down_to={2**63}",
        "down_to=eins",
        "&".join(["down_to=1"] * 11),
    ],
)
def test_training_22_wrong_parameters_are_refused(
    client: TestClient, query: str
) -> None:
    exercise = add_exercise(client)
    log(client, exercise)

    response = client.get(f"/api/exercises/{exercise['id']}/workouts?{query}")

    assert_error(response, INVALID, 422)


def test_training_22_largest_allowed_parameters_are_accepted(
    client: TestClient,
) -> None:
    exercise = add_exercise(client)
    logged = fill(client, exercise, 2)

    step = answer(client, exercise, limit=100_000, down_to=[2**63 - 1] * 10)
    assert ids(step) == logged
    step = answer(client, exercise, before_day=TODAY, before_id=2**63 - 1)
    assert ids(step) == logged


def test_training_9_new_workout_takes_the_newest_beyond_the_first_step(
    client: TestClient,
) -> None:
    exercise = add_exercise(client)
    log(client, exercise, date=day(0), workout_sets=sets((60, 8), (70, 6)))
    for ago in range(1, 13):  # logged later, but older days
        log(client, exercise, date=day(ago))

    response = client.get(f"/api/exercises/{exercise['id']}/template")

    assert response.json()["sets"] == sets((60, 8), (70, 6))


def test_training_22_list_and_number_belong_to_the_same_state(
    client: TestClient, db_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another device saves between the reads of one answer: it must wait, or
    the answer must not see it."""
    exercise = add_exercise(client)
    fill(client, exercise, 12)
    tried: list[str] = []
    real = workouts._count_older

    def save_elsewhere_then_count(
        conn: sqlite3.Connection, exercise_id: int, position: workouts.Position
    ) -> int:
        with closing(sqlite3.connect(db_path, timeout=0)) as other:
            try:
                with other:
                    other.execute("DELETE FROM workout")
                tried.append("saved")
            except sqlite3.OperationalError:
                tried.append("locked out")
        return real(conn, exercise_id, position)

    monkeypatch.setattr(workouts, "_count_older", save_elsewhere_then_count)

    step = answer(client, exercise)

    assert tried == ["locked out"]
    assert (len(step["workouts"]), step["older"]) == (10, 2)
