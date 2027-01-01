"""The values of the progress chart: one point for each day with a workout."""

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from fitness_tracker.dependencies import Database, Id, Today
from fitness_tracker.exercises import require_exercise
from fitness_tracker.time_ranges import in_ranges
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
    points = [
        Point(
            date=row["day"],
            top_weight=row["top_weight"],
            volume=row["volume"],
            max_reps=row["max_reps"],
            **in_ranges(row["day"], today),
        )
        for row in rows
    ]
    return Progress(
        without_weight=bool(points) and all(p.top_weight == 0 for p in points),
        points=points,
    )
