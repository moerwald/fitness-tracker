import unicodedata

import pytest
from fastapi.testclient import TestClient
from helpers import add_exercise, assert_error, delete, history, log, names, sets


@pytest.mark.parametrize(
    ("given", "stored"),
    [
        ("A", "A"),
        ("x" * 80, "x" * 80),
        ("  Latzug \t", "Latzug"),
        (" " + "y" * 80 + " ", "y" * 80),
    ],
)
def test_training_11_exercise_is_added_without_outer_spaces(
    client: TestClient, given: str, stored: str
) -> None:
    exercise = add_exercise(client, given)

    assert exercise["name"] == stored
    assert client.get("/api/exercises").json() == [exercise]


# Names that show nothing are empty names: zero-width space, byte order mark,
# soft hyphen, word joiner.
INVISIBLE_NAMES = ["\u200b", " \u200b\ufeff ", "\u00ad", "\u2060\u200d"]

INVALID_NAMES = [
    *[(name, "Namen") for name in ["", "   ", "\t\n", None, 7, *INVISIBLE_NAMES]],
    ("x" * 81, "höchstens 80"),
]


@pytest.mark.parametrize(("name", "keyword"), INVALID_NAMES)
def test_training_11_invalid_name_is_rejected(
    client: TestClient, name: object, keyword: str
) -> None:
    assert_error(client.post("/api/exercises", json={"name": name}), keyword)

    assert names(client) == []


@pytest.mark.parametrize(
    ("existing", "added"),
    [
        ("Latzug", "latzug"),
        ("Latzug", " LATZUG "),
        ("Latzug", "Latzug"),
        ("Überzug", "überzug"),
        ("überzug", "ÜBERZUG"),
        ("Bankdrücken", "BANKDRÜCKEN"),
        ("Fußheben", "Fussheben"),
        ("Fussheben", "FUẞHEBEN"),
        # The same umlaut typed as one or as two code points.
        ("Überzug", unicodedata.normalize("NFD", "überzug")),
    ],
)
def test_training_12_existing_exercise_is_suggested(
    client: TestClient, existing: str, added: str
) -> None:
    exercise = add_exercise(client, existing)

    response = client.post("/api/exercises", json={"name": added})

    assert_error(response, "gibt es schon", 409)
    assert response.json()["existing"] == exercise
    assert names(client) == [existing]


def test_training_12_suggested_exercise_can_be_used_to_log(client: TestClient) -> None:
    add_exercise(client, "Latzug")
    suggestion = client.post("/api/exercises", json={"name": "latzug"}).json()

    assert log(client, suggestion["existing"]).status_code == 201


def test_training_13_rename_keeps_all_workouts(client: TestClient) -> None:
    exercise = add_exercise(client, "Latzgu")
    log(client, exercise, workout_sets=sets((40, 15)))
    log(client, exercise, date="2026-12-01", note="alt")
    before = history(client, exercise)

    response = client.put(f"/api/exercises/{exercise['id']}", json={"name": " Latzug "})

    assert response.status_code == 200
    assert response.json() == {"id": exercise["id"], "name": "Latzug"}
    assert names(client) == ["Latzug"]
    assert history(client, exercise) == before


@pytest.mark.parametrize(
    ("old", "new"), [("latzug", "Latzug"), ("überzug", "Überzug"), ("Dips", "Dips")]
)
def test_training_13_rename_can_change_only_case(
    client: TestClient, old: str, new: str
) -> None:
    exercise = add_exercise(client, old)

    response = client.put(f"/api/exercises/{exercise['id']}", json={"name": new})

    assert response.status_code == 200
    assert names(client) == [new]


@pytest.mark.parametrize("new", ["Überzug", "überzug", " ÜBERZUG "])
def test_training_13_rename_to_other_exercise_changes_nothing(
    client: TestClient, new: str
) -> None:
    other = add_exercise(client, "Überzug")
    exercise = add_exercise(client, "Rudern")
    log(client, exercise, workout_sets=sets((40, 15)))
    log(client, other, workout_sets=sets((20, 10)))
    before = (history(client, exercise), history(client, other))

    response = client.put(f"/api/exercises/{exercise['id']}", json={"name": new})

    assert_error(response, "gibt es schon", 409)
    assert sorted(names(client)) == ["Rudern", "Überzug"]
    assert (history(client, exercise), history(client, other)) == before


def test_training_13_after_a_rename_only_the_new_name_is_taken(
    client: TestClient,
) -> None:
    exercise = add_exercise(client, "Latzgu")
    client.put(f"/api/exercises/{exercise['id']}", json={"name": "Latzug"})

    taken = client.post("/api/exercises", json={"name": "latzug"})

    assert_error(taken, "gibt es schon", 409)
    assert taken.json()["existing"] == {"id": exercise["id"], "name": "Latzug"}
    add_exercise(client, "Latzgu")
    assert sorted(names(client)) == ["Latzgu", "Latzug"]


@pytest.mark.parametrize(("name", "keyword"), INVALID_NAMES)
def test_training_13_rename_to_invalid_name_is_rejected(
    client: TestClient, name: object, keyword: str
) -> None:
    exercise = add_exercise(client, "Rudern")

    response = client.put(f"/api/exercises/{exercise['id']}", json={"name": name})

    assert_error(response, keyword)
    assert names(client) == ["Rudern"]


def test_training_13_rename_of_missing_exercise_is_an_error(client: TestClient) -> None:
    response = client.put("/api/exercises/999", json={"name": "Neu"})

    assert_error(response, "Übung gibt es nicht", 404)


def test_training_14_delete_removes_exercise_and_its_workouts(
    client: TestClient,
) -> None:
    exercise = add_exercise(client, "Latzug")
    other = add_exercise(client, "Rudern")
    workout = log(client, exercise).json()
    log(client, other)
    other_history = history(client, other)
    [seen] = history(client, exercise)

    response = client.delete(f"/api/exercises/{exercise['id']}")

    assert response.status_code == 204
    assert names(client) == ["Rudern"]
    assert history(client, other) == other_history
    gone = delete(client, exercise, workout["id"], seen)
    assert_error(gone, "Training gibt es nicht", 404)
    again = client.delete(f"/api/exercises/{exercise['id']}")
    assert_error(again, "Übung gibt es nicht", 404)
    # A new exercise with the same name starts empty.
    assert history(client, add_exercise(client, "Latzug")) == []
