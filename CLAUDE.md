# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What the app is

A gym tracker for one person, used mainly on a phone at the gym. The user logs one exercise at a time (date, then weight and reps for each set) and sees in a chart per exercise how their strength grows over time.

Example: lat pulldown, 3 sets of 15 reps with 40, 50 and 60 kg. Weeks later the same exercise is logged with more weight, and the chart goes up.

FastAPI + SQLite backend, plain HTML + Alpine.js + Chart.js frontend. Keep it lightweight: no frontend build step and no heavy framework.

## Decisions by the user

- One user only: no accounts and no user management, just one password.
- The text in the app is German. Code, comments and docs are English.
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
- To see the status of all documents: `grep -rn "Status:" docs`
- Write an ADR for every architectural decision (context, decision, consequences). Do not rewrite an accepted ADR: add a new one that supersedes it.

## Code patterns

Rules for all new code. The reasons are in `docs/adr/0005-code-structure.adr.md`. Code from before plan 0008 does not follow them yet.

- Python: one router file per feature, Pydantic models in strict mode for input and output, FastAPI dependencies for the database connection and the clock, plain SQL without an ORM, mypy in strict mode.
- JavaScript: one ES module per topic, types as JSDoc comments, no build step.
- Python checks every rule. Checks in the page are only for convenience.

## Workflow for every new feature

The user wants these steps for each new feature, in this order. The main session plans and coordinates; it does not write the feature code itself.

1. **Plan** the feature with the user and save the plan. Ask about open decisions instead of assuming. Write no code yet.
2. **Specify** it: numbered rules (such as `TRAINING-1`) in Given / When / Then form, including error cases. Write it together with the user: ask questions, add the answers, show the result, repeat. **Until the user explicitly approves the specification, build nothing:** no code, no tests, no implementation agent.
3. **Implement** with a new agent on Sonnet (Agent tool, `model: "sonnet"`). It starts without this conversation, so give it the path of the specification and everything else it needs. It writes the code and the backend tests. Each test comes from a rule and names it. If a rule is unclear or missing, it reports that back instead of guessing.
4. **Code review** with a new agent on Opus (`model: "opus"`): does the code fulfill every rule, does each test check its rule, and are there bugs?
5. **Security review** with a second, separate agent on Opus (`model: "opus"`). The app will be public on the internet, so check at least login, access to data, input handling and secrets.
6. **Fix** confirmed findings with the Sonnet agent, then run the tests and lint. If a finding would change the specification, ask the user first.
7. **Report** to the user: what was built, what both reviews found, and what is still open.

Both reviewers only report; they do not change code. If a test fails, change the code, not the specification.

## Roadmap

1. German text
2. Optional note per workout
3. Body weight with its own chart
4. CSV export that opens correctly in German Excel
5. Login with one password
6. Build pipeline: GitHub Actions, Docker image, tests and security checks
7. Hosting: HTTPS, daily database backup, home screen icon

Steps 1 to 5 are specified in this order: 0001 training (with notes), 0002 progress, 0003 body weight, 0004 export, 0005 login. The build pipeline is 0006 and is built right after 0001. Hosting is 0007. The code structure (plan 0008, ADR 0005) comes after 0006 and before 0002; it changes no behavior. The German text belongs to each of them.

The first draft of the code was deleted on purpose. Every feature is built new from its approved specification.

Offline use is not planned.

## Commands

```sh
uv run uvicorn --factory fitness_tracker.app:create_app --host 127.0.0.1 --port 8000  # run (add --reload while developing)
uv run pytest                                                                       # all tests
uv run pytest -k test_training_4_future_date_is_rejected                            # one test
uv run ruff check                                                                   # lint
uv run ruff format                                                                  # format
npm ci && npm run lint                                                              # JavaScript, CSS and HTML lint
docker compose up --build -d                                                        # run in Docker, with the data on a volume
docker build -t fitness-tracker . && python3 ci/container.py check                  # check the container
python3 ci/container.py start                                                       # test app for the browser tests (stop: ... stop)
uv run --group browser pytest browser_tests --browser chromium                      # browser tests (iPhone: --browser webkit --device "iPhone 15")
```

Set `FITNESS_TRACKER_DB` to try things without touching the real data in `data/`.

## Architecture

- `create_app(db_path, clock)` in `fitness_tracker/app.py` holds all routes. Tests pass a temporary database and a fixed clock. "Today" comes only from that clock, converted to Europe/Berlin. `GET /api/exercises/{id}/template` pre-fills the form for a new workout and sends the server time (`X-Server-Time`), so that the page can follow midnight without trusting the clock or time zone of the phone (`berlinDay` in `app.js`).
- The app answers only for `ALLOWED_HOSTS` in `app.py` (tests use `base_url="http://127.0.0.1"`), and sends a Content-Security-Policy without inline styles or scripts.
- Each new form has a random `form_id`, unique in the database, so that repeating a save whose answer got lost stores nothing twice.
- In the page, user actions go through `run()`, which disables the controls meanwhile. `reload()` fetches data again and never throws, so a failed reload is not mistaken for a failed save.
- All rules are checked in the server (`validation.py`; the limit of 50 sets is repeated in `app.js`). The page sends unreadable input as typed, so that the server rejects it with its German message.
- Every error response is `{"message": <German text>}`, also for framework errors (handlers in `app.py`). The page shows `message` as it is. Raise `ApiError` for new errors.
- Change the schema only by appending to `MIGRATIONS` in `db.py` (versioned by `PRAGMA user_version`), so that existing data is kept.
- Exercise names are unique through the `name_key` column (casefolded, NFC), because SQLite ignores only ASCII case.
- The pipeline is `.github/workflows/pipeline.yml`, its scripts are in `ci/`. Its job names are required checks on `main`: do not rename them without telling the user. Node is used only for linting.
- The page is `static/index.html` + `static/app.js`, without a build step. Show user text only with `x-text`, never as HTML. Browser dialogs and native date display would not be German, so the page has its own confirm dialog and draws the date itself over an invisible date input.
