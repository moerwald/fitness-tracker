# fitness-tracker

A gym tracker for one person, made for the phone. You log one exercise at a time (date, weight and reps for each set, optional note) and see the history of each exercise. The text in the app is German.

## Start

You need [uv](https://docs.astral.sh/uv/).

```sh
uv run uvicorn --factory fitness_tracker.app:create_app --host 127.0.0.1 --port 8000
```

Then open <http://127.0.0.1:8000>.

There is no login yet. Keep `--host 127.0.0.1`, so that only your own computer can reach the app.

## Start in Docker

You need [Docker](https://docs.docker.com/get-docker/) with Compose. In the project folder:

```sh
docker compose up --build -d
```

Then open <http://127.0.0.1:8000>. Only your own computer can reach it, because there is no login yet. Run the same command again after an update. `docker compose down` stops the app and keeps your data. **`docker compose down -v` deletes your data.**

## Data

All data is in one SQLite file, `data/fitness-tracker.db`. To use another file, set the environment variable `FITNESS_TRACKER_DB` to its path.

In Docker the file is on the volume `fitness-tracker_data`, separate from the `data/` folder.

## Backup

Without Docker: stop the app and copy the database file somewhere safe. To restore, stop the app and copy the file back.

## Checks

GitHub Actions runs these checks for every pull request and every change on `main` (`.github/workflows/pipeline.yml`). Once a week the last three and `build` run again on `main`.

| Check | What it does |
|---|---|
| `code` | lock file, Python, JavaScript, CSS and HTML lint |
| `backend-tests` | `pytest` |
| `build` | builds the Docker image that the later checks use |
| `container` | the app starts, and a saved workout survives a new container |
| `browser` | iPhone size with WebKit, desktop size with Chromium. A failed run has the screenshots for download. |
| `secret-scan` | passwords, keys and tokens in the files and the history |
| `dependency-scan` | known problems in the Python libraries |
| `image-scan` | known problems and secrets in the image |

A known problem fails the check if it is "high" or "critical" and a fixed version exists. All others are warnings on the page of the run. The stored JavaScript libraries are not scanned.

Dependabot opens pull requests for new versions once a week. The versions of Node and uv in the workflow and of the scanners in `ci/get_scanner.sh` are updated by hand.

### Run them on your computer

```sh
uv run ruff check && uv run ruff format --check && uv run pytest
npm ci && npm run lint                  # needs Node 22.22 or 24.8 or newer
docker build -t fitness-tracker .
python3 ci/container.py check
```

Browser tests. Stop your own app first, because both use port 8000. The test app has its own data.

```sh
uv run --group browser playwright install webkit chromium    # once
python3 ci/container.py start
uv run --group browser pytest browser_tests --browser webkit --device "iPhone 15"
uv run --group browser pytest browser_tests --browser chromium
python3 ci/container.py stop
```

## Lock `main`

Do this once, after the pipeline has run for the first time. GitHub only offers checks that it has seen.

1. Open the repository on GitHub: **Settings** → **Rules** → **Rulesets** → **New ruleset** → **New branch ruleset**.
2. **Ruleset Name:** `main`. **Enforcement status:** **Active**. Leave the **Bypass list** empty.
3. **Target branches** → **Add target** → **Include default branch**.
4. Keep **Restrict deletions** and **Block force pushes** on.
5. Turn on **Require a pull request before merging**. Keep **Required approvals** at `0`, because you cannot approve your own pull request.
6. Turn on **Require status checks to pass**. With **Add checks**, add all eight: `code`, `backend-tests`, `build`, `container`, `browser`, `secret-scan`, `dependency-scan`, `image-scan`.
7. **Create**.

Add all eight: when `build` fails, GitHub skips the checks that need it, and a skipped check does not block a merge.

In a private repository, GitHub enforces rulesets only with a paid plan.

## License of included software

The page uses Alpine.js (MIT). Its license is in `fitness_tracker/static/vendor/`.
