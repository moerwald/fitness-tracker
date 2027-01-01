"""Browser tests against a running app (PIPELINE-9), see README.md.

They add and delete exercises, so they only run against the test app of
ci/container.py, which has its own port and data.
"""

import subprocess

import pytest
from playwright.sync_api import Cookie, Page

from ci.container import TEST_PASSPHRASE


@pytest.fixture(scope="session")
def base_url(base_url: str | None) -> str:
    """Only the address where Docker says that the test app is."""
    command = "docker compose -p fitness-tracker-check port app 8000"
    result = subprocess.run(command.split(), capture_output=True, text=True)
    test_app = f"http://{result.stdout.strip()}"
    if result.returncode or (base_url and base_url.rstrip("/") != test_app):
        pytest.exit(
            "Start the test app first: python3 ci/container.py start", returncode=1
        )
    return test_app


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
