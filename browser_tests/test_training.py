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

from browser_tests.helpers import (
    answer,
    button,
    create,
    exercise_select,
    first_held,
    german,
    held_timers,
    hold,
    keep_what_appears_new,
    tap_at_once,
)

GONE_INPUT = "Die Eingaben bleiben als neues Training im Formular."


def unique(name: str) -> str:
    return f"{name} {uuid.uuid4().hex[:8]}"


def today() -> datetime:
    return datetime.now(ZoneInfo("Europe/Berlin"))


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
    """All workouts, not only the first step (TRAINING-22)."""
    history = page.request.get(f"{workouts_url(page, name)}?limit=100000").json()
    workouts: list[dict[str, Any]] = history["workouts"]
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


# TRAINING-22 and 23: the history in steps of 10. The workout of `n` days ago
# has 100 + n kg.

STEPS = re.compile(r"/workouts\?before_day=")


def many(page: Page, count: int) -> str:
    """A new exercise with one workout a day, which is selected."""
    name = create(page, *((ago, 100 + ago) for ago in range(count)))
    exercise_select(page).select_option(label=name)
    expect(articles(page)).to_have_count(min(count, 10))
    return name


def articles(page: Page) -> Locator:
    return page.locator("#panel-training").get_by_role("article")


def workout_of(page: Page, ago: int) -> Locator:
    return articles(page).filter(has_text=re.compile(f"\\b{100 + ago} kg"))


def number_of_workouts(page: Page) -> Locator:
    return page.locator("#history-count")


def more(page: Page) -> Locator:
    return button(page, "Mehr anzeigen")


def expect_history(page: Page, shown: int, total: int) -> None:
    expect(articles(page)).to_have_count(shown)
    expect(number_of_workouts(page)).to_have_text(f"{shown} von {total} Trainings")
    if shown < total:
        expect(more(page)).to_be_visible()
    else:
        expect(more(page)).to_be_hidden()


def log_elsewhere(page: Page, name: str, ago: int, weight: float) -> None:
    day = today().date() - timedelta(days=ago)
    body = {"date": day.isoformat(), "sets": [{"weight": weight, "reps": 10}]}
    assert page.request.post(workouts_url(page, name), data=body).ok


def workout_seen(page: Page, name: str, ago: int) -> dict[str, Any]:
    """The stored workout of `n` days ago, as another device has seen it."""
    [seen] = [w for w in stored(page, name) if w["sets"][0]["weight"] == 100 + ago]
    return seen


def change_one_elsewhere(page: Page, name: str, ago: int, **new: object) -> None:
    seen = workout_seen(page, name, ago)
    body = {**seen, "shown": seen, **new}
    assert page.request.put(f"/api/workouts/{seen['id']}", data=body).ok


def delete_one_elsewhere(page: Page, name: str, ago: int) -> None:
    seen = workout_seen(page, name, ago)
    url = f"/api/workouts/{seen['id']}"
    assert page.request.delete(url, data={"shown": seen}).ok


def open_to_change(page: Page, ago: int) -> None:
    workout_of(page, ago).get_by_role("button", name="Ändern").click()
    expect(page.get_by_role("heading", name="Training ändern")).to_be_visible()


def delete_here(page: Page, ago: int) -> None:
    workout_of(page, ago).get_by_role("button", name="Löschen").click()
    answer(page, "Löschen")


def set_date(page: Page, ago: int) -> None:
    day = today().date() - timedelta(days=ago)
    page.get_by_label("Datum", exact=True).fill(day.isoformat())


def test_training_22_history_comes_in_steps_of_10(app: Page) -> None:
    many(app, 25)
    expect_history(app, 10, 25)
    expect(articles(app)).to_contain_text(shows(*map(str, range(100, 110))))

    for shown, sent in ((20, 10), (25, 5)):
        with app.expect_response(STEPS) as response:
            more(app).click()
        assert len(response.value.json()["workouts"]) == sent
        expect_history(app, shown, 25)
    expect(articles(app)).to_contain_text(shows(*map(str, range(100, 125))))


@pytest.mark.parametrize("count", [9, 10])
def test_training_22_no_text_and_no_button_up_to_10(app: Page, count: int) -> None:
    many(app, count)

    expect(number_of_workouts(app)).to_be_hidden()
    expect(more(app)).to_be_hidden()


def test_training_22_11_workouts_have_text_and_button(app: Page) -> None:
    many(app, 11)

    expect_history(app, 10, 11)


def test_training_22_a_double_tap_loads_only_once(app: Page) -> None:
    many(app, 35)
    held = hold(app, STEPS)
    asked: list[str] = []
    app.on("request", lambda r: asked.append(r.url) if STEPS.search(r.url) else None)

    more(app).dblclick(force=True)
    first_held(app, held).continue_()

    expect_history(app, 20, 35)
    assert len(asked) == 1


def test_training_22_without_a_connection_list_and_input_stay(app: Page) -> None:
    many(app, 25)
    app.get_by_label("Notiz (optional)").fill("noch nicht gespeichert")
    app.route(STEPS, lambda route: route.abort())

    more(app).click()

    expect(app.get_by_text("Keine Verbindung")).to_be_visible()
    expect_history(app, 10, 25)
    expect(app.get_by_label("Notiz (optional)")).to_have_value("noch nicht gespeichert")
    app.unroute(STEPS)
    more(app).click()
    expect_history(app, 20, 25)
    expect(app.get_by_label("Notiz (optional)")).to_have_value("noch nicht gespeichert")


def test_training_22_another_exercise_starts_with_10_again(app: Page) -> None:
    name = many(app, 25)
    more(app).click()
    expect_history(app, 20, 25)

    many(app, 11)
    expect_history(app, 10, 11)
    exercise_select(app).select_option(label=name)
    expect_history(app, 10, 25)


def test_training_22_late_answer_for_another_exercise_is_ignored(app: Page) -> None:
    other = many(app, 11)
    many(app, 25)
    held = hold(app, STEPS)
    more(app).click()

    # The selection is disabled meanwhile: only the app itself can switch here.
    app.evaluate(
        """name => {
            const tracker = Alpine.$data(document.querySelector('main'));
            return tracker.show(tracker.exercises.find((e) => e.name === name).id);
        }""",
        other,
    )
    expect_history(app, 10, 11)
    with app.expect_response(STEPS):
        first_held(app, held).continue_()

    expect(more(app)).not_to_have_attribute("aria-disabled", "true")
    expect_history(app, 10, 11)


def test_training_22_exercise_deleted_elsewhere(app: Page) -> None:
    name = many(app, 25)
    url = workouts_url(app, name).removesuffix("/workouts")
    assert app.request.delete(url).ok

    more(app).click()

    expect(app.get_by_text("Diese Übung gibt es nicht mehr.")).to_be_visible()
    expect(articles(app)).to_have_count(0)
    expect(more(app)).to_be_hidden()


def test_training_22_login_ended_elsewhere(app: Page) -> None:
    many(app, 25)
    app.context.clear_cookies()

    more(app).click()

    expect(app.get_by_label("Passwort", exact=True)).to_be_visible()


def test_training_22_workout_added_elsewhere_appears_not_twice(app: Page) -> None:
    name = many(app, 25)
    # The last one that is shown gets an older date: the next step has it too.
    older = today().date() - timedelta(days=12)
    change_one_elsewhere(app, name, 9, date=older.isoformat())

    more(app).click()

    expect_history(app, 19, 25)  # 10 more were sent, one of them is shown already
    expect(workout_of(app, 9)).to_have_count(1)


def test_training_22_last_shown_workout_deleted_elsewhere(app: Page) -> None:
    name = many(app, 25)
    delete_one_elsewhere(app, name, 9)

    more(app).click()

    expect(workout_of(app, 10)).to_have_count(1)
    expect(articles(app)).to_have_count(20)
    expect(number_of_workouts(app)).to_have_text("20 von 25 Trainings")


def test_training_22_and_23_last_shown_workout_deleted_here(app: Page) -> None:
    many(app, 25)

    delete_here(app, 9)

    expect_history(app, 10, 24)
    expect(workout_of(app, 10)).to_have_count(1)
    more(app).click()
    expect_history(app, 20, 24)


def test_training_22_focus_stays_when_the_button_goes_away(app: Page) -> None:
    many(app, 21)
    expect(number_of_workouts(app)).to_have_attribute("aria-live", "polite")

    more(app).press("Enter")
    expect_history(app, 20, 21)
    expect(more(app)).to_be_focused()
    more(app).press("Enter")
    expect_history(app, 21, 21)
    expect(number_of_workouts(app)).to_be_focused()


def test_training_23_save_change_and_delete_keep_the_list_long(app: Page) -> None:
    many(app, 25)
    more(app).click()
    expect_history(app, 20, 25)

    app.get_by_label("Gewicht (kg)").fill("200")
    button(app, "Training speichern").click()
    expect(app.get_by_text("Training gespeichert.")).to_be_visible()
    expect_history(app, 20, 26)

    open_to_change(app, 15)
    app.get_by_label("Notiz (optional)").fill("schwer")
    button(app, "Änderung speichern").click()
    expect(workout_of(app, 15)).to_contain_text("schwer")
    expect_history(app, 20, 26)

    delete_here(app, 3)
    expect(workout_of(app, 3)).to_have_count(0)
    expect_history(app, 20, 25)


def test_training_23_new_workout_with_an_old_date_is_shown(app: Page) -> None:
    many(app, 25)

    set_date(app, 15)
    app.get_by_label("Gewicht (kg)").fill("200")
    button(app, "Training speichern").click()

    expect(workout_of(app, 100)).to_have_count(1)  # 200 kg
    expect_history(app, 16, 26)
    set_date(app, 90)
    app.get_by_label("Gewicht (kg)").fill("300")
    button(app, "Training speichern").click()
    expect_history(app, 27, 27)


def test_training_23_workout_changed_to_an_old_date_is_shown(app: Page) -> None:
    many(app, 25)
    open_to_change(app, 2)

    set_date(app, 20)
    button(app, "Änderung speichern").click()

    expect(app.get_by_text("Änderung gespeichert.")).to_be_visible()
    expect(workout_of(app, 2)).to_have_count(1)
    expect_history(app, 21, 25)  # logged before the other one of that day


def test_training_23_workout_in_the_form_is_not_taken_for_deleted(app: Page) -> None:
    name = many(app, 25)
    open_to_change(app, 9)
    app.get_by_label("Notiz (optional)").fill("meins")
    for weight in (201, 202, 203):  # they push it out of the first step
        log_elsewhere(app, name, 0, weight)

    button(app, "Umbenennen").click()  # any reload
    app.get_by_label("Neuer Name").fill(unique("Neu"))
    button(app, "Name speichern").click()

    expect_history(app, 13, 28)
    expect(app.get_by_role("heading", name="Training ändern")).to_be_visible()
    expect(app.get_by_label("Notiz (optional)")).to_have_value("meins")
    expect(app.get_by_text(GONE_INPUT)).to_have_count(0)


def push_out(page: Page, name: str) -> None:
    """Another device logs so much that an old workout falls out of the step."""
    for weight in range(201, 213):
        log_elsewhere(page, name, 0, weight)


def test_device_1_old_workout_changed_elsewhere_keeps_the_input(app: Page) -> None:
    name = many(app, 25)
    open_to_change(app, 9)
    app.get_by_label("Notiz (optional)").fill("meins")
    change_one_elsewhere(app, name, 9, note="vom anderen Gerät")
    push_out(app, name)

    button(app, "Änderung speichern").click()

    expect(form_message(app)).to_contain_text("inzwischen geändert")
    expect(workout_of(app, 9)).to_contain_text("vom anderen Gerät")
    expect(app.get_by_role("heading", name="Training ändern")).to_be_visible()
    expect(app.get_by_label("Notiz (optional)")).to_have_value("meins")


def test_device_2_old_workout_changed_elsewhere_is_not_deleted(app: Page) -> None:
    name = many(app, 25)
    change_one_elsewhere(app, name, 9, note="vom anderen Gerät")
    push_out(app, name)

    delete_here(app, 9)

    expect(app.get_by_text("inzwischen geändert")).to_be_visible()
    expect(workout_of(app, 9)).to_contain_text("vom anderen Gerät")
    expect(app.get_by_text(GONE_INPUT)).to_have_count(0)


def test_device_3_old_workout_deleted_elsewhere_keeps_the_input(app: Page) -> None:
    name = many(app, 25)
    more(app).click()
    open_to_change(app, 15)
    app.get_by_label("Notiz (optional)").fill("meins")
    delete_one_elsewhere(app, name, 15)

    button(app, "Änderung speichern").click()

    expect(app.get_by_text(GONE_INPUT)).to_be_visible()
    expect(app.get_by_role("heading", name="Neues Training")).to_be_visible()
    expect(app.get_by_label("Notiz (optional)")).to_have_value("meins")
    expect_history(app, 20, 24)


def test_device_1_form_that_has_created_an_old_workout(app: Page) -> None:
    many(app, 25)
    set_date(app, 90)
    app.get_by_label("Gewicht (kg)").fill("300")
    lose_the_first_answer(app)
    button(app, "Training speichern").click()
    expect(form_message(app)).to_contain_text("Keine Verbindung")

    app.get_by_label("Notiz (optional)").fill("anders")
    button(app, "Training speichern").click()

    expect(form_message(app)).to_contain_text("schon mit anderen Werten")
    expect(app.get_by_role("heading", name="Training ändern")).to_be_visible()
    expect_history(app, 26, 26)


HISTORY = re.compile(r"/workouts(\?(?!before_day=).*)?$")  # not the next step


def fail_to_load(page: Page) -> None:
    """The history cannot be loaded, but what is sent arrives."""
    page.route(
        HISTORY,
        lambda route: (
            route.abort() if route.request.method == "GET" else route.continue_()
        ),
    )


def reload_in_the_background(page: Page) -> None:
    """As after a login while an action still runs: nothing is disabled."""
    page.evaluate("() => { Alpine.$data(document.querySelector('main')).reload() }")


def test_training_23_old_date_is_shown_after_loading_again(app: Page) -> None:
    many(app, 25)
    set_date(app, 200)
    app.get_by_label("Gewicht (kg)").fill("300")
    fail_to_load(app)
    button(app, "Training speichern").click()
    expect(button(app, "Erneut laden")).to_be_visible()
    app.unroute(HISTORY)

    button(app, "Erneut laden").click()

    expect_history(app, 26, 26)


def test_training_22_step_during_a_reload_is_ignored(app: Page) -> None:
    many(app, 25)
    held = hold(app, HISTORY)
    reload_in_the_background(app)
    reloading = first_held(app, held)

    with app.expect_response(STEPS) as step:
        more(app).click()
    step.value.finished()
    expect(more(app)).not_to_have_attribute("aria-disabled", "true")

    expect_history(app, 10, 25)
    reloading.continue_()
    expect_history(app, 10, 25)


def test_device_3_workout_opened_during_a_reload_is_not_taken_for_deleted(
    app: Page,
) -> None:
    name = many(app, 25)
    held = hold(app, HISTORY)
    reload_in_the_background(app)
    reloading = first_held(app, held)
    open_to_change(app, 9)
    app.get_by_label("Notiz (optional)").fill("meins")
    log_elsewhere(app, name, 0, 201)  # it is not in the answer

    reloading.continue_()

    expect(number_of_workouts(app)).to_have_text("10 von 26 Trainings")
    expect(app.get_by_role("heading", name="Training ändern")).to_be_visible()
    expect(app.get_by_label("Notiz (optional)")).to_have_value("meins")
    expect(app.get_by_text(GONE_INPUT)).to_have_count(0)
