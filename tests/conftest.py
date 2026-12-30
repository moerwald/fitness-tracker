from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from fitness_tracker.app import create_app


class Clock:
    def __init__(self):
        # Wednesday noon UTC, so UTC and Berlin agree on the day.
        self.now = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def db_path(tmp_path):
    return tmp_path / "test.db"


@pytest.fixture
def client(db_path, clock):
    app = create_app(db_path=db_path, clock=clock)
    with TestClient(app, base_url="http://127.0.0.1") as test_client:
        yield test_client
