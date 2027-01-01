# fitness-tracker

A gym tracker for one person, made for the phone. You log one exercise at a time (date, weight and reps for each set, optional note), see the history of each exercise and a chart of your progress. You can also log your body weight, one value per day, and see how it changes. The text in the app is German.

## Start

You need [uv](https://docs.astral.sh/uv/).

```sh
uv run uvicorn --factory fitness_tracker.app:create_app --host 127.0.0.1 --port 8000
```

Then open <http://127.0.0.1:8000>. Before you can log in, [set a password](#password).

Keep `--host 127.0.0.1`, so that only your own computer can reach the app. It is not ready for the internet: HTTPS and a limit for the size of requests are missing.

## Start in Docker

You need [Docker](https://docs.docker.com/get-docker/): Docker Desktop, or Docker Engine 28 or newer with Compose. Older versions can let other devices in your local network reach ports on `127.0.0.1`. In the project folder:

```sh
docker compose up --build -d
```

Then [set a password](#password) and open <http://127.0.0.1:8000>. Only your own computer can reach it: the app is not ready for the internet yet. Run the same command again after an update. `docker compose down` stops the app and keeps your data. **`docker compose down -v` deletes your data.**

To update with the newest security fixes, get the new code and run:

```sh
docker compose build --pull --no-cache && docker compose up -d
```

## Password

One password protects all data. The app has none until you set it, and until then nobody gets in. Set it for the first time, and change it later, with this command:

```sh
uv run python -m fitness_tracker.set_password                   # without Docker
docker compose exec app python -m fitness_tracker.set_password  # with Docker, while the app runs
```

It asks twice and shows nothing while you type. The password needs at least 12 characters. The command logs out all devices and ends a waiting time.

In the app you can change it under "Menü" → "Passwort ändern", with the old password. That logs out all other devices; the one you use stays logged in. If the answer gets lost, tap "Speichern" again. A forgotten password can only be set with the command. "Abmelden" and "Überall abmelden" are under "Menü" too.

A device stays logged in for 90 days after its last visit. After 5 wrong passwords in a row nobody can log in for a minute, and each further wrong one doubles the time, up to an hour. A wrong old password counts too. Devices that are logged in keep working.

If you use another database file (`FITNESS_TRACKER_DB`), set the variable for the command too: the password is stored in that file.

For scripts, `--stdin` reads the password from the first line of standard input. Do not write the password into the command itself: it would stay in the history of your command line.

## A lost phone

The app stays logged in on the phone, so the phone's own lock is the real protection. If you lose it, log out all devices: tap "Menü" → "Überall abmelden" on another device, or run the password command on the server. Make sure that you can reach the server without the phone, for example without a key or a code that only the phone has. A browser on the phone may fill in the saved password, so whoever finds it could change it. If all other devices are logged out too, set a new password with the command on the server.

If somebody else may have a copy of the login of your device, tap "Menü" → "Überall abmelden" on that device: this ends the copy too. Changing the password in the app does not.

## Data

All data is in one SQLite file, `data/fitness-tracker.db`. To use another file, set the environment variable `FITNESS_TRACKER_DB` to its path.

The file also holds a hash of the password and of each login. Keep a copy of it as safe as the data.

In Docker the file is on the volume `fitness-tracker_data`, separate from the `data/` folder.

## Backup

Without Docker: stop the app and copy the database file somewhere safe. To restore, stop the app and copy the file back.

## Checks

GitHub Actions runs these checks for every pull request and every change on `main` (`.github/workflows/pipeline.yml`). Once a week the last three and `build` run again on `main`.

| Check | What it does |
|---|---|
| `code` | lock file, Python, JavaScript, CSS and HTML lint, type checks for Python and JavaScript |
| `backend-tests` | `pytest` |
| `build` | builds the Docker image that the later checks use |
| `container` | the app starts, and a saved workout survives a new container |
| `browser` | iPhone size with WebKit, desktop size with Chromium. A failed run has the screenshots for download. |
| `secret-scan` | passwords, keys and tokens in the files and the history |
| `dependency-scan` | known problems in the Python libraries |
| `image-scan` | known problems and secrets in the image |

A known problem fails the check if a fixed version exists and it is "high" or "critical", or has no level yet. All others are warnings on the page of the run. `image-scan` also fails when the system in the image gets no security updates any more.

Not scanned, a known and accepted limit: the stored JavaScript libraries, and Python itself. Merge Dependabot's pull requests for a new Python version soon.

`secret-scan` also finds simple passwords written as quoted text, such as `password = "..."`. A finding stays as long as it is in the history.

GitHub stops the weekly run after 60 days without activity in the repository. To turn it on again: **Actions** → **pipeline** → **Enable workflow**.

Dependabot opens pull requests once a week, for versions that are at least 7 days old. Updated by hand: the versions of Node, uv and Python in `.github/workflows/pipeline.yml`, and of the scanners in `ci/get_scanner.sh`. When Dependabot moves the image in the `Dockerfile` to a new Python version, change `UV_PYTHON` in the workflow too.

A pull request can change the checks themselves. Before you merge one from someone else, look at its changes in `.github/`, `ci/` (also the scanner configuration), `Dockerfile` and the lock files (`uv.lock`, `package-lock.json`). Read the whole pull request before you run its checks on your own computer: they execute its code, and `npm run lint` executes the modules of the page too.

### Run them on your computer

```sh
uv run ruff check && uv run ruff format --check && uv run pytest
uv run --group browser mypy
npm ci && npm run lint && npm run typecheck   # needs Node 22.22 or 24.8 or newer
docker build -t fitness-tracker .
python3 ci/container.py check
```

Browser tests. They run only against the test app, which has its own port (8765) and data, so your own app can keep running.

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

The page uses Alpine.js and Chart.js (both MIT). Their licenses are in `fitness_tracker/static/vendor/`.
