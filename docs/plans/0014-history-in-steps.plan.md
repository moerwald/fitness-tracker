# Plan 0014: The history in steps of 10

- **Status:** Implemented
- **Specification:** TRAINING-22 and TRAINING-23 in [0001-training.spec.md](../specs/0001-training.spec.md)

## Goal

Your question: does the history below a new workout get only the first 10 entries from the server? **No.** At the moment `GET /api/exercises/{id}/workouts` sends all workouts of the exercise, with all sets and notes. This happens again after each save. With each workout the answer gets larger, and the page gets longer.

The server also reads all workouts of the exercise to fill the form for a new one, although it needs only the newest.

## Decisions by the user

- The history shows the newest 10 workouts. The button "Mehr anzeigen" below them gets the next 10 from the server.
- You see how many workouts there are on the server, and how many of them are shown.

```
Verlauf: Latzug
  02.01.2027   40 kg × 15 ...
  ...                            (10 workouts)
       10 von 25 Trainings
  [      Mehr anzeigen      ]
```

## Not changed

The chart, the calendar and the body weight. The list of the body weight uses the same data as its chart, which needs all values of the chosen time.

## Approach

No change of the database: the index `workout_history` (exercise, day, id) already fits. No new library.

**Server, `fitness_tracker/workouts.py`**
- `_history()` gets a limit. The limit counts workouts, not rows, because one workout has one row for each set. `group_workouts()` stays as it is.
- The answer becomes an object: `workouts`, and `older` (the number of older workouts that are not in this answer). The page shows "shown von shown + older". So the text and the button always agree, also if another device adds or deletes a workout in between. The server only counts these workouts and does not send them.
- Query parameters, checked by FastAPI:
  - `limit`: default 10.
  - `before_day` and `before_id`: continue after the last workout that is shown. A position ("skip 10") would show a workout twice if another device adds one.
  - `down_to`: ids that must be in the list. The list goes down to the oldest of them. Ids that do not exist or belong to another exercise are ignored.
- `new_workout_template()` reads only the newest workout.

### How the server calculates a step, with SQL

The database does the work. Python does not read all workouts and cut the list. The way is called "keyset pagination": the next step starts after the last workout that is shown, and not at a position (`OFFSET 10`).

**1. The workouts of one step, with their sets**

```sql
SELECT page.id, day, note, weight, reps
FROM (SELECT id, day, note
      FROM workout
      WHERE exercise_id = :exercise
        AND (day, id) < (:before_day, :before_id)
      ORDER BY day DESC, id DESC
      LIMIT :limit) AS page
JOIN workout_set ON workout_id = page.id
ORDER BY day DESC, page.id DESC, position
```

**Why the join?** The data of a workout is in two tables, because one workout has many sets. In C#, it is a class `Workout` with a `List<Set>`. A table cell cannot hold a list, so the sets have their own table. Each set holds the id of its workout.

Table `workout`:

| id | day | note |
|---|---|---|
| 7 | 2027-01-02 | good |
| 6 | 2026-12-29 | |

Table `workout_set`:

| workout_id | position | weight | reps |
|---|---|---|---|
| 7 | 0 | 40 | 15 |
| 7 | 1 | 50 | 15 |
| 6 | 0 | 40 | 15 |

The history shows "40 kg × 15 Wdh." for each set. These numbers are only in `workout_set`. The `JOIN` puts each set beside its workout:

| id | day | note | weight | reps |
|---|---|---|---|---|
| 7 | 2027-01-02 | good | 40 | 15 |
| 7 | 2027-01-02 | good | 50 | 15 |
| 6 | 2026-12-29 | | 40 | 15 |

The result has one row for each set. `group_workouts()` in Python then makes one workout with a list of sets from the rows with the same id. This is like `GroupBy` in LINQ, and it exists already.

**The query, step by step:**

1. `WHERE exercise_id = :exercise`: only workouts of this exercise, such as "Latzug".
2. `(day, id) < (:before_day, :before_id)`: only workouts that are older than the last one on the screen. SQL compares the day first. If the day is the same, it compares the id. A higher id means "logged later".
3. `ORDER BY day DESC, id DESC`: the newest first.
4. `LIMIT :limit`: stop after 10 workouts.
5. `JOIN workout_set`: now add the sets of these 10 workouts.
6. The last `ORDER BY`: newest workout first, and the sets in the order in which you logged them.

**Why two `SELECT`?** `LIMIT` counts rows. After the join, a workout with 3 sets has 3 rows. `LIMIT 10` would then give only about 3 workouts. So the inner `SELECT` picks the 10 workouts first, and the join comes after it.

In C# with LINQ and Entity Framework, it is about this:

```csharp
db.Workouts
  .Where(w => w.ExerciseId == exercise && w is older than the last shown)
  .OrderByDescending(w => w.Day).ThenByDescending(w => w.Id)
  .Take(10)
  .Include(w => w.Sets)   // this is the join
```

The first step has no "last one on the screen". It uses a day and an id that are later than all others.

**2. How many older ones are left**

```sql
SELECT count(*) FROM workout
WHERE exercise_id = :exercise AND (day, id) < (:last_day, :last_id)
```

`:last_day` and `:last_id` are from the last workout of this step. The page calculates: 10 shown + 15 older = "10 von 25 Trainings".

**3. Only with `down_to`:** a `count(*)` of the workouts from the newest down to the oldest of these ids. If it is more than `limit`, it becomes the limit.

- All queries run in one read transaction, so that the list and the number belong to the same state.
- All values are parameters, never part of the SQL text.
- The index `workout_history` finds the start directly and gives the workouts in the right order. The queries were tried with SQLite: 25 workouts give 10, 10 and 5, with 15, 5 and 0 older ones.

**Page, `fitness_tracker/static/`**
- `api.js`: `listWorkouts()` with the new parameters and the new answer.
- `tracker.js`: `loadMore()` adds the next 10 through `run()`, so that a double tap loads only once. An answer for an exercise that is no longer selected is ignored. A workout that is already in the list is not added again.
- `tracker.js`, `reload()`: asks for as many as are shown, and always for the workout that is open in the form. **This is the most important point:** the page now thinks "not in the list = deleted on another device". Without `down_to`, a change of an old workout would be treated as deleted.
- `showStored()`, `deleteWorkout()` and `openWorkout()` in `calendar.js` use the same check, so they also pass their workout.
- `index.html`: the text and the button, in the look of the rest of the page. A screen reader reads the new text after a tap.

**Also to adapt:** the helpers and tests that read this answer, in `tests/`, `browser_tests/` and `ci/`. `update.py` reads only the status of this address and stays as it is.

## Steps

1. Finish the burger menu first (pull request 21): review, findings, and the gap between the entries that you want removed. Then merge it, as you said, when all checks are green.
2. Save this plan as `docs/plans/0014-history-in-steps.plan.md`. Add the rules to `docs/specs/0001-training.spec.md`. Add 0014 to the order in `CLAUDE.md`, before the iPhone icon.
3. A Sonnet agent builds it with tests from the rules.
4. One combined Opus review (code and security), because the feature is small and does not change the database or the login. The Sonnet agent fixes the findings.
5. One pull request with screenshots of the text and the button. **You look at it before the merge**, because the look changes.

## Verification

- Backend tests: 0, 9, 10, 11 and 25 workouts; several on one day at the border between two steps; workouts with many sets; a workout added or deleted between two steps; `down_to` with an old, a deleted and a foreign id; wrong parameters; the form for a new workout still has the newest sets.
- Browser tests on iPhone (WebKit) and desktop: the text with the right numbers after each step and after a save or a deletion, the button, its end, double tap, no connection, another exercise; change, delete and save with an old date; open an old workout from the calendar; change an old workout that was changed or deleted on another device (DEVICE-1, DEVICE-2), with the input kept.
- Measure the size of the answer with 500 workouts, before and after.
- `uv run pytest`, ruff, mypy, `npm run lint`, `npm run typecheck`. All 8 pipeline checks are green, and the browser job passes 3 times.
