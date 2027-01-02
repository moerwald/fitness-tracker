"""The calendar (0011): the days with a workout, and the workouts of one day."""

from fastapi import APIRouter, Response
from fastapi.responses import JSONResponse

from fitness_tracker.dependencies import Database, Now, Today
from fitness_tracker.errors import read
from fitness_tracker.validation import Day, InputModel
from fitness_tracker.workouts import Workout, group_workouts


class DayIn(InputModel):
    date: Day


class DayWorkout(Workout):
    exercise_id: int
    exercise: str  # its name


# JSONResponse: FastAPI's default writes some numbers differently (1e-7).
router = APIRouter(default_response_class=JSONResponse)


@router.get("/api/workout-days")
def list_workout_days(response: Response, database: Database, now: Now) -> list[str]:
    with database() as conn:
        rows = conn.execute("SELECT DISTINCT day FROM workout ORDER BY day").fetchall()
    # The page marks today with this, whatever the phone's clock says.
    response.headers["X-Server-Time"] = str(int(now.timestamp() * 1000))
    return [row["day"] for row in rows]


@router.get("/api/workout-days/{day}")
def list_day_workouts(day: str, database: Database, today: Today) -> list[DayWorkout]:
    """The workout that was logged first comes first."""
    read(DayIn, {"date": day}, {"today": today})
    with database() as conn:
        rows = conn.execute(
            """
            SELECT workout.id, day, note, weight, reps,
                exercise_id, exercise.name AS exercise
            FROM workout
            JOIN workout_set ON workout_id = workout.id
            JOIN exercise ON exercise.id = exercise_id
            WHERE day = ?
            ORDER BY workout.id, position
            """,
            (day,),
        ).fetchall()  # see exercises.list_exercises
    return group_workouts(
        rows,
        lambda row: DayWorkout(
            id=row["id"],
            date=row["day"],
            note=row["note"],
            sets=[],
            exercise_id=row["exercise_id"],
            exercise=row["exercise"],
        ),
    )
