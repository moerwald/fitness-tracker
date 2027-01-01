"""Specification 0003: the rules that only exist in the page.

The values are tested in tests/test_body_weight.py. There is one body weight per
day for all tests, so each test starts without any.
"""

import re
from datetime import timedelta
from typing import Any

import pytest
from playwright.sync_api import Locator, Page, Route, expect

from browser_tests.test_progress import (
    button,
    chart,
    create,
    german,
    hold,
    reading,
    tab,
    tap,
    today,
)

URL = "/api/body-weights"


@pytest.fixture(autouse=True)
def no_values(app: Page) -> None:
    for entry in app.request.get(URL).json():
        assert app.request.delete(f"{URL}/{entry['id']}", data=shown(entry)).ok


def shown(entry: dict[str, Any]) -> dict[str, Any]:
    """What a page sends with a change or a deletion of this value."""
    return {"shown_date": entry["date"], "shown_weight": entry["weight"]}


def change_elsewhere(page: Page, weight: float, days_ago: int = 0) -> None:
    """Another device changes the only value."""
    [entry] = page.request.get(URL).json()
    day = (today() - timedelta(days=days_ago)).isoformat()
    body = {"date": day, "weight": weight, **shown(entry)}
    assert page.request.put(f"{URL}/{entry['id']}", data=body).ok


def store(page: Page, weight: float, days_ago: int = 0) -> None:
    day = (today() - timedelta(days=days_ago)).isoformat()
    assert page.request.post(URL, data={"date": day, "weight": weight}).ok


def stored(page: Page) -> list[float]:
    return [entry["weight"] for entry in page.request.get(URL).json()]


def exercise_select(page: Page) -> Locator:
    """The selection of either tab, also while it offers the body weight."""
    return page.get_by_role("combobox", name=re.compile("^Übung"))


def open_weight(page: Page) -> None:
    tab(page, "Fortschritt")
    exercise_select(page).select_option("weight")


def weight_input(page: Page) -> Locator:
    return page.get_by_label("Körpergewicht (kg)")


def date_input(page: Page) -> Locator:
    return page.locator("#panel-progress").get_by_label("Datum")


def enter(page: Page, weight: str) -> None:
    weight_input(page).fill(weight)
    button(page, "Speichern").click()


def history(page: Page) -> Locator:
    return page.locator("#panel-progress").get_by_role("article")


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


def values_text(*weights: str) -> re.Pattern[str]:
    return re.compile(".*".join(f"{weight} kg" for weight in weights))


def test_weight_1_first_in_the_selection_also_without_an_exercise(app: Page) -> None:
    app.route("**/api/exercises", lambda route: route.fulfill(json=[]))
    app.reload()
    tab(app, "Fortschritt")
    options = exercise_select(app).locator("option")
    expect(options).to_have_text(["Körpergewicht", "Noch keine Übung"])
    # Apart from the exercises, which are in a group of their own.
    expect(exercise_select(app).locator("optgroup option")).to_have_count(1)

    exercise_select(app).select_option("weight")

    expect(app.get_by_text("Noch kein Körpergewicht.")).to_be_visible()  # WEIGHT-8
    expect(chart(app)).to_be_hidden()
    expect(button(app, "Höchstgewicht")).to_be_hidden()
    enter(app, "82,4")
    expect(history(app)).to_have_count(1)
    parts = [weight_input(app), chart(app), history(app)]
    tops = []
    for part in parts:
        box = part.bounding_box()
        assert box is not None
        tops.append(box["y"])
    assert tops == sorted(tops)


def test_weight_2_the_training_tab_stays_as_it_is(app: Page) -> None:
    other = create(app, (1, 20))
    name = create(app, (1, 40))
    exercise_select(app).select_option(label=name)
    app.get_by_label("Gewicht (kg)").first.fill("45")

    open_weight(app)
    expect(dialog(app)).to_be_hidden()
    tab(app, "Training")
    expect(exercise_select(app).locator("option:checked")).to_have_text(name)
    expect(exercise_select(app).locator("option[value=weight]")).to_have_count(0)
    expect(app.get_by_label("Gewicht (kg)").first).to_have_value("45")
    tab(app, "Fortschritt")
    expect(exercise_select(app)).to_have_value("weight")

    # The same exercise again: the workout form is not left, so nothing is asked.
    exercise_select(app).select_option(label=name)
    expect(chart(app)).to_have_accessible_name(re.compile(f"{name}.*40 kg"))
    expect(dialog(app)).to_be_hidden()
    tab(app, "Training")
    expect(app.get_by_label("Gewicht (kg)").first).to_have_value("45")

    open_weight(app)
    tab(app, "Training")
    exercise_select(app).select_option(label=other)
    answer(app, "Verwerfen")
    tab(app, "Fortschritt")
    expect(chart(app)).to_have_accessible_name(re.compile(other))
    expect(weight_input(app)).to_be_hidden()


def test_weight_2_a_suggestion_in_the_training_tab_selects_the_exercise(
    app: Page,
) -> None:
    name = create(app, (1, 40))
    exercise_select(app).select_option(label=name)
    open_weight(app)
    tab(app, "Training")

    app.get_by_label("Neue Übung").fill(name)
    button(app, "Hinzufügen").click()
    button(app, f"„{name}“ auswählen").click()
    tab(app, "Fortschritt")

    expect(chart(app)).to_have_accessible_name(re.compile(f"{name}.*40 kg"))
    expect(weight_input(app)).to_be_hidden()


def test_weight_5_form_is_new_again_after_another_selection(app: Page) -> None:
    name = create(app, (1, 40))
    store(app, 80, 1)
    open_weight(app)
    history(app).first.get_by_role("button", name="Ändern").click()
    expect(weight_input(app)).to_have_value("80")

    tab(app, "Training")
    exercise_select(app).select_option(label=name)
    open_weight(app)

    expect(weight_input(app)).to_have_value("")
    expect(date_input(app)).to_have_value(today().isoformat())
    expect(button(app, "Speichern")).to_be_visible()


def test_weight_3_and_5_enter_today_with_comma_or_point(app: Page) -> None:
    open_weight(app)
    expect(date_input(app)).to_have_value(today().isoformat())
    expect(weight_input(app)).to_have_value("")

    enter(app, "82,45")

    expect(history(app)).to_contain_text([re.compile(f"{german(today())}\\s+82,45 kg")])
    expect(weight_input(app)).to_have_value("")
    expect(chart(app)).to_have_accessible_name(values_text("82,45"))  # WEIGHT-11

    date_input(app).fill((today() - timedelta(days=1)).isoformat())
    enter(app, "80.5")
    expect(history(app)).to_have_count(2)
    expect(history(app).nth(1)).to_contain_text("80,5 kg")


def test_weight_4_question_before_a_value_is_replaced(app: Page) -> None:
    store(app, 82.4)
    open_weight(app)

    enter(app, "81,9")
    expect(dialog(app)).to_contain_text(values_text("82,4", "81,9"))
    answer(app, "Nein")
    expect(weight_input(app)).to_have_value("81,9")
    expect(history(app)).to_contain_text(["82,4 kg"])
    assert stored(app) == [82.4]

    button(app, "Speichern").click()
    answer(app, "Ersetzen")
    expect(history(app)).to_contain_text(["81,9 kg"])
    expect(history(app)).to_have_count(1)
    expect(chart(app)).to_have_accessible_name(values_text("81,9"))

    with app.expect_response("**/body-weights") as same:
        enter(app, "81,9")
    assert same.value.ok
    expect(dialog(app)).to_be_hidden()


def test_weight_4_early_tap_replaces_nothing(app: Page) -> None:
    store(app, 82.4)
    open_weight(app)
    weight_input(app).fill("81,9")
    keep_what_appears_new(app)
    button(app, "Speichern").click()
    replace = dialog(app).get_by_role("button", name="Ersetzen")
    expect(replace).to_be_visible()
    assert held_timers(app) == 1

    tap_at_once(app, replace)

    expect(dialog(app)).to_be_visible()
    assert stored(app) == [82.4]


def test_weight_4_another_value_meanwhile_is_asked_about_again(app: Page) -> None:
    store(app, 82.4)
    open_weight(app)
    enter(app, "81,9")
    expect(dialog(app)).to_contain_text(values_text("82,4", "81,9"))
    body = {"date": today().isoformat(), "weight": 83, "replaces": 82.4}
    assert app.request.post(URL, data=body).ok  # from another device

    answer(app, "Ersetzen")

    expect(dialog(app)).to_contain_text(values_text("83", "81,9"))
    assert stored(app) == [83]
    answer(app, "Ersetzen")
    expect(history(app)).to_contain_text(["81,9 kg"])


def test_weight_4_lost_answer_and_double_tap_store_once(app: Page) -> None:
    open_weight(app)
    weight_input(app).fill("82,4")

    def lose_the_answer(route: Route) -> None:
        route.fetch()  # the server saves it
        route.abort()

    app.route("**/body-weights", lose_the_answer, times=1)
    button(app, "Speichern").click()
    expect(app.locator("#weight-form").get_by_role("alert")).to_contain_text(
        "Keine Verbindung"
    )
    expect(weight_input(app)).to_have_value("82,4")

    button(app, "Speichern").dblclick()

    expect(weight_input(app)).to_have_value("")
    expect(dialog(app)).to_be_hidden()
    assert stored(app) == [82.4]


def test_weight_9_change_a_value_and_ask_for_a_taken_date(app: Page) -> None:
    store(app, 82.4)
    store(app, 80, 1)
    open_weight(app)

    history(app).nth(1).get_by_role("button", name="Ändern").click()
    expect(weight_input(app)).to_have_value("80")
    weight_input(app).fill("79,5")
    button(app, "Änderung speichern").click()
    expect(history(app).nth(1)).to_contain_text("79,5 kg")

    history(app).nth(1).get_by_role("button", name="Ändern").click()
    date_input(app).fill(today().isoformat())
    button(app, "Änderung speichern").click()
    expect(dialog(app)).to_contain_text(values_text("82,4", "79,5"))
    answer(app, "Nein")
    assert stored(app) == [82.4, 79.5]
    expect(app.locator("#weight-form fieldset")).to_be_enabled()
    button(app, "Änderung speichern").press("Enter")
    answer(app, "Ersetzen")

    expect(history(app)).to_have_count(1)
    expect(history(app)).to_contain_text([re.compile(f"{german(today())}\\s+79,5 kg")])


def test_weight_10_delete_asks_first(app: Page) -> None:
    store(app, 82.4)
    store(app, 80, 1)
    open_weight(app)
    delete = history(app).first.get_by_role("button", name="Löschen")

    delete.click()
    answer(app, "Abbrechen")
    expect(history(app)).to_have_count(2)
    delete.click()
    answer(app, "Löschen")

    expect(history(app)).to_contain_text(["80 kg"])
    expect(history(app)).to_have_count(1)
    expect(chart(app)).to_have_accessible_name(re.compile("Ein Tag.*80 kg"))


def test_weight_6_error_is_seen_when_the_other_tab_is_open(app: Page) -> None:
    open_weight(app)
    saving = hold(app, "**/body-weights", "POST")
    enter(app, "500")
    tab(app, "Training")

    saving[0].continue_()

    expect(
        app.get_by_text("Körpergewicht: Erlaubt sind 20 bis 400 kg.")
    ).to_be_visible()


def test_weight_10_deleting_the_edited_value_closes_its_form(app: Page) -> None:
    store(app, 82.4)
    open_weight(app)
    history(app).first.get_by_role("button", name="Ändern").click()
    weight_input(app).fill("83")  # also with input: there is nothing left to change

    history(app).first.get_by_role("button", name="Löschen").click()
    answer(app, "Löschen")

    expect(history(app)).to_have_count(0)
    expect(weight_input(app)).to_have_value("")
    expect(button(app, "Speichern")).to_be_visible()


def test_weight_11_and_progress_7_time_range_stays(app: Page) -> None:
    name = create(app, (1, 40))
    store(app, 90, 500)
    store(app, 82.4)
    exercise_select(app).select_option(label=name)
    tab(app, "Fortschritt")
    button(app, "3 Monate").click()

    exercise_select(app).select_option("weight")

    expect(chart(app)).to_have_accessible_name(re.compile("Ein Tag.*82,4 kg"))
    expect(button(app, "3 Monate")).to_have_attribute("aria-pressed", "true")


def test_weight_13_changed_elsewhere_while_changing_it_here(app: Page) -> None:
    store(app, 82.4)
    open_weight(app)
    history(app).first.get_by_role("button", name="Ändern").click()
    weight_input(app).fill("81")
    change_elsewhere(app, 80)
    # The list is loaded again, but the form was opened with 82,4 kg.
    app.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    expect(history(app)).to_contain_text(["80 kg"])

    button(app, "Änderung speichern").click()

    message = app.locator("#weight-form").get_by_role("alert")
    expect(message).to_contain_text("inzwischen geändert: 80 kg")
    expect(dialog(app)).to_be_hidden()
    expect(weight_input(app)).to_have_value("81")
    assert stored(app) == [80]
    expect(app.locator("#weight-form fieldset")).to_be_enabled()
    button(app, "Änderung speichern").press("Enter")
    expect(history(app)).to_contain_text(["81 kg"])


def test_weight_13_date_changed_elsewhere_is_kept(app: Page) -> None:
    store(app, 82.4)
    open_weight(app)
    history(app).first.get_by_role("button", name="Ändern").click()
    weight_input(app).fill("81")
    change_elsewhere(app, 82.4, days_ago=1)

    button(app, "Änderung speichern").click()
    message = app.locator("#weight-form").get_by_role("alert")
    expect(message).to_contain_text("inzwischen geändert")
    expect(app.locator("#weight-form fieldset")).to_be_enabled()
    button(app, "Änderung speichern").press("Enter")

    yesterday = german(today() - timedelta(days=1))
    expect(history(app)).to_contain_text([re.compile(f"{yesterday}\\s+81 kg")])
    expect(history(app)).to_have_count(1)


def test_weight_13_deleted_elsewhere_while_changing_it_here(app: Page) -> None:
    name = create(app, (1, 40))
    store(app, 82.4, 1)
    open_weight(app)
    history(app).first.get_by_role("button", name="Ändern").click()
    weight_input(app).fill("81")
    [entry] = app.request.get(URL).json()
    assert app.request.delete(f"{URL}/{entry['id']}", data=shown(entry)).ok

    button(app, "Änderung speichern").click()

    expect(app.get_by_text("Diesen Wert gibt es nicht mehr.")).to_be_visible()
    expect(history(app)).to_have_count(0)
    expect(weight_input(app)).to_have_value("81")
    yesterday = today() - timedelta(days=1)
    expect(date_input(app)).to_have_value(yesterday.isoformat())
    exercise_select(app).select_option(label=name)  # still unsaved input
    answer(app, "Nein")
    button(app, "Speichern").click()
    expect(history(app)).to_contain_text([re.compile(f"{german(yesterday)}\\s+81 kg")])


def test_weight_13_double_tap_saves_over_nothing_unread(app: Page) -> None:
    store(app, 82.4)
    open_weight(app)
    history(app).first.get_by_role("button", name="Ändern").click()
    weight_input(app).fill("81")
    change_elsewhere(app, 80)
    save = button(app, "Änderung speichern")
    message = app.locator("#weight-form").get_by_role("alert")
    save.click()
    expect(message).to_contain_text("80 kg")
    expect(save).to_be_enabled()  # the first message has been there long enough
    change_elsewhere(app, 79)  # once more, while the first message is read
    keep_what_appears_new(app)

    tap_at_once(app, save)
    expect(message).to_contain_text("79 kg")
    assert held_timers(app) == 1
    tap_at_once(app, save)  # the second tap of a double tap

    expect(message).to_contain_text("79 kg")
    assert stored(app) == [79]
    save.press("Enter")  # the keyboard keeps working
    expect(history(app)).to_contain_text(["81 kg"])


def test_weight_13_changed_elsewhere_before_deleting_it_here(app: Page) -> None:
    store(app, 82.4)
    open_weight(app)
    delete = history(app).first.get_by_role("button", name="Löschen")
    expect(delete).to_be_visible()
    change_elsewhere(app, 80, days_ago=1)

    delete.click()
    answer(app, "Löschen")

    expect(app.get_by_text("inzwischen geändert: 80 kg")).to_be_visible()
    yesterday = german(today() - timedelta(days=1))
    expect(history(app)).to_contain_text([re.compile(f"{yesterday}\\s+80 kg")])
    assert stored(app) == [80]
    delete.click()
    answer(app, "Löschen")
    expect(history(app)).to_have_count(0)


def test_weight_11_ranges_and_reading_a_point(app: Page) -> None:
    store(app, 90, 500)
    store(app, 82.4)
    open_weight(app)
    expect(chart(app)).to_have_accessible_name(re.compile("2 Tage.*90 kg.*82,4 kg"))

    tap(app, 0.9)
    expect(reading(app)).to_have_text(f"{german(today())}: 82,4 kg")
    button(app, "3 Monate").click()
    expect(chart(app)).to_have_accessible_name(re.compile("Ein Tag.*82,4 kg"))

    history(app).first.get_by_role("button", name="Löschen").click()
    answer(app, "Löschen")
    expect(app.get_by_text("Kein Körpergewicht in diesem Zeitraum.")).to_be_visible()


def test_weight_11_history_after_a_save_with_a_lost_reload(app: Page) -> None:
    store(app, 80, 1)
    open_weight(app)
    expect(history(app)).to_have_count(1)

    def lose_the_list(route: Route) -> None:
        if route.request.method == "GET":
            route.abort()
        else:
            route.continue_()

    app.route("**/body-weights", lose_the_list)
    enter(app, "82,4")

    # Not the old history without a word.
    expect(app.locator("#panel-progress")).to_contain_text("Laden fehlgeschlagen.")
    app.unroute("**/body-weights")
    button(app, "Erneut laden").click()
    expect(history(app)).to_have_count(2)


def test_weight_12_unsaved_input_is_protected(app: Page) -> None:
    name = create(app, (1, 40))
    store(app, 80, 1)
    open_weight(app)
    weight_input(app).fill("82")

    tab(app, "Training")  # never asks
    exercise_select(app).select_option(label=name)  # hides nothing of this form
    expect(dialog(app)).to_be_hidden()
    tab(app, "Fortschritt")
    exercise_select(app).select_option("weight")
    expect(weight_input(app)).to_have_value("82")

    history(app).first.get_by_role("button", name="Ändern").click()
    answer(app, "Nein")
    expect(weight_input(app)).to_have_value("82")
    exercise_select(app).select_option(label=name)
    answer(app, "Nein")
    expect(exercise_select(app)).to_have_value("weight")
    expect(weight_input(app)).to_have_value("82")

    exercise_select(app).select_option(label=name)
    answer(app, "Verwerfen")
    expect(chart(app)).to_have_accessible_name(re.compile(name))
    exercise_select(app).select_option("weight")
    expect(weight_input(app)).to_have_value("")
    exercise_select(app).select_option(label=name)  # nothing typed: no question
    expect(chart(app)).to_have_accessible_name(re.compile(name))
    expect(dialog(app)).to_be_hidden()


def test_weight_12_a_new_question_is_not_answered_by_the_one_before(
    app: Page,
) -> None:
    name = create(app, (1, 40))
    open_weight(app)
    weight_input(app).fill("82")

    # "Nein", and the same question again before the browser has reported that
    # the first dialog is closed.
    exercise_select(app).evaluate(
        """(select, name) => {
            const id = [...select.options].find((o) => o.text === name).value;
            const choose = () => {
                select.value = id;
                select.dispatchEvent(new Event('change', { bubbles: true }));
            };
            choose();
            document.querySelector('dialog [value=no]').click();
            choose();
        }""",
        name,
    )
    answer(app, "Verwerfen")

    expect(chart(app)).to_have_accessible_name(re.compile(name))


@pytest.mark.parametrize("typed", [True, False])
def test_weight_12_input_started_before_midnight(app: Page, typed: bool) -> None:
    later = [0]  # milliseconds that the server's clock is ahead

    def set_server_time(route: Route) -> None:
        response = route.fetch()
        time = int(response.headers["x-server-time"]) + later[0]
        headers = {**response.headers, "x-server-time": str(time)}
        route.fulfill(response=response, headers=headers)

    app.route("**/body-weights", set_server_time)
    open_weight(app)
    expect(date_input(app)).to_have_value(today().isoformat())
    if typed:
        weight_input(app).fill("82")

    later[0] = 24 * 60 * 60 * 1000
    # The phone wakes up on the next day and learns the time.
    with app.expect_response("**/body-weights") as woken:
        app.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    woken.value.finished()
    app.evaluate("new Promise((resolve) => setTimeout(resolve, 100))")

    day = today() if typed else today() + timedelta(days=1)
    expect(date_input(app)).to_have_value(day.isoformat())
    if typed:
        app.unroute("**/body-weights")
        button(app, "Speichern").click()
        expect(history(app)).to_contain_text([german(today())])


def test_weight_12_save_and_leave_at_once(app: Page) -> None:
    open_weight(app)
    saving = hold(app, "**/body-weights", "POST")
    enter(app, "82,4")
    tab(app, "Training")
    tab(app, "Fortschritt")
    expect(app.get_by_text("Lädt …")).to_be_visible()

    saving[0].continue_()

    expect(history(app)).to_contain_text(["82,4 kg"])
    expect(chart(app)).to_have_accessible_name(values_text("82,4"))


def test_weight_12_no_sideways_scroll_in_dark_mode(
    app: Page, device: str | None
) -> None:
    if not (device or "").startswith("iPhone"):
        pytest.skip("only in iPhone size")
    app.set_viewport_size({"width": 375, "height": 550})
    app.emulate_media(color_scheme="dark")
    store(app, 399.99, 400)
    open_weight(app)
    enter(app, "399,95")
    history(app).first.get_by_role("button", name="Ändern").click()
    expect(history(app)).to_have_count(2)

    assert app.evaluate("document.documentElement.scrollWidth") <= 375
