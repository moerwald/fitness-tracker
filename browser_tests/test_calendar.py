"""Specification 0011: the rules of the calendar that only exist in the page.

The days and lists are tested in tests/test_calendar.py. The calendar shows the
workouts of all exercises, so each test starts without any.
"""

import re
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

import pytest
from playwright.sync_api import Locator, Page, Route, expect

from browser_tests.helpers import (
    button,
    create,
    exercise_select,
    first_held,
    german,
    hold,
    today,
)
from ci.container import TEST_PASSPHRASE

MONTHS = [
    "Januar",
    "Februar",
    "März",
    "April",
    "Mai",
    "Juni",
    "Juli",
    "August",
    "September",
    "Oktober",
    "November",
    "Dezember",
]
NOTHING = "Kein Training an diesem Tag."
GONE = "Dieses Training gibt es nicht mehr."


@pytest.fixture(autouse=True)
def no_workouts(app: Page) -> None:
    for exercise in app.request.get("/api/exercises").json():
        assert app.request.delete(f"/api/exercises/{exercise['id']}").ok
    app.reload()


def log(page: Page, name: str, day: date, *weights: float, note: str = "") -> None:
    """A workout of an exercise that exists already."""
    exercises = page.request.get("/api/exercises").json()
    [found] = [e["id"] for e in exercises if e["name"] == name]
    sets = [{"weight": weight, "reps": 15} for weight in weights or (40,)]
    body = {"date": day.isoformat(), "sets": sets, "note": note}
    assert page.request.post(f"/api/exercises/{found}/workouts", data=body).ok


def exercise(page: Page) -> str:
    return create(page)


def one_set(page: Page, weight: str) -> None:
    """The form of an exercise without workouts has 3 sets: 2 are removed."""
    for number in (3, 2):
        page.get_by_role("button", name=f"Satz {number} entfernen").click()
    page.get_by_label("Gewicht (kg)").fill(weight)


def open_calendar(page: Page) -> None:
    page.get_by_role("tab", name="Kalender").click()
    expect(panel(page)).to_be_visible()
    expect(page.locator("#panel-training")).to_be_hidden()
    expect(page.locator("#panel-progress")).to_be_hidden()


def open_training(page: Page) -> None:
    page.get_by_role("tab", name="Training").click()
    expect(panel(page)).to_be_hidden()


def panel(page: Page) -> Locator:
    return page.locator("#panel-calendar")


def month_heading(page: Page) -> Locator:
    return panel(page).get_by_role("heading", level=2).first


def month_name(day: date) -> str:
    return f"{MONTHS[day.month - 1]} {day.year}"


def day_button(page: Page, day: date) -> Locator:
    label = re.compile(f"^{re.escape(german(day))}, (mit|ohne) Training$")
    return panel(page).get_by_role("button", name=label)


def expect_dot(page: Page, day: date, dot: bool = True) -> None:
    button_ = day_button(page, day)
    word = "mit" if dot else "ohne"
    expect(button_).to_have_accessible_name(f"{german(day)}, {word} Training")
    color = button_.evaluate("b => getComputedStyle(b, '::after').backgroundColor")
    assert (color != "rgba(0, 0, 0, 0)") == dot, color


def workouts(page: Page) -> Locator:
    return panel(page).get_by_role("article")


def list_heading(page: Page, day: date) -> Locator:
    return panel(page).get_by_role("heading", name=german(day), exact=True)


def go_to(page: Page, month: date) -> None:
    """Back or forward from the month that is shown."""
    expect(month_heading(page)).to_have_text(re.compile(r"\d{4}"))
    name, year = month_heading(page).inner_text().split()
    steps = (month.year - int(year)) * 12 + month.month - MONTHS.index(name) - 1
    for _ in range(abs(steps)):
        button(page, "Vorheriger Monat" if steps < 0 else "Nächster Monat").click()
    expect(month_heading(page)).to_have_text(month_name(month))


def last_month() -> date:
    return (today().replace(day=1) - timedelta(days=1)).replace(day=1)


def wake(page: Page) -> None:
    """What the phone sends when the app is on the screen again."""
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")


def settle(page: Page) -> None:
    page.evaluate("new Promise((resolve) => setTimeout(resolve, 100))")


def shift_server_time(page: Page) -> list[int]:
    """The milliseconds that the server seems ahead, for the answer with the days.
    The page takes "today" from that time. The test sets the number."""
    ahead = [0]

    def set_server_time(route: Route) -> None:
        response = route.fetch()
        time_ = int(response.headers["x-server-time"]) + ahead[0]
        headers = {**response.headers, "x-server-time": str(time_)}
        route.fulfill(response=response, headers=headers)

    page.route("**/api/workout-days", set_server_time)
    return ahead


def column(page: Page, day: date) -> int:
    """0 is the column under "Mo"."""
    box = day_button(page, day).bounding_box()
    monday = panel(page).get_by_text("Mo", exact=True).bounding_box()
    assert box is not None and monday is not None
    centre = box["x"] + box["width"] / 2
    return round((centre - monday["x"] - monday["width"] / 2) / (box["width"] + 2))


def test_calendar_1_third_tab_with_the_workouts_of_all_exercises(app: Page) -> None:
    first, second = exercise(app), exercise(app)
    log(app, first, today())
    log(app, second, today())
    expect(app.get_by_role("tab")).to_have_text(["Training", "Fortschritt", "Kalender"])
    expect(app.get_by_role("tab", name="Training")).to_have_attribute(
        "aria-selected", "true"
    )

    open_calendar(app)

    expect(workouts(app)).to_contain_text([first, second])


def test_calendar_1_unsaved_input_stays_when_only_the_tab_changes(app: Page) -> None:
    name = exercise(app)
    exercise_select(app).select_option(label=name)
    app.get_by_label("Gewicht (kg)").first.fill("45")
    app.get_by_role("tab", name="Fortschritt").click()
    selection = app.locator("#panel-progress").get_by_role("combobox")
    selection.select_option("weight")
    app.get_by_label("Körpergewicht (kg)").fill("82")

    open_calendar(app)
    expect(app.get_by_role("dialog")).to_be_hidden()
    app.get_by_role("tab", name="Fortschritt").click()
    expect(app.get_by_label("Körpergewicht (kg)")).to_have_value("82")
    open_training(app)
    expect(app.get_by_label("Gewicht (kg)").first).to_have_value("45")


def test_calendar_2_dot_on_the_days_with_a_workout(app: Page) -> None:
    name = exercise(app)
    month = last_month()
    log(app, name, month.replace(day=5))
    log(app, name, month.replace(day=5))
    weight = {"date": month.replace(day=7).isoformat(), "weight": 80}
    entries = app.request.get("/api/body-weights").json()
    if not any(entry["date"] == weight["date"] for entry in entries):
        assert app.request.post("/api/body-weights", data=weight).ok
    open_calendar(app)

    go_to(app, month)

    expect_dot(app, month.replace(day=5))
    expect_dot(app, month.replace(day=6), False)
    expect_dot(app, month.replace(day=7), False)


def test_calendar_3_current_month_today_marked_and_no_later_one(app: Page) -> None:
    # "Today" is the middle of last month, so that days follow it on any date.
    now = last_month().replace(day=15)
    noon = datetime.combine(now, time(12), UTC)
    ahead = shift_server_time(app)
    ahead[0] = int((noon - datetime.now(UTC)).total_seconds() * 1000)
    open_calendar(app)

    expect(month_heading(app)).to_have_text(month_name(now))
    expect(day_button(app, now)).to_have_attribute("aria-current", "date")
    expect(panel(app).locator("[aria-current]")).to_have_count(1)
    next_month = button(app, "Nächster Monat")
    expect(next_month).to_have_attribute("aria-disabled", "true")
    next_month.click(force=True)
    expect(month_heading(app)).to_have_text(month_name(now))
    expect(day_button(app, now + timedelta(days=1))).to_be_disabled()
    expect(day_button(app, now)).to_be_enabled()


def test_calendar_3_month_and_selected_day_stay(app: Page) -> None:
    name = exercise(app)
    chosen = last_month().replace(day=5)
    log(app, name, chosen)
    open_calendar(app)
    go_to(app, chosen)
    day_button(app, chosen).click()
    expect(workouts(app)).to_contain_text([name])

    go_to(app, date(chosen.year - 1, chosen.month, 1))  # without a limit
    expect(list_heading(app, chosen)).to_be_visible()
    expect(workouts(app)).to_contain_text([name])
    open_training(app)
    open_calendar(app)

    expect(month_heading(app)).to_have_text(
        month_name(date(chosen.year - 1, chosen.month, 1))
    )
    expect(list_heading(app, chosen)).to_be_visible()
    go_to(app, chosen)
    expect(day_button(app, chosen)).to_have_attribute("aria-pressed", "true")


def test_calendar_3_from_december_to_january_and_back(app: Page) -> None:
    year = today().year - 1
    open_calendar(app)
    go_to(app, date(year, 1, 1))

    button(app, "Vorheriger Monat").click()
    expect(month_heading(app)).to_have_text(f"Dezember {year - 1}")
    expect(day_button(app, date(year - 1, 12, 31))).to_be_visible()
    button(app, "Nächster Monat").click()

    expect(month_heading(app)).to_have_text(f"Januar {year}")
    expect(day_button(app, date(year, 1, 1))).to_be_visible()


@pytest.mark.parametrize(
    # The 1st of February 2024 was a Thursday, of February 2023 a Wednesday.
    ("year", "days", "first_column"),
    [(2024, 29, 3), (2023, 28, 2)],
)
def test_calendar_3_february_and_weeks_from_monday(
    app: Page, year: int, days: int, first_column: int
) -> None:
    open_calendar(app)

    go_to(app, date(year, 2, 1))

    expect(
        panel(app).get_by_role("button", name=re.compile("Training$"))
    ).to_have_count(days)
    assert column(app, date(year, 2, 1)) == first_column
    assert column(app, date(year, 2, days)) == (first_column + days - 1) % 7


def test_calendar_4_list_of_the_tapped_day(app: Page) -> None:
    latzug, squat = exercise(app), exercise(app)
    day = last_month().replace(day=5)
    log(app, latzug, day, 40, 50)
    log(app, squat, day, 80, note="tief\nlangsam")
    log(app, latzug, day, 30)
    open_calendar(app)
    go_to(app, day)

    day_button(app, day).click()

    expect(day_button(app, day)).to_have_attribute("aria-pressed", "true")
    expect(panel(app).locator("[aria-pressed=true]")).to_have_count(1)
    expect(list_heading(app, day)).to_be_visible()
    expect(workouts(app)).to_contain_text([latzug, squat, latzug])
    first, second, third = workouts(app).all()
    expect(first.get_by_role("listitem")).to_have_text(
        ["40 kg × 15 Wdh.", "50 kg × 15 Wdh."]
    )
    expect(second.locator(".note")).to_have_text("tief\nlangsam", use_inner_text=True)
    expect(third.get_by_role("listitem")).to_have_text(["30 kg × 15 Wdh."])


def test_calendar_5_today_is_selected_first(app: Page) -> None:
    open_calendar(app)

    expect(day_button(app, today())).to_have_attribute("aria-pressed", "true")
    expect(list_heading(app, today())).to_be_visible()
    expect(panel(app).get_by_text(NOTHING)).to_be_visible()


@pytest.mark.parametrize("selected", [True, False])
def test_training_23_old_workout_from_the_calendar_is_in_the_history(
    app: Page, selected: bool
) -> None:
    name, other = exercise(app), exercise(app)
    day = today() - timedelta(days=30)
    log(app, name, day, 77)
    for days_ago in range(15):  # it is beyond the first step
        log(app, name, today() - timedelta(days=days_ago))
    exercise_select(app).select_option(label=name if selected else other)
    if selected:
        expect(app.locator("#history-count")).to_have_text("10 von 16 Trainings")
    open_calendar(app)
    go_to(app, day)
    day_button(app, day).click()

    workouts(app).click()

    history = app.locator("#panel-training").get_by_role("article")
    expect(history.filter(has_text="77 kg")).to_be_in_viewport()
    expect(history).to_have_count(16)
    expect(app.locator("#history-count")).to_have_text("16 von 16 Trainings")
    expect(app.get_by_text(GONE)).to_have_count(0)


def old_workout_in_the_calendar(app: Page) -> None:
    """The exercise is selected, and the calendar shows the day of a workout that
    is beyond the first step of its history."""
    name = exercise(app)
    day = today() - timedelta(days=30)
    log(app, name, day, 77)
    for days_ago in range(15):
        log(app, name, today() - timedelta(days=days_ago))
    exercise_select(app).select_option(label=name)
    expect(app.locator("#history-count")).to_have_text("10 von 16 Trainings")
    open_calendar(app)
    go_to(app, day)
    day_button(app, day).click()


def test_training_23_old_workout_is_in_the_history_after_loading_again(
    app: Page,
) -> None:
    old_workout_in_the_calendar(app)
    app.route("**/api/exercises/*/workouts*", lambda route: route.abort())
    workouts(app).click()
    expect(button(app, "Erneut laden")).to_be_visible()
    app.unroute("**/api/exercises/*/workouts*")

    button(app, "Erneut laden").click()

    expect(app.locator("#history-count")).to_have_text("16 von 16 Trainings")


def test_calendar_6_reload_that_is_overtaken_waits_for_the_newer(app: Page) -> None:
    old_workout_in_the_calendar(app)
    url = "**/api/exercises/*/workouts*"
    first = hold(app, url)
    workouts(app).click()
    overtaken = first_held(app, first)
    second = hold(app, url)
    app.evaluate("() => { Alpine.$data(document.querySelector('main')).reload() }")
    newer = first_held(app, second)

    with app.expect_response(url) as response:
        overtaken.continue_()
    response.value.finished()
    settle(app)
    newer.continue_()

    history = app.locator("#panel-training").get_by_role("article")
    expect(history.filter(has_text="77 kg")).to_be_in_viewport()
    expect(app.get_by_text(GONE)).to_have_count(0)


def test_calendar_6_tap_opens_the_workout_in_the_history(app: Page) -> None:
    name, other = exercise(app), exercise(app)
    day = today() - timedelta(days=30)
    log(app, name, day, 77)
    for days_ago in range(8):  # it is far down in the history
        log(app, name, today() - timedelta(days=days_ago))
    exercise_select(app).select_option(label=other)
    open_calendar(app)
    go_to(app, day)
    day_button(app, day).click()

    # Anywhere on the workout, not only on the name: at its lower edge.
    workouts(app).scroll_into_view_if_needed()
    box = workouts(app).bounding_box()
    assert box is not None
    app.mouse.click(box["x"] + 30, box["y"] + box["height"] - 15)

    expect(app.get_by_role("tab", name="Training")).to_have_attribute(
        "aria-selected", "true"
    )
    expect(exercise_select(app).locator("option:checked")).to_have_text(name)
    history = app.locator("#panel-training").get_by_role("article")
    expect(history.filter(has_text="77 kg")).to_be_in_viewport()
    expect(app.get_by_text(GONE)).to_have_count(0)
    expect(app.get_by_role("dialog")).to_be_hidden()


def test_calendar_6_unsaved_input_of_another_exercise_is_protected(app: Page) -> None:
    name, other = exercise(app), exercise(app)
    log(app, name, today())
    exercise_select(app).select_option(label=other)
    weight = app.get_by_label("Gewicht (kg)").first
    weight.fill("45")
    open_calendar(app)

    button(app, name).click()
    app.get_by_role("dialog").get_by_role("button", name="Nein").press("Enter")
    expect(panel(app)).to_be_visible()
    expect(app.get_by_role("tab", name="Kalender")).to_have_attribute(
        "aria-selected", "true"
    )
    open_training(app)
    expect(weight).to_have_value("45")
    open_calendar(app)

    button(app, name).click()
    app.get_by_role("dialog").get_by_role("button", name="Verwerfen").press("Enter")
    expect(panel(app)).to_be_hidden()
    expect(exercise_select(app).locator("option:checked")).to_have_text(name)


def test_calendar_6_selected_exercise_keeps_its_input(app: Page) -> None:
    name = exercise(app)
    log(app, name, today())
    exercise_select(app).select_option(label=name)
    weight = app.get_by_label("Gewicht (kg)").first
    weight.fill("45")
    open_calendar(app)

    button(app, name).click()

    expect(panel(app)).to_be_hidden()
    expect(app.get_by_role("dialog")).to_be_hidden()
    expect(weight).to_have_value("45")


def test_calendar_7_changes_in_the_app_show_without_a_reload(app: Page) -> None:
    name = exercise(app)
    exercise_select(app).select_option(label=name)
    open_calendar(app)
    expect_dot(app, today(), False)
    open_training(app)

    one_set(app, "45")
    button(app, "Training speichern").click()
    expect(app.get_by_text("Training gespeichert.")).to_be_visible()
    open_calendar(app)
    expect_dot(app, today())
    expect(workouts(app)).to_contain_text(["45 kg"])
    open_training(app)

    app.get_by_role("article").first.get_by_role("button", name="Ändern").click()
    app.get_by_label("Gewicht (kg)").first.fill("47,5")
    button(app, "Änderung speichern").click()
    expect(app.get_by_text("Änderung gespeichert.")).to_be_visible()
    open_calendar(app)
    expect(workouts(app)).to_contain_text(["47,5 kg"])
    open_training(app)

    button(app, "Umbenennen").click()
    app.get_by_label("Neuer Name").fill(f"{name} neu")
    button(app, "Name speichern").click()
    expect(app.get_by_text("Name gespeichert.")).to_be_visible()
    open_calendar(app)
    expect(button(app, f"{name} neu")).to_be_visible()
    open_training(app)

    app.get_by_role("article").first.get_by_role("button", name="Löschen").click()
    app.get_by_role("dialog").get_by_role("button", name="Löschen").press("Enter")
    expect(app.get_by_text("Training gelöscht.")).to_be_visible()
    open_calendar(app)
    expect_dot(app, today(), False)
    expect(panel(app).get_by_text(NOTHING)).to_be_visible()
    open_training(app)

    one_set(app, "45")
    button(app, "Training speichern").click()
    expect(app.get_by_text("Training gespeichert.")).to_be_visible()
    button(app, "Übung löschen").click()
    app.get_by_role("dialog").get_by_role("button", name="Löschen").press("Enter")
    expect(app.get_by_text("Übung gelöscht.")).to_be_visible()
    open_calendar(app)
    expect_dot(app, today(), False)
    expect(workouts(app)).to_have_count(0)


def test_calendar_7_waits_for_a_save(app: Page) -> None:
    name = exercise(app)
    exercise_select(app).select_option(label=name)
    saving = hold(app, "**/workouts", "POST")
    one_set(app, "45")
    button(app, "Training speichern").click()
    open_calendar(app)  # while it is being saved
    settle(app)
    expect(workouts(app)).to_have_count(0)
    expect(panel(app).get_by_text(NOTHING)).to_be_hidden()

    first_held(app, saving).continue_()

    expect(workouts(app)).to_contain_text(["45 kg"])
    expect_dot(app, today())


def test_calendar_7_waits_for_a_new_name(app: Page) -> None:
    name = exercise(app)
    log(app, name, today())
    exercise_select(app).select_option(label=name)
    renaming = hold(app, "**/api/exercises/*", "PUT")
    button(app, "Umbenennen").click()
    app.get_by_label("Neuer Name").fill(f"{name} neu")
    button(app, "Name speichern").click()
    open_calendar(app)  # while it is being saved
    settle(app)
    expect(workouts(app)).to_have_count(0)

    first_held(app, renaming).continue_()

    expect(button(app, f"{name} neu")).to_be_visible()


def test_calendar_7_mark_moves_after_midnight_and_the_day_stays(app: Page) -> None:
    later = shift_server_time(app)
    open_calendar(app)
    expect(day_button(app, today())).to_have_attribute("aria-current", "date")

    later[0] = 24 * 60 * 60 * 1000
    wake(app)

    tomorrow = today() + timedelta(days=1)
    if tomorrow.month != today().month:
        button(app, "Nächster Monat").click()
    expect(day_button(app, tomorrow)).to_have_attribute("aria-current", "date")
    expect(list_heading(app, today())).to_be_visible()  # the selected day


@pytest.mark.parametrize("url", ["**/api/workout-days", "**/api/workout-days/*"])
def test_calendar_8_failed_loading_can_be_tried_again(app: Page, url: str) -> None:
    name = exercise(app)
    log(app, name, today())
    app.route(url, lambda route: route.abort())
    open_calendar(app)
    expect(panel(app).get_by_role("alert")).to_contain_text("Laden fehlgeschlagen.")
    expect(panel(app).get_by_text(NOTHING)).to_be_hidden()

    app.unroute(url)
    button(app, "Erneut laden").click()

    expect(workouts(app)).to_contain_text([name])
    expect_dot(app, today())
    expect(app.get_by_role("alert")).to_have_count(0)


def test_calendar_8_failed_list_of_a_tapped_day_keeps_the_calendar(app: Page) -> None:
    name = exercise(app)
    day = last_month().replace(day=5)
    log(app, name, day)
    open_calendar(app)
    go_to(app, day)
    app.route("**/api/workout-days/*", lambda route: route.abort())

    day_button(app, day).click()

    expect(panel(app).get_by_role("alert")).to_contain_text("Laden fehlgeschlagen.")
    expect_dot(app, day)
    expect(workouts(app)).to_have_count(0)
    app.unroute("**/api/workout-days/*")
    button(app, "Erneut laden").click()
    expect(workouts(app)).to_contain_text([name])


@pytest.mark.parametrize("url", ["**/api/workout-days", "**/api/workout-days/*"])
def test_calendar_8_waking_up_without_a_connection_keeps_it(
    app: Page, url: str
) -> None:
    name = exercise(app)
    log(app, name, today())
    open_calendar(app)
    expect(workouts(app)).to_contain_text([name])
    app.route(url, lambda route: route.abort())

    with app.expect_event("requestfailed"):
        wake(app)
    settle(app)

    expect(app.get_by_role("alert")).to_have_count(0)
    expect(workouts(app)).to_contain_text([name])
    expect_dot(app, today())


def test_calendar_8_late_answer_of_another_day_is_ignored(app: Page) -> None:
    name = exercise(app)
    day = last_month().replace(day=5)
    log(app, name, day, 40)
    log(app, name, day.replace(day=6), 60)
    open_calendar(app)
    go_to(app, day)
    held = hold(app, "**/api/workout-days/*")
    day_button(app, day).click()
    expect(panel(app).get_by_text("Lädt …")).to_be_visible()
    day_button(app, day.replace(day=6)).click()
    expect(workouts(app)).to_contain_text(["60 kg"])

    with app.expect_response("**/api/workout-days/*") as late:
        first_held(app, held).continue_()
    late.value.finished()
    settle(app)

    expect(workouts(app)).to_contain_text(["60 kg"])
    expect(list_heading(app, day.replace(day=6))).to_be_visible()


@pytest.mark.parametrize("selected", [True, False])
def test_calendar_8_exercise_deleted_on_another_device(
    app: Page, selected: bool
) -> None:
    name = exercise(app)
    log(app, name, today())
    if selected:
        exercise_select(app).select_option(label=name)
        expect(app.get_by_role("heading", name=f"Verlauf: {name}")).to_be_visible()
    open_calendar(app)
    expect(button(app, name)).to_be_visible()
    for entry in app.request.get("/api/exercises").json():
        assert app.request.delete(f"/api/exercises/{entry['id']}").ok

    button(app, name).click()

    expect(app.get_by_text("Diese Übung gibt es nicht mehr.")).to_be_visible()
    expect(exercise_select(app).locator("option", has_text=name)).to_have_count(0)
    expect(app.get_by_role("heading", name=f"Verlauf: {name}")).to_have_count(0)
    open_calendar(app)
    expect(panel(app).get_by_text(NOTHING)).to_be_visible()


def test_calendar_9_login_ended_asks_for_the_password(app: Page) -> None:
    name = exercise(app)
    log(app, name, today())
    open_calendar(app)
    expect(workouts(app)).to_contain_text([name])
    app.context.clear_cookies()

    day_button(app, today()).click()

    expect(app.get_by_label("Passwort")).to_be_visible()
    expect(panel(app)).to_be_hidden()
    settle(app)
    # Not by its role: the app is hidden, and the text would show after a login.
    expect(app.get_by_text("Laden fehlgeschlagen")).to_have_count(0)


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_calendar_10_month_with_6_weeks_fits_on_a_small_iphone(
    app: Page, device: str | None, scheme: str
) -> None:
    if not (device or "").startswith("iPhone"):
        pytest.skip("only in iPhone size")
    # iPhone SE, with the bars of the browser.
    app.set_viewport_size({"width": 375, "height": 550})
    app.emulate_media(color_scheme=scheme)  # type: ignore[arg-type]
    name = exercise(app)
    log(app, name, date(2026, 8, 31), 1000, note="W" * 200)
    open_calendar(app)
    go_to(app, date(2026, 8, 1))  # 6 weeks
    day_button(app, date(2026, 8, 31)).click()
    expect(workouts(app)).to_have_count(1)
    app.evaluate("window.scrollTo(0, 0)")

    for tab in app.get_by_role("tab").all():
        expect(tab).to_be_in_viewport(ratio=1)
    for day in (date(2026, 8, 1), date(2026, 8, 31)):
        expect(day_button(app, day)).to_be_in_viewport(ratio=1)
        box = day_button(app, day).bounding_box()
        assert box is not None and box["height"] >= 44 and box["width"] >= 40, box
    assert app.evaluate("document.documentElement.scrollWidth") <= 375


def test_calendar_10_keyboard_and_german_text(app: Page) -> None:
    name = exercise(app)
    log(app, name, today(), 62.5)
    expect(app.get_by_role("tab", name="Training")).to_be_visible()
    app.get_by_role("tab", name="Training").focus()
    app.keyboard.press("ArrowLeft")  # around to the last tab
    expect(app.get_by_role("tab", name="Kalender")).to_be_focused()
    expect(panel(app)).to_be_visible()
    app.keyboard.press("ArrowRight")
    expect(app.get_by_role("tab", name="Training")).to_be_focused()
    app.keyboard.press("ArrowRight")
    app.keyboard.press("ArrowRight")
    expect(app.get_by_role("tab", name="Kalender")).to_be_focused()
    expect(workouts(app)).to_contain_text(["62,5 kg"])

    app.keyboard.press("Tab")
    expect(button(app, "Vorheriger Monat")).to_be_focused()
    app.keyboard.press("Enter")
    expect(month_heading(app)).to_have_text(month_name(last_month()))
    app.keyboard.press("Tab")
    next_month = button(app, "Nächster Monat")
    expect(next_month).to_be_focused()
    app.keyboard.press("Enter")
    expect(month_heading(app)).to_have_text(month_name(today()))
    expect(next_month).to_be_focused()  # also when there is no month after it

    day_button(app, today().replace(day=1)).focus()
    app.keyboard.press("Enter")
    expect(list_heading(app, today().replace(day=1))).to_be_visible()
    day_button(app, today()).focus()
    app.keyboard.press("Space")
    button(app, name).press("Enter")
    expect(panel(app)).to_be_hidden()
    expect(exercise_select(app).locator("option:checked")).to_have_text(name)


def test_calendar_8_day_ahead_of_the_server_becomes_today(app: Page) -> None:
    name = exercise(app)
    log(app, name, today())
    ahead = shift_server_time(app)
    ahead[0] = 48 * 60 * 60 * 1000  # the server refuses that day
    open_calendar(app)
    expect(panel(app).get_by_role("alert")).to_contain_text("in der Zukunft")
    expect(button(app, "Vorheriger Monat")).to_be_visible()  # the month stays

    ahead[0] = 0
    button(app, "Erneut laden").click()

    expect(workouts(app)).to_contain_text([name])
    expect(day_button(app, today())).to_have_attribute("aria-pressed", "true")
    expect(month_heading(app)).to_have_text(month_name(today()))
    expect(app.get_by_role("alert")).to_have_count(0)


def test_calendar_8_another_day_can_be_tapped_after_an_error(app: Page) -> None:
    name = exercise(app)
    day = last_month().replace(day=5)
    log(app, name, day.replace(day=6))
    open_calendar(app)
    go_to(app, day)
    broken = {"status": 500, "json": {"message": "Fehler auf dem Server."}}
    app.route("**/api/workout-days/*", lambda route: route.fulfill(**broken))
    day_button(app, day).click()
    expect(panel(app).get_by_role("alert")).to_contain_text("Fehler auf dem Server.")
    expect(month_heading(app)).to_have_text(month_name(day))
    app.unroute("**/api/workout-days/*")
    held = hold(app, "**/api/workout-days/*")

    day_button(app, day.replace(day=6)).click()

    expect(app.get_by_role("alert")).to_have_count(0)  # before the answer
    first_held(app, held).continue_()
    expect(workouts(app)).to_contain_text([name])


def test_calendar_8_retry_shows_at_once_that_it_loads(app: Page) -> None:
    # Only the list fails: the calendar stays, and with it what was loaded.
    app.route("**/api/workout-days/*", lambda route: route.abort())
    open_calendar(app)
    expect(panel(app).get_by_role("alert")).to_be_visible()
    app.unroute("**/api/workout-days/*")
    held = hold(app, "**/api/workout-days")

    button(app, "Erneut laden").click()

    expect(panel(app).get_by_text("Lädt …")).to_be_visible()
    expect(app.get_by_role("alert")).to_have_count(0)
    first_held(app, held).continue_()
    expect(panel(app).get_by_text(NOTHING)).to_be_visible()


def test_calendar_4_days_and_list_are_asked_for_at_once(app: Page) -> None:
    open_calendar(app)
    expect(panel(app).get_by_text(NOTHING)).to_be_visible()
    held = hold(app, "**/api/workout-days")

    with app.expect_request("**/api/workout-days/*", timeout=5000):
        day_button(app, today()).click()

    first_held(app, held).continue_()


@pytest.mark.parametrize(
    "answer",
    [
        {"json": []},  # no day with a workout
        {"status": 500, "json": {"message": "Fehler auf dem Server."}},
    ],
)
def test_calendar_8_late_answer_of_the_days_is_ignored(
    app: Page, answer: dict[str, Any]
) -> None:
    name = exercise(app)
    log(app, name, today())
    open_calendar(app)
    expect(workouts(app)).to_contain_text([name])
    held = hold(app, "**/api/workout-days")
    with app.expect_request("**/api/workout-days"):
        wake(app)
    with app.expect_response("**/api/workout-days/*") as newer:
        wake(app)
    newer.value.finished()
    settle(app)

    with app.expect_response("**/api/workout-days") as late:
        first_held(app, held).fulfill(**answer)
    late.value.finished()
    settle(app)

    expect_dot(app, today())
    expect(workouts(app)).to_contain_text([name])
    expect(app.get_by_role("alert")).to_have_count(0)


def test_calendar_7_old_dots_do_not_stay_without_a_connection(app: Page) -> None:
    name = exercise(app)
    exercise_select(app).select_option(label=name)
    open_calendar(app)
    expect_dot(app, today(), False)
    open_training(app)
    one_set(app, "45")
    button(app, "Training speichern").click()
    expect(app.get_by_text("Training gespeichert.")).to_be_visible()
    app.route("**/api/workout-days**", lambda route: route.abort())

    open_calendar(app)

    expect(panel(app).get_by_role("alert")).to_contain_text("Laden fehlgeschlagen.")
    expect(day_button(app, today())).to_be_hidden()


def test_calendar_9_new_login_loads_the_calendar_again(app: Page) -> None:
    name = exercise(app)
    log(app, name, today())
    open_calendar(app)
    expect(workouts(app)).to_contain_text([name])
    app.context.clear_cookies()
    day_button(app, today()).click()

    app.get_by_label("Passwort").fill(TEST_PASSPHRASE)
    button(app, "Anmelden").click()

    expect(workouts(app)).to_contain_text([name])
    expect_dot(app, today())


def test_calendar_8_card_of_the_training_tab_is_not_in_the_calendar(
    app: Page,
) -> None:
    name = exercise(app)
    app.route("**/api/exercises/*/workouts*", lambda route: route.abort())
    exercise_select(app).select_option(label=name)
    expect(app.get_by_role("alert")).to_contain_text("Laden fehlgeschlagen.")

    open_calendar(app)

    expect(panel(app).get_by_text(NOTHING)).to_be_visible()
    expect(app.get_by_role("alert")).to_have_count(0)


def test_calendar_10_three_tabs_fit_at_320_px(app: Page) -> None:
    app.set_viewport_size({"width": 320, "height": 550})
    tabs = app.get_by_role("tab")
    row = app.get_by_role("tablist").bounding_box()
    assert row is not None
    edge = row["x"] + row["width"] + 0.5  # the margin of the page begins here
    for selected in ("Training", "Fortschritt", "Kalender"):  # bold when selected
        app.get_by_role("tab", name=selected).click()
        for tab in tabs.all():
            box = tab.bounding_box()
            assert box is not None and box["x"] + box["width"] <= edge, (selected, box)
            overflow = tab.evaluate("t => t.scrollWidth - t.clientWidth")
            assert overflow <= 0, (selected, tab.inner_text(), overflow)


def delete_workouts(page: Page, name: str) -> None:
    """Another device deletes all workouts of the exercise, which stays."""
    exercises = page.request.get("/api/exercises").json()
    [found] = [e["id"] for e in exercises if e["name"] == name]
    history = page.request.get(f"/api/exercises/{found}/workouts").json()
    for workout in history["workouts"]:
        url = f"/api/workouts/{workout['id']}"
        assert page.request.delete(url, data={"shown": workout}).ok


@pytest.mark.parametrize("selected", [True, False])
def test_calendar_8_workout_deleted_on_another_device(
    app: Page, selected: bool
) -> None:
    name = exercise(app)
    log(app, name, today())
    weight = app.get_by_label("Gewicht (kg)").first
    if selected:
        exercise_select(app).select_option(label=name)
        weight.fill("45")
    open_calendar(app)
    expect(button(app, name)).to_be_visible()
    delete_workouts(app, name)

    button(app, name).click()

    expect(app.get_by_text(GONE, exact=True)).to_be_visible()
    expect(panel(app)).to_be_hidden()
    expect(exercise_select(app).locator("option:checked")).to_have_text(name)
    expect(app.get_by_role("heading", name=f"Verlauf: {name}")).to_be_visible()
    if selected:
        expect(weight).to_have_value("45")


def test_calendar_8_workout_in_the_form_deleted_on_another_device(app: Page) -> None:
    name = exercise(app)
    log(app, name, today())
    exercise_select(app).select_option(label=name)
    app.get_by_role("article").first.get_by_role("button", name="Ändern").click()
    weight = app.get_by_label("Gewicht (kg)")
    weight.fill("45")
    open_calendar(app)
    expect(button(app, name)).to_be_visible()
    delete_workouts(app, name)

    button(app, name).click()

    # The message also says where the input is.
    expect(app.get_by_text(f"{GONE} Die Eingaben bleiben")).to_be_visible()
    expect(weight).to_have_value("45")


@pytest.mark.parametrize("selected", [True, False])
def test_calendar_8_failed_load_does_not_say_that_the_workout_is_gone(
    app: Page, selected: bool
) -> None:
    name = exercise(app)
    log(app, name, today())
    if selected:
        exercise_select(app).select_option(label=name)
        expect(app.get_by_role("heading", name=f"Verlauf: {name}")).to_be_visible()
    open_calendar(app)
    expect(button(app, name)).to_be_visible()
    app.route("**/api/exercises/*/workouts*", lambda route: route.abort())

    button(app, name).click()

    expect(app.get_by_role("alert")).to_contain_text("Laden fehlgeschlagen.")
    settle(app)
    expect(app.get_by_text(GONE)).to_have_count(0)
