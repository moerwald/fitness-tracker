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
    expect(page.get_by_role("tabpanel")).to_have_accessible_name(name)


def exercise_select(page: Page) -> Locator:
    return page.get_by_role("combobox", name="Übung", exact=True)


def chart(page: Page) -> Locator:
    return page.get_by_role("img", name=re.compile("^Diagramm"))


def button(page: Page, name: str) -> Locator:
    return page.get_by_role("button", name=name, exact=True)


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


def test_progress_2_unsaved_input_stays_and_is_protected(app: Page) -> None:
    other = create(app, (1, 20))
    name = create(app, (1, 40))
    exercise_select(app).select_option(label=name)
    app.get_by_label("Gewicht (kg)").first.fill("45")

    tab(app, "Fortschritt")
    expect(app.get_by_role("dialog")).to_be_hidden()
    exercise_select(app).select_option(label=other)
    app.get_by_role("dialog").get_by_role("button", name="Nein").click()
    expect(exercise_select(app).locator("option:checked")).to_have_text(name)

    tab(app, "Training")
    expect(app.get_by_label("Gewicht (kg)").first).to_have_value("45")


def test_progress_4_5_and_7_choices_of_value_and_time_range(app: Page) -> None:
    pullups = create(app, (1, 0))
    open_progress(app, (200, 40), (1, 50))
    for name in ("Höchstgewicht", "Alles"):
        expect(button(app, name)).to_have_attribute("aria-pressed", "true")

    button(app, "Volumen").click()
    button(app, "3 Monate").click()
    expect(chart(app)).to_have_accessible_name(
        re.compile(r"^Diagramm Volumen.*Ein Trainingstag.*500 kg")
    )

    exercise_select(app).select_option(label=pullups)
    expect(chart(app)).to_have_accessible_name(
        re.compile("^Diagramm Meiste Wiederholungen")
    )
    tab(app, "Training")
    tab(app, "Fortschritt")
    expect(button(app, "Meiste Wiederholungen")).to_have_attribute(
        "aria-pressed", "true"
    )
    expect(button(app, "3 Monate")).to_have_attribute("aria-pressed", "true")

    app.reload()
    tab(app, "Fortschritt")
    exercise_select(app).select_option(index=1)
    expect(button(app, "Alles")).to_have_attribute("aria-pressed", "true")


def test_progress_8_tapping_near_a_point_shows_date_and_value(app: Page) -> None:
    open_progress(app, (3, 62.5))
    expect(chart(app)).to_be_visible()
    reading = app.locator("#panel-progress").get_by_role("status")
    expect(reading).to_have_text("")

    tap(app, 0.65)  # the only point is in the middle

    expect(reading).to_have_text(f"{german(today() - timedelta(days=3))}: 62,5 kg")


def test_progress_9_points_are_as_far_apart_as_their_days(app: Page) -> None:
    # One week, then four weeks: the middle day is at a fifth of the width.
    open_progress(app, (35, 40), (28, 40), (0, 40))
    expect(chart(app)).to_be_visible()

    # Right of the middle. With equal steps, the middle day would be nearest.
    tap(app, 0.7)

    expect(app.locator("#panel-progress").get_by_role("status")).to_have_text(
        f"{german(today())}: 40 kg"
    )


def test_progress_10_no_workout_and_nothing_in_the_range(app: Page) -> None:
    empty = create(app)
    open_progress(app, (500, 40))
    button(app, "1 Jahr").click()
    expect(app.get_by_text("Kein Training in diesem Zeitraum.")).to_be_visible()
    expect(chart(app)).to_be_hidden()

    exercise_select(app).select_option(label=empty)
    expect(app.locator("#panel-progress").get_by_text("Noch kein")).to_be_visible()
    expect(chart(app)).to_be_hidden()


@pytest.mark.parametrize("url", ["**/progress", "**/static/vendor/chart-*"])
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


def test_progress_11_saved_workout_is_in_the_chart(app: Page) -> None:
    open_progress(app, (1, 40))
    expect(chart(app)).to_have_accessible_name(re.compile("40 kg"))
    tab(app, "Training")

    app.get_by_label("Gewicht (kg)").first.fill("47,5")
    button(app, "Training speichern").click()
    tab(app, "Fortschritt")  # at once, also while it is being saved

    expect(chart(app)).to_have_accessible_name(re.compile("2 Trainingstage.*47,5 kg"))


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
