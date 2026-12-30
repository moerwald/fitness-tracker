from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from helpers import Clock

from fitness_tracker.app import create_app


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "test.db"


@pytest.fixture
def client(db_path: Path, clock: Clock) -> Iterator[TestClient]:
    app = create_app(db_path=db_path, clock=clock)
    with TestClient(app, base_url="http://127.0.0.1") as test_client:
        yield test_client
