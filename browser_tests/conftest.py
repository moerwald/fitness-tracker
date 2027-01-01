"""Browser tests against a running app (PIPELINE-9), see README.md.

They add and delete exercises, so they only run against the test apps of
ci/container.py, which have their own ports and data.
"""

import subprocess

import pytest
from playwright.sync_api import Page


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


@pytest.fixture
def app(page: Page) -> Page:
    page.goto("/")
    return page
