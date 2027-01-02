import json
import math
import sqlite3
import sys
from collections.abc import Callable
from datetime import date
from typing import Annotated, Any, cast

from fastapi import Query, Response
from pydantic import AfterValidator, BeforeValidator, Field, model_validator

from fitness_tracker.db import start_writing
from fitness_tracker.dependencies import MAX_ID, Database, Id, Now, Today, berlin_day
from fitness_tracker.errors import INVALID_REQUEST, ApiError, Error, read
from fitness_tracker.exercises import require_exercise
from fitness_tracker.routing import feature_router, send_server_time
from fitness_tracker.validation import (
    Day,
    InputModel,
    Model,
    Saved,
    is_stored_day,
    is_text,
)

MAX_NOTE_LENGTH = 2000
MAX_WEIGHT = 1000
MAX_REPS = 1000
MAX_SETS = 50  # also in static/form.js
MAX_FORM_ID_LENGTH = 100
HISTORY_STEP = 10  # also in static/tracker.js
MAX_HISTORY_LIMIT = 100_000  # far more than one exercise gets in a lifetime
MAX_DOWN_TO = 10  # the page names two at most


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
    if not is_stored_day(day):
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


class History(Model):
    """Newest workouts first. `older` counts those that come after the last one."""

    workouts: list[Workout]
    older: int


class ChangedError(Error):
    id: int


class OutdatedError(Error):
    # Not `id`: that belongs to a form that has already created its workout.
    workout: Workout


def _not_found() -> ApiError:
    return ApiError("Dieses Training gibt es nicht mehr.", 404)


# Where a history stands: after the workout with this day and id.
type Position = tuple[str, int]

_NEWEST: Position = ("9999-99-99", MAX_ID)  # every workout comes after this


def _page(
    conn: sqlite3.Connection, exercise_id: int, limit: int, after: Position = _NEWEST
) -> list[Workout]:
    """Up to `limit` workouts, newest day first, then logged last first."""
    # The inner SELECT picks the workouts: a LIMIT after the join would count sets.
    rows = conn.execute(
        """
        SELECT page.id, day, note, weight, reps
        FROM (SELECT id, day, note
              FROM workout
              WHERE exercise_id = ? AND (day, id) < (?, ?)
              ORDER BY day DESC, id DESC
              LIMIT ?) AS page
        JOIN workout_set ON workout_id = page.id
        ORDER BY day DESC, page.id DESC, position
        """,
        (exercise_id, *after, limit),
    ).fetchall()  # see exercises.list_exercises
    return group_workouts(
        rows,
        lambda row: Workout(id=row["id"], date=row["day"], note=row["note"], sets=[]),
    )


def _count_older(conn: sqlite3.Connection, exercise_id: int, position: Position) -> int:
    row = conn.execute(
        "SELECT count(*) FROM workout WHERE exercise_id = ? AND (day, id) < (?, ?)",
        (exercise_id, *position),
    ).fetchone()
    count: int = row[0]
    return count


def _count_down_to(
    conn: sqlite3.Connection, exercise_id: int, after: Position, ids: list[int]
) -> int:
    """How many workouts there are down to the oldest of these ids. Ids of no
    workout of this exercise count for nothing."""
    row = conn.execute(
        """
        SELECT count(*) FROM workout
        WHERE exercise_id = :exercise AND (day, id) < (:day, :id)
            AND (day, id) >= (SELECT day, id FROM workout
                              WHERE exercise_id = :exercise
                                  AND id IN (SELECT value FROM json_each(:ids))
                              ORDER BY day, id
                              LIMIT 1)
        """,
        {"exercise": exercise_id, "day": after[0], "id": after[1]}
        | {"ids": json.dumps(ids)},
    ).fetchone()
    count: int = row[0]
    return count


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


router = feature_router()


def _check_position_day(value: str) -> str:
    if not is_stored_day(value):
        raise ValueError
    date.fromisoformat(value)  # raises ValueError for a day that does not exist
    return value


@router.get("/api/exercises/{exercise_id}/workouts")
def list_workouts(
    exercise_id: Id,
    database: Database,
    limit: Annotated[int, Query(ge=1, le=MAX_HISTORY_LIMIT)] = HISTORY_STEP,
    before_day: Annotated[str | None, AfterValidator(_check_position_day)] = None,
    before_id: Annotated[int | None, Query(ge=1, le=MAX_ID)] = None,
    down_to: Annotated[
        list[Annotated[int, Field(ge=1, le=MAX_ID)]] | None,
        Query(max_length=MAX_DOWN_TO),
    ] = None,
) -> History:
    """The newest workouts, or those after the workout at `before_day` and
    `before_id`. `down_to`: workouts that must be among them."""
    if before_day is None and before_id is None:
        after = _NEWEST
    elif before_day is not None and before_id is not None:
        after = before_day, before_id
    else:
        raise ApiError(INVALID_REQUEST)
    with database() as conn:
        conn.execute("BEGIN")  # one state of the database for all that is read
        require_exercise(conn, exercise_id)
        if down_to:
            limit = max(limit, _count_down_to(conn, exercise_id, after, down_to))
        workouts = _page(conn, exercise_id, limit, after)
        older = 0
        if workouts:
            last = workouts[-1]
            older = _count_older(conn, exercise_id, (last.date, last.id))
    return History(workouts=workouts, older=older)


@router.get("/api/exercises/{exercise_id}/template")
def new_workout_template(
    exercise_id: Id, response: Response, database: Database, now: Now
) -> Template:
    """What the form for a new workout is filled with."""
    with database() as conn:
        require_exercise(conn, exercise_id)
        newest = _page(conn, exercise_id, 1)
    if newest:
        sets = newest[0].sets
    else:
        sets = [SetOut(weight=None, reps=15) for _ in range(3)]
    # The page follows midnight with this, whatever the phone's clock says.
    send_server_time(response, now)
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
        start_writing(conn)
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
        start_writing(conn)
        _require_shown(_stored(conn, workout_id), shown, "Es wurde nicht gelöscht.")
        conn.execute("DELETE FROM workout WHERE id = ?", (workout_id,))
