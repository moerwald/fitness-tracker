"""What more than one file of the browser tests uses."""

import re
import uuid
from datetime import date, datetime, timedelta
from time import monotonic
from zoneinfo import ZoneInfo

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


def any_exercise_select(page: Page) -> Locator:
    """The selection of either tab, also while it offers the body weight."""
    return page.get_by_role("combobox", name=re.compile("^Übung"))


def button(page: Page, name: str) -> Locator:
    return page.get_by_role("button", name=name, exact=True)


def chart(page: Page) -> Locator:
    return page.get_by_role("img", name=re.compile("^Diagramm"))


def reading(page: Page) -> Locator:
    """Date and value of the tapped point."""
    return page.locator("#panel-progress").get_by_role("status")


def hold(page: Page, url: str | re.Pattern[str], method: str = "GET") -> list[Route]:
    """Keeps the first such request back until the test lets it go on. The test
    gets it with first_held()."""
    held: list[Route] = []

    def keep(route: Route) -> None:
        if route.request.method == method and not held:
            held.append(route)
        else:
            route.continue_()

    page.route(url, keep)
    return held


def first_held(page: Page, held: list[Route]) -> Route:
    """The request that hold() keeps back, as soon as it is there.

    Not held[0]: the request may not be sent yet, and also after expect_request()
    for an earlier one its route may not have run yet.
    """
    deadline = monotonic() + 10
    while not held:
        assert monotonic() < deadline, "the request has not been sent"
        page.evaluate("1")  # lets Playwright handle what has arrived meanwhile
    return held[0]


def tap(page: Page, x: float) -> None:
    """In the middle of the height, at this share of the width of the chart."""
    box = chart(page).bounding_box()
    assert box is not None
    chart(page).click(position={"x": box["width"] * x, "y": box["height"] / 2})


def open_weight(page: Page) -> None:
    tab(page, "Fortschritt")
    any_exercise_select(page).select_option("weight")


def weight_input(page: Page) -> Locator:
    return page.get_by_label("Körpergewicht (kg)")


def dialog(page: Page) -> Locator:
    return page.get_by_role("dialog")


def answer(page: Page, name: str) -> None:
    # With the keyboard: a tap would have to wait until the question can be read.
    dialog(page).get_by_role("button", name=name, exact=True).press("Enter")


def keep_what_appears_new(page: Page) -> None:
    """Holds back the page's 400 ms timer, and no other, so that what appears stays new.

    Not page.clock: it also replaces requestAnimationFrame, which Alpine needs to hide
    a panel.
    """
    page.evaluate(
        """() => {
            const schedule = window.setTimeout.bind(window);
            window.heldTimers = 0;
            window.setTimeout = (run, delay, ...args) => {
                if (delay !== 400) return schedule(run, delay, ...args);
                window.heldTimers += 1;
                return 0;
            };
        }"""
    )


def held_timers(page: Page) -> int:
    count: int = page.evaluate("window.heldTimers")
    return count


def tap_at_once(page: Page, target: Locator) -> None:
    """Without waiting until the target accepts taps, unlike click()."""
    target.scroll_into_view_if_needed()
    box = target.bounding_box()
    assert box is not None
    page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
