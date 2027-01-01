"""Specification 0005: what the page does for the login. The server's part is in
tests/test_login.py.

Only the test of LOGIN-6 logs out all devices. The others log in for themselves,
or only forget their own cookie.
"""

from playwright.sync_api import Cookie, Locator, Page, expect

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


def test_login_1_and_2_only_the_password_is_asked_for(page: Page) -> None:
    waiting = hold(page, "**/api/exercises")
    page.goto("/")
    # Nothing of the app before the server has answered.
    expect(page.get_by_role("heading", name="Fitness-Tracker")).to_be_visible()
    expect(page.get_by_role("tab")).to_have_count(0)
    waiting[0].continue_()
    page.unroute("**/api/exercises")

    expect(password(page)).to_have_attribute("autocomplete", "current-password")
    expect(password(page)).to_have_attribute("type", "password")
    # All that can be used: the field and the button.
    expect(page.locator("input:visible:not([name=username])")).to_have_count(1)
    expect(page.get_by_role("button")).to_have_text(["Anmelden"])
    expect(page.get_by_role("tab")).to_have_count(0)
    expect(page.get_by_role("combobox")).to_have_count(0)

    log_in(page, "falsches Passwort")
    expect(page.get_by_role("alert")).to_have_text("Das Passwort ist falsch.")
    expect(page.get_by_role("tab")).to_have_count(0)

    log_in(page)
    expect(page.get_by_role("tab", name="Training")).to_be_visible()
    expect(password(page)).to_be_hidden()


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

    # Input in the workout.
    sets(page).fill("47,5")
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
    # Logged out meanwhile, as from another tab. Then "back" brings this page.
    app.context.clear_cookies()
    back = "new PageTransitionEvent('pageshow', { persisted: true })"
    app.evaluate(f"window.dispatchEvent({back})")

    expect(password(app)).to_be_visible()
    expect(app.get_by_role("heading", name=f"Verlauf: {name}")).to_have_count(0)


def test_login_6_logging_out_everywhere_is_confirmed_first(
    app: Page, stored_session: list[Cookie]
) -> None:
    other = app.context.browser
    assert other
    context = other.new_context(base_url=app.url)
    assert context.request.post("/api/login", data={"password": TEST_PASSPHRASE}).ok
    try:
        button(app, "Überall abmelden").click()
        expect(dialog(app)).to_contain_text("allen Geräten")
        answer(app, "Abbrechen")
        assert context.request.get("/api/exercises").ok

        button(app, "Überall abmelden").click()
        answer(app, "Abmelden")

        expect(password(app)).to_be_visible()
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

    app.context.clear_cookies()
    app.evaluate("document.dispatchEvent(new Event('visibilitychange'))")

    expect(password(app)).to_be_visible()
    expect(dialog(app)).to_be_hidden()
    log_in(app)
    expect(sets(app)).to_have_value("47,5")
    expect(app.get_by_role("article")).to_have_count(1)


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
