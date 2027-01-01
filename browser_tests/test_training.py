"""One test for each rule that PIPELINE-9 lists, and the page's part of
specification 0009: workouts on two devices. The other device uses the API.

All tests share one database, so every exercise name is unique.
"""

import re
import uuid
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from playwright.sync_api import Locator, Page, Route, expect

from browser_tests.test_body_weight import (
    held_timers,
    keep_what_appears_new,
    tap_at_once,
)
from browser_tests.test_progress import button, create, german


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
    dialog.get_by_role("button", name="Abbrechen").press("Enter")
    expect(dialog).to_be_hidden()
    expect(app.get_by_role("article")).to_have_count(1)

    app.get_by_role("button", name="Übung löschen").click()
    dialog.get_by_role("button", name="Löschen").press("Enter")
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


def workouts_url(page: Page, name: str) -> str:
    exercises = page.request.get("/api/exercises").json()
    [exercise] = [e["id"] for e in exercises if e["name"] == name]
    return f"/api/exercises/{exercise}/workouts"


def stored(page: Page, name: str) -> list[dict[str, Any]]:
    workouts: list[dict[str, Any]] = page.request.get(workouts_url(page, name)).json()
    return workouts


def weights(page: Page, name: str) -> list[list[float]]:
    return [[s["weight"] for s in w["sets"]] for w in stored(page, name)]


def change_elsewhere(page: Page, name: str, weight: float, **also: str) -> None:
    """Another device changes the newest workout."""
    seen = stored(page, name)[0]
    body = {**seen, "sets": [{"weight": weight, "reps": 10}], "shown": seen, **also}
    assert page.request.put(f"/api/workouts/{seen['id']}", data=body).ok


def shows(*weights: str) -> list[re.Pattern[str]]:
    """The history, one workout for each weight."""
    return [re.compile(f"\\b{weight} kg") for weight in weights]


def form_message(page: Page) -> Locator:
    return page.locator("#panel-training").get_by_role("alert")


def open_newest(page: Page, *workouts: tuple[int, float]) -> str:
    """A new exercise, with its newest workout in the form to change it."""
    name = create(page, *workouts)
    exercise_select(page).select_option(label=name)
    page.get_by_role("article").first.get_by_role("button", name="Ändern").click()
    expect(page.get_by_role("heading", name="Training ändern")).to_be_visible()
    return name


def no_reading_time(page: Page) -> None:
    """The page accepts taps at once, for tests that are not about double taps.

    Waiting the 400 ms after each refusal would make these tests slow.
    """
    page.evaluate(
        """() => {
            const schedule = window.setTimeout.bind(window);
            window.setTimeout = (run, delay, ...args) =>
                schedule(run, delay === 400 ? 0 : delay, ...args);
        }"""
    )


def lose_the_first_answer(
    page: Page, method: str = "POST", url: str = "**/workouts"
) -> None:
    """The first such request is done, but the page gets no answer."""
    lost: list[bool] = []

    def lose(route: Route) -> None:
        if route.request.method == method and not lost:
            lost.append(True)
            route.fetch()
            route.abort()
        else:
            route.continue_()

    page.route(url, lose)


def save_without_an_answer(page: Page, weight: str) -> None:
    """A change that is stored, though the page does not learn it."""
    lose_the_first_answer(page, "PUT", "**/api/workouts/*")
    page.get_by_label("Gewicht (kg)").fill(weight)
    button(page, "Änderung speichern").click()
    expect(form_message(page)).to_contain_text("Keine Verbindung")


def delete_elsewhere(page: Page, name: str) -> None:
    seen = stored(page, name)[0]
    body = {"shown": seen}
    assert page.request.delete(f"/api/workouts/{seen['id']}", data=body).ok


def delete_after_the_refusal(page: Page, name: str) -> None:
    """Deleted elsewhere between the refusal and the reload of the history."""

    def delete(route: Route) -> None:
        refusal = route.fetch()
        delete_elsewhere(page, name)
        route.fulfill(response=refusal)

    page.route("**/api/workouts/*", delete)


def test_device_1_changed_elsewhere_while_changing_it_here(app: Page) -> None:
    name = open_newest(app, (1, 40), (2, 30))
    no_reading_time(app)  # until the double tap below
    weight = app.get_by_label("Gewicht (kg)")
    note = app.get_by_label("Notiz (optional)")
    weight.fill("45")
    day = today().date().isoformat()
    change_elsewhere(app, name, 65, note="schwer", date=day)
    # The history is loaded again, but the form was opened with 40 kg.
    app.get_by_role("article").last.get_by_role("button", name="Löschen").click()
    app.get_by_role("dialog").get_by_role("button", name="Löschen").press("Enter")
    history = app.get_by_role("article")
    expect(history).to_contain_text(shows("65"))
    save = button(app, "Änderung speichern")
    expect(save).to_be_enabled()
    save.click()
    expect(form_message(app)).to_contain_text("Was du nicht geändert hast")
    # Taken over, as they were not changed here. The changed weight stays.
    expect(note).to_have_value("schwer")
    expect(app.get_by_label("Datum")).to_have_value(day)
    expect(weight).to_have_value("45")
    expect(save).to_be_enabled()  # the first message has been there long enough
    change_elsewhere(app, name, 70)  # once more: this refusal has to show it
    keep_what_appears_new(app)

    tap_at_once(app, save)
    expect(history).to_contain_text(shows("70"))
    expect(save).to_have_attribute("aria-disabled", "true")
    assert held_timers(app) == 1
    tap_at_once(app, save)  # the second tap of a double tap

    expect(weight).to_have_value("45")
    # Nothing was taken over this time, so that is not said.
    expect(form_message(app)).not_to_contain_text("Was du nicht")
    assert weights(app, name) == [[70]]
    save.press("Enter")  # saved again, now that the current workout is shown
    expect(history).to_contain_text(shows("45"))
    [workout] = stored(app, name)
    assert (workout["date"], workout["note"]) == (day, "schwer")
    assert weights(app, name) == [[45]]

    # Only the note is changed here: "45.0" is still the 45 kg that were shown.
    history.get_by_role("button", name="Ändern").click()
    weight.fill("45.0")
    note.fill("leicht")
    change_elsewhere(app, name, 80)
    save.press("Enter")
    expect(weight).to_have_value("80")
    expect(note).to_have_value("leicht")
    save.press("Enter")
    expect(history).to_contain_text(shows("80"))
    assert stored(app, name)[0]["note"] == "leicht"


def test_device_2_changed_elsewhere_before_deleting_it_here(app: Page) -> None:
    name = open_newest(app, (1, 40))
    no_reading_time(app)
    history = app.get_by_role("article")
    change_elsewhere(app, name, 65)
    dialog = app.get_by_role("dialog")

    history.get_by_role("button", name="Löschen").click()
    dialog.get_by_role("button", name="Löschen").press("Enter")

    expect(app.get_by_text("nicht gelöscht")).to_be_visible()
    expect(history).to_contain_text(shows("65"))
    assert weights(app, name) == [[65]]
    # The form was not typed in, so opening it again shows what is there now.
    history.get_by_role("button", name="Ändern").click()
    expect(app.get_by_label("Gewicht (kg)")).to_have_value("65")
    history.get_by_role("button", name="Löschen").click()
    dialog.get_by_role("button", name="Löschen").press("Enter")
    expect(history).to_have_count(0)

    # Refused, and gone before the reload: the typed input is said to stay.
    name = open_newest(app, (1, 40))
    app.get_by_label("Gewicht (kg)").fill("45")
    change_elsewhere(app, name, 65)
    delete_after_the_refusal(app, name)
    history.get_by_role("button", name="Löschen").click()
    dialog.get_by_role("button", name="Löschen").press("Enter")
    expect(app.get_by_text("Die Eingaben bleiben als neues Training")).to_be_visible()


def test_device_1_and_3_refusal_without_the_current_workout(app: Page) -> None:
    name = open_newest(app, (1, 40))
    no_reading_time(app)
    weight = app.get_by_label("Gewicht (kg)")
    weight.fill("45")
    change_elsewhere(app, name, 65)
    app.route("**/api/exercises", lambda route: route.abort())  # no reload
    save = button(app, "Änderung speichern")
    history = app.get_by_role("article")

    for _ in range(2):  # refused again: 65 kg has not been shown
        save.click()
        expect(form_message(app)).to_contain_text("nicht gespeichert")
        expect(save).to_be_enabled()
    assert weights(app, name) == [[65]]
    app.unroute("**/api/exercises")
    save.click()
    expect(history).to_contain_text(shows("65"))
    save.click()
    expect(history).to_contain_text(shows("45"))

    # Deleted between the refusal and the reload: only that is said.
    history.get_by_role("button", name="Ändern").click()
    weight.fill("50")
    change_elsewhere(app, name, 70)

    delete_after_the_refusal(app, name)
    save.click()
    expect(app.get_by_text("Dieses Training gibt es nicht mehr")).to_be_visible()
    expect(app.get_by_role("heading", name="Neues Training")).to_be_visible()
    expect(app.get_by_text("nicht gespeichert")).to_be_hidden()
    expect(weight).to_have_value("50")


def test_device_3_deleted_elsewhere_while_changing_it_here(app: Page) -> None:
    other = create(app, (1, 20))
    name = open_newest(app, (1, 40))
    weight = app.get_by_label("Gewicht (kg)")
    weight.fill("45")
    delete_elsewhere(app, name)
    keep_what_appears_new(app)

    button(app, "Änderung speichern").click()

    expect(app.get_by_text("Dieses Training gibt es nicht mehr")).to_be_visible()
    expect(app.get_by_role("heading", name="Neues Training")).to_be_visible()
    expect(app.get_by_role("article")).to_have_count(0)
    expect(weight).to_have_value("45")
    save = button(app, "Training speichern")
    expect(save).to_have_attribute("aria-disabled", "true")
    tap_at_once(app, save)  # the second tap of a double tap creates nothing
    assert weights(app, name) == []
    yesterday = today() - timedelta(days=1)
    exercise_select(app).select_option(label=other)  # still unsaved input
    app.get_by_role("dialog").get_by_role("button", name="Nein").press("Enter")

    lose_the_first_answer(app)
    save.press("Enter")
    expect(form_message(app)).to_contain_text("Keine Verbindung")
    save.press("Enter")

    history = app.get_by_role("article")
    expect(history).to_contain_text([german(yesterday)])
    assert weights(app, name) == [[45]]


def test_device_4_form_that_has_created_the_workout_changes_it(app: Page) -> None:
    name = create(app)
    exercise_select(app).select_option(label=name)
    no_reading_time(app)
    weight = app.get_by_label("Gewicht (kg)")
    for index in (2, 1):
        app.get_by_role("button", name=f"Satz {index + 1} entfernen").click()
    weight.fill("40")
    lose_the_first_answer(app)
    save = button(app, "Training speichern")
    save.click()
    expect(form_message(app)).to_contain_text("Keine Verbindung")
    weight.fill("45")
    app.route("**/api/exercises", lambda route: route.abort())  # no reload
    for _ in range(2):  # it stays a new form until the history shows the workout
        save.click()
        expect(form_message(app)).to_contain_text("schon mit anderen Werten")
        expect(save).to_be_enabled()
    assert weights(app, name) == [[40]]
    app.unroute("**/api/exercises")
    save.click()
    expect(app.get_by_role("article")).to_contain_text(shows("40"))

    button(app, "Änderung speichern").click()

    expect(app.get_by_text("Änderung gespeichert.")).to_be_visible()
    assert weights(app, name) == [[45]]


def test_device_4_own_change_after_a_lost_answer_is_no_other_device(app: Page) -> None:
    name = open_newest(app, (1, 40))
    no_reading_time(app)
    weight = app.get_by_label("Gewicht (kg)")
    save = button(app, "Änderung speichern")
    history = app.get_by_role("article")

    note = app.get_by_label("Notiz (optional)")
    note.fill("neu")
    save_without_an_answer(app, "40")
    note.fill("")  # as it was before, but not as it is stored
    # All of the form is as shown, but it is not filled again: that would forget
    # what was sent.
    history.get_by_role("button", name="Ändern").click()
    save.click()
    expect(app.get_by_text("Änderung gespeichert.")).to_be_visible()
    assert weights(app, name) == [[40]]
    assert stored(app, name)[0]["note"] == ""

    history.get_by_role("button", name="Ändern").click()
    save_without_an_answer(app, "50")
    weight.fill("40")  # changed back, which is a change of the stored 50 kg
    change_elsewhere(app, name, 65)  # now another device has changed it
    save.click()
    expect(form_message(app)).to_contain_text("inzwischen geändert")
    expect(history).to_contain_text(shows("65"))
    expect(weight).to_have_value("40")
    assert weights(app, name) == [[65]]

    # 65 kg have been shown now, so what was sent before excuses nothing.
    change_elsewhere(app, name, 50)
    save.click()
    expect(history).to_contain_text(shows("50"))
    assert weights(app, name) == [[50]]

    save_without_an_answer(app, "55")  # the history still shows 65 kg
    history.get_by_role("button", name="Löschen").click()
    app.get_by_role("dialog").get_by_role("button", name="Löschen").press("Enter")
    expect(app.get_by_text("Training gelöscht.")).to_be_visible()
    assert stored(app, name) == []
