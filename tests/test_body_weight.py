"""Specification 0003: body weight."""

import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from helpers import TODAY, Clock, assert_error
from httpx2 import Response

URL = "/api/body-weights"
YESTERDAY = "2026-12-29"
NO_WEIGHT = "Bitte ein Gewicht"
OUT_OF_RANGE = "20 bis 400 kg"


def save(
    client: TestClient, weight: object, date: object = TODAY, **extra: object
) -> Response:
    return client.post(URL, json={"date": date, "weight": weight, **extra})


def shown(client: TestClient, entry: int) -> dict[str, object]:
    """What a page that is up to date sends with a change or a deletion."""
    stored = next((e for e in entries(client) if e["id"] == entry), None)
    # A deleted value: the page still has what it showed before.
    date, weight = (stored["date"], stored["weight"]) if stored else (TODAY, 82.4)
    return {"shown_date": date, "shown_weight": weight}


def change(
    client: TestClient, entry: int, weight: object, date: object, **extra: object
) -> Response:
    body = {"date": date, "weight": weight, **shown(client, entry), **extra}
    return client.put(f"{URL}/{entry}", json=body)


def delete(client: TestClient, entry: int, **seen: object) -> Response:
    body = seen or shown(client, entry)
    return client.request("DELETE", f"{URL}/{entry}", json=body)


def saved(client: TestClient, weight: float, date: str = TODAY) -> int:
    response = save(client, weight, date)
    assert response.is_success, response.text
    entry: int = response.json()["id"]
    return entry


def entries(client: TestClient) -> list[dict[str, Any]]:
    response = client.get(URL)
    assert response.status_code == 200, response.text
    result: list[dict[str, Any]] = response.json()
    return result


def history(client: TestClient) -> list[tuple[str, float]]:
    return [(entry["date"], entry["weight"]) for entry in entries(client)]


def assert_asks(response: Response, stored: float, new: str) -> None:
    """Refused with a German question that shows both values."""
    assert_error(response, "ersetzen", 409)
    message = response.json()["message"]
    assert f"{stored:g}".replace(".", ",") + " kg" in message
    assert f"{new} kg" in message
    assert response.json()["stored"]["weight"] == stored


def test_weight_1_works_without_any_exercise(client: TestClient) -> None:
    saved(client, 82.4)

    assert client.get("/api/exercises").json() == []
    assert history(client) == [(TODAY, 82.4)]


def test_weight_3_entered_value_is_in_the_history(client: TestClient) -> None:
    assert save(client, 82.4).is_success

    assert history(client) == [(TODAY, 82.4)]


def test_weight_4_second_value_of_a_day_needs_a_yes(client: TestClient) -> None:
    saved(client, 82.4)

    assert_asks(save(client, 81.9), 82.4, "81,9")

    assert history(client) == [(TODAY, 82.4)]


def test_weight_4_yes_replaces_the_value(client: TestClient) -> None:
    saved(client, 82.4)
    stored = save(client, 81.9).json()["stored"]["weight"]

    assert save(client, 81.9, replaces=stored).is_success

    assert history(client) == [(TODAY, 81.9)]


def test_weight_4_same_value_is_not_asked_and_changes_nothing(
    client: TestClient,
) -> None:
    saved(client, 82.4)
    before = entries(client)

    assert save(client, 82.4).is_success

    assert entries(client) == before


def test_weight_4_yes_is_only_for_the_value_that_was_shown(
    client: TestClient,
) -> None:
    saved(client, 82.4)
    seen = save(client, 81.9).json()["stored"]["weight"]
    assert save(client, 83, replaces=seen).is_success  # from another device

    assert_asks(save(client, 81.9, replaces=seen), 83, "81,9")

    assert history(client) == [(TODAY, 83)]


def test_weight_4_repeated_requests_ask_nothing_new(client: TestClient) -> None:
    for _ in range(2):  # the first answer got lost
        assert save(client, 82.4).is_success
    for _ in range(2):
        assert save(client, 81.9, replaces=82.4).is_success

    assert history(client) == [(TODAY, 81.9)]


def test_weight_4_database_allows_one_value_per_day(
    client: TestClient, db_path: Path
) -> None:
    saved(client, 82.4)

    with sqlite3.connect(db_path) as conn, pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO body_weight (day, weight) VALUES (?, ?)", (TODAY, 81))


@pytest.mark.parametrize(
    ("entered", "value"),
    [
        (20, 20),
        (400, 400),
        (82, 82),
        (82.4, 82.4),
        (82.45, 82.45),
        (20.01, 20.01),
        (399.99, 399.99),
        ("82,4", 82.4),
        ("82.4", 82.4),
        ("20,00", 20),
    ],
)
def test_weight_6_allowed_weight_is_saved_exactly(
    client: TestClient, entered: object, value: float
) -> None:
    assert save(client, entered).is_success

    assert history(client) == [(TODAY, value)]


BAD_WEIGHTS: dict[str, tuple[object, str]] = {
    "missing": (None, NO_WEIGHT),
    "empty": ("", NO_WEIGHT),
    "text": ("schwer", NO_WEIGHT),
    "two commas": ("82,4,1", NO_WEIGHT),
    "with unit": ("82 kg", NO_WEIGHT),
    "boolean": (True, NO_WEIGHT),
    "list": ([82], NO_WEIGHT),
    "object": ({"kg": 82}, NO_WEIGHT),
    "zero": (0, OUT_OF_RANGE),
    "negative": (-82, OUT_OF_RANGE),
    "below 20": (19.99, OUT_OF_RANGE),
    "above 400": (400.01, OUT_OF_RANGE),
    "huge": (10**400, OUT_OF_RANGE),
    "3 decimals": (82.405, "2 Nachkommastellen"),
    "3 decimals as text": ("82,405", "2 Nachkommastellen"),
}


@pytest.mark.parametrize(
    ("weight", "keyword"), BAD_WEIGHTS.values(), ids=BAD_WEIGHTS.keys()
)
def test_weight_6_other_input_is_rejected(
    client: TestClient, weight: object, keyword: str
) -> None:
    entry = saved(client, 80, YESTERDAY)

    assert_error(save(client, weight), keyword, 422)
    assert_error(change(client, entry, weight, YESTERDAY), keyword, 422)

    assert history(client) == [(YESTERDAY, 80)]


@pytest.mark.parametrize("number", ["NaN", "Infinity", "-Infinity", "1e999"])
def test_weight_6_weight_that_is_no_number_is_rejected(
    client: TestClient, number: str
) -> None:
    response = client.post(
        URL,
        content=f'{{"date": "{TODAY}", "weight": {number}}}',
        headers={"Content-Type": "application/json"},
    )

    assert_error(response, "kg", 422)
    assert history(client) == []


def test_weight_7_day_in_the_past_is_saved(client: TestClient) -> None:
    saved(client, 82.4, "2019-02-28")

    assert history(client) == [("2019-02-28", 82.4)]


@pytest.mark.parametrize(
    ("day", "keyword"),
    [
        (None, "gültiges Datum"),
        ("", "gültiges Datum"),
        ("30.12.2026", "gültiges Datum"),
        ("2026-02-30", "gültiges Datum"),
        (20261230, "gültiges Datum"),
        ("2026-12-31", "Zukunft"),
    ],
)
def test_weight_7_missing_or_future_date_is_rejected(
    client: TestClient, day: object, keyword: str
) -> None:
    entry = saved(client, 80, YESTERDAY)

    assert_error(save(client, 82.4, day), keyword, 422)
    assert_error(change(client, entry, 82.4, day), keyword, 422)

    assert history(client) == [(YESTERDAY, 80)]


@pytest.mark.parametrize(
    ("utc", "today", "tomorrow"),
    [
        (datetime(2026, 12, 30, 22, 59, tzinfo=UTC), "2026-12-30", "2026-12-31"),
        (datetime(2026, 12, 30, 23, 0, tzinfo=UTC), "2026-12-31", "2027-01-01"),
    ],
)
def test_weight_7_today_is_the_day_in_berlin(
    client: TestClient, clock: Clock, utc: datetime, today: str, tomorrow: str
) -> None:
    clock.now = utc

    assert save(client, 82.4, today).is_success
    assert_error(save(client, 82.4, tomorrow), "Zukunft")


def test_weight_8_newest_day_comes_first(client: TestClient) -> None:
    for day in ("2026-10-05", "2025-01-02", TODAY, "2026-03-04"):
        saved(client, 80, day)

    assert [day for day, _ in history(client)] == [
        TODAY,
        "2026-10-05",
        "2026-03-04",
        "2025-01-02",
    ]


def test_weight_9_weight_and_date_can_be_changed(client: TestClient) -> None:
    entry = saved(client, 82.4, YESTERDAY)
    saved(client, 80, "2026-10-05")

    assert change(client, entry, 81, YESTERDAY).is_success  # no question
    assert history(client) == [(YESTERDAY, 81), ("2026-10-05", 80)]
    assert change(client, entry, 81.5, "2026-12-01").is_success

    assert history(client) == [("2026-12-01", 81.5), ("2026-10-05", 80)]


def test_weight_9_date_with_another_value_needs_a_yes(client: TestClient) -> None:
    saved(client, 82.4)
    entry = saved(client, 80, YESTERDAY)

    assert_asks(change(client, entry, 81.9, TODAY), 82.4, "81,9")

    assert history(client) == [(TODAY, 82.4), (YESTERDAY, 80)]


def test_weight_9_yes_replaces_the_other_value(client: TestClient) -> None:
    saved(client, 82.4)
    entry = saved(client, 80, YESTERDAY)
    saved(client, 79, "2026-12-01")
    seen = shown(client, entry)

    for _ in range(2):  # also when the first answer got lost
        assert change(client, entry, 81.9, TODAY, replaces=82.4, **seen).is_success

    assert history(client) == [(TODAY, 81.9), ("2026-12-01", 79)]


def test_weight_9_yes_is_only_for_the_value_that_was_shown(
    client: TestClient,
) -> None:
    saved(client, 82.4)
    entry = saved(client, 80, YESTERDAY)
    assert save(client, 83, replaces=82.4).is_success  # from another device

    assert_asks(change(client, entry, 81.9, TODAY, replaces=82.4), 83, "81,9")

    assert history(client) == [(TODAY, 83), (YESTERDAY, 80)]


def test_weight_9_change_of_a_deleted_value_is_refused(client: TestClient) -> None:
    entry = saved(client, 82.4)
    assert delete(client, entry).is_success

    assert_error(change(client, entry, 81, TODAY), "nicht mehr", 404)

    assert history(client) == []


def test_weight_10_delete_removes_only_this_value(client: TestClient) -> None:
    entry = saved(client, 82.4)
    saved(client, 80, YESTERDAY)

    assert delete(client, entry).is_success

    assert history(client) == [(YESTERDAY, 80)]
    assert_error(delete(client, entry), "nicht mehr", 404)


def test_weight_10_old_id_never_meets_a_newer_value(client: TestClient) -> None:
    gone = saved(client, 82.4)
    assert delete(client, gone).is_success
    saved(client, 80, YESTERDAY)  # entered after the deletion

    assert_error(delete(client, gone), "nicht mehr", 404)
    assert_error(change(client, gone, 81, TODAY), "nicht mehr", 404)

    assert history(client) == [(YESTERDAY, 80)]


def test_weight_9_date_with_the_same_weight_is_not_asked(client: TestClient) -> None:
    saved(client, 82.4)
    entry = saved(client, 82.4, YESTERDAY)

    assert change(client, entry, 82.4, TODAY).is_success

    assert history(client) == [(TODAY, 82.4)]


def assert_changed_elsewhere(response: Response, weight: str, day: str) -> None:
    assert_error(response, "inzwischen geändert", 409)
    assert f"{weight} kg am {day}" in response.json()["message"]
    # Not the question whether another value should be replaced.
    assert "ersetzen" not in response.json()["message"]
    assert "stored" not in response.json()


@pytest.mark.parametrize(
    ("weight", "day", "text"),
    [(80, TODAY, ("80", "30.12.2026")), (82.4, YESTERDAY, ("82,4", "29.12.2026"))],
    ids=["weight changed", "date changed"],
)
def test_weight_13_value_changed_elsewhere_is_not_changed_or_deleted(
    client: TestClient, weight: float, day: str, text: tuple[str, str]
) -> None:
    entry = saved(client, 82.4)
    seen = shown(client, entry)
    assert change(client, entry, weight, day).is_success  # on another device

    assert_changed_elsewhere(change(client, entry, 81, TODAY, **seen), *text)
    assert_changed_elsewhere(delete(client, entry, **seen), *text)

    assert history(client) == [(day, weight)]


def test_weight_13_nothing_is_written_not_even_the_agreed_replacement(
    client: TestClient,
) -> None:
    saved(client, 79, YESTERDAY)
    entry = saved(client, 82.4)
    seen = shown(client, entry)
    assert change(client, entry, 80, TODAY).is_success  # on another device

    response = change(client, entry, 81, YESTERDAY, replaces=79, **seen)

    assert_changed_elsewhere(response, "80", "30.12.2026")
    assert history(client) == [(TODAY, 80), (YESTERDAY, 79)]


def test_weight_13_works_after_the_current_value_was_seen(client: TestClient) -> None:
    entry = saved(client, 82.4)
    seen = shown(client, entry)
    assert change(client, entry, 80, TODAY).is_success  # on another device
    assert_error(change(client, entry, 81, TODAY, **seen), "inzwischen", 409)

    assert change(client, entry, 81, TODAY).is_success
    assert history(client) == [(TODAY, 81)]
    assert delete(client, entry).is_success


@pytest.mark.parametrize(
    ("other", "weight", "day", "extra"),
    [
        (None, 81, TODAY, {}),
        (None, 81, "2026-12-01", {}),
        (79, 81, YESTERDAY, {"replaces": 79}),
        (81, 81, YESTERDAY, {}),
    ],
    ids=["weight", "date", "date with a replacement", "date with the same weight"],
)
def test_weight_13_repeated_change_has_no_message(
    client: TestClient,
    other: float | None,
    weight: float,
    day: str,
    extra: dict[str, object],
) -> None:
    if other:
        saved(client, other, YESTERDAY)
    entry = saved(client, 82.4)
    seen = shown(client, entry)

    for _ in range(2):  # the first answer got lost
        response = change(client, entry, weight, day, **seen, **extra)
        assert response.is_success, response.text

    assert history(client) == [(day, weight)]


@pytest.mark.parametrize(
    ("flag", "first_day", "day_before"),
    [
        ("in_3_months", "2026-09-30", "2026-09-29"),
        ("in_1_year", "2025-12-30", "2025-12-29"),
    ],
)
def test_weight_11_ranges_count_their_first_day(
    client: TestClient, flag: str, first_day: str, day_before: str
) -> None:
    saved(client, 82, first_day)
    saved(client, 83, day_before)

    assert [e["date"] for e in entries(client) if e[flag]] == [first_day]
    assert len(entries(client)) == 2  # "Alles"


def test_weight_11_range_starts_on_the_last_day_of_a_short_month(
    client: TestClient, clock: Clock
) -> None:
    clock.now = datetime(2026, 5, 31, 12, tzinfo=UTC)
    saved(client, 82, "2026-02-28")
    saved(client, 83, "2026-02-27")

    assert [e["date"] for e in entries(client) if e["in_3_months"]] == ["2026-02-28"]


def test_weight_12_page_learns_the_time_of_the_server(
    client: TestClient, clock: Clock
) -> None:
    """Without an exercise, nothing else tells the page when midnight is."""
    server_time = client.get(URL).headers["X-Server-Time"]

    assert int(server_time) == clock.now.timestamp() * 1000
