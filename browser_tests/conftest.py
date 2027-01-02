"""Browser tests against a running app (PIPELINE-9), see README.md.

They add and delete exercises, so they only run against the test apps of
ci/container.py, which have their own ports and data.
"""

import subprocess

import pytest
from playwright.sync_api import Cookie, Page

from ci.container import TEST_PASSPHRASE

# So that a failed assert there shows its values, as in the test files.
pytest.register_assert_rewrite("browser_tests.helpers")


@pytest.fixture(scope="session")
def base_url(base_url: str | None) -> str:
    """Only an address where Docker says that a test app is.

    Without --base-url it is the first test app.
    """
    for project in ("fitness-tracker-check", "fitness-tracker-check-second"):
        command = f"docker compose -p {project} port app 8000"
        result = subprocess.run(command.split(), capture_output=True, text=True)
        test_app = f"http://{result.stdout.strip()}"
        found = not result.returncode
        if found and (not base_url or base_url.rstrip("/") == test_app):
            return test_app
    pytest.exit("Start the test app first: python3 ci/container.py start", returncode=1)


@pytest.fixture(scope="session")
def stored_session() -> list[Cookie]:
    """The cookie of one login, which the tests share: logging in takes a while.
    A test that logs out everywhere has to empty it."""
    return []


@pytest.fixture
def app(page: Page, stored_session: list[Cookie]) -> Page:
    """The app, logged in (0005)."""
    if stored_session:
        page.context.add_cookies(stored_session)  # type: ignore[arg-type]
    else:
        response = page.request.post("/api/login", data={"password": TEST_PASSPHRASE})
        assert response.ok, response.text()
        stored_session.extend(page.context.cookies())
    page.goto("/")
    return page
