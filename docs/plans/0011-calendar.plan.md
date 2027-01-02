# Plan 0011: Calendar

- **Status:** Implemented
- **Specification:** [0011-calendar.spec.md](../specs/0011-calendar.spec.md)

## Goal

Today the app shows workouts only for one exercise at a time. You cannot see on which days you trained, or all that you did on one day. The calendar shows this.

## Decisions by the user

- A day with a workout has a dot.
- A tap on a day shows the list of the workouts of that day.
- The calendar is a third tab, "Kalender". It shows the workouts of all exercises.
- A tap on a workout in the list opens the tab "Training" with that exercise. You change or delete the workout there.
- The calendar is built directly after hosting part 3. The iPhone icon and the CSV export come later.

## Proposals (you decide on them in the specification)

- The calendar shows one month. It opens with the current month. Two buttons go to the month before and the month after. You cannot go to a month in the future.
- The week starts on Monday. Today has a mark. "Today" is the day in Europe/Berlin.
- One dot for each day, also if the day has many workouts.
- At the start, today is selected. A day without a workout shows "Kein Training an diesem Tag."
- The list shows the exercise, the sets and the note. The workout that was logged first is at the top.
- After a tap on a workout, the page scrolls to that workout in the history. If the form has unsaved input for another exercise, the app asks first (TRAINING-18).
- After you save, change or delete a workout, the calendar shows the new state.
- If the connection fails, you see an error and can try again.
- On the iPhone, the tabs and the full month fit on the screen. The list below can scroll.

**Not in scope:** body weight in the calendar, a filter for one exercise, a new workout from the calendar, planned workouts.

## Changes of existing rules (need your approval with the specification)

- **TRAINING-8** says: "There is no history for all exercises together." The calendar is an exception, so the sentence needs a change.
- **PROGRESS-1** names two tabs. There will be three.

## Approach

No change of the database and no new library.

**Server**, new file `fitness_tracker/calendar_days.py` (not `calendar.py`, which is a name of the standard library), added in `app.py`:
- `GET /api/workout-days`: all days with a workout, as a list of dates. One short request is enough for all months.
- `GET /api/workout-days/{day}`: the workouts of this day with exercise id, exercise name, sets and note. A day that is not a valid date gets a German error.
- Reuse `Database` (`dependencies.py`), `Model` and the date check (`validation.py`), `SetOut` and the row grouping of `_history()` (`workouts.py`).
- The login protects both routes without extra work (`refuse()` in `login.py`).

**Page**, in `fitness_tracker/static/`:
- New module `calendar.js` with its own Alpine component, as `progress.js`. Its names must not be the same as names in `tracker.js`, because Alpine merges them.
- `tracker.js`: the type of `tab`, and `otherTab()` for three tabs (left and right arrow keys). The jump uses `mayDrop()`, `show()` and `showTab()`. If the exercise is already selected, the form stays as it is.
- `dates.js`: the days of a month, calculated from date text and not from the time zone of the phone.
- `index.html` (tab, panel, `modulepreload`), `api.js` (two requests), `app.js`, `style.css` (three tabs, grid with 7 columns, dot, dark mode).
- Each day is a button. Its label for screen readers has the date and says if there is a workout.

## Steps

1. Finish and merge hosting part 3 (pull request 16).
2. On a new branch, save this plan as `docs/plans/0011-calendar.plan.md`. Write `docs/specs/0011-calendar.spec.md` with rules CALENDAR-1 and up. Add 0011 to the order in `CLAUDE.md`.
3. You approve the specification. **Nothing is built before that.**
4. A Sonnet agent builds the code, the backend tests and the browser tests.
5. Opus review. I recommend one combined review, because the calendar only reads data. You decide when you approve the specification.
6. The Sonnet agent fixes the confirmed findings. You get a pull request.

## Verification

- Backend tests from the rules: several exercises on one day, order of the list, a deleted or moved workout, an invalid day, no login.
- Browser tests on iPhone (WebKit) and desktop (Chromium): dot, list, change of month (also December to January and February in a leap year), jump to the exercise, unsaved input, no connection, size on the screen.
- `uv run pytest`, `ruff`, `mypy`, `npm run lint`, `npm run typecheck`. All 8 pipeline checks are green, and the browser job passes 3 times.
- You look at screenshots in light and dark mode before the merge.
