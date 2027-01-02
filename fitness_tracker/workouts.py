import math
import sqlite3
import sys
from collections.abc import Callable
from typing import Annotated, Any, cast

from fastapi import APIRouter, Response
from fastapi.responses import JSONResponse
from pydantic import BeforeValidator, model_validator

from fitness_tracker.dependencies import Database, Id, Now, Today, berlin_day
from fitness_tracker.errors import INVALID_REQUEST, ApiError, Error, read
from fitness_tracker.exercises import require_exercise
from fitness_tracker.validation import STORED_DAY, Day, InputModel, Model, is_text

MAX_NOTE_LENGTH = 2000
MAX_WEIGHT = 1000
MAX_REPS = 1000
MAX_SETS = 50  # also in static/form.js
MAX_FORM_ID_LENGTH = 100


def _check_weight(value: object) -> float:
    # Not math.isfinite for whole numbers: huge ones overflow it.
    if (
        not isinstance(value, int | float)
        or isinstance(value, bool)
        or (isinstance(value, float) and not math.isfinite(value))
    ):
        raise ValueError("Satz {number}: Bitte ein Gewicht in kg eingeben.")
    if value < 0:
        raise ValueError("Satz {number}: Das Gewicht darf nicht unter 0 kg liegen.")
    if value > MAX_WEIGHT:
        raise ValueError(f"Satz {{number}}: Erlaubt sind höchstens {MAX_WEIGHT} kg.")
    return float(value) + 0.0  # turns -0.0 into 0.0


def _check_reps(value: object) -> int:
    if type(value) is not int or value < 1:
        raise ValueError(
            "Satz {number}: Bitte die Wiederholungen als ganze Zahl ab 1 eingeben."
        )
    if value > MAX_REPS:
        raise ValueError(
            f"Satz {{number}}: Erlaubt sind höchstens {MAX_REPS} Wiederholungen."
        )
    return value


def _check_sets(value: object) -> list[object]:
    if not isinstance(value, list) or not value:
        raise ValueError("Ein Training braucht mindestens einen Satz.")
    if len(value) > MAX_SETS:
        raise ValueError(f"Ein Training darf höchstens {MAX_SETS} Sätze haben.")
    return value


def _check_note(value: object) -> str:
    if value is None:
        return ""
    if not is_text(value):
        raise ValueError("Die Notiz ist ungültig.")
    note = value.replace("\r\n", "\n")
    if len(note) > MAX_NOTE_LENGTH:
        raise ValueError(f"Die Notiz darf höchstens {MAX_NOTE_LENGTH} Zeichen haben.")
    return note if note.strip() else ""


def _check_form_id(value: object) -> str | None:
    """Optional ID of the filled form, so that a repeated request stores nothing."""
    if value is None:
        return None
    if not is_text(value) or not 0 < len(value) <= MAX_FORM_ID_LENGTH:
        raise ValueError(INVALID_REQUEST)
    return value


# Day, note and the sets (weight and reps) in their order: all that can differ
# between two states of a workout.
type Content = tuple[str, str, list[tuple[float, int]]]


def _check_shown(value: object) -> Content:
    """A workout that the page has got from the server.

    Only the types are checked, and what the database itself guarantees: a
    stored workout must be accepted, also if it breaks today's rules.
    """
    invalid = ValueError(INVALID_REQUEST)
    if not isinstance(value, dict):
        raise invalid
    day, note, sets = value.get("date"), value.get("note"), value.get("sets")
    if not isinstance(day, str) or not STORED_DAY.fullmatch(day):
        raise invalid
    if not is_text(note) or not isinstance(sets, list):
        raise invalid
    content = []
    for item in sets:
        if not isinstance(item, dict):
            raise invalid
        weight, reps = item.get("weight"), item.get("reps")
        # Compared before it becomes a float, which a huge whole number cannot.
        if type(weight) not in (int, float) or type(reps) is not int:
            raise invalid
        assert isinstance(weight, int | float)
        if not 0 <= weight <= sys.float_info.max or reps < 1:  # also NaN
            raise invalid
        content.append((float(weight), reps))
    return day, note, content


# The order of the fields is the order of the checks.
class SetIn(InputModel):
    weight: Annotated[float, BeforeValidator(_check_weight)]
    reps: Annotated[int, BeforeValidator(_check_reps)]

    @model_validator(mode="before")
    @classmethod
    def is_an_object(cls, value: object) -> object:
        if not isinstance(value, dict):
            raise ValueError("Satz {number} ist ungültig.")
        return value


class WorkoutIn(InputModel):
    date: Day
    note: Annotated[str, BeforeValidator(_check_note)]
    sets: Annotated[list[SetIn], BeforeValidator(_check_sets)]


class ShownIn(InputModel):
    """The workout to change or delete, as the user has seen it."""

    shown: Annotated[Content, BeforeValidator(_check_shown)]


class ChangeIn(ShownIn, WorkoutIn):  # the fields of WorkoutIn come first
    pass


class NewWorkoutIn(WorkoutIn):
    form_id: Annotated[str | None, BeforeValidator(_check_form_id)]


class SetOut(Model):
    weight: float | None  # None only in the template of a first workout
    reps: int


class Workout(Model):
    id: int
    date: str
    note: str
    sets: list[SetOut]


class Template(Model):
    date: str
    note: str
    sets: list[SetOut]


class Saved(Model):
    id: int


class ChangedError(Error):
    id: int


class OutdatedError(Error):
    # Not `id`: that belongs to a form that has already created its workout.
    workout: Workout


def _not_found() -> ApiError:
    return ApiError("Dieses Training gibt es nicht mehr.", 404)


def _history(conn: sqlite3.Connection, exercise_id: int) -> list[Workout]:
    """All workouts of an exercise, newest day first, then logged last first."""
    rows = conn.execute(
        """
        SELECT workout.id, day, note, weight, reps
        FROM workout JOIN workout_set ON workout_id = workout.id
        WHERE exercise_id = ?
        ORDER BY day DESC, workout.id DESC, position
        """,
        (exercise_id,),
    ).fetchall()  # see exercises.list_exercises
    return group_workouts(
        rows,
        lambda row: Workout(id=row["id"], date=row["day"], note=row["note"], sets=[]),
    )


def group_workouts[W: Workout](
    rows: list[sqlite3.Row], start: Callable[[sqlite3.Row], W]
) -> list[W]:
    """One workout for each id of the rows, which are one for each set, in order.
    `start` makes a workout without sets from its first row."""
    workouts: dict[int, W] = {}
    for row in rows:
        workout = workouts.get(row["id"])
        if workout is None:
            workout = workouts[row["id"]] = start(row)
        workout.sets.append(SetOut(weight=row["weight"], reps=row["reps"]))
    return list(workouts.values())


def _stored(conn: sqlite3.Connection, workout_id: int) -> Workout:
    query = "SELECT day, note FROM workout WHERE id = ?"
    row = conn.execute(query, (workout_id,)).fetchone()
    if not row:
        raise _not_found()
    query = (
        "SELECT weight, reps FROM workout_set WHERE workout_id = ? ORDER BY position"
    )
    sets = conn.execute(query, (workout_id,)).fetchall()
    return Workout(
        id=workout_id,
        date=row["day"],
        note=row["note"],
        sets=[SetOut(weight=s["weight"], reps=s["reps"]) for s in sets],
    )


def _content(workout: Workout | WorkoutIn) -> Content:
    sets = [(s.weight, s.reps) for s in workout.sets]
    # Only a template has a set without weight.
    return workout.date, workout.note, cast(list[tuple[float, int]], sets)


def _require_shown(current: Workout, shown: Content, refused: str) -> None:
    """Refuses to touch a workout that the user has not seen (DEVICE-1, 2)."""
    if _content(current) != shown:
        message = f"Dieses Training wurde inzwischen geändert. {refused}"
        raise ApiError(OutdatedError(message=message, workout=current), 409)


def _repeated_workout(
    conn: sqlite3.Connection, form_id: str | None, exercise_id: int, new: WorkoutIn
) -> Saved:
    """The answer for a form that has already created a workout."""
    query = "SELECT id, exercise_id FROM workout WHERE form_id = ?"
    row = conn.execute(query, (form_id,)).fetchone()
    stored = _stored(conn, row["id"])
    if row["exercise_id"] != exercise_id or _content(stored) != _content(new):
        message = (
            "Dieses Training wurde schon mit anderen Werten gespeichert. Erneut"
            " speichern, um es zu ändern."
        )
        raise ApiError(ChangedError(message=message, id=row["id"]), 409)
    return Saved(id=row["id"])


def _insert_sets(conn: sqlite3.Connection, workout_id: int, sets: list[SetIn]) -> None:
    conn.executemany(
        "INSERT INTO workout_set (workout_id, position, weight, reps)"
        " VALUES (?, ?, ?, ?)",
        [(workout_id, position, s.weight, s.reps) for position, s in enumerate(sets)],
    )


# JSONResponse: FastAPI's default writes some numbers differently (1e-7).
router = APIRouter(default_response_class=JSONResponse)


@router.get("/api/exercises/{exercise_id}/workouts")
def list_workouts(exercise_id: Id, database: Database) -> list[Workout]:
    with database() as conn:
        require_exercise(conn, exercise_id)
        return _history(conn, exercise_id)


@router.get("/api/exercises/{exercise_id}/template")
def new_workout_template(
    exercise_id: Id, response: Response, database: Database, now: Now
) -> Template:
    """What the form for a new workout is filled with."""
    with database() as conn:
        require_exercise(conn, exercise_id)
        workouts = _history(conn, exercise_id)
    if workouts:
        sets = workouts[0].sets
    else:
        sets = [SetOut(weight=None, reps=15) for _ in range(3)]
    # The page follows midnight with this, whatever the phone's clock says.
    response.headers["X-Server-Time"] = str(int(now.timestamp() * 1000))
    return Template(date=berlin_day(now).isoformat(), note="", sets=sets)


@router.post("/api/exercises/{exercise_id}/workouts", status_code=201)
def add_workout(
    exercise_id: Id, body: dict[Any, Any], database: Database, today: Today
) -> Saved:
    with database() as conn:
        require_exercise(conn, exercise_id)
        new = read(NewWorkoutIn, body, {"today": today})
        try:
            cursor = conn.execute(
                "INSERT INTO workout (exercise_id, day, note, form_id)"
                " VALUES (?, ?, ?, ?)",
                (exercise_id, new.date, new.note, new.form_id),
            )
        except sqlite3.IntegrityError:
            return _repeated_workout(conn, new.form_id, exercise_id, new)
        saved = Saved.model_validate({"id": cursor.lastrowid})
        _insert_sets(conn, saved.id, new.sets)
        return saved


@router.put("/api/workouts/{workout_id}")
def change_workout(
    workout_id: Id, body: dict[Any, Any], database: Database, today: Today
) -> Saved:
    with database() as conn:
        _stored(conn, workout_id)  # 404 before anything about the body
        new = read(ChangeIn, body, {"today": today})  # without the write lock
        # Nobody else writes between looking at the workout and changing it.
        conn.execute("BEGIN IMMEDIATE")
        current = _stored(conn, workout_id)  # it can have changed meanwhile
        if _content(current) == _content(new):
            return Saved(id=workout_id)  # saved already, as after a lost answer
        _require_shown(current, new.shown, "Deine Änderung wurde nicht gespeichert.")
        conn.execute(
            "UPDATE workout SET day = ?, note = ? WHERE id = ?",
            (new.date, new.note, workout_id),
        )
        conn.execute("DELETE FROM workout_set WHERE workout_id = ?", (workout_id,))
        _insert_sets(conn, workout_id, new.sets)
        return Saved(id=workout_id)


@router.delete("/api/workouts/{workout_id}", status_code=204)
def delete_workout(workout_id: Id, body: dict[Any, Any], database: Database) -> None:
    with database() as conn:
        _stored(conn, workout_id)
        shown = read(ShownIn, body).shown
        conn.execute("BEGIN IMMEDIATE")
        _require_shown(_stored(conn, workout_id), shown, "Es wurde nicht gelöscht.")
        conn.execute("DELETE FROM workout WHERE id = ?", (workout_id,))
