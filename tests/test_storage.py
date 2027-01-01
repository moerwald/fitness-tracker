import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from helpers import Clock, add_exercise, history, log, log_in

from fitness_tracker.app import create_app
from fitness_tracker.db import MIGRATIONS


def test_training_19_data_survives_a_restart(db_path: Path, clock: Clock) -> None:
    first = TestClient(create_app(db_path, clock), base_url="http://127.0.0.1")
    log_in(first, db_path)
    exercise = add_exercise(first)
    log(first, exercise, note="bleibt")

    second = TestClient(create_app(db_path, clock), base_url="http://127.0.0.1")
    second.cookies = first.cookies  # the same device, still logged in

    assert history(second, exercise)[0]["note"] == "bleibt"
    with sqlite3.connect(db_path) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == len(MIGRATIONS)


def test_training_20_newer_database_is_not_touched(db_path: Path) -> None:
    with sqlite3.connect(db_path) as conn:
        conn.execute("PRAGMA user_version = 999")
    before = db_path.read_bytes()

    with pytest.raises(RuntimeError):
        create_app(db_path)

    assert db_path.read_bytes() == before


def test_training_21_database_path_comes_from_the_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "neu" / "env.db"
    monkeypatch.setenv("FITNESS_TRACKER_DB", str(path))

    client = TestClient(create_app(), base_url="http://127.0.0.1")
    log_in(client, path)
    add_exercise(client)

    assert path.exists()


def test_training_12_database_itself_rejects_a_duplicate(
    client: TestClient, db_path: Path
) -> None:
    add_exercise(client, "Überzug")

    with sqlite3.connect(db_path) as conn, pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO exercise (name, name_key) VALUES ('x', 'überzug')")


def test_training_19_data_of_the_previous_version_is_kept(
    db_path: Path, clock: Clock
) -> None:
    """A database of schema version 1, before body weight (0003)."""
    with sqlite3.connect(db_path) as conn:
        for statement in MIGRATIONS[0]:
            conn.execute(statement)
        conn.execute("INSERT INTO exercise VALUES (1, 'Latzug', 'latzug')")
        conn.execute("INSERT INTO workout VALUES (1, 1, '2026-10-05', 'alt', NULL)")
        conn.execute("INSERT INTO workout_set VALUES (1, 0, 62.5, 15)")
        conn.execute("PRAGMA user_version = 1")

    client = TestClient(create_app(db_path, clock), base_url="http://127.0.0.1")
    log_in(client, db_path)

    assert history(client, {"id": 1}) == [
        {
            "id": 1,
            "date": "2026-10-05",
            "note": "alt",
            "sets": [{"weight": 62.5, "reps": 15}],
        }
    ]
