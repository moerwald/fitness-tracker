import sqlite3
from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import FastAPI, Request
from fastapi import Path as PathParam
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException

from fitness_tracker import db, validation
from fitness_tracker.errors import ApiError

STATIC = Path(__file__).parent / "static"
TIME_ZONE = "Europe/Berlin"

# The upper limit is SQLite's largest integer.
Id = Annotated[int, PathParam(ge=1, le=2**63 - 1)]

HTTP_MESSAGES = {
    404: "Nicht gefunden.",
    405: "Diese Aktion ist nicht möglich.",
}
INVALID_REQUEST = "Die Anfrage ist ungültig."


def utc_now() -> datetime:
    return datetime.now(UTC)


def _require_exercise(conn: sqlite3.Connection, exercise_id: int) -> None:
    query = "SELECT 1 FROM exercise WHERE id = ?"
    if not conn.execute(query, (exercise_id,)).fetchone():
        raise ApiError("Diese Übung gibt es nicht mehr.", 404)


def _workout_not_found() -> ApiError:
    return ApiError("Dieses Training gibt es nicht mehr.", 404)


def _duplicate(conn: sqlite3.Connection, key: str) -> ApiError:
    query = "SELECT id, name FROM exercise WHERE name_key = ?"
    existing = dict(conn.execute(query, (key,)).fetchone())
    return ApiError(
        f"Die Übung „{existing['name']}“ gibt es schon.", 409, existing=existing
    )


def _history(conn: sqlite3.Connection, exercise_id: int) -> list[dict]:
    """All workouts of an exercise, newest day first, then logged last first."""
    rows = conn.execute(
        """
        SELECT workout.id, day, note, weight, reps
        FROM workout JOIN workout_set ON workout_id = workout.id
        WHERE exercise_id = ?
        ORDER BY day DESC, workout.id DESC, position
        """,
        (exercise_id,),
    )
    workouts: dict[int, dict] = {}
    for row in rows:
        workout = workouts.setdefault(
            row["id"],
            {"id": row["id"], "date": row["day"], "note": row["note"], "sets": []},
        )
        workout["sets"].append({"weight": row["weight"], "reps": row["reps"]})
    return list(workouts.values())


def _insert_sets(
    conn: sqlite3.Connection, workout_id: int, sets: list[tuple[float, int]]
) -> None:
    conn.executemany(
        "INSERT INTO workout_set (workout_id, position, weight, reps)"
        " VALUES (?, ?, ?, ?)",
        [(workout_id, position, *values) for position, values in enumerate(sets)],
    )


def create_app(
    db_path: Path | str | None = None, clock: Callable[[], datetime] = utc_now
) -> FastAPI:
    path = Path(db_path) if db_path else db.path_from_env()
    db.migrate(path)
    # The generated API docs are English and load scripts from other servers.
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    def today() -> date:
        return clock().astimezone(ZoneInfo(TIME_ZONE)).date()

    def parse_workout(body: dict) -> tuple[str, str, list[tuple[float, int]]]:
        return (
            validation.parse_day(body.get("date"), today()),
            validation.parse_note(body.get("note")),
            validation.parse_sets(body.get("sets")),
        )

    @app.exception_handler(ApiError)
    def api_error(request: Request, error: ApiError):
        return JSONResponse(error.body, error.status)

    @app.exception_handler(RequestValidationError)
    def invalid_request(request: Request, error: RequestValidationError):
        return JSONResponse({"message": INVALID_REQUEST}, 422)

    @app.exception_handler(HTTPException)
    def http_error(request: Request, error: HTTPException):
        message = HTTP_MESSAGES.get(error.status_code, INVALID_REQUEST)
        return JSONResponse({"message": message}, error.status_code, error.headers)

    @app.exception_handler(Exception)
    def server_error(request: Request, error: Exception):
        return JSONResponse({"message": "Fehler auf dem Server."}, 500)

    @app.get("/api/exercises")
    def list_exercises():
        with db.connect(path) as conn:
            rows = conn.execute("SELECT id, name FROM exercise ORDER BY name_key")
            return [dict(row) for row in rows]

    @app.post("/api/exercises", status_code=201)
    def add_exercise(body: dict):
        name = validation.parse_name(body.get("name"))
        key = validation.name_key(name)
        with db.connect(path) as conn:
            try:
                cursor = conn.execute(
                    "INSERT INTO exercise (name, name_key) VALUES (?, ?)", (name, key)
                )
            except sqlite3.IntegrityError:
                raise _duplicate(conn, key) from None
            return {"id": cursor.lastrowid, "name": name}

    @app.put("/api/exercises/{exercise_id}")
    def rename_exercise(exercise_id: Id, body: dict):
        name = validation.parse_name(body.get("name"))
        key = validation.name_key(name)
        with db.connect(path) as conn:
            _require_exercise(conn, exercise_id)
            try:
                conn.execute(
                    "UPDATE exercise SET name = ?, name_key = ? WHERE id = ?",
                    (name, key, exercise_id),
                )
            except sqlite3.IntegrityError:
                raise _duplicate(conn, key) from None
            return {"id": exercise_id, "name": name}

    @app.delete("/api/exercises/{exercise_id}", status_code=204)
    def delete_exercise(exercise_id: Id):
        with db.connect(path) as conn:
            _require_exercise(conn, exercise_id)
            conn.execute("DELETE FROM exercise WHERE id = ?", (exercise_id,))

    @app.get("/api/exercises/{exercise_id}/workouts")
    def list_workouts(exercise_id: Id):
        with db.connect(path) as conn:
            _require_exercise(conn, exercise_id)
            return _history(conn, exercise_id)

    @app.get("/api/exercises/{exercise_id}/template")
    def new_workout_template(exercise_id: Id):
        """What the form for a new workout is filled with."""
        with db.connect(path) as conn:
            _require_exercise(conn, exercise_id)
            workouts = _history(conn, exercise_id)
        if workouts:
            sets = workouts[0]["sets"]
        else:
            sets = [{"weight": None, "reps": 15} for _ in range(3)]
        return {"date": today().isoformat(), "note": "", "sets": sets}

    @app.post("/api/exercises/{exercise_id}/workouts", status_code=201)
    def add_workout(exercise_id: Id, body: dict):
        with db.connect(path) as conn:
            _require_exercise(conn, exercise_id)
            day, note, sets = parse_workout(body)
            workout_id = conn.execute(
                "INSERT INTO workout (exercise_id, day, note) VALUES (?, ?, ?)",
                (exercise_id, day, note),
            ).lastrowid
            _insert_sets(conn, workout_id, sets)
            return {"id": workout_id}

    @app.put("/api/workouts/{workout_id}")
    def change_workout(workout_id: Id, body: dict):
        with db.connect(path) as conn:
            query = "SELECT 1 FROM workout WHERE id = ?"
            if not conn.execute(query, (workout_id,)).fetchone():
                raise _workout_not_found()
            day, note, sets = parse_workout(body)
            conn.execute(
                "UPDATE workout SET day = ?, note = ? WHERE id = ?",
                (day, note, workout_id),
            )
            conn.execute("DELETE FROM workout_set WHERE workout_id = ?", (workout_id,))
            _insert_sets(conn, workout_id, sets)
            return {"id": workout_id}

    @app.delete("/api/workouts/{workout_id}", status_code=204)
    def delete_workout(workout_id: Id):
        with db.connect(path) as conn:
            cursor = conn.execute("DELETE FROM workout WHERE id = ?", (workout_id,))
            if not cursor.rowcount:
                raise _workout_not_found()

    @app.get("/")
    def page():
        return FileResponse(STATIC / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app
