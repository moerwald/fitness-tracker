import sqlite3
import unicodedata
from typing import Annotated, Any

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from pydantic import BeforeValidator

from fitness_tracker.dependencies import Database, Id
from fitness_tracker.errors import ApiError, Error, read
from fitness_tracker.validation import InputModel, Model, is_text

MAX_NAME_LENGTH = 80


def _check_name(value: object) -> str:
    name = unicodedata.normalize("NFC", value).strip() if is_text(value) else ""
    # Control, format, separator and mark characters alone show nothing.
    if all(unicodedata.category(char)[0] in "CZM" for char in name):
        raise ValueError("Bitte einen Namen für die Übung eingeben.")
    if len(name) > MAX_NAME_LENGTH:
        raise ValueError(f"Der Name darf höchstens {MAX_NAME_LENGTH} Zeichen haben.")
    return name


class ExerciseIn(InputModel):
    name: Annotated[str, BeforeValidator(_check_name)]


class Exercise(Model):
    id: int
    name: str


class DuplicateError(Error):
    existing: Exercise


def _name_key(name: str) -> str:
    return unicodedata.normalize("NFC", name.casefold())


def require_exercise(conn: sqlite3.Connection, exercise_id: int) -> None:
    query = "SELECT 1 FROM exercise WHERE id = ?"
    if not conn.execute(query, (exercise_id,)).fetchone():
        raise ApiError("Diese Übung gibt es nicht mehr.", 404)


def _duplicate(conn: sqlite3.Connection, key: str) -> ApiError:
    query = "SELECT id, name FROM exercise WHERE name_key = ?"
    existing = Exercise.model_validate(dict(conn.execute(query, (key,)).fetchone()))
    message = f"Die Übung „{existing.name}“ gibt es schon."
    return ApiError(DuplicateError(message=message, existing=existing), 409)


# JSONResponse: FastAPI's default writes some numbers differently (1e-7).
router = APIRouter(default_response_class=JSONResponse)


@router.get("/api/exercises")
def list_exercises(database: Database) -> list[Exercise]:
    with database() as conn:
        query = "SELECT id, name FROM exercise ORDER BY name_key"
        # All rows before the first model: a row that a model refuses would
        # otherwise leave the query open, and its lock would block every save.
        rows = conn.execute(query).fetchall()
        return [Exercise.model_validate(dict(row)) for row in rows]


@router.post("/api/exercises", status_code=201)
def add_exercise(body: dict[Any, Any], database: Database) -> Exercise:
    name = read(ExerciseIn, body).name
    key = _name_key(name)
    with database() as conn:
        try:
            cursor = conn.execute(
                "INSERT INTO exercise (name, name_key) VALUES (?, ?)", (name, key)
            )
        except sqlite3.IntegrityError:
            raise _duplicate(conn, key) from None
        return Exercise.model_validate({"id": cursor.lastrowid, "name": name})


@router.put("/api/exercises/{exercise_id}")
def rename_exercise(
    exercise_id: Id, body: dict[Any, Any], database: Database
) -> Exercise:
    name = read(ExerciseIn, body).name
    key = _name_key(name)
    with database() as conn:
        require_exercise(conn, exercise_id)
        try:
            conn.execute(
                "UPDATE exercise SET name = ?, name_key = ? WHERE id = ?",
                (name, key, exercise_id),
            )
        except sqlite3.IntegrityError:
            raise _duplicate(conn, key) from None
        return Exercise(id=exercise_id, name=name)


@router.delete("/api/exercises/{exercise_id}", status_code=204)
def delete_exercise(exercise_id: Id, database: Database) -> None:
    with database() as conn:
        require_exercise(conn, exercise_id)
        conn.execute("DELETE FROM exercise WHERE id = ?", (exercise_id,))
