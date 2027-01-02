"""Specification 0013: the menu at the top. What its entries then do is also
tested in test_login.py, which opens each of them through the menu.
"""

import zlib
from itertools import pairwise

import pytest
from playwright.sync_api import FloatRect, Locator, Page, expect

from browser_tests.helpers import (
    answer,
    button,
    create,
    dialog,
    exercise_select,
    held_timers,
    keep_what_appears_new,
    tap_at_once,
)

ENTRIES = ["Passwort ändern", "Abmelden", "Überall abmelden"]


def symbol(page: Page) -> Locator:
    return button(page, "Menü")


def menu(page: Page) -> Locator:
    return page.get_by_role("dialog", name="Menü")


def open_menu(page: Page) -> None:
    """Waits until the list can be tapped."""
    symbol(page).click()
    expect(button(page, "Passwort ändern")).to_be_enabled()


def box(target: Locator) -> FloatRect:
    found = target.bounding_box()
    assert found is not None
    return found


def middle(target: Locator) -> tuple[float, float]:
    found = box(target)
    return found["x"] + found["width"] / 2, found["y"] + found["height"] / 2


def tap_point(page: Page, x: float, y: float) -> None:
    """With the finger where the device has a touch screen."""
    if page.evaluate("navigator.maxTouchPoints > 0"):
        page.touchscreen.tap(x, y)
    else:
        page.mouse.click(x, y)


def new_exercise(page: Page) -> None:
    """Selected, so that the page has buttons below the title."""
    name = create(page, (1, 40))
    exercise_select(page).select_option(label=name)
    expect(button(page, "Umbenennen")).to_be_visible()


def keep_logged_in(page: Page) -> None:
    """With input, "Abmelden" asks first: a failure that presses it does not end
    the login that the tests share."""
    page.get_by_label("Neue Übung").fill("Rudern")


def brightness(page: Page) -> int:
    """Of one point of the background at the left edge."""
    size = page.viewport_size
    assert size
    clip: FloatRect = {"x": 2, "y": size["height"] - 2, "width": 1, "height": 1}
    png = page.screenshot(clip=clip, scale="css", animations="disabled")
    # A PNG file: 8 bytes, then chunks of length, type, data and check sum. Of
    # one pixel, the colors follow the filter byte of the row as they are.
    at, data = 8, b""
    while at < len(png):
        length = int.from_bytes(png[at : at + 4])
        if png[at + 4 : at + 8] == b"IDAT":
            data += png[at + 8 : at + 8 + length]
        at += length + 12
    row = zlib.decompress(data)
    return sum(row[1:4])


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_menu_1_a_symbol_without_frame_and_word_in_every_view(
    app: Page, scheme: str
) -> None:
    app.emulate_media(color_scheme="dark" if scheme == "dark" else "light")
    new_exercise(app)
    title = app.get_by_role("heading", name="Fitness-Tracker")

    def at_the_top() -> None:
        # The name for a screen reader, and no visible word.
        expect(symbol(app)).to_have_accessible_name("Menü")
        expect(symbol(app)).to_have_text("")
        expect(symbol(app).locator("svg")).to_have_attribute("aria-hidden", "true")
        found, heading = box(symbol(app)), box(title)
        assert found["width"] >= 44 and found["height"] >= 44
        size = app.viewport_size
        assert size and found["x"] + found["width"] <= size["width"]
        assert found["x"] > size["width"] / 2
        # In the middle of the title line, which is as high as the title.
        assert abs(middle(symbol(app))[1] - middle(title)[1]) < 1
        tabs = box(app.get_by_role("tablist"))
        assert abs(heading["y"] + heading["height"] + 8 - tabs["y"]) < 1

    for view in ("Training", "Fortschritt", "Kalender"):
        app.get_by_role("tab", name=view).click()
        at_the_top()

    style = symbol(app).evaluate(
        """(button) => {
            const shown = getComputedStyle(button);
            const drawn = getComputedStyle(button.querySelector('svg'));
            return [shown.borderTopWidth, shown.backgroundColor, drawn.stroke,
                    getComputedStyle(document.body).color];
        }"""
    )
    border, background, lines, text = style
    assert (border, background) == ("0px", "rgba(0, 0, 0, 0)")
    assert lines == text  # follows light and dark
    assert text == ("rgb(236, 238, 242)" if scheme == "dark" else "rgb(22, 24, 29)")

    # The keyboard sees where it is.
    symbol(app).press("Enter")
    app.keyboard.press("Escape")
    expect(symbol(app)).to_be_focused()
    expect(symbol(app)).not_to_have_css("outline-style", "none")


# The list has followed the symbol, which moves when the window changes.
PLACED = """() => {
    const list = document.querySelector('.menu-list').getBoundingClientRect();
    const symbol = document.querySelector('.menu').getBoundingClientRect();
    const right = Math.min(symbol.right, document.documentElement.clientWidth - 12);
    return Math.abs(list.right - right) < 1;
}"""


def assert_below_and_on_the_screen(page: Page) -> None:
    size = page.viewport_size
    assert size
    symbol_box, listed = box(symbol(page)), box(menu(page))
    assert abs(listed["y"] - (symbol_box["y"] + symbol_box["height"])) < 1
    assert listed["x"] >= 0
    assert listed["x"] + listed["width"] <= size["width"]
    assert listed["y"] + listed["height"] <= size["height"]
    # At the right edge of the symbol, and not closer than 12 px to an edge of
    # the screen, also where the list is as wide as that leaves.
    right = min(symbol_box["x"] + symbol_box["width"], size["width"] - 12)
    right = max(right, 12 + listed["width"])
    assert abs(listed["x"] + listed["width"] - right) < 1


@pytest.mark.parametrize(
    "width, height", [(320, 568), (568, 320), (844, 390), (1280, 800)]
)
def test_menu_2_the_list_opens_below_the_symbol(
    app: Page, width: int, height: int
) -> None:
    app.set_viewport_size({"width": width, "height": height})
    open_menu(app)

    expect(menu(app).get_by_role("button")).to_have_text(ENTRIES)
    assert_below_and_on_the_screen(app)
    listed = box(menu(app))
    for name in ENTRIES:
        entry = button(app, name)
        # Easy to tap: as wide as the list, and the words at the left.
        assert box(entry)["width"] > listed["width"] - 12
        assert box(entry)["height"] >= 44
        expect(entry).to_have_css("text-align", "left")


def test_menu_2_the_list_stays_on_the_screen_when_it_is_turned_or_text_is_large(
    app: Page,
) -> None:
    app.set_viewport_size({"width": 390, "height": 750})
    open_menu(app)
    assert_below_and_on_the_screen(app)
    # Turned and narrowed while it is open.
    for width, height in ((750, 390), (320, 568), (1024, 700)):
        app.set_viewport_size({"width": width, "height": height})
        app.wait_for_function(PLACED)
        assert_below_and_on_the_screen(app)

    app.keyboard.press("Escape")
    app.set_viewport_size({"width": 320, "height": 568})
    app.evaluate("document.documentElement.style.fontSize = '200%'")
    open_menu(app)
    assert_below_and_on_the_screen(app)
    assert menu(app).evaluate("(list) => list.scrollWidth <= list.clientWidth")

    # Too low for all entries: the list ends on the screen and can be scrolled.
    app.set_viewport_size({"width": 568, "height": 240})
    app.wait_for_function(
        "document.querySelector('.menu-list').getBoundingClientRect().bottom"
        " <= innerHeight"
    )
    assert_below_and_on_the_screen(app)
    button(app, "Überall abmelden").scroll_into_view_if_needed()
    expect(button(app, "Überall abmelden")).to_be_in_viewport(ratio=1)


def test_menu_2_the_list_stays_on_the_page_when_zoomed(
    app: Page, browser_name: str
) -> None:
    if browser_name != "chromium":
        pytest.skip("Only Chromium can be zoomed from a test.")
    app.set_viewport_size({"width": 393, "height": 700})
    expect(symbol(app)).to_be_visible()
    zoom = app.context.new_cdp_session(app)
    zoom.send("Emulation.setPageScaleFactor", {"pageScaleFactor": 2})
    # With the keyboard, which moves the zoomed view to the symbol.
    symbol(app).press("Enter")
    expect(menu(app)).to_be_visible()
    assert app.evaluate("visualViewport.scale === 2 && visualViewport.offsetLeft > 0")

    # Places in the page, not in the zoomed view.
    right, symbol_right, width = app.evaluate(
        """() => [
            document.querySelector('.menu-list').getBoundingClientRect().right,
            document.querySelector('.menu').getBoundingClientRect().right,
            document.documentElement.clientWidth,
        ]"""
    )
    assert abs(right - min(symbol_right, width - 12)) < 1


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_menu_2_the_page_behind_gets_only_a_little_darker(
    app: Page, scheme: str
) -> None:
    app.emulate_media(color_scheme="dark" if scheme == "dark" else "light")
    new_exercise(app)
    before = brightness(app)

    open_menu(app)
    assert 0.75 * before < brightness(app) < 0.95 * before

    # Other windows are as dark as before.
    app.keyboard.press("Escape")
    button(app, "Übung löschen").click()
    expect(dialog(app)).to_be_visible()
    assert brightness(app) < 0.65 * before
    answer(app, "Abbrechen")


def test_menu_3_a_tap_beside_closes_and_presses_nothing_behind(app: Page) -> None:
    new_exercise(app)
    # A button of the page, and a tab, which are not under the list.
    behind = middle(button(app, "Umbenennen"))
    other_tab = middle(app.get_by_role("tab", name="Training"))
    for point in (behind, other_tab):
        open_menu(app)
        listed = box(menu(app))
        assert not (
            listed["x"] <= point[0] <= listed["x"] + listed["width"]
            and listed["y"] <= point[1] <= listed["y"] + listed["height"]
        )
        tap_point(app, *point)
        expect(menu(app)).to_be_hidden()
        expect(symbol(app)).to_be_focused()
        expect(app.get_by_label("Neuer Name")).to_have_count(0)
        expect(app.get_by_role("dialog")).to_have_count(0)

    # There the button really is.
    tap_point(app, *behind)
    expect(app.get_by_label("Neuer Name")).to_be_visible()


def test_menu_2_there_is_no_gap_between_the_entries(app: Page) -> None:
    open_menu(app)
    boxes = [box(button(app, name)) for name in ENTRIES]
    for above, below in pairwise(boxes):
        assert abs(above["y"] + above["height"] - below["y"]) < 0.1


def test_menu_3_a_tap_inside_the_list_does_not_close_it(app: Page) -> None:
    keep_logged_in(app)
    open_menu(app)
    listed = box(menu(app))
    height = listed["y"] + listed["height"] / 2
    # With the mouse, which hits the exact point: a phone may move the tap of a
    # finger there to the entry next to it.
    for point in (
        (listed["x"] + 0.5, height),  # the border
        (listed["x"] + 2, height),  # the padding
        (middle(menu(app))[0], listed["y"] + 2),  # above the first entry
    ):
        app.mouse.click(*point)
        expect(menu(app)).to_be_visible()


def test_menu_3_a_drag_between_the_list_and_beside_does_not_close_it(
    app: Page,
) -> None:
    keep_logged_in(app)
    open_menu(app)
    listed = box(menu(app))
    inside = (listed["x"] + 3, listed["y"] + listed["height"] / 2)
    entry = middle(button(app, "Abmelden"))
    beside = (10, listed["y"] + listed["height"] + 100)
    for start, end in ((inside, beside), (entry, beside), (beside, inside)):
        app.mouse.move(*start)
        app.mouse.down()
        app.mouse.move(*end)
        app.mouse.up()
        expect(menu(app)).to_be_visible()
    # A tap beside still closes it.
    tap_point(app, *beside)
    expect(menu(app)).to_be_hidden()


def test_menu_3_escape_closes_the_list_and_nothing_else_happens(app: Page) -> None:
    new_exercise(app)
    symbol(app).press("Enter")
    expect(menu(app)).to_be_visible()

    app.keyboard.press("Escape")

    expect(menu(app)).to_be_hidden()
    expect(symbol(app)).to_be_focused()
    expect(app.get_by_role("dialog")).to_have_count(0)


def test_menu_3_two_quick_taps_on_the_symbol_leave_the_list_open(app: Page) -> None:
    point = middle(symbol(app))
    app.mouse.dblclick(*point)
    expect(menu(app)).to_be_visible()
    app.keyboard.press("Escape")

    keep_what_appears_new(app)  # the reading time does not end
    tap_point(app, *point)
    tap_point(app, *point)
    assert held_timers(app) == 1
    expect(menu(app)).to_be_visible()
    # Where the second tap meets an entry, it does not press it. Not "Abmelden":
    # a failure would end the login that the tests share.
    for name in ("Passwort ändern", "Überall abmelden"):
        tap_at_once(app, button(app, name))
        expect(menu(app)).to_be_visible()
        expect(app.get_by_role("dialog")).to_have_count(1)
    # The keyboard always works.
    button(app, "Passwort ändern").press("Enter")
    expect(app.get_by_label("Altes Passwort")).to_be_visible()


def test_menu_4_the_entries_do_what_they_did(app: Page) -> None:
    open_menu(app)
    tap_point(app, *middle(button(app, "Passwort ändern")))
    expect(app.get_by_label("Altes Passwort")).to_be_focused()
    expect(menu(app)).to_be_hidden()
    app.keyboard.press("Escape")
    expect(symbol(app)).to_be_focused()

    # With input, so that logging out asks first.
    app.get_by_label("Neue Übung").fill("Rudern")
    open_menu(app)
    tap_point(app, *middle(button(app, "Abmelden")))
    expect(dialog(app)).to_contain_text("verwerfen und abmelden?")
    expect(menu(app)).to_be_hidden()
    answer(app, "Nein")

    open_menu(app)
    tap_point(app, *middle(button(app, "Überall abmelden")))
    expect(dialog(app)).to_contain_text("Auf allen Geräten abmelden?")
    expect(menu(app)).to_be_hidden()
    answer(app, "Abbrechen")
    expect(app.get_by_label("Neue Übung")).to_have_value("Rudern")


def test_menu_4_the_list_closes_when_the_login_ends(app: Page) -> None:
    open_menu(app)

    app.context.clear_cookies()
    app.evaluate("document.dispatchEvent(new Event('visibilitychange'))")

    password = app.get_by_label("Passwort", exact=True)
    expect(password).to_be_visible()
    expect(password).to_be_focused()
    expect(app.get_by_role("dialog")).to_have_count(0)
    expect(symbol(app)).to_be_hidden()
