import sqlite3
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from helpers import (
    TODAY,
    Set,
    add_exercise,
    assert_error,
    change,
    delete,
    history,
    log,
    sets,
    stored,
)
from httpx2 import Response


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

    new = {"date": "2026-12-31", "sets": sets((99, 1)), "note": "neu"}
    response = change(client, exercise, workout["id"], new)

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

    response = change(client, exercise, workout["id"], new)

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
        assert_error(change(client, exercise, workout["id"], body), keyword)

    assert history(client, exercise) == before


def test_training_6_change_of_missing_workout_is_an_error(client: TestClient) -> None:
    new = {"date": TODAY, "sets": sets((1, 1))}
    response = change(client, {}, 999, new, seen={**new, "note": ""})

    assert_error(response, "Training gibt es nicht", 404)


def test_training_7_delete_removes_only_that_workout(client: TestClient) -> None:
    exercise = add_exercise(client)
    other = add_exercise(client, "Rudern")
    gone = log(client, exercise, workout_sets=sets((40, 15))).json()
    log(client, exercise, workout_sets=sets((50, 15)))
    log(client, other)
    kept = history(client, exercise)[:1]
    other_history = history(client, other)

    seen = stored(client, exercise, gone["id"])
    response = delete(client, exercise, gone["id"])

    assert response.status_code == 204
    assert history(client, exercise) == kept
    assert history(client, other) == other_history
    again = delete(client, exercise, gone["id"], seen)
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


OTHER_DEVICE = {
    "weight": {"sets": sets((40, 15), (50, 15), (65, 15))},
    "reps": {"sets": sets((40, 15), (50, 15), (60, 12))},
    "set added": {"sets": sets((40, 15), (50, 15), (60, 15), (60, 15))},
    "set removed": {"sets": sets((40, 15), (50, 15))},
    "order of the sets": {"sets": sets((50, 15), (40, 15), (60, 15))},
    "date": {"date": "2026-12-29"},
    "note": {"note": "schwer"},
}

FIRST: dict[str, Any] = {
    "date": TODAY,
    "note": "",
    "sets": sets((40, 15), (50, 15), (60, 15)),
}
# What this page wants to save.
MINE: dict[str, Any] = {
    "date": TODAY,
    "note": "",
    "sets": sets((40, 15), (50, 15), (62.5, 15)),
}


def changed_elsewhere(
    client: TestClient, differs: dict[str, object]
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """An exercise, its workout as this page shows it, and as it is stored now."""
    exercise = add_exercise(client)
    workout = log(client, exercise, workout_sets=FIRST["sets"]).json()["id"]
    seen = stored(client, exercise, workout)
    assert change(client, exercise, workout, {**FIRST, **differs}).is_success
    return exercise, seen, stored(client, exercise, workout)


@pytest.mark.parametrize("differs", OTHER_DEVICE.values(), ids=OTHER_DEVICE.keys())
def test_device_1_workout_changed_elsewhere_is_not_changed(
    client: TestClient, differs: dict[str, object]
) -> None:
    exercise, seen, current = changed_elsewhere(client, differs)

    response = change(client, exercise, seen["id"], MINE, seen)

    assert_error(response, "inzwischen geändert", 409)
    assert response.json()["workout"] == current
    assert history(client, exercise) == [current]
    # Saved again, now that the current workout is shown.
    assert change(client, exercise, seen["id"], MINE, current).is_success
    assert history(client, exercise) == [{"id": seen["id"], **MINE}]


@pytest.mark.parametrize("differs", OTHER_DEVICE.values(), ids=OTHER_DEVICE.keys())
def test_device_2_workout_changed_elsewhere_is_not_deleted(
    client: TestClient, differs: dict[str, object]
) -> None:
    exercise, seen, current = changed_elsewhere(client, differs)

    response = delete(client, exercise, seen["id"], seen)

    assert_error(response, "inzwischen geändert", 409)
    assert history(client, exercise) == [current]
    assert delete(client, exercise, seen["id"], current).status_code == 204
    assert history(client, exercise) == []


def test_device_3_workout_deleted_elsewhere_is_gone_before_anything_else(
    client: TestClient,
) -> None:
    exercise = add_exercise(client)
    workout = log(client, exercise).json()["id"]
    seen = stored(client, exercise, workout)
    assert delete(client, exercise, workout).status_code == 204
    missing = "Training gibt es nicht"

    for body in (MINE, {"date": "gestern"}):  # 404 also for unreadable input
        assert_error(change(client, exercise, workout, body, seen), missing, 404)
    assert_error(delete(client, exercise, workout, seen), missing, 404)
    assert history(client, exercise) == []


@pytest.mark.parametrize(
    "new",
    [
        MINE,
        {**FIRST, "date": "2026-12-29"},
        {**FIRST, "note": "erste\r\nzweite"},
        {**FIRST, "note": "  "},
        {**FIRST, "sets": sets((0.1, 15), (1000, 1000))},
    ],
    ids=["sets", "date", "line breaks", "blank note", "fewer sets"],
)
def test_device_4_repeated_change_has_no_message(
    client: TestClient, new: dict[str, object]
) -> None:
    exercise = add_exercise(client)
    workout = log(client, exercise, workout_sets=FIRST["sets"]).json()["id"]
    seen = stored(client, exercise, workout)

    for _ in range(2):  # the first answer got lost
        response = change(client, exercise, workout, new, seen)
        assert response.is_success, response.text

    assert len(history(client, exercise)) == 1


def test_device_4_unchanged_elsewhere_works_with_every_stored_value(
    client: TestClient,
) -> None:
    exercise = add_exercise(client)
    note = 'Erste\r\nZweite\rDritte\n\tvierte "\\" <b> 💪\u2028\x00'
    weights = sets((0, 1), (-0.0, 1), (0.1, 1), (0.30000000000000004, 1), (1e-7, 1000))
    workout = log(client, exercise, workout_sets=weights, note=note).json()["id"]
    new = {"date": TODAY, "sets": sets((1 / 3, 5))}

    assert change(client, exercise, workout, new).is_success
    assert delete(client, exercise, workout).status_code == 204


def test_device_4_old_workout_against_todays_rules_can_be_changed_and_deleted(
    client: TestClient, db_path: Path
) -> None:
    exercise = add_exercise(client)
    ids = [log(client, exercise).json()["id"] for _ in range(2)]
    # As if it had been stored under other rules.
    with closing(sqlite3.connect(db_path)) as conn, conn:
        conn.execute(
            "UPDATE workout SET day = '2099-01-01', note = ?", ("x\r\n" * 1500,)
        )
        conn.execute("UPDATE workout_set SET weight = 5000.5, reps = 5000")
        conn.executemany(
            "INSERT INTO workout_set (workout_id, position, weight, reps)"
            " VALUES (?, ?, 1e300, 1)",
            [(ids[0], position) for position in range(1, 60)],
        )

    assert change(client, exercise, ids[0], MINE).is_success
    assert delete(client, exercise, ids[1]).status_code == 204


def raw_sets(weight: str, reps: str = "1") -> str:
    return f'[{{"weight": {weight}, "reps": {reps}}}]'


SHOWN = {"date": f'"{TODAY}"', "note": '""', "sets": raw_sets("40", "15")}
INVALID_SHOWN = {
    "missing": None,
    "not an object": "[1]",
    **{
        f"{field} {name}": "{"
        + ", ".join(f'"{k}": {v}' for k, v in {**SHOWN, field: value}.items())
        + "}"
        for field, name, value in [
            ("date", "null", "null"),
            ("date", "text", '"gestern"'),
            ("note", "null", "null"),
            ("note", "number", "5"),
            ("note", "surrogate", '"\\ud800"'),
            ("date", "surrogate", '"\\ud800"'),
            ("sets", "null", "null"),
            ("sets", "text", '"3x15"'),
            ("sets", "of numbers", "[1]"),
            ("sets", "without weight", '[{"reps": 1}]'),
            ("sets", "NaN", raw_sets("NaN")),
            ("sets", "infinite", raw_sets("1e999")),
            ("sets", "huge weight", raw_sets("1" + "0" * 400)),
            ("sets", "huge number", raw_sets("1" + "0" * 5000)),
            ("sets", "negative weight", raw_sets("-1")),
            ("sets", "weight text", raw_sets('"40"')),
            ("sets", "weight boolean", raw_sets("true")),
            ("sets", "no reps", raw_sets("40", "0")),
            ("sets", "reps fraction", raw_sets("40", "1.5")),
        ]
    },
}


@pytest.mark.parametrize("shown", INVALID_SHOWN.values(), ids=INVALID_SHOWN.keys())
def test_device_1_and_2_invalid_shown_workout_changes_nothing(
    client: TestClient, shown: str | None
) -> None:
    exercise = add_exercise(client)
    workout = log(client, exercise, workout_sets=FIRST["sets"]).json()["id"]
    before = history(client, exercise)
    extra = "" if shown is None else f', "shown": {shown}'
    new = f'{{"date": "{TODAY}", "sets": {raw_sets("99")}{extra}}}'
    headers = {"Content-Type": "application/json"}

    for method, body in (("PUT", new), ("DELETE", f'{{"x": 0{extra}}}')):
        response = client.request(
            method, f"/api/workouts/{workout}", content=body, headers=headers
        )
        assert_error(response, "Anfrage ist ungültig")

    assert history(client, exercise) == before


def test_device_1_shown_workout_with_very_many_sets_is_just_different(
    client: TestClient,
) -> None:
    exercise = add_exercise(client)
    workout = log(client, exercise).json()["id"]
    before = history(client, exercise)
    seen = {**before[0], "sets": sets((40, 15)) * 100_000}

    assert_error(delete(client, exercise, workout, seen), "inzwischen", 409)
    assert_error(change(client, exercise, workout, MINE, seen), "inzwischen", 409)
    assert history(client, exercise) == before


@pytest.mark.parametrize("request_of", [change, delete], ids=["change", "delete"])
def test_device_1_and_2_change_while_the_request_runs_is_seen(
    client: TestClient, db_path: Path, request_of: Callable[..., Response]
) -> None:
    exercise = add_exercise(client)
    workout = log(client, exercise).json()["id"]
    seen = stored(client, exercise, workout)
    body = (MINE,) if request_of is change else ()

    with closing(sqlite3.connect(db_path, isolation_level=None)) as other_device:
        other_device.execute("BEGIN IMMEDIATE")
        other_device.execute("UPDATE workout SET note = 'schwer'")
        with ThreadPoolExecutor() as pool:
            answer = pool.submit(
                request_of, client, exercise, workout, *body, seen=seen
            )
            time.sleep(0.3)  # the request is waiting now
            other_device.execute("COMMIT")

    assert_error(answer.result(), "inzwischen geändert", 409)
    assert history(client, exercise) == [{**seen, "note": "schwer"}]
