import pytest
from helpers import TODAY, add_exercise, assert_error, history, log, sets


def test_training_1_workout_appears_in_history_with_sets_in_order(client):
    exercise = add_exercise(client)

    response = log(client, exercise, workout_sets=sets((40, 15), (50, 15), (60, 15)))

    assert response.status_code == 201
    [workout] = history(client, exercise)
    assert workout["date"] == TODAY
    assert workout["sets"] == sets((40, 15), (50, 15), (60, 15))


def test_training_2_two_workouts_on_one_day_stay_separate(client):
    exercise = add_exercise(client)

    log(client, exercise, workout_sets=sets((40, 15)))
    log(client, exercise, workout_sets=sets((50, 12)))

    workouts = history(client, exercise)
    assert len(workouts) == 2
    assert workouts[0]["id"] != workouts[1]["id"]
    assert [w["sets"] for w in workouts] == [sets((50, 12)), sets((40, 15))]


@pytest.mark.parametrize("weight", [0, 62.5, 1.25, 0.1])
def test_training_3_zero_and_decimal_weights_are_saved_exactly(client, weight):
    exercise = add_exercise(client)

    assert log(client, exercise, workout_sets=sets((weight, 10))).status_code == 201

    assert history(client, exercise)[0]["sets"][0]["weight"] == weight


@pytest.mark.parametrize("weight", [-0.5, -1, -100])
def test_training_3_negative_weight_is_rejected(client, weight):
    exercise = add_exercise(client)

    assert_error(log(client, exercise, workout_sets=sets((40, 10), (weight, 10))))

    assert history(client, exercise) == []


def test_training_4_template_has_todays_date(client):
    exercise = add_exercise(client)

    template = client.get(f"/api/exercises/{exercise['id']}/template").json()

    assert template["date"] == TODAY


@pytest.mark.parametrize("day", ["2026-12-29", "2025-02-28"])
def test_training_4_past_date_is_saved(client, day):
    exercise = add_exercise(client)

    assert log(client, exercise, date=day).status_code == 201

    assert history(client, exercise)[0]["date"] == day


@pytest.mark.parametrize("day", ["2026-12-31", "2027-05-01"])
def test_training_4_future_date_is_rejected(client, day):
    exercise = add_exercise(client)

    assert_error(log(client, exercise, date=day))

    assert history(client, exercise) == []


def test_training_4_change_to_future_date_is_rejected(client):
    exercise = add_exercise(client)
    workout = log(client, exercise).json()
    before = history(client, exercise)

    response = client.put(
        f"/api/workouts/{workout['id']}",
        json={"date": "2026-12-31", "sets": sets((99, 1)), "note": "neu"},
    )

    assert_error(response)
    assert history(client, exercise) == before


@pytest.mark.parametrize(
    "day", [None, "", "30.12.2026", "2026-02-30", "20261230", "gestern", 20261230]
)
def test_training_4_missing_or_invalid_date_is_rejected(client, day):
    exercise = add_exercise(client)

    assert_error(log(client, exercise, date=day))

    assert history(client, exercise) == []


INCOMPLETE_SETS = {
    "no sets": [],
    "sets is null": None,
    "sets not a list": "3x15",
    "set not an object": [40],
    "weight missing": [{"reps": 10}],
    "weight null": [{"weight": None, "reps": 10}],
    "weight empty": [{"weight": "", "reps": 10}],
    "weight text": [{"weight": "schwer", "reps": 10}],
    "weight boolean": [{"weight": True, "reps": 10}],
    "reps missing": [{"weight": 40}],
    "reps null": [{"weight": 40, "reps": None}],
    "reps zero": [{"weight": 40, "reps": 0}],
    "reps negative": [{"weight": 40, "reps": -3}],
    "reps fraction": [{"weight": 40, "reps": 0.5}],
    "reps text": [{"weight": 40, "reps": "15"}],
    "reps boolean": [{"weight": 40, "reps": True}],
    "reps huge": [{"weight": 40, "reps": 10**30}],
    "weight huge": [{"weight": 10**400, "reps": 10}],
    "second set incomplete": [{"weight": 40, "reps": 10}, {"weight": 50}],
}


@pytest.mark.parametrize("bad", INCOMPLETE_SETS.values(), ids=INCOMPLETE_SETS.keys())
def test_training_5_incomplete_workout_is_rejected(client, bad):
    exercise = add_exercise(client)

    response = client.post(
        f"/api/exercises/{exercise['id']}/workouts",
        json={"date": TODAY, "sets": bad},
    )

    assert_error(response)
    assert history(client, exercise) == []


@pytest.mark.parametrize("number", ["NaN", "Infinity", "-Infinity", "1e999"])
def test_training_5_weight_that_is_no_number_is_rejected(client, number):
    exercise = add_exercise(client)
    body = f'{{"date": "{TODAY}", "sets": [{{"weight": {number}, "reps": 10}}]}}'

    response = client.post(
        f"/api/exercises/{exercise['id']}/workouts",
        content=body,
        headers={"Content-Type": "application/json"},
    )

    assert_error(response)
    assert history(client, exercise) == []


def test_training_6_history_shows_only_the_new_values(client):
    exercise = add_exercise(client)
    workout = log(
        client, exercise, workout_sets=sets((40, 15), (50, 15)), note="alt"
    ).json()
    new = {"date": "2026-12-01", "sets": sets((62.5, 8)), "note": "neu"}

    response = client.put(f"/api/workouts/{workout['id']}", json=new)

    assert response.status_code == 200
    assert history(client, exercise) == [{"id": workout["id"], **new}]


def test_training_6_invalid_change_changes_nothing(client):
    exercise = add_exercise(client)
    workout = log(client, exercise, note="alt").json()
    before = history(client, exercise)

    for bad in (
        {"date": TODAY, "sets": []},
        {"date": TODAY, "sets": sets((40, 0))},
        {"date": TODAY, "sets": sets((-1, 5))},
        {"date": TODAY, "sets": sets((40, 5)), "note": "x" * 2001},
    ):
        assert_error(client.put(f"/api/workouts/{workout['id']}", json=bad))

    assert history(client, exercise) == before


def test_training_6_change_of_missing_workout_is_an_error(client):
    response = client.put(
        "/api/workouts/999", json={"date": TODAY, "sets": sets((1, 1))}
    )

    assert_error(response, 404)


def test_training_7_delete_removes_only_that_workout(client):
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
    assert_error(client.delete(f"/api/workouts/{gone['id']}"), 404)


def test_training_8_newest_day_first_then_logged_last_first(client):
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


def test_training_9_form_is_filled_with_the_newest_workout(client):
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


def test_training_9_first_workout_has_3_sets_of_15_without_weight(client):
    exercise = add_exercise(client)
    other = add_exercise(client, "Rudern")
    log(client, other)

    template = client.get(f"/api/exercises/{exercise['id']}/template").json()

    assert template == {
        "date": TODAY,
        "note": "",
        "sets": sets((None, 15), (None, 15), (None, 15)),
    }


def test_training_10_note_keeps_its_line_breaks(client):
    exercise = add_exercise(client)
    note = "Erste Zeile\n\n  Zweite Zeile <b>nicht fett</b>\nÄÖÜß 💪"

    assert log(client, exercise, note=note).status_code == 201

    assert history(client, exercise)[0]["note"] == note


@pytest.mark.parametrize("extra", [{}, {"note": ""}, {"note": None}])
def test_training_10_workout_without_note_is_saved(client, extra):
    exercise = add_exercise(client)

    assert log(client, exercise, **extra).status_code == 201

    assert history(client, exercise)[0]["note"] == ""


@pytest.mark.parametrize(
    "note",
    ["x" * 2000, "💪" * 2000, "a\r\n" * 1000],
    ids=["ascii", "emoji", "windows line breaks"],
)
def test_training_10_note_with_2000_characters_is_saved(client, note):
    exercise = add_exercise(client)

    assert log(client, exercise, note=note).status_code == 201

    assert history(client, exercise)[0]["note"] == note.replace("\r\n", "\n")


@pytest.mark.parametrize("note", ["x" * 2001, "💪" * 2001, 5, ["a"]])
def test_training_10_too_long_or_invalid_note_is_rejected(client, note):
    exercise = add_exercise(client)

    assert_error(log(client, exercise, note=note))

    assert history(client, exercise) == []


def test_training_1_unknown_exercise_is_an_error(client):
    unknown = {"id": 999}

    assert_error(log(client, unknown), 404)
    assert_error(client.get("/api/exercises/999/workouts"), 404)
    assert_error(client.get("/api/exercises/999/template"), 404)
