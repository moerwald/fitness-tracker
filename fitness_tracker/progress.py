"""The values of the progress chart: one point for each day with a workout."""

import calendar
from datetime import date

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from fitness_tracker.dependencies import Database, Id, Today
from fitness_tracker.exercises import require_exercise
from fitness_tracker.validation import Model


class Point(Model):
    date: str
    top_weight: float  # heaviest set of the day
    volume: float  # weight times reps of all sets
    max_reps: int
    # The time ranges of the chart, which also has "everything".
    in_3_months: bool
    in_1_year: bool


class Progress(Model):
    without_weight: bool  # there are workouts, and all their sets have 0 kg
    points: list[Point]  # oldest day first


def _months_back(day: date, months: int) -> date:
    """The same day of an earlier month, or its last day if it is shorter."""
    year, month = divmod(day.year * 12 + day.month - 1 - months, 12)
    last = calendar.monthrange(year, month + 1)[1]
    return date(year, month + 1, min(day.day, last))


# JSONResponse: FastAPI's default writes some numbers differently (1e-7).
router = APIRouter(default_response_class=JSONResponse)


@router.get("/api/exercises/{exercise_id}/progress")
def exercise_progress(exercise_id: Id, database: Database, today: Today) -> Progress:
    with database() as conn:
        require_exercise(conn, exercise_id)
        rows = conn.execute(
            """
            SELECT day, max(weight) AS top_weight, sum(weight * reps) AS volume,
                max(reps) AS max_reps
            FROM workout JOIN workout_set ON workout_id = workout.id
            WHERE exercise_id = ?
            GROUP BY day
            ORDER BY day
            """,
            (exercise_id,),
        ).fetchall()  # see exercises.list_exercises
    # The first day of a range counts too.
    first_of_3_months = _months_back(today, 3).isoformat()
    first_of_1_year = _months_back(today, 12).isoformat()
    points = [
        Point(
            date=row["day"],
            top_weight=row["top_weight"],
            volume=row["volume"],
            max_reps=row["max_reps"],
            in_3_months=row["day"] >= first_of_3_months,
            in_1_year=row["day"] >= first_of_1_year,
        )
        for row in rows
    ]
    return Progress(
        without_weight=bool(points) and all(p.top_weight == 0 for p in points),
        points=points,
    )
