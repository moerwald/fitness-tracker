"""Specification 0005: what the page does for the login. The server's part is in
tests/test_login.py.

Only the test of LOGIN-6 logs out all devices. The others log in for themselves,
or only forget their own cookie.
"""

import uuid
from contextlib import suppress
from time import monotonic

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
    return page.get_by_label("Passwort")


def log_in(page: Page, entered: str = TEST_PASSPHRASE) -> None:
    password(page).fill(entered)
    button(page, "Anmelden").click()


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

    button(page, "Abmelden").click()
    expect(dialog(page)).to_contain_text("verwerfen")
    answer(page, "Nein")
    open_weight(page)
    expect(weight_input(page)).to_have_value("81,5")
    weight_input(page).fill("")
    tab(page, "Training")

    # A name for a new exercise, and a changed name.
    page.get_by_label("Neue Übung").fill("Rudern")
    button(page, "Abmelden").click()
    expect(dialog(page)).to_contain_text("verwerfen")
    answer(page, "Nein")
    page.get_by_label("Neue Übung").fill("")
    button(page, "Umbenennen").click()
    page.get_by_label("Neuer Name").fill(f"{name} eng")
    button(page, "Abmelden").click()
    expect(dialog(page)).to_contain_text("verwerfen")
    answer(page, "Nein")
    button(page, "Abbrechen").click()

    # Input in the workout. Without a connection it stays, and the page says so.
    sets(page).fill("47,5")
    page.route("**/api/logout", lambda route: route.abort())
    button(page, "Abmelden").click()
    answer(page, "Abmelden")
    expect(page.locator(".toast")).to_contain_text("Nicht abgemeldet.")
    expect(sets(page)).to_have_value("47,5")
    expect(password(page)).to_be_hidden()
    page.unroute("**/api/logout")

    button(page, "Abmelden").click()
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

    button(page, "Abmelden").click()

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
    while not held:
        page.evaluate("1")  # lets Playwright handle what has arrived meanwhile
    return held[0]


def watch(tab: Page) -> None:
    """From now on `window.shown` says whether the app has ever been shown, and
    `window.told` waits for the news of another tab."""
    tab.evaluate(
        """() => {
          const app = document.querySelector('[role=tab]');
          new MutationObserver(() => { window.shown ||= !app.closest('.hidden'); })
            .observe(document.body, { attributes: true, subtree: true });
          window.told = new Promise((told) => {
            new BroadcastChannel('login').onmessage = () => told(true);
          });
        }"""
    )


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
        button(page, "Abmelden").click()
    other.evaluate("window.told")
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
    button(page, "Abmelden").click()
    expect(password(other)).to_be_visible()
    log_in(page)
    expect(page.get_by_role("tab", name="Training")).to_be_visible()
    watch(other)
    checking = hold(other, "**/api/exercises")
    other.evaluate(RETURN)
    check = first_held(other, checking)
    answered = check.fetch()  # yes, logged in

    button(page, "Abmelden").click()
    other.evaluate("window.told")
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
    button(page, "Abmelden").click()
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
    button(app, "Überall abmelden").click()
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
        button(app, "Überall abmelden").click()
        expect(dialog(app)).to_contain_text("allen Geräten")
        answer(app, "Abbrechen")
        assert context.request.get("/api/exercises").ok

        button(app, "Überall abmelden").click()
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


def test_login_9_the_page_says_that_a_password_must_be_set(page: Page) -> None:
    said = "Auf dem Server muss zuerst ein Passwort gesetzt werden."
    body = {"message": said, "password_missing": True}
    page.route("**/api/**", lambda route: route.fulfill(status=401, json=body))

    page.goto("/")

    expect(page.get_by_role("alert")).to_have_text(said)
    expect(password(page)).to_be_hidden()
    expect(page.get_by_role("tab")).to_have_count(0)
    expect(page.get_by_role("button")).to_have_text(["Erneut laden"])
