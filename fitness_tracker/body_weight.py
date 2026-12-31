"""Body weight: one value per day."""

import re
import sqlite3
from typing import Annotated, Any

from fastapi import APIRouter, Response
from fastapi.responses import JSONResponse
from pydantic import BeforeValidator

from fitness_tracker.dependencies import Database, Id, Now, Today, berlin_day
from fitness_tracker.errors import INVALID_REQUEST, ApiError, Error, read
from fitness_tracker.time_ranges import in_ranges
from fitness_tracker.validation import Day, InputModel, Model

MIN_WEIGHT = 20
MAX_WEIGHT = 400
# As typed: a comma or a point is the decimal sign.
TYPED_NUMBER = re.compile(r"-?([0-9]+([.,][0-9]*)?|[.,][0-9]+)")


def _check_weight(value: object) -> float:
    if isinstance(value, str) and TYPED_NUMBER.fullmatch(value.strip()):
        value = float(value.strip().replace(",", "."))
    if type(value) not in (int, float) or value != value:  # NaN
        raise ValueError("Bitte ein Gewicht in kg eingeben.")
    assert isinstance(value, int | float)
    if not MIN_WEIGHT <= value <= MAX_WEIGHT:
        raise ValueError(f"Erlaubt sind {MIN_WEIGHT} bis {MAX_WEIGHT} kg.")
    if round(value, 2) != value:
        raise ValueError("Erlaubt sind höchstens 2 Nachkommastellen.")
    return float(value)


def _check_replaces(value: object) -> float | None:
    """The stored weight that the user has agreed to replace."""
    if value is None:
        return None
    # Compared before it becomes a float, which a huge whole number cannot.
    if type(value) not in (int, float):
        raise ValueError(INVALID_REQUEST)
    assert isinstance(value, int | float)
    if not MIN_WEIGHT <= value <= MAX_WEIGHT:
        raise ValueError(INVALID_REQUEST)
    return float(value)


# The order of the fields is the order of the checks.
class BodyWeightIn(InputModel):
    date: Day
    weight: Annotated[float, BeforeValidator(_check_weight)]
    replaces: Annotated[float | None, BeforeValidator(_check_replaces)]


class Stored(Model):
    id: int
    date: str
    weight: float


class BodyWeight(Stored):
    # The time ranges of the chart, which also has "everything".
    in_3_months: bool
    in_1_year: bool


class Saved(Model):
    id: int


class ReplaceError(Error):
    stored: Stored


def _not_found() -> ApiError:
    return ApiError("Diesen Wert gibt es nicht mehr.", 404)


def _german(weight: float) -> str:
    return f"{weight:.2f}".rstrip("0").rstrip(".").replace(".", ",")


def _ask(stored: Stored, new: float) -> ApiError:
    """The question whether the stored value of a day should be replaced."""
    day = ".".join(reversed(stored.date.split("-")))
    message = (
        f"Körpergewicht am {day}: {_german(stored.weight)} kg sind gespeichert."
        f" Durch {_german(new)} kg ersetzen?"
    )
    return ApiError(ReplaceError(message=message, stored=stored), 409)


def _require(conn: sqlite3.Connection, weight_id: int) -> None:
    query = "SELECT 1 FROM body_weight WHERE id = ?"
    if not conn.execute(query, (weight_id,)).fetchone():
        raise _not_found()


def _store(conn: sqlite3.Connection, own_id: int | None, new: BodyWeightIn) -> Saved:
    """Saves a new value, or the changed value `own_id`.

    Another value of the day is only removed if it is equal, so that nothing
    gets lost, or if it is the one that the user has agreed to replace. So a
    repeated request finds its own result and asks nothing.
    """
    query = "SELECT id, day AS date, weight FROM body_weight WHERE day = ?"
    row = conn.execute(query, (new.date,)).fetchone()
    other = Stored.model_validate(dict(row)) if row and row["id"] != own_id else None
    if other and other.weight not in (new.weight, new.replaces):
        raise _ask(other, new.weight)
    if own_id is None:
        if other:
            update = "UPDATE body_weight SET weight = ? WHERE id = ?"
            conn.execute(update, (new.weight, other.id))
            return Saved(id=other.id)
        cursor = conn.execute(
            "INSERT INTO body_weight (day, weight) VALUES (?, ?)",
            (new.date, new.weight),
        )
        return Saved.model_validate({"id": cursor.lastrowid})
    if other:
        conn.execute("DELETE FROM body_weight WHERE id = ?", (other.id,))
    # The changed value keeps its id, so that the request can be repeated.
    conn.execute(
        "UPDATE body_weight SET day = ?, weight = ? WHERE id = ?",
        (new.date, new.weight, own_id),
    )
    return Saved(id=own_id)


# JSONResponse: FastAPI's default writes some numbers differently (1e-7).
router = APIRouter(default_response_class=JSONResponse)


@router.get("/api/body-weights")
def list_body_weights(
    response: Response, database: Database, now: Now
) -> list[BodyWeight]:
    """All values, newest day first."""
    with database() as conn:
        query = "SELECT id, day, weight FROM body_weight ORDER BY day DESC"
        rows = conn.execute(query).fetchall()  # see exercises.list_exercises
    # The page follows midnight with this, also when there is no exercise.
    response.headers["X-Server-Time"] = str(int(now.timestamp() * 1000))
    today = berlin_day(now)
    return [
        BodyWeight(
            id=row["id"],
            date=row["day"],
            weight=row["weight"],
            **in_ranges(row["day"], today),
        )
        for row in rows
    ]


@router.post("/api/body-weights")
def add_body_weight(body: dict[Any, Any], database: Database, today: Today) -> Saved:
    new = read(BodyWeightIn, body, {"today": today})
    with database() as conn:
        # Nobody else writes between looking at the day and saving.
        conn.execute("BEGIN IMMEDIATE")
        return _store(conn, None, new)


@router.put("/api/body-weights/{weight_id}")
def change_body_weight(
    weight_id: Id, body: dict[Any, Any], database: Database, today: Today
) -> Saved:
    with database() as conn:
        _require(conn, weight_id)  # 404 before anything about the body
        new = read(BodyWeightIn, body, {"today": today})  # without the write lock
        conn.execute("BEGIN IMMEDIATE")
        _require(conn, weight_id)  # it can have been deleted meanwhile
        return _store(conn, weight_id, new)


@router.delete("/api/body-weights/{weight_id}", status_code=204)
def delete_body_weight(weight_id: Id, database: Database) -> None:
    with database() as conn:
        cursor = conn.execute("DELETE FROM body_weight WHERE id = ?", (weight_id,))
        if not cursor.rowcount:
            raise _not_found()
