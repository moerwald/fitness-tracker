"""Specifications 0005 and 0010: what the page does for the login and for
changing the password. The server's part is in tests/test_login.py.

Only the tests of LOGIN-6 and LOGIN-16 log out all devices. The others log in for
themselves, or only forget their own cookie.
"""

import uuid
from contextlib import suppress
from time import monotonic

import pytest
from playwright.sync_api import (
    Cookie,
    Error,
    Locator,
    Page,
    Request,
    Route,
    expect,
)

from browser_tests.test_body_weight import (
    answer,
    dialog,
    open_weight,
    weight_input,
)
from browser_tests.test_progress import button, chart, create, hold, tab
from ci.container import TEST_PASSPHRASE


def password(page: Page) -> Locator:
    return page.get_by_label("Passwort", exact=True)


def log_in(page: Page, entered: str = TEST_PASSPHRASE) -> None:
    password(page).fill(entered)
    button(page, "Anmelden").click()


def from_menu(page: Page, action: str) -> None:
    """Taps "Menü" and then one of what it shows (LOGIN-13)."""
    button(page, "Menü").click()
    button(page, action).click()


def sets(page: Page) -> Locator:
    """The weight of each set of the workout."""
    return page.get_by_label("Gewicht (kg)", exact=True)


def select_new_exercise(page: Page) -> str:
    """With one workout of 40 kg."""
    name = create(page, (1, 40))
    page.get_by_role("combobox", name="Übung", exact=True).select_option(label=name)
    expect(sets(page)).to_have_value("40")
    return name


def stored_exercise(page: Page, base_url: str) -> str:
    """Made by another device, before this page has logged in."""
    browser = page.context.browser
    assert browser
    context = browser.new_context(base_url=base_url)
    assert context.request.post("/api/login", data={"password": TEST_PASSPHRASE}).ok
    name = f"Vorhanden {uuid.uuid4().hex[:8]}"
    assert context.request.post("/api/exercises", data={"name": name}).ok
    context.close()
    return name


def test_login_1_and_2_only_the_password_is_asked_for(
    page: Page, base_url: str
) -> None:
    name = stored_exercise(page, base_url)
    waiting = hold(page, "**/api/exercises")
    page.goto("/")
    # Nothing of the app before the server has answered.
    expect(page.get_by_role("heading", name="Fitness-Tracker")).to_be_visible()
    expect(page.get_by_role("tab")).to_have_count(0)
    waiting[0].continue_()
    page.unroute("**/api/exercises")

    expect(password(page)).to_have_attribute("autocomplete", "current-password")
    expect(password(page)).to_have_attribute("type", "password")
    expect(password(page)).to_be_focused()
    # All that can be used: the field and the button.
    expect(page.locator("input:visible:not([name=username])")).to_have_count(1)
    expect(page.get_by_role("button")).to_have_text(["Anmelden"])
    expect(page.get_by_role("tab")).to_have_count(0)
    expect(page.get_by_role("combobox")).to_have_count(0)

    log_in(page, "falsches Passwort")
    expect(page.get_by_role("alert")).to_have_text("Das Passwort ist falsch.")
    expect(password(page)).to_have_value("")
    expect(page.get_by_role("tab")).to_have_count(0)

    # Without a connection the password stays for the next try.
    page.route("**/api/login", lambda route: route.abort())
    log_in(page)
    expect(page.get_by_role("alert")).to_have_text("Keine Verbindung zum Server.")
    expect(password(page)).to_have_value(TEST_PASSPHRASE)
    page.unroute("**/api/login")

    button(page, "Anmelden").click()
    expect(page.get_by_role("tab", name="Training")).to_be_visible()
    expect(password(page)).to_be_hidden()
    # What is stored is loaded now.
    expect(page.locator("#panel-training option", has_text=name)).to_have_count(1)


def test_login_5_logging_out_asks_about_input_and_leaves_no_data(page: Page) -> None:
    page.goto("about:blank")
    page.goto("/")
    log_in(page)
    expect(page.get_by_role("tab", name="Training")).to_be_visible()
    name = select_new_exercise(page)
    # Input in the body weight only, which the other tab does not show.
    open_weight(page)
    weight_input(page).fill("81,5")
    tab(page, "Training")

    from_menu(page, "Abmelden")
    expect(dialog(page)).to_contain_text("verwerfen")
    answer(page, "Nein")
    open_weight(page)
    expect(weight_input(page)).to_have_value("81,5")
    weight_input(page).fill("")
    tab(page, "Training")

    # A name for a new exercise, and a changed name.
    page.get_by_label("Neue Übung").fill("Rudern")
    from_menu(page, "Abmelden")
    expect(dialog(page)).to_contain_text("verwerfen")
    answer(page, "Nein")
    page.get_by_label("Neue Übung").fill("")
    button(page, "Umbenennen").click()
    page.get_by_label("Neuer Name").fill(f"{name} eng")
    from_menu(page, "Abmelden")
    expect(dialog(page)).to_contain_text("verwerfen")
    answer(page, "Nein")
    button(page, "Abbrechen").click()

    # Input in the workout. Without a connection it stays, and the page says so.
    sets(page).fill("47,5")
    page.route("**/api/logout", lambda route: route.abort())
    from_menu(page, "Abmelden")
    answer(page, "Abmelden")
    expect(page.locator(".toast")).to_contain_text("Nicht abgemeldet.")
    expect(sets(page)).to_have_value("47,5")
    expect(password(page)).to_be_hidden()
    page.unroute("**/api/logout")

    from_menu(page, "Abmelden")
    expect(dialog(page)).to_contain_text("verwerfen")
    answer(page, "Abmelden")

    expect(password(page)).to_be_visible()
    expect(page.get_by_text(name)).to_have_count(0)
    page.go_back()
    expect(page.get_by_text(name)).to_have_count(0)
    page.go_forward()
    expect(password(page)).to_be_visible()
    expect(page.get_by_text(name)).to_have_count(0)


def test_login_5_a_page_from_memory_shows_no_data_after_logging_out(
    app: Page,
) -> None:
    name = select_new_exercise(app)
    app.evaluate("scrollTo(0, 200)")
    back = "new PageTransitionEvent('pageshow', { persisted: true })"
    slow = hold(app, "**/api/exercises")
    app.evaluate(f"window.dispatchEvent({back})")
    expect(app.get_by_role("tab")).to_have_count(0)  # hidden until the answer
    first_held(app, slow).continue_()
    app.wait_for_function("scrollY === 200")  # where the page was
    app.unroute("**/api/exercises")
    # Logged out meanwhile, as from another tab. Then "back" brings this page.
    app.context.clear_cookies()
    app.evaluate(f"window.dispatchEvent({back})")

    expect(password(app)).to_be_visible()
    expect(app.get_by_role("heading", name=f"Verlauf: {name}")).to_have_count(0)


def test_login_5_and_7_other_tabs_hide_their_data_at_once(page: Page) -> None:
    page.goto("/")
    log_in(page)
    expect(page.get_by_role("tab", name="Training")).to_be_visible()
    name = select_new_exercise(page)
    clean, typed = page.context.new_page(), page.context.new_page()
    for other in (clean, typed):
        other.goto(page.url)
        other.get_by_role("combobox", name="Übung", exact=True).select_option(
            label=name
        )
        expect(sets(other)).to_have_value("40")
    sets(typed).fill("47,5")

    from_menu(page, "Abmelden")

    for other in (clean, typed):
        expect(password(other)).to_be_visible()
        expect(other.get_by_role("heading", name=f"Verlauf: {name}")).to_have_count(0)
    # Nothing of the tab without input stays in the page.
    expect(clean.locator("option", has_text=name)).to_have_count(0)

    # Logged in again here: the tab with input opens when the user comes back.
    log_in(page)
    expect(page.get_by_role("tab", name="Training")).to_be_visible()
    typed.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    expect(sets(typed)).to_have_value("47,5")
    expect(password(typed)).to_be_hidden()


def first_held(page: Page, held: list[Route]) -> Route:
    """The request that hold() keeps back, as soon as it has been sent."""
    deadline = monotonic() + 10
    while not held:
        assert monotonic() < deadline, "the request has not been sent"
        page.evaluate("1")  # lets Playwright handle what has arrived meanwhile
    return held[0]


def watch(tab: Page) -> None:
    """From now on `window.shown` says whether the app has ever been shown, and
    `window.told` whether news of another tab has arrived."""
    tab.evaluate(
        """() => {
          const app = document.querySelector('[role=tab]');
          new MutationObserver(() => { window.shown ||= !app.closest('.hidden'); })
            .observe(document.body, { attributes: true, subtree: true });
          new BroadcastChannel('login').onmessage = () => { window.told = true; };
        }"""
    )


def wait_for_news(tab: Page) -> None:
    """Fails after 10 seconds without any. Asks by the clock, not by frames, which
    a tab in the background may not draw."""
    tab.wait_for_function("window.told", polling=50, timeout=10_000)


def own_login(page: Page) -> str:
    """For a test that logs out: the session that the other tests share stays.
    Returns the name of a new exercise."""
    page.goto("/")
    log_in(page)
    expect(page.get_by_role("tab", name="Training")).to_be_visible()
    return select_new_exercise(page)


def test_login_5_a_late_answer_does_not_show_a_tab_that_is_leaving(
    page: Page,
) -> None:
    own_login(page)
    other = page.context.new_page()
    loading = hold(other, "**/api/exercises")
    other.goto(page.url)
    late = first_held(other, loading)
    answered = late.fetch()  # now, while it is still logged in
    # "No content": the tab keeps its old page, as while the new one is on its way.
    other.route(page.url, lambda route: route.fulfill(status=204))
    ended: list[Request] = []
    other.on("requestfinished", ended.append)
    other.on("requestfailed", ended.append)
    watch(other)

    with other.expect_response(page.url):
        from_menu(page, "Abmelden")
    wait_for_news(other)
    # A browser may have cancelled the request because the tab is leaving.
    with suppress(Error):
        late.fulfill(response=answered)
    deadline = monotonic() + 10
    while late.request not in ended:
        assert monotonic() < deadline, "the held request has not ended"
        other.evaluate("1")
    # Asked after the held one has ended, so answered after the page has read it.
    other.evaluate("fetch('/api/exercises').then((answer) => answer.text())")

    assert not other.evaluate("window.shown")
    expect(other.get_by_role("tab")).to_have_count(0)


def tab_with_input(page: Page) -> Page:
    """Logs in, and opens a second tab of the same browser with unsaved input."""
    name = own_login(page)
    other = page.context.new_page()
    other.goto(page.url)
    other.get_by_role("combobox", name="Übung", exact=True).select_option(label=name)
    sets(other).fill("47,5")
    return other


RETURN = "document.dispatchEvent(new Event('visibilitychange'))"


def test_login_5_an_old_yes_does_not_open_a_tab_after_logging_out(page: Page) -> None:
    other = tab_with_input(page)
    from_menu(page, "Abmelden")
    expect(password(other)).to_be_visible()
    log_in(page)
    expect(page.get_by_role("tab", name="Training")).to_be_visible()
    watch(other)
    checking = hold(other, "**/api/exercises")
    other.evaluate(RETURN)
    check = first_held(other, checking)
    answered = check.fetch()  # yes, logged in

    from_menu(page, "Abmelden")
    wait_for_news(other)
    check.fulfill(response=answered)
    # A second check is answered after the first one.
    with other.expect_response("**/api/exercises"):
        other.evaluate(RETURN)

    assert not other.evaluate("window.shown")
    expect(password(other)).to_be_visible()


def test_login_7_a_save_refused_after_another_tab_logged_in(page: Page) -> None:
    other = tab_with_input(page)
    url = "**/api/exercises/*/workouts"
    saving = hold(other, url, "POST")
    button(other, "Training speichern").click()
    save = first_held(other, saving)
    from_menu(page, "Abmelden")
    expect(password(other)).to_be_visible()
    log_in(page)
    expect(page.get_by_role("tab", name="Training")).to_be_visible()
    other.evaluate(RETURN)
    expect(password(other)).to_be_hidden()

    refusal = {"message": "Bitte melde dich an.", "password_missing": False}
    with other.expect_response(url):  # it is sent once more
        save.fulfill(status=401, json=refusal)

    expect(other.get_by_role("article")).to_have_count(2)
    expect(password(other)).to_be_hidden()


def test_login_6_with_an_ended_login_it_says_that_nothing_happened(app: Page) -> None:
    select_new_exercise(app)
    other_tab = app.context.new_page()
    other_tab.goto(app.url)
    expect(other_tab.get_by_role("tab", name="Training")).to_be_visible()
    app.context.clear_cookies()
    from_menu(app, "Überall abmelden")
    answer(app, "Abmelden")

    # This device is logged out: also its other tabs hide their data.
    expect(password(other_tab)).to_be_visible()
    log_in(app)

    expect(app.locator(".toast")).to_have_text(
        "Die letzte Aktion wurde nicht ausgeführt."
    )


def test_login_6_logging_out_everywhere_is_confirmed_first(
    app: Page, stored_session: list[Cookie]
) -> None:
    other = app.context.browser
    assert other
    context = other.new_context(base_url=app.url)
    assert context.request.post("/api/login", data={"password": TEST_PASSPHRASE}).ok
    other_tab = app.context.new_page()
    other_tab.goto(app.url)
    expect(other_tab.get_by_role("tab", name="Training")).to_be_visible()
    try:
        from_menu(app, "Überall abmelden")
        expect(dialog(app)).to_contain_text("allen Geräten")
        answer(app, "Abbrechen")
        assert context.request.get("/api/exercises").ok

        from_menu(app, "Überall abmelden")
        answer(app, "Abmelden")

        expect(password(app)).to_be_visible()
        expect(password(other_tab)).to_be_visible()  # the tabs of this browser
        assert context.request.get("/api/exercises").status == 401
    finally:
        stored_session.clear()
        context.close()


def test_login_7_input_stays_when_the_login_has_ended(app: Page) -> None:
    name = select_new_exercise(app)
    open_weight(app)
    weight_input(app).fill("81,5")
    tab(app, "Training")
    sets(app).fill("47,5")
    app.get_by_label("Notiz (optional)").fill("schwer")

    app.context.clear_cookies()
    button(app, "Training speichern").click()

    expect(password(app)).to_be_visible()
    expect(password(app)).to_be_focused()
    expect(app.get_by_role("tab")).to_have_count(0)
    expect(app.get_by_role("heading", name=f"Verlauf: {name}")).to_have_count(0)
    log_in(app)

    expect(sets(app)).to_have_value("47,5")
    expect(app.get_by_label("Notiz (optional)")).to_have_value("schwer")
    expect(app.get_by_role("article")).to_have_count(1)  # nothing was saved
    button(app, "Training speichern").click()
    expect(app.get_by_role("article")).to_have_count(2)
    open_weight(app)
    expect(weight_input(app)).to_have_value("81,5")


def test_login_7_loading_asks_for_the_password_and_closes_a_question(
    app: Page,
) -> None:
    select_new_exercise(app)
    sets(app).fill("47,5")
    button(app, "Übung löschen").click()
    expect(dialog(app)).to_be_visible()
    app.evaluate("scrollTo(0, 200)")
    assert app.evaluate("scrollY") == 200

    app.context.clear_cookies()
    app.evaluate("document.dispatchEvent(new Event('visibilitychange'))")

    expect(password(app)).to_be_visible()
    expect(dialog(app)).to_be_hidden()
    slow = hold(app, "**/api/exercises")
    log_in(app)
    app.wait_for_function("scrollY === 200")  # where the page was
    # The user scrolls while it loads: the page does not jump back.
    app.evaluate("scrollTo(0, 50)")
    slow[0].continue_()
    expect(button(app, "Training speichern")).to_be_enabled()
    expect(sets(app)).to_have_value("47,5")
    expect(app.get_by_role("article")).to_have_count(1)
    assert app.evaluate("scrollY") == 50
    # Nothing that the user did was refused.
    expect(app.locator(".toast")).to_be_hidden()


def test_login_7_a_refusal_that_arrives_after_the_new_login(app: Page) -> None:
    """A request that was sent before, on a slow connection."""
    select_new_exercise(app)
    url = "**/api/exercises/*/progress"
    slow = hold(app, url)
    tab(app, "Fortschritt")
    expect(app.get_by_text("Lädt …")).to_be_visible()

    app.context.clear_cookies()
    # Back in the page: it asks again and is refused.
    app.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    log_in(app)
    expect(chart(app)).to_be_visible()

    refusal = {"message": "Bitte melde dich an.", "password_missing": False}
    with app.expect_request(url):  # it is sent once more
        slow[0].fulfill(status=401, json=refusal)
    expect(password(app)).to_be_hidden()
    expect(chart(app)).to_be_visible()


# Specification 0010


def test_login_13_the_menu_is_at_the_top_of_every_view(app: Page) -> None:
    select_new_exercise(app)
    menu = button(app, "Menü")
    title = app.get_by_role("heading", name="Fitness-Tracker")

    def at_the_top() -> None:
        button_box, title_box = menu.bounding_box(), title.bounding_box()
        tabs_box = app.get_by_role("tablist").bounding_box()
        assert button_box and title_box and tabs_box and app.viewport_size
        assert button_box["x"] > title_box["x"] + title_box["width"] / 2
        assert button_box["y"] + button_box["height"] <= tabs_box["y"]
        # The title line is as high as the title: 8 px of margin follow it.
        assert abs(title_box["y"] + title_box["height"] + 8 - tabs_box["y"]) < 1
        # Logging out is only in the menu.
        expect(app.get_by_role("button", name="abmelden")).to_have_count(0)

    at_the_top()
    tab(app, "Fortschritt")
    expect(chart(app)).to_be_visible()
    at_the_top()
    open_weight(app)
    at_the_top()

    menu.press("Enter")  # with the keyboard
    expect(dialog(app)).to_have_accessible_name("Menü")
    expect(dialog(app).get_by_role("button")).to_have_text(
        ["Passwort ändern", "Abmelden", "Überall abmelden", "Abbrechen"]
    )
    app.keyboard.press("Escape")
    expect(dialog(app)).to_be_hidden()
    expect(menu).to_be_focused()
    from_menu(app, "Abbrechen")
    expect(dialog(app)).to_be_hidden()
    expect(menu).to_be_focused()

    from_menu(app, "Passwort ändern")
    expect(dialog(app)).to_have_accessible_name("Passwort ändern")
    old = app.get_by_label("Altes Passwort")
    expect(old).to_be_focused()
    fields = dialog(app).locator("input:not([name=username])")
    expect(fields).to_have_count(3)
    for field, filled_in in zip(
        fields.all(), ["current-password", "new-password", "new-password"], strict=True
    ):
        expect(field).to_have_attribute("type", "password")
        expect(field).to_have_attribute("autocomplete", filled_in)
        field.fill("etwas Geheimes")
    app.keyboard.press("Escape")
    expect(dialog(app)).to_be_hidden()
    expect(menu).to_be_focused()
    from_menu(app, "Passwort ändern")
    for field in fields.all():
        expect(field).to_have_value("")


def kept(page: Page) -> Locator:
    return page.get_by_text(
        "Nicht gespeichert. Deine Eingaben sind nach dem Anmelden noch da."
    )


def test_login_14_and_15_the_login_page_says_what_is_kept_and_not_done(
    app: Page,
) -> None:
    select_new_exercise(app)
    said = app.locator(".toast")
    not_done = "Die letzte Aktion wurde nicht ausgeführt."

    # Nothing typed: only the action was not carried out.
    app.context.clear_cookies()
    button(app, "Löschen").click()
    answer(app, "Löschen")
    expect(password(app)).to_be_visible()
    expect(kept(app)).to_be_hidden()
    log_in(app)
    expect(said).to_have_text(not_done)
    expect(app.get_by_role("article")).to_have_count(1)

    sets(app).fill("47,5")
    app.context.clear_cookies()
    button(app, "Training speichern").click()
    expect(kept(app)).to_be_visible()
    expect(password(app)).to_have_accessible_description(kept(app).inner_text())
    line, field = kept(app).bounding_box(), password(app).bounding_box()
    assert line and field and line["y"] < field["y"]
    log_in(app)
    expect(said).to_have_text(not_done)
    expect(sets(app)).to_have_value("47,5")


def test_login_14_also_when_another_tab_has_logged_out(page: Page) -> None:
    other = tab_with_input(page)

    from_menu(page, "Abmelden")

    expect(kept(other)).to_be_visible()
    expect(password(page)).to_be_visible()
    expect(kept(page)).to_be_hidden()


NEW_PASSPHRASE = "also only for the test app"


def change(page: Page, old: str, new: str, again: str | None = None) -> None:
    page.get_by_label("Altes Passwort").fill(old)
    page.get_by_label("Neues Passwort", exact=True).fill(new)
    page.get_by_label("Neues Passwort wiederholen").fill(again or new)
    button(page, "Speichern").click()


def restore_passphrase(page: Page, base_url: str) -> None:
    """The other tests need it, also when this one fails half way."""
    browser = page.context.browser
    assert browser
    context = browser.new_context(base_url=base_url)
    entered = {"password": NEW_PASSPHRASE}
    if context.request.post("/api/login", data=entered).ok:
        body = {"old_password": NEW_PASSPHRASE, "new_password": TEST_PASSPHRASE}
        assert context.request.post("/api/password", data=body).ok
    context.close()


def test_login_16_the_password_is_changed_in_the_app(
    page: Page, base_url: str, stored_session: list[Cookie]
) -> None:
    other = tab_with_input(page)
    browser = page.context.browser
    assert browser
    elsewhere = browser.new_context(base_url=base_url)
    assert elsewhere.request.post("/api/login", data={"password": TEST_PASSPHRASE}).ok
    url = "**/api/exercises"
    refusal = {"message": "Bitte melde dich an.", "password_missing": False}
    said = dialog(page).get_by_role("alert")
    try:
        from_menu(page, "Passwort ändern")
        change(page, TEST_PASSPHRASE, NEW_PASSPHRASE, "ein anderes Passwort")
        expect(said).to_have_text("Die beiden neuen Passwörter sind verschieden.")
        change(page, TEST_PASSPHRASE, "zu kurz")
        expect(said).to_contain_text("mindestens 12 Zeichen")
        change(page, "falsches Passwort", NEW_PASSPHRASE)
        expect(said).to_have_text("Das alte Passwort ist falsch.")
        expect(password(page)).to_be_hidden()

        # The other tab of this browser: a request on its way is refused for the
        # old cookie. It arrives after the news of the change.
        checking = hold(other, url)
        other.evaluate(RETURN)
        check = first_held(other, checking)
        watch(other)
        change(page, TEST_PASSPHRASE, NEW_PASSPHRASE)
        expect(page.locator(".toast")).to_have_text("Passwort geändert.")
        expect(dialog(page)).to_be_hidden()
        expect(button(page, "Menü")).to_be_focused()
        assert elsewhere.request.get("/api/exercises").status == 401
        wait_for_news(other)
        with other.expect_request(url):  # it is sent once more
            check.fulfill(status=401, json=refusal)
        expect(password(other)).to_be_hidden()
        expect(sets(other)).to_have_value("47,5")

        # It arrives before the news: the tab is locked, and opens again.
        other.unroute(url)
        checking = hold(other, url)
        other.evaluate(RETURN)
        first_held(other, checking).fulfill(status=401, json=refusal)
        expect(password(other)).to_be_visible()
        from_menu(page, "Passwort ändern")
        change(page, NEW_PASSPHRASE, TEST_PASSPHRASE)
        expect(password(other)).to_be_hidden()
        expect(sets(other)).to_have_value("47,5")
    finally:
        restore_passphrase(page, base_url)
        stored_session.clear()
        elsewhere.close()


MAYBE = "Keine Antwort vom Server. Das Passwort ist vielleicht schon geändert."


def test_login_17_and_18_a_change_that_has_to_wait_or_gets_no_answer(
    app: Page,
) -> None:
    select_new_exercise(app)
    url = "**/api/password"
    said = dialog(app).get_by_role("alert")
    wait = "Zu viele falsche Passwörter. Bitte noch 1 Minute warten."
    # Not a real waiting time: it would lock out the other tests.
    app.route(url, lambda route: route.fulfill(status=429, json={"message": wait}))
    from_menu(app, "Passwort ändern")
    change(app, TEST_PASSPHRASE, NEW_PASSPHRASE)
    expect(said).to_have_text(wait)
    expect(password(app)).to_be_hidden()

    app.unroute(url)
    app.route(url, lambda route: route.abort())
    button(app, "Speichern").click()
    expect(said).to_have_text(MAYBE)

    # It was changed, and this device still has the old cookie. Tried again, also
    # in a window that has been opened again: nothing says that it has failed.
    app.unroute(url)
    app.keyboard.press("Escape")
    app.context.clear_cookies()
    from_menu(app, "Passwort ändern")
    change(app, TEST_PASSPHRASE, NEW_PASSPHRASE)
    expect(app.get_by_role("alert")).to_have_text(MAYBE)
    expect(password(app)).to_be_visible()
    expect(dialog(app)).to_be_hidden()
    expect(kept(app)).to_be_hidden()  # typed passwords are no unsaved input
    log_in(app)
    expect(app.get_by_role("tab", name="Training")).to_be_visible()
    expect(app.locator(".toast")).to_be_hidden()

    # A first try that is refused has not been carried out (LOGIN-15).
    app.context.clear_cookies()
    from_menu(app, "Passwort ändern")
    expect(app.get_by_label("Altes Passwort")).to_have_value("")
    change(app, TEST_PASSPHRASE, NEW_PASSPHRASE)
    expect(password(app)).to_be_visible()
    expect(app.get_by_role("alert")).to_be_hidden()
    log_in(app)
    expect(app.locator(".toast")).to_have_text(
        "Die letzte Aktion wurde nicht ausgeführt."
    )


def start_a_change(page: Page) -> Route:
    """Saves a new password, and keeps the request back. The tests answer it
    themselves, so the password of the test app stays."""
    held = hold(page, "**/api/password", "POST")
    from_menu(page, "Passwort ändern")
    change(page, TEST_PASSPHRASE, NEW_PASSPHRASE)
    return first_held(page, held)


def said_changed(page: Page) -> Locator:
    return page.get_by_role("status").filter(has_text="Passwort geändert.")


def test_login_16_the_window_is_closed_while_the_change_runs(app: Page) -> None:
    select_new_exercise(app)
    url = "**/api/exercises/*/progress"
    refusal = {"message": "Bitte melde dich an.", "password_missing": False}

    # A request from before the change is refused after it: it is sent once more.
    loading = hold(app, url)
    request = start_a_change(app)
    app.keyboard.press("Escape")
    expect(dialog(app)).to_be_hidden()
    app.get_by_role("tab", name="Fortschritt").click()
    late = first_held(app, loading)
    request.fulfill(status=204)
    expect(said_changed(app)).to_be_visible()
    with app.expect_request(url):
        late.fulfill(status=401, json=refusal)
    expect(chart(app)).to_be_visible()
    expect(password(app)).to_be_hidden()

    # Refused during the change: the page is locked, and opens again after it.
    tab(app, "Training")
    loading = hold(app, url)
    request = start_a_change(app)
    app.keyboard.press("Escape")
    app.get_by_role("tab", name="Fortschritt").click()
    first_held(app, loading).fulfill(status=401, json=refusal)
    expect(password(app)).to_be_visible()
    request.fulfill(status=204)
    expect(password(app)).to_be_hidden()
    expect(said_changed(app)).to_be_visible()

    # Closed, and then the login ends: without a session the page stays locked.
    tab(app, "Training")
    request = start_a_change(app)
    button(app, "Abbrechen").click()
    app.context.clear_cookies()
    app.get_by_role("tab", name="Fortschritt").click()  # its request is refused
    expect(password(app)).to_be_visible()
    watch(app)
    with app.expect_response("**/api/exercises"):  # the server is asked
        request.fulfill(status=204)
    expect(said_changed(app)).to_be_visible()
    assert not app.evaluate("window.shown")
    expect(password(app)).to_be_visible()
    expect(app.get_by_role("tab")).to_have_count(0)
    log_in(app)
    expect(app.locator(".toast")).to_have_text("Passwort geändert.")


def refused_as_for_an_old_cookie(route: Route) -> None:
    refusal = {"message": "Bitte melde dich an.", "password_missing": False}
    route.fulfill(status=401, json=refusal)


def log_out_in(other: Page, action: str) -> None:
    from_menu(other, action)
    if action == "Überall abmelden":
        answer(other, "Abmelden")


@pytest.mark.parametrize(
    ("action", "path", "while_running"),
    [
        ("Abmelden", "**/api/logout", True),
        ("Überall abmelden", "**/api/logout-all", False),
    ],
)
def test_login_5_logging_out_in_another_tab_during_a_change(
    page: Page, base_url: str, action: str, path: str, while_running: bool
) -> None:
    own_login(page)
    cookies = page.context.cookies()
    other = page.context.new_page()
    other.goto(page.url)
    expect(other.get_by_role("tab", name="Training")).to_be_visible()
    # The server has changed the password, and this tab has the old cookie.
    other.route(path, refused_as_for_an_old_cookie)
    request = start_a_change(page)

    if while_running:
        # The other tab is loaded anew, and shows data: the mock ended nothing.
        with other.expect_response("**/api/exercises"):
            log_out_in(other, action)
        expect(other.get_by_role("tab", name="Training")).to_be_visible()
        expect(password(page)).to_be_visible()
        # Back in this tab before the answer: the server would still say yes.
        watch(page)
        page.evaluate(RETURN)
        page.evaluate("fetch('/api/exercises').then((answer) => answer.text())")
        assert not page.evaluate("window.shown")
        with page.expect_event("load"):  # logged out, and loaded anew
            request.fulfill(status=204)
        expect(said_changed(page)).to_be_visible()
    else:
        request.fulfill(status=204)
        expect(said_changed(page)).to_be_visible()
        with page.expect_event("load"):
            log_out_in(other, action)

    for tab_of_it in (page, other):
        expect(password(tab_of_it)).to_be_visible()
        expect(tab_of_it.get_by_role("tab")).to_have_count(0)
    # Ended in the server too: a copy of the cookie is worth nothing.
    browser = page.context.browser
    assert browser
    copy = browser.new_context(base_url=base_url)
    copy.add_cookies(cookies)  # type: ignore[arg-type]
    assert copy.request.get("/api/exercises").status == 401
    copy.close()


def test_login_5_a_logout_after_a_change_that_cannot_be_confirmed(page: Page) -> None:
    typed = tab_with_input(page)
    other = page.context.new_page()
    other.goto(page.url)
    expect(other.get_by_role("tab", name="Training")).to_be_visible()
    other.route("**/api/logout-all", refused_as_for_an_old_cookie)
    page.route("**/api/logout", lambda route: route.abort())
    request = start_a_change(page)
    log_out_in(other, "Überall abmelden")
    expect(password(page)).to_be_visible()

    request.fulfill(status=204)

    for tab_of_it in (page, typed, other):
        expect(tab_of_it.get_by_role("alert")).to_have_text(
            "Das Abmelden ist nicht bestätigt."
        )
        expect(password(tab_of_it)).to_be_visible()
        expect(tab_of_it.get_by_role("tab")).to_have_count(0)


def test_login_9_the_page_says_that_a_password_must_be_set(page: Page) -> None:
    said = "Auf dem Server muss zuerst ein Passwort gesetzt werden."
    body = {"message": said, "password_missing": True}
    page.route("**/api/**", lambda route: route.fulfill(status=401, json=body))

    page.goto("/")

    expect(page.get_by_role("alert")).to_have_text(said)
    expect(password(page)).to_be_hidden()
    expect(page.get_by_role("tab")).to_have_count(0)
    expect(page.get_by_role("button")).to_have_text(["Erneut laden"])
