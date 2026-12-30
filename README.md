# fitness-tracker

A gym tracker for one person, made for the phone. You log one exercise at a time (date, weight and reps for each set, optional note) and see the history of each exercise. The text in the app is German.

## Start

You need [uv](https://docs.astral.sh/uv/).

```sh
uv run uvicorn --factory fitness_tracker.app:create_app --host 127.0.0.1 --port 8000
```

Then open <http://127.0.0.1:8000>.

There is no login yet. Keep `--host 127.0.0.1`, so that only your own computer can reach the app.

## Data

All data is in one SQLite file, `data/fitness-tracker.db`. To use another file, set the environment variable `FITNESS_TRACKER_DB` to its path.

## Backup

Stop the app and copy the database file somewhere safe. To restore, stop the app and copy the file back.

## License of included software

The page uses Alpine.js (MIT). Its license is in `fitness_tracker/static/vendor/`.
