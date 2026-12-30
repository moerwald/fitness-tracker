"""Browser tests against a running app (PIPELINE-9), see README.md.

They add and delete exercises, so never point them at your real data.
"""

import pytest


@pytest.fixture(scope="session")
def base_url(base_url):
    return base_url or "http://127.0.0.1:8000"


@pytest.fixture
def app(page):
    page.goto("/")
    return page
