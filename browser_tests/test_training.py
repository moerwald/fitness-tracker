"""One test for each rule that PIPELINE-9 lists.

All tests share one database, so every exercise name is unique.
"""

import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from playwright.sync_api import Locator, Page, expect


def unique(name: str) -> str:
    return f"{name} {uuid.uuid4().hex[:8]}"


def today() -> datetime:
    return datetime.now(ZoneInfo("Europe/Berlin"))


def exercise_select(page: Page) -> Locator:
    return page.get_by_role("combobox", name="Übung", exact=True)


def option(page: Page, name: str) -> Locator:
    return exercise_select(page).locator("option", has_text=name)


def add_exercise(page: Page, name: str) -> None:
    page.get_by_label("Neue Übung").fill(name)
    page.get_by_role("button", name="Hinzufügen").click()
    expect(page.get_by_role("heading", name=f"Verlauf: {name}")).to_be_visible()
    expect(page.get_by_role("heading", name="Neues Training")).to_be_visible()


def log_workout(page: Page, weights: list[str], note: str = "") -> None:
    workouts = page.get_by_role("article")
    count = workouts.count()
    for index, weight in enumerate(weights):
        page.get_by_label("Gewicht (kg)").nth(index).fill(weight)
        page.get_by_label("Wdh.").nth(index).fill("15")
    page.get_by_label("Notiz (optional)").fill(note)
    page.get_by_role("button", name="Training speichern").click()
    expect(workouts).to_have_count(count + 1)


def test_training_1_logged_workout_is_in_the_history(app: Page) -> None:
    add_exercise(app, unique("Latzug"))
    before = today()
    log_workout(app, ["40", "50", "60"])

    workout = app.get_by_role("article")
    dates = {f"{day:%d.%m.%Y}" for day in (before, today())}
    assert workout.get_by_role("heading").inner_text() in dates
    expect(workout.get_by_role("listitem")).to_have_text(
        ["40 kg × 15 Wdh.", "50 kg × 15 Wdh.", "60 kg × 15 Wdh."]
    )


def test_training_9_new_workout_starts_with_the_last_one(app: Page) -> None:
    name = unique("Latzug")
    add_exercise(app, name)
    log_workout(app, ["10", "20", "30"])
    log_workout(app, ["40", "50", "60"], note="schwer")

    app.reload()  # open the form again, with nothing left in the page
    exercise_select(app).select_option(label=name)

    weights = app.get_by_label("Gewicht (kg)")
    expect(weights).to_have_count(3)
    for index, weight in enumerate(["40", "50", "60"]):
        expect(weights.nth(index)).to_have_value(weight)
        expect(app.get_by_label("Wdh.").nth(index)).to_have_value("15")
    expect(app.get_by_label("Datum")).to_have_value(f"{today():%Y-%m-%d}")
    expect(app.get_by_label("Notiz (optional)")).to_have_value("")


def test_training_12_existing_exercise_is_suggested_and_can_be_selected(
    app: Page,
) -> None:
    name = unique("Latzug")
    add_exercise(app, name)
    add_exercise(app, unique("Rudern"))  # so that selecting changes something

    app.get_by_label("Neue Übung").fill(f" {name.upper()} ")
    app.get_by_role("button", name="Hinzufügen").click()
    app.get_by_role("button", name=f"„{name}“ auswählen").click()

    expect(exercise_select(app).locator("option:checked")).to_have_text(name)
    expect(app.get_by_role("heading", name=f"Verlauf: {name}")).to_be_visible()
    expect(exercise_select(app).get_by_text(name)).to_have_count(1)
    log_workout(app, ["40", "50", "60"])


def test_training_14_deleting_an_exercise_asks_first(app: Page) -> None:
    other = unique("Rudern")
    add_exercise(app, other)
    log_workout(app, ["20", "20", "20"])
    name = unique("Latzug")
    add_exercise(app, name)
    log_workout(app, ["40", "50", "60"])
    dialog = app.get_by_role("dialog")

    app.get_by_role("button", name="Übung löschen").click()
    expect(dialog).to_contain_text(name)
    dialog.get_by_role("button", name="Abbrechen").click()
    expect(dialog).to_be_hidden()
    expect(app.get_by_role("article")).to_have_count(1)

    app.get_by_role("button", name="Übung löschen").click()
    dialog.get_by_role("button", name="Löschen").click()
    expect(option(app, name)).to_have_count(0)

    app.reload()  # gone in the server, not only in the page
    expect(option(app, other)).to_have_count(1)
    expect(option(app, name)).to_have_count(0)
    exercise_select(app).select_option(label=other)
    expect(app.get_by_role("article")).to_have_count(1)


def test_pipeline_9_no_sideways_scroll_on_the_iphone(
    app: Page, device: str | None
) -> None:
    if not (device or "").startswith("iPhone"):
        pytest.skip("only in iPhone size")
    # The longest name, a long word and large numbers.
    add_exercise(app, uuid.uuid4().hex.ljust(80, "W"))
    log_workout(app, ["1000", "999.75", "62,5"], note="W" * 200)

    assert app.viewport_size is not None
    width = app.viewport_size["width"]
    assert app.evaluate("document.documentElement.scrollWidth") <= width
