# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What the app is

A gym tracker for one person, used mainly on a phone at the gym. The user logs one exercise at a time (date, then weight and reps for each set) and sees in a chart per exercise how their strength grows over time.

Example: lat pulldown, 3 sets of 15 reps with 40, 50 and 60 kg. Weeks later the same exercise is logged with more weight, and the chart goes up.

FastAPI + SQLite backend, plain HTML + Alpine.js + Chart.js frontend. Keep it lightweight: no frontend build step and no heavy framework.

## Decisions by the user

- One user only: no accounts and no user management, just one password.
- The text in the app is German. Code, comments and docs are English.
- Answer the user in ASD-STE100 Simplified Technical English: short sentences, active voice, one instruction in each sentence, one meaning for each word.
- Exercises are logged one at a time. Training plans with several exercises are not wanted.
- The app will run on a small rented server.
- Backend tests come from specifications that the user defines, never from the existing code. If a behavior has no specification, ask the user for one instead of writing a test for what the code does now.

## Plans, specifications and decisions

| Document | Path |
|---|---|
| Plan | `docs/plans/NNNN-<feature>.plan.md` |
| Specification | `docs/specs/NNNN-<feature>.spec.md` |
| Architectural decision record (ADR) | `docs/adr/NNNN-<topic>.adr.md` |

- Numbers have four digits and are never reused. A plan and its specification share number and name. ADRs have their own numbers.
- Each document has a status at the top. Plan and specification: Draft, Approved, Implemented. ADR: Proposed, Accepted, Superseded. Only the user approves or accepts.
- If a plan has more than one part, give each part a checkbox. Set the checkbox in the pull request that implements the part.
- To see the status of all documents: `grep -rn "Status:" docs`
- Write an ADR for every architectural decision (context, decision, consequences). Do not rewrite an accepted ADR: add a new one that supersedes it.

## Code patterns

Rules for all code. The reasons are in `docs/adr/0005-code-structure.adr.md`.

- Python: one router file per feature, Pydantic models in strict mode for input and output, FastAPI dependencies for the database connection and the clock, plain SQL without an ORM, mypy in strict mode, type aliases with the `type` statement.
- JavaScript: one ES module per topic, types as JSDoc comments, no build step.
- Shared code is in helper modules, one for each topic (ADR 0011). Look for a helper before you write a new one. There is no module for everything.
- Python checks every rule. Checks in the page are only for convenience.

## Workflow for every new feature

The user wants these steps for each new feature, in this order. The main session plans and coordinates; it does not write the feature code itself.

1. **Plan** the feature with the user and save the plan. Ask about open decisions instead of assuming. Write no code yet.
2. **Specify** it: numbered rules (such as `TRAINING-1`) in Given / When / Then form, including error cases. Write it together with the user: ask questions, add the answers, show the result, repeat. **Until the user explicitly approves the specification, build nothing:** no code, no tests, no implementation agent.
3. **Implement** with a new agent on Sonnet (Agent tool, `model: "sonnet"`). It starts without this conversation, so give it the path of the specification and everything else it needs. It writes the code and the backend tests. Each test comes from a rule and names it. If a rule is unclear or missing, it reports that back instead of guessing.
4. **Code review** with a new agent on Opus (`model: "opus"`): does the code fulfill every rule, does each test check its rule, and are there bugs?
5. **Security review** with a second, separate agent on Opus (`model: "opus"`). The app runs on a server that only the user's own devices reach (ADR 0008), and may get a public address later, so check at least login, access to data, input handling and secrets.
6. **Fix** confirmed findings with the Sonnet agent, then run the tests and lint. If a finding would change the specification, ask the user first.
7. **Report** to the user: what was built, what both reviews found, and what is still open.

Small features get one combined review: one new agent on Opus does steps 4 and 5 together. Login, access to data, hosting, backup and changes of the database always get both reviews. If it is not clear whether a feature is small, ask the user when the specification is approved.

The reviewers only report; they do not change code. If a test fails, change the code, not the specification.

## Pull requests

Assess every pull request before the merge: does a person have to look at it? Write the result and the reason in the pull request, and tell the user.

- **Human review needed:** tell the user what to look at, and wait for their yes. This is so for login, access to data, hosting, backup, updates, changes of the database, rights or secrets in the pipeline, a new or changed look of the app, an open finding, something important that could not be tested, and whenever it is not clear.
- **No human review needed:** merge it when the reviews of the workflow are done, their findings are fixed and all checks are green. Then tell the user what was merged.

## Roadmap

1. German text
2. Optional note per workout
3. Body weight with its own chart
4. CSV export that opens correctly in German Excel
5. Login with one password
6. Build pipeline: GitHub Actions, Docker image, tests and security checks
7. Hosting: HTTPS, daily database backup, home screen icon
8. Calendar with the workouts of each day

Steps 1 to 5 are specified in this order: 0001 training (with notes), 0002 progress, 0003 body weight, 0004 export, 0005 login. The build pipeline is 0006 and is built right after 0001. Hosting is 0007. The code structure (plan 0008, ADR 0005) comes after 0006 and before 0002; it changes no behavior. The calendar is 0011 and comes after the updates of 0007, before its icon and 0004. The shared helpers (plan 0012, ADR 0011) come after the calendar and before that icon; they change no behavior. The burger menu is 0013 and comes before that icon. The history in steps of 10 is plan 0014 (TRAINING-22 and 23) and comes after the burger menu, also before that icon. The German text belongs to each of them.

The first draft of the code was deleted on purpose. Every feature is built new from its approved specification.

Offline use is not planned.

## Commands

```sh
uv run uvicorn --factory fitness_tracker.app:create_app --host 127.0.0.1 --port 8000  # run (add --reload while developing)
uv run pytest                                                                       # all tests
uv run pytest -k test_training_4_future_date_is_rejected                            # one test
uv run ruff check                                                                   # lint
uv run ruff format                                                                  # format
uv run --group browser mypy                                                         # Python type check
npm ci && npm run lint                                                              # JavaScript, CSS and HTML lint
npm run typecheck                                                                   # JavaScript type check
docker compose up --build -d                                                        # run in Docker, with the data on a volume
docker build -t fitness-tracker . && python3 ci/container.py check                  # check the container
docker build -t server-test -f ci/server_test.Dockerfile ci                          # test the server scripts:
docker run --rm --network none -v "$PWD:/repo:ro" server-test python3 /repo/ci/server_test.py
python3 ci/backup_test.py                                                           # test the backup (needs docker and age)
python3 ci/update_test.py                                                           # test updates (needs docker, the built image and the image server-test-noble)
python3 ci/container.py start                                                       # test app for the browser tests (stop: ... stop)
uv run python -m fitness_tracker.set_password                                       # set or change the password
uv run --group browser pytest browser_tests --browser chromium                      # browser tests (iPhone: --browser webkit --device "iPhone 15")
```

Set `FITNESS_TRACKER_DB` to try things without touching the real data in `data/`.

## Architecture

Server, in `fitness_tracker/`:

- `app.py`: `create_app(db_path, clock)` puts the app together: security headers, error handlers, page and static files. Tests pass a temporary database and a fixed clock.
- The login (0005, ADR 0006) has three modules: `login.py` (the lock and the routes), `passwords.py` (hash, rules for a new password, counting wrong guesses) and `sessions.py` (the session of each device and its cookie). Everything except `/`, `/static/` and `POST /api/login` needs a login. This is checked in one place, `refuse()` in `login.py`, before any route: a new route is protected without extra work, also outside `/api`. Do not add exceptions. `OnlyHttp` refuses everything but HTTP, such as WebSockets. `refuse()` also rejects changes that a browser says come from another website. `set_password.py` is the command that sets the password. The app can change it too, with the old one (0010, `POST /api/password`): this device keeps its session and cookie, all others end, and the same request sent twice gets the same answer. Every guess at a password goes through `check_password()`, which counts it.
- Backend tests hash passwords cheaply (`cheap_hashing` in `tests/conftest.py`); the app has no setting for that.
- Tests of other features are logged in by `log_in()` in `tests/helpers.py` (the `client` fixture does it); browser tests by the `app` fixture, which shares one stored session. A test that logs out everywhere has to empty `stored_session`.
- One router file per feature, with its Pydantic models and SQL: `exercises.py`, `workouts.py`, `progress.py` (the values of the chart of an exercise), `calendar_days.py` (0011: the days with a workout, and the workouts of one day; not `calendar.py`, a name of the standard library), `body_weight.py` (one value per day; replacing another value needs `replaces` with the stored weight that the user has seen, else 409). `time_ranges.py` says which time ranges of the charts a day belongs to. `db.py` has the schema and the transaction.
- `dependencies.py`: routes get the database (`with database() as conn:` is one transaction), the clock (`Now`, `Today`) and path ids from FastAPI. "Today" comes only from that clock, converted to Europe/Berlin.
- `validation.py`: the base of all models and the checks that features share. A request body arrives as a `dict` and is read with `read(Model, body)` from `errors.py`, after the route has looked for the 404. The exception is `rename_exercise`, which checks the name first. A check is a `BeforeValidator` that raises `ValueError` with the German message, so that Pydantic's own English messages never appear. The order of the fields is the order of the checks.
- Every error response is `{"message": <German text>}`, also for framework errors (handlers in `app.py`). The page shows `message` as it is. Raise `ApiError` for new errors.
- Fetch all rows (`fetchall()`) before you build models from them. A model that refuses a row would otherwise leave the query open, and its lock blocks every later save.
- `routing.py`: a router comes from `feature_router()` (FastAPI's default response writes some numbers differently), the header `X-Server-Time` from `send_server_time()`, and `is_page_file()` says what needs no login and may be cached.
- Before you write shared code, look for a helper (ADR 0011): `routing.py`, `errors.py` (`ApiError`, and `error_response()` for what does not raise), `db.py` (`start_writing()` takes the write lock), `validation.py` (`Day`, `is_stored_day()`, the answer `Saved`).
- For the programs around the app there are also `files.py` (`write_whole()` a file all or nothing, `sync_folder()`, `time_stamp()` for a kept file), `time_limit.py` (`time_limit()` by SIGALRM; the caller names the error), `terminal.py` (`hidden_input()`) and in `db.py` `SIDE_FILES` and `schema_version()`. They use the standard library only. Those that a program on the server imports are in `FILES` of `tests/test_server_files.py`.
- The app answers only for `LOCAL_HOSTS` in `app.py` (tests use `base_url="http://127.0.0.1"`) and for the one name in the setting `FITNESS_TRACKER_HOST`, the address of a server (0007). Behind Tailscale Serve the app sees plain HTTP, so `sessions.py` makes the cookie `Secure` for that name. It sends a Content-Security-Policy without inline styles or scripts. The page and its files are sent with `Cache-Control: no-cache`, so that old and new modules never meet.
- `GET /api/exercises/{id}/template` pre-fills the form for a new workout. It and `GET /api/body-weights` send the server time (`X-Server-Time`), so that the page can follow midnight without trusting the clock or time zone of the phone (`berlinDay` in `dates.js`).
- The history comes in steps of 10 (TRAINING-22, 23): `GET /api/exercises/{id}/workouts` answers `{workouts, older}` and reads all of it in one transaction. A step starts after the last shown workout (`before_day`, `before_id`), not at a position. The page takes "not in the list" for "deleted elsewhere", so every load of the history names the workouts that it must reach in `down_to`, always the one in the form (`reload()` in `tracker.js`).
- Each new form has a random `form_id`, unique in the database, so that repeating a save whose answer got lost stores nothing twice.
- All rules are checked in the server (the limit of 50 sets is repeated in `form.js`). The page sends unreadable input as typed, so that the server rejects it with its German message.
- `db.py` keeps the database file readable for its owner only (HOST-8).
- Change the schema only by appending to `MIGRATIONS` in `db.py` (versioned by `PRAGMA user_version`), so that existing data is kept.
- Exercise names are unique through the `name_key` column (casefolded, NFC), because SQLite ignores only ASCII case.

Page, in `fitness_tracker/static/`, without a build step:

- `index.html`, and ES modules by topic: `app.js` (entry, registers the component), `tracker.js` (the component), `login.js` (logging in and out, part of that component), `account.js` (the menu ☰ at the top, a `<dialog>` that it places below the button, and changing the password, also part of it), `progress.js` (the component of the tab "Fortschritt", inside it, with the charts), `weight.js` (the component for the body weight inside that one: selection, form and history), `calendar.js` (the component of the tab "Kalender", inside the tracker), `plot.js` (the line chart), `form.js` (the workout form), `api.js` (server access: one typed function for each request), `dates.js`, `numbers.js`, `messages.js` (texts that more than one module shows), `latest.js` (of requests that overtake each other, only the latest counts).
- `index.html` preloads every module that `app.js` imports, directly or indirectly, so that they load at once. `npm run lint` checks the list (`ci/modulepreload.mjs`).
- Chart.js is in `vendor/` and is not in `index.html`: `plot.js` loads it when a chart is needed first, so that opening the app stays fast.
- The tab "Fortschritt" fetches its values each time it is shown, but not while a workout is being saved or deleted, or an exercise changed (`store()` in `tracker.js`).
- The tab "Kalender" fetches in the same way. It keeps the shown month and the selected day, and calculates a month from date text (`calendarMonth` in `dates.js`). `GET /api/workout-days` sends `X-Server-Time` too.
- Every request goes through `api()` in `api.js`, which reports a 401 to `lock()`: the app is hidden, not removed, so that all input stays (LOGIN-7). Code that catches errors shows no message for status 401 (`run()`, `reload()`, `load()` in `progress.js`). Whatever shows data or input belongs inside the element that is hidden unless `access === 'in'` (a class, not `x-show`, which shows only a moment later: focus and scroll position need it at once). A new form with unsaved input must be counted in `unsaved()`, so that logging out asks first and other tabs of the browser keep it. A new `<dialog>` must be closed in `closeDialogs()` in `account.js`, so that nothing lies on top of the password field.
- Types are JSDoc comments, checked by TypeScript (`tsconfig.json`). `types/page.d.ts` describes what is used of Alpine.js. The components inside the tracker see it as the type `Tracker` of `tracker.js`.
- In the page, user actions go through `run()`, which disables the controls meanwhile. `reload()` fetches data again and never throws, so a failed reload is not mistaken for a failed save.
- Alpine merges nested components: a name in an inner component silently replaces the same name of the tracker. A `form` or `dirty` in the progress component would switch off the protection of unsaved input. A form in the tab "Fortschritt" needs its own component with its own names, as in `weight.js`. `$refs` of an inner component are not visible to the outer one.
- Ask with `ask()` of the tracker. Just after it opens, the dialog ignores taps (`aria-disabled`, so browser tests wait).
- Show user text only with `x-text`, never as HTML. Browser dialogs and native date display would not be German, so the page has its own confirm dialog and draws the date itself over an invisible date input.

Server (0007, ADR 0008), in `server/`, Bash:

- `setup.sh` sets up a new Ubuntu LTS server and can be run again. It also installs the nightly job and, if the user wants, configures the backup. Tailscale and Tailscale Serve run on the host, the app runs from the same `compose.yaml` as on the own computer, on 127.0.0.1 only (Docker bypasses the firewall). Never Tailscale Funnel.
- Nobody must get locked out: the checks come before the first change, SSH passwords are switched off only with a key in place, and the firewall closes only after a login through Tailscale was seen. Keep this when you change the script, and add a test to `ci/server_test.py`.
- Call a function with system commands plainly: after `||` or in an `if`, bash ignores failing commands inside it.
- `update.sh` (`fitness-tracker-update`, `fitness-tracker-version`) gets the newest server files of `main`, then updates the app. `common.sh` is shared. The name of the server and the image that runs are in `.env`. No secrets in the scripts, their arguments or output.
- `backup.sh` is `fitness-tracker-backup` and `fitness-tracker-restore`. `nightly.sh` is the nightly job (`fitness-tracker-nightly.timer`, 01:15 UTC): backup, then update. `fitness-tracker-recover.timer` finishes an interrupted update.

Backup (0007, ADR 0009):

- `backup.py` runs outside of the app (server as root, or own computer), so it uses the standard library and the program `age` only, and must work with Python 3.12. `s3.py` is its storage client; it has no call that deletes.
- `database_file.py` runs where the app runs: a consistent copy, and replacing the database. No readable copy is written except the data that is kept before a restore.
- Take the copy with `docker compose exec`, never `run`: Docker keeps the output of a container of its own in a log file.
- The storage key and the ping address are in `/etc/fitness-tracker/backup.json` (root only). Never print them or the text of an exception that could hold them.
- A new table needs nothing: the whole database is backed up. A restore also runs `MIGRATIONS`.

Updates (0007, ADR 0010):

- **The number of the server files.** At night only the app is replaced. When a new image needs a changed server file, raise the number in `server/version` **and** in the label in `Dockerfile`. This is always so for a new migration (the backup on the server checks the database with `db.py` of the server), and for another way to run the app. `tests/test_server_files.py` fails on every change of these files and says what to do.
- `update.py` runs on the server as root, from the checkout: standard library, Python 3.12, no code of the new image. `update_data.py` is piped into a container of the old image, so it imports nothing of the app: it has its own copies of the file writing, the time stamp, the name of a kept copy and the side files. `tests/test_update.py` compares the last three, not the writing. Only these containers mount the volume of the kept copies (`/kept`).
- `server/proof` is what an image must prove: the server and `ci/publish.sh` read it. What an image or the app says is untrusted: not into shell arithmetic, and not into the e-mail.
- The phases in `update.py` make every interruption safe. Data is put back only while nobody could save. Keep this, and add a kill point to `ci/update_test.py` for a new step.
- A migration must keep all rows of all old columns: the check before a new version is used refuses everything else. It also uses `/api/exercises`, `/api/body-weights`, the cookie name and the table `session`.
- The server installs only images signed by `pipeline.yml` on `main`. Renaming this file or the repository breaks updates on every server until `fitness-tracker-update` runs.

Test tools (ADR 0011): what several browser test files use is in `browser_tests/helpers.py`. The test programs in `ci/` share `processes.py` (run a command), `web.py` (ask the app, wait for an address) and `terminal.py` (type into a terminal, not for Windows). A script in `ci/` puts the repository into `sys.path` before it imports them, so that it also runs in a container without installed packages.

Pipeline: `.github/workflows/pipeline.yml`, its scripts are in `ci/`. Its job names are required checks on `main`: do not rename them without telling the user. The job `publish` (`ci/publish.sh`) is not one of them: it runs only on `main`, after them. Node is used only for linting and type checks.
