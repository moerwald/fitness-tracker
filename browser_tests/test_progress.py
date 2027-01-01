"""Specification 0002: the rules that only exist in the page.

The values and time ranges are tested in tests/test_progress.py. A chart is a
picture, so these tests read its text alternative and tap on it.
"""

import re
import uuid
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from playwright.sync_api import Locator, Page, Route, expect


def today() -> date:
    return datetime.now(ZoneInfo("Europe/Berlin")).date()


def german(day: date) -> str:
    return f"{day:%d.%m.%Y}"


def create(page: Page, *workouts: tuple[int, float]) -> str:
    """A new exercise with one set of 10 reps for each (days ago, weight)."""
    name = f"Fortschritt {uuid.uuid4().hex[:8]}"
    response = page.request.post("/api/exercises", data={"name": name})
    assert response.ok
    url = f"/api/exercises/{response.json()['id']}/workouts"
    for days_ago, weight in workouts:
        day = today() - timedelta(days=days_ago)
        sets = [{"weight": weight, "reps": 10}]
        body = {"date": day.isoformat(), "sets": sets}
        assert page.request.post(url, data=body).ok
    page.reload()  # so that the page knows the exercise
    return name


def tab(page: Page, name: str) -> None:
    page.get_by_role("tab", name=name).click()
    # The other panel is hidden a moment later, with a select of the same name.
    # Each by its id: while both show, Playwright tries again.
    shown, hidden = "training", "progress"
    if name == "Fortschritt":
        shown, hidden = hidden, shown
    expect(page.locator(f"#panel-{shown}")).to_be_visible()
    expect(page.locator(f"#panel-{hidden}")).to_be_hidden()


def exercise_select(page: Page) -> Locator:
    return page.get_by_role("combobox", name="Übung", exact=True)


def chart(page: Page) -> Locator:
    return page.get_by_role("img", name=re.compile("^Diagramm"))


def button(page: Page, name: str) -> Locator:
    return page.get_by_role("button", name=name, exact=True)


def reading(page: Page) -> Locator:
    """Date and value of the tapped point."""
    return page.locator("#panel-progress").get_by_role("status")


def pressed(page: Page, *names: str) -> None:
    for name in names:
        expect(button(page, name)).to_have_attribute("aria-pressed", "true")


def hold(page: Page, url: str, method: str = "GET") -> list[Route]:
    """Keeps the first such request back until the test lets it go on."""
    held: list[Route] = []

    def keep(route: Route) -> None:
        if route.request.method == method and not held:
            held.append(route)
        else:
            route.continue_()

    page.route(url, keep)
    return held


def axis_labels(page: Page, axis: str) -> list[str]:
    """As Chart.js draws them: a canvas has no text to read."""
    script = "(c, axis) => Chart.getChart(c).scales[axis].ticks.map((t) => t.label)"
    labels: list[str] = chart(page).evaluate(script, axis)
    return labels


def open_progress(page: Page, *workouts: tuple[int, float]) -> str:
    name = create(page, *workouts)
    exercise_select(page).select_option(label=name)
    tab(page, "Fortschritt")
    return name


def tap(page: Page, x: float) -> None:
    """In the middle of the height, at this share of the width of the chart."""
    box = chart(page).bounding_box()
    assert box is not None
    chart(page).click(position={"x": box["width"] * x, "y": box["height"] / 2})


def test_progress_1_and_2_tabs_share_the_exercise(app: Page) -> None:
    other = create(app, (1, 20))
    name = create(app, (1, 40))
    expect(app.get_by_role("tab", name="Training")).to_have_attribute(
        "aria-selected", "true"
    )
    exercise_select(app).select_option(label=name)

    tab(app, "Fortschritt")
    expect(chart(app)).to_have_accessible_name(re.compile(f"{name}.*40 kg"))

    exercise_select(app).select_option(label=other)
    expect(chart(app)).to_have_accessible_name(re.compile(f"{other}.*20 kg"))
    tab(app, "Training")
    expect(exercise_select(app).locator("option:checked")).to_have_text(other)


def test_progress_1_late_answer_of_another_exercise_is_ignored(app: Page) -> None:
    other = create(app, (1, 20))
    name = create(app, (1, 40))
    held = hold(app, "**/progress")
    exercise_select(app).select_option(label=name)
    tab(app, "Fortschritt")
    expect(app.get_by_text("Lädt …")).to_be_visible()
    exercise_select(app).select_option(label=other)
    expect(chart(app)).to_have_accessible_name(re.compile(other))

    with app.expect_response("**/progress") as late:
        held[0].continue_()
    late.value.finished()
    app.evaluate("new Promise((resolve) => setTimeout(resolve, 100))")

    expect(chart(app)).to_have_accessible_name(re.compile(f"{other}.*20 kg"))


def test_progress_2_unsaved_input_stays_and_is_protected(app: Page) -> None:
    other = create(app, (1, 20))
    name = create(app, (1, 40))
    exercise_select(app).select_option(label=name)
    app.get_by_label("Gewicht (kg)").first.fill("45")

    tab(app, "Fortschritt")
    expect(app.get_by_role("dialog")).to_be_hidden()
    exercise_select(app).select_option(label=other)
    app.get_by_role("dialog").get_by_role("button", name="Nein").press("Enter")
    expect(exercise_select(app).locator("option:checked")).to_have_text(name)

    tab(app, "Training")
    expect(app.get_by_label("Gewicht (kg)").first).to_have_value("45")


def test_progress_4_and_6_each_choice_shows_its_values(app: Page) -> None:
    open_progress(app, (500, 40), (1, 50))
    pressed(app, "Höchstgewicht", "Alles")
    old = german(today() - timedelta(days=500))  # "Alles" has no limit
    expect(chart(app)).to_have_accessible_name(
        re.compile(f"^Diagramm Höchstgewicht.*2 Trainingstage. Erster {old}: 40 kg")
    )

    button(app, "Volumen").click()
    expect(chart(app)).to_have_accessible_name(
        re.compile("^Diagramm Volumen.*40.*400 kg.*500 kg")
    )
    button(app, "Meiste Wiederholungen").click()
    expect(chart(app)).to_have_accessible_name(
        re.compile("^Diagramm Meiste Wiederholungen.*10 Wdh")
    )
    button(app, "3 Monate").click()
    expect(chart(app)).to_have_accessible_name(re.compile("Ein Trainingstag"))


def test_progress_5_and_7_choices_stay_until_the_app_is_opened_again(
    app: Page,
) -> None:
    pullups = create(app, (1, 0))
    other = create(app, (1, 30))
    name = open_progress(app, (1, 50))
    button(app, "Volumen").click()
    button(app, "3 Monate").click()

    exercise_select(app).select_option(label=other)
    expect(chart(app)).to_have_accessible_name(re.compile(f"Volumen, {other}"))
    tab(app, "Training")
    tab(app, "Fortschritt")
    expect(chart(app)).to_have_accessible_name(re.compile(f"Volumen, {other}"))
    pressed(app, "Volumen", "3 Monate")

    exercise_select(app).select_option(label=pullups)
    expect(chart(app)).to_have_accessible_name(
        re.compile("^Diagramm Meiste Wiederholungen")
    )
    # The user's own choice for this exercise survives a change of the tab.
    button(app, "Höchstgewicht").click()
    tab(app, "Training")
    tab(app, "Fortschritt")
    expect(chart(app)).to_have_accessible_name(re.compile("^Diagramm Höchstgewicht"))

    button(app, "Volumen").click()
    app.reload()
    exercise_select(app).select_option(label=name)
    tab(app, "Fortschritt")
    pressed(app, "Höchstgewicht", "Alles")


def test_progress_4_choice_while_loading_counts(app: Page) -> None:
    held = hold(app, "**/progress")
    open_progress(app, (1, 0))  # without weight
    button(app, "Volumen").click()

    held[0].continue_()

    expect(chart(app)).to_have_accessible_name(re.compile("^Diagramm Volumen"))


def test_progress_8_tapping_near_a_point_shows_date_and_value(app: Page) -> None:
    other = create(app, (1, 20))
    open_progress(app, (3, 62.5))
    expect(chart(app)).to_be_visible()
    expect(reading(app)).to_have_text("")

    tap(app, 0.65)  # the only point is in the middle
    expect(reading(app)).to_have_text(f"{german(today() - timedelta(days=3))}: 62,5 kg")

    exercise_select(app).select_option(label=other)
    expect(chart(app)).to_have_accessible_name(re.compile(other))
    expect(reading(app)).to_have_text("")


def test_progress_9_points_are_as_far_apart_as_their_days(app: Page) -> None:
    # One week, then four weeks: the middle day is at a fifth of the width.
    open_progress(app, (35, 40), (28, 40), (0, 40))
    expect(chart(app)).to_be_visible()

    # Right of the middle. With equal steps, the middle day would be nearest.
    tap(app, 0.7)

    expect(reading(app)).to_have_text(f"{german(today())}: 40 kg")


def test_progress_9_and_12_axis_near_the_values_with_german_labels(app: Page) -> None:
    open_progress(app, (20, 100.05), (1, 100.15))
    button(app, "Volumen").click()  # 1.000,5 and 1.001,5 kg
    expect(chart(app)).to_have_accessible_name(re.compile("^Diagramm Volumen"))

    lowest = chart(app).evaluate("(c) => Chart.getChart(c).scales.y.min")
    assert 0 < lowest <= 1000.5
    values = axis_labels(app, "y")
    assert all(re.fullmatch(r"1\.00\d(,\d+)? kg", label) for label in values), values
    assert any("," in label for label in values), values
    days = axis_labels(app, "x")
    assert all(re.fullmatch(r"\d\d\.\d\d\.", label) for label in days), days


def test_progress_10_no_workout_and_nothing_in_the_range(app: Page) -> None:
    empty = create(app)
    open_progress(app, (500, 40))
    button(app, "1 Jahr").click()
    message = app.get_by_text("Kein Training in diesem Zeitraum.", exact=True)
    expect(message).to_be_visible()
    expect(chart(app)).to_be_hidden()

    exercise_select(app).select_option(label=empty)
    message = app.locator("#panel-progress").get_by_text(
        "Noch kein Training.", exact=True
    )
    expect(message).to_be_visible()
    expect(chart(app)).to_be_hidden()


# The values, the library, or everything about the exercise, as without a network.
@pytest.mark.parametrize(
    "url", ["**/progress", "**/static/vendor/chart-*", "**/api/exercises/**"]
)
def test_progress_10_failed_loading_can_be_tried_again(app: Page, url: str) -> None:
    def lose(route: Route) -> None:
        route.abort()

    app.route(url, lose)
    open_progress(app, (1, 40))
    expect(app.get_by_role("alert")).to_contain_text("Laden fehlgeschlagen.")

    app.unroute(url)
    button(app, "Erneut laden").click()

    expect(chart(app)).to_be_visible()
    expect(app.get_by_role("alert")).to_have_count(0)
    tab(app, "Training")  # the one retry is enough for both tabs
    expect(app.get_by_role("heading", name="Neues Training")).to_be_visible()
    expect(app.get_by_role("alert")).to_have_count(0)


def test_progress_10_waking_up_without_a_connection_keeps_the_chart(
    app: Page,
) -> None:
    open_progress(app, (1, 40))
    expect(chart(app)).to_have_accessible_name(re.compile("40 kg"))
    app.route("**/progress", lambda route: route.abort())

    # What the phone sends when the app is on the screen again.
    with app.expect_event("requestfailed"):
        app.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    app.evaluate("new Promise((resolve) => setTimeout(resolve, 100))")

    expect(app.get_by_role("alert")).to_have_count(0)
    expect(chart(app)).to_have_accessible_name(re.compile("40 kg"))


def test_progress_11_chart_waits_for_a_save_and_a_delete(app: Page) -> None:
    open_progress(app, (1, 40))
    expect(chart(app)).to_have_accessible_name(re.compile("40 kg"))
    tab(app, "Training")

    saving = hold(app, "**/workouts", "POST")
    app.get_by_label("Gewicht (kg)").first.fill("47,5")
    button(app, "Training speichern").click()
    tab(app, "Fortschritt")  # while it is being saved
    expect(app.get_by_text("Lädt …")).to_be_visible()
    saving[0].continue_()
    expect(chart(app)).to_have_accessible_name(re.compile("2 Trainingstage.*47,5 kg"))

    tab(app, "Training")
    deleting = hold(app, "**/api/workouts/*", "DELETE")
    app.get_by_role("article").first.get_by_role("button", name="Löschen").click()
    app.get_by_role("dialog").get_by_role("button", name="Löschen").press("Enter")
    tab(app, "Fortschritt")  # while it is being deleted
    expect(app.get_by_text("Lädt …")).to_be_visible()
    deleting[0].continue_()
    expect(chart(app)).to_have_accessible_name(re.compile("Ein Trainingstag.*40 kg"))


def test_progress_12_fits_on_a_small_iphone(app: Page, device: str | None) -> None:
    if not (device or "").startswith("iPhone"):
        pytest.skip("only in iPhone size")
    # iPhone SE, with the bars of the browser.
    app.set_viewport_size({"width": 375, "height": 550})
    app.emulate_media(color_scheme="dark")
    open_progress(app, (400, 1000), (1, 999.75))
    button(app, "Volumen").click()
    tap(app, 0.5)
    expect(app.locator("#panel-progress").get_by_role("status")).to_contain_text("kg")

    size = app.evaluate(
        "[document.documentElement.scrollWidth, document.documentElement.scrollHeight]"
    )
    assert size[0] <= 375 and size[1] <= 550, size
