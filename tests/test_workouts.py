from typing import Any

import pytest
from fastapi.testclient import TestClient
from helpers import TODAY, Set, add_exercise, assert_error, history, log, sets


def test_training_1_workout_appears_in_history_with_sets_in_order(
    client: TestClient,
) -> None:
    exercise = add_exercise(client)

    response = log(client, exercise, workout_sets=sets((40, 15), (50, 15), (60, 15)))

    assert response.status_code == 201
    [workout] = history(client, exercise)
    assert workout["date"] == TODAY
    assert workout["sets"] == sets((40, 15), (50, 15), (60, 15))


def test_training_2_two_workouts_on_one_day_stay_separate(client: TestClient) -> None:
    exercise = add_exercise(client)

    log(client, exercise, workout_sets=sets((40, 15)))
    log(client, exercise, workout_sets=sets((50, 12)))

    workouts = history(client, exercise)
    assert len(workouts) == 2
    assert workouts[0]["id"] != workouts[1]["id"]
    assert [w["sets"] for w in workouts] == [sets((50, 12)), sets((40, 15))]


@pytest.mark.parametrize("weight", [0, 62.5, 1.25, 0.1, 999.5, 1000])
def test_training_3_zero_and_decimal_weights_are_saved_exactly(
    client: TestClient, weight: float
) -> None:
    exercise = add_exercise(client)

    assert log(client, exercise, workout_sets=sets((weight, 10))).status_code == 201

    assert history(client, exercise)[0]["sets"][0]["weight"] == weight


@pytest.mark.parametrize("weight", [-0.5, -1, -100])
def test_training_3_negative_weight_is_rejected(
    client: TestClient, weight: float
) -> None:
    exercise = add_exercise(client)

    response = log(client, exercise, workout_sets=sets((40, 10), (weight, 10)))

    assert_error(response, "unter 0 kg")

    assert history(client, exercise) == []


@pytest.mark.parametrize("weight", [1000.5, 1001, 10**400])
def test_training_3_weight_above_1000_is_rejected(
    client: TestClient, weight: float
) -> None:
    exercise = add_exercise(client)

    response = log(client, exercise, workout_sets=sets((40, 10), (weight, 10)))

    assert_error(response, "höchstens 1000 kg")
    assert history(client, exercise) == []


def test_training_4_template_has_todays_date(client: TestClient) -> None:
    exercise = add_exercise(client)

    template = client.get(f"/api/exercises/{exercise['id']}/template").json()

    assert template["date"] == TODAY


@pytest.mark.parametrize("day", ["2026-12-29", "2025-02-28"])
def test_training_4_past_date_is_saved(client: TestClient, day: str) -> None:
    exercise = add_exercise(client)

    assert log(client, exercise, date=day).status_code == 201

    assert history(client, exercise)[0]["date"] == day


@pytest.mark.parametrize("day", ["2026-12-31", "2027-05-01"])
def test_training_4_future_date_is_rejected(client: TestClient, day: str) -> None:
    exercise = add_exercise(client)

    assert_error(log(client, exercise, date=day), "Zukunft")

    assert history(client, exercise) == []


def test_training_4_change_to_future_date_is_rejected(client: TestClient) -> None:
    exercise = add_exercise(client)
    workout = log(client, exercise).json()
    before = history(client, exercise)

    response = client.put(
        f"/api/workouts/{workout['id']}",
        json={"date": "2026-12-31", "sets": sets((99, 1)), "note": "neu"},
    )

    assert_error(response, "Zukunft")
    assert history(client, exercise) == before


@pytest.mark.parametrize(
    "day", [None, "", "30.12.2026", "2026-02-30", "20261230", "gestern", 20261230]
)
def test_training_4_missing_or_invalid_date_is_rejected(
    client: TestClient, day: object
) -> None:
    exercise = add_exercise(client)

    assert_error(log(client, exercise, date=day), "gültiges Datum")

    assert history(client, exercise) == []


SET = {"weight": 40, "reps": 10}
NO_SET = "mindestens einen Satz"
BAD_SET = "Satz 1 ist ungültig"
NO_WEIGHT = "Satz 1: Bitte ein Gewicht"
NO_REPS = "Satz 1: Bitte die Wiederholungen"

INCOMPLETE_SETS = {
    "no sets": ([], NO_SET),
    "sets is null": (None, NO_SET),
    "sets not a list": ("3x15", NO_SET),
    "set not an object": ([40], BAD_SET),
    "weight missing": ([{"reps": 10}], NO_WEIGHT),
    "weight null": ([{"weight": None, "reps": 10}], NO_WEIGHT),
    "weight empty": ([{"weight": "", "reps": 10}], NO_WEIGHT),
    "weight text": ([{"weight": "schwer", "reps": 10}], NO_WEIGHT),
    "weight boolean": ([{"weight": True, "reps": 10}], NO_WEIGHT),
    "reps missing": ([{"weight": 40}], NO_REPS),
    "reps null": ([{"weight": 40, "reps": None}], NO_REPS),
    "reps zero": ([{"weight": 40, "reps": 0}], NO_REPS),
    "reps negative": ([{"weight": 40, "reps": -3}], NO_REPS),
    "reps fraction": ([{"weight": 40, "reps": 0.5}], NO_REPS),
    "reps text": ([{"weight": 40, "reps": "15"}], NO_REPS),
    "reps boolean": ([{"weight": 40, "reps": True}], NO_REPS),
    "reps 1001": ([{"weight": 40, "reps": 1001}], "höchstens 1000 Wiederholungen"),
    "reps huge": ([{"weight": 40, "reps": 10**30}], "höchstens 1000 Wiederholungen"),
    "51 sets": ([SET] * 51, "höchstens 50 Sätze"),
    "second set incomplete": ([SET, {"weight": 50}], "Satz 2: Bitte die Wieder"),
}


@pytest.mark.parametrize(
    ("bad", "keyword"), INCOMPLETE_SETS.values(), ids=INCOMPLETE_SETS.keys()
)
def test_training_5_incomplete_or_unrealistic_workout_is_rejected(
    client: TestClient, bad: dict[str, object], keyword: str
) -> None:
    exercise = add_exercise(client)

    response = client.post(
        f"/api/exercises/{exercise['id']}/workouts",
        json={"date": TODAY, "sets": bad},
    )

    assert_error(response, keyword)
    assert history(client, exercise) == []


@pytest.mark.parametrize(
    "workout_sets",
    [sets((40, 1)), sets((40, 1000)), sets((40, 10)) * 50, sets((1000, 1000)) * 50],
    ids=["1 rep", "1000 reps", "50 sets", "all at the limit"],
)
def test_training_5_workout_at_the_limits_is_saved(
    client: TestClient, workout_sets: list[Set]
) -> None:
    exercise = add_exercise(client)

    assert log(client, exercise, workout_sets=workout_sets).status_code == 201

    assert history(client, exercise)[0]["sets"] == workout_sets


@pytest.mark.parametrize("number", ["NaN", "Infinity", "-Infinity", "1e999"])
def test_training_5_weight_that_is_no_number_is_rejected(
    client: TestClient, number: str
) -> None:
    exercise = add_exercise(client)
    body = f'{{"date": "{TODAY}", "sets": [{{"weight": {number}, "reps": 10}}]}}'

    response = client.post(
        f"/api/exercises/{exercise['id']}/workouts",
        content=body,
        headers={"Content-Type": "application/json"},
    )

    assert_error(response, NO_WEIGHT)
    assert history(client, exercise) == []


def test_training_6_history_shows_only_the_new_values(client: TestClient) -> None:
    exercise = add_exercise(client)
    workout = log(
        client, exercise, workout_sets=sets((40, 15), (50, 15)), note="alt"
    ).json()
    new = {"date": "2026-12-01", "sets": sets((62.5, 8)), "note": "neu"}

    response = client.put(f"/api/workouts/{workout['id']}", json=new)

    assert response.status_code == 200
    assert history(client, exercise) == [{"id": workout["id"], **new}]


def test_training_6_invalid_change_changes_nothing(client: TestClient) -> None:
    exercise = add_exercise(client)
    workout = log(client, exercise, note="alt").json()
    before = history(client, exercise)

    for bad, keyword in (
        ({"sets": []}, NO_SET),
        ({"sets": sets((40, 0))}, NO_REPS),
        ({"sets": sets((-1, 5))}, "unter 0 kg"),
        ({"sets": sets((1001, 5))}, "höchstens 1000 kg"),
        ({"sets": sets((40, 1001))}, "höchstens 1000 Wiederholungen"),
        ({"sets": sets((40, 5)) * 51}, "höchstens 50 Sätze"),
        ({"note": "x" * 2001}, "Notiz"),
    ):
        body = {"date": TODAY, "sets": sets((40, 5)), **bad}
        assert_error(client.put(f"/api/workouts/{workout['id']}", json=body), keyword)

    assert history(client, exercise) == before


def test_training_6_change_of_missing_workout_is_an_error(client: TestClient) -> None:
    response = client.put(
        "/api/workouts/999", json={"date": TODAY, "sets": sets((1, 1))}
    )

    assert_error(response, "Training gibt es nicht", 404)


def test_training_7_delete_removes_only_that_workout(client: TestClient) -> None:
    exercise = add_exercise(client)
    other = add_exercise(client, "Rudern")
    gone = log(client, exercise, workout_sets=sets((40, 15))).json()
    log(client, exercise, workout_sets=sets((50, 15)))
    log(client, other)
    kept = history(client, exercise)[:1]
    other_history = history(client, other)

    response = client.delete(f"/api/workouts/{gone['id']}")

    assert response.status_code == 204
    assert history(client, exercise) == kept
    assert history(client, other) == other_history
    again = client.delete(f"/api/workouts/{gone['id']}")
    assert_error(again, "Training gibt es nicht", 404)


def test_training_8_newest_day_first_then_logged_last_first(client: TestClient) -> None:
    exercise = add_exercise(client)
    for day, weight in [
        ("2026-12-20", 1),
        ("2026-12-30", 2),
        ("2026-12-10", 3),
        ("2026-12-20", 4),
        ("2026-12-30", 5),
    ]:
        log(client, exercise, date=day, workout_sets=sets((weight, 1)))

    order = [w["sets"][0]["weight"] for w in history(client, exercise)]

    assert order == [5, 2, 4, 1, 3]


def test_training_9_form_is_filled_with_the_newest_workout(client: TestClient) -> None:
    exercise = add_exercise(client)
    log(client, exercise, workout_sets=sets((40, 15), (50, 15), (60, 15)), note="gut")
    # Logged later, but not the newest day.
    log(client, exercise, date="2026-11-01", workout_sets=sets((10, 5)))

    template = client.get(f"/api/exercises/{exercise['id']}/template").json()

    assert template == {
        "date": TODAY,
        "note": "",
        "sets": sets((40, 15), (50, 15), (60, 15)),
    }


def test_training_9_two_on_the_newest_day_takes_the_one_logged_last(
    client: TestClient,
) -> None:
    exercise = add_exercise(client)
    log(client, exercise, workout_sets=sets((40, 15), (50, 15)))
    log(client, exercise, workout_sets=sets((70, 8)))

    template = client.get(f"/api/exercises/{exercise['id']}/template").json()

    assert template["sets"] == sets((70, 8))


def test_training_9_first_workout_has_3_sets_of_15_without_weight(
    client: TestClient,
) -> None:
    exercise = add_exercise(client)
    other = add_exercise(client, "Rudern")
    log(client, other)

    template = client.get(f"/api/exercises/{exercise['id']}/template").json()

    assert template == {
        "date": TODAY,
        "note": "",
        "sets": sets((None, 15), (None, 15), (None, 15)),
    }


def test_training_10_note_keeps_its_line_breaks(client: TestClient) -> None:
    exercise = add_exercise(client)
    note = "Erste Zeile\n\n  Zweite Zeile <b>nicht fett</b>\nÄÖÜß 💪"

    assert log(client, exercise, note=note).status_code == 201

    assert history(client, exercise)[0]["note"] == note


@pytest.mark.parametrize("extra", [{}, {"note": ""}, {"note": None}])
def test_training_10_workout_without_note_is_saved(
    client: TestClient, extra: dict[str, Any]
) -> None:
    exercise = add_exercise(client)

    assert log(client, exercise, **extra).status_code == 201

    assert history(client, exercise)[0]["note"] == ""


@pytest.mark.parametrize(
    "note",
    ["x" * 2000, "💪" * 2000, "a\r\n" * 1000],
    ids=["ascii", "emoji", "windows line breaks"],
)
def test_training_10_note_with_2000_characters_is_saved(
    client: TestClient, note: str
) -> None:
    exercise = add_exercise(client)

    assert log(client, exercise, note=note).status_code == 201

    assert history(client, exercise)[0]["note"] == note.replace("\r\n", "\n")


@pytest.mark.parametrize("note", ["x" * 2001, "💪" * 2001, 5, ["a"]])
def test_training_10_too_long_or_invalid_note_is_rejected(
    client: TestClient, note: object
) -> None:
    exercise = add_exercise(client)

    assert_error(log(client, exercise, note=note), "Notiz")

    assert history(client, exercise) == []


def test_training_1_unknown_exercise_is_an_error(client: TestClient) -> None:
    unknown = {"id": 999}

    missing = "Übung gibt es nicht"
    assert_error(log(client, unknown), missing, 404)
    assert_error(client.get("/api/exercises/999/workouts"), missing, 404)
    assert_error(client.get("/api/exercises/999/template"), missing, 404)
