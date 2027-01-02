# Plan 0012: Shared helpers

- **Status:** Implemented
- **Specification:** none, because the behavior stays the same
- **Decision record:** [0011-shared-helpers.adr.md](../adr/0011-shared-helpers.adr.md)

## Goal

Eight features were built one after the other, each by a new agent. Some code now exists two or more times. You want one place for each shared task, several small helpers by topic, no unnecessary global variables, and a fix for other bad practices.

**The behavior of the app stays the same.** So there is no specification, as with plan 0008.

## Decisions by the user

- Helpers are **modules with functions**, one file for each topic. This is like a static class in C#. There is no file for "everything".
- All areas are refactored, in **3 pull requests**.

**Order:** before the iPhone icon and the CSV export. The export can then use the new helpers.

## Part 1: Python app

- [x] Part 1

| Topic | Found | Change |
|---|---|---|
| HTTP routing, new `routing.py` | 6 files create the same router with the same comment. 3 files set the header `X-Server-Time` by hand. `app.py` and `login.py` both decide what a page file is. | `feature_router()`, `send_server_time()`, `is_page_file()` |
| Errors, `errors.py` | 4 places build an error answer by hand (`app.py`, `login.py`) | `error_response()` |
| Database, `db.py` | 5 places in the routes write `BEGIN IMMEDIATE` as text | `start_writing(conn)` |
| Checks, `validation.py` | The check of a stored day exists 2 times, the model `Saved` 2 times (`workouts.py`, `body_weight.py`) | One of each |
| Login | `login.py` has 496 lines and 4 topics | `passwords.py` (hash, rules, counting), `sessions.py` (sessions, cookie), `login.py` (lock of the app, routes) |

The lock `refuse()` stays the only place that protects the app.

## Part 2: Page and test tools

- [x] Part 2

**Page** (`fitness_tracker/static/`):
- New `messages.js`: "Laden fehlgeschlagen. …" (4 times), "Keine Verbindung zum Server." (2 times) and the text `GONE`. Then `calendar.js` does not import from `tracker.js` anymore.
- `numbers.js`: one pattern for a decimal number (now in `form.js` and `weight.js`).
- One description of the tracker type. Now `progress.js`, `calendar.js` and `weight.js` each have their own.
- One small helper for "only the latest request counts" (now in `tracker.js`, `progress.js` and `calendar.js`).
- A new module needs its `modulepreload` line in `index.html`.

**Test tools:**
- New `browser_tests/helpers.py`. Now test files import helpers from other test files.
- New shared module in `ci/`: run a command, send a request, type in a terminal. Now `backup_test.py`, `server_test.py`, `update_test.py` and `container.py` have their own copies.
- Remove the two changeable global variables `server_name` (`ci/container.py`) and `build_number` (`ci/update_test.py`).

## Part 3: Backup and update programs

- [x] Part 3

| Topic | Found | Change |
|---|---|---|
| Files, new `files.py` | Safe file writing exists 3 times (`backup.py`, `database_file.py`, `update.py`). The time stamp for kept files exists 2 times. | `write_whole()`, `time_stamp()` |
| Time limit, new `time_limit.py` | 2 times (`backup.py`, `update.py`) | One function. The caller says which error it raises. |
| Hidden input, new `terminal.py` | 2 times (`backup.py`, `set_password.py`) | `hidden_input()` |
| Database, `db.py` | The names of the SQLite side files and the query for the schema version are repeated | `SIDE_FILES`, `schema_version()` |

- These files use the standard library only and work with Python 3.12. Files for the server are added to `FILES` in `tests/test_server_files.py`.
- New images also work with the old server files. So the number in `server/version` stays, and only the checksum in the test changes (also in part 1, because of `db.py`).
- `update_data.py` keeps its own copies. It runs inside the old image and must not import anything. A test checks that its values are the same.
- Two small improvements are possible here: the backup settings are also safe after a power cut, and input with wrong characters gives a message instead of a crash. Nothing else may change.

## What stays, and why

- **Global variables in the app:** Python has no changeable ones, only constants. JavaScript has 5 (`clockSkew`, `logins`, `onRefused`, `library`, `setKey`). Each is private to its module, and there is only one page. They are needed.
- **Settings at the top of `update.py`:** they are read once and never change.
- **The weight checks** for training and body weight look similar, but have different rules.
- **`update.py` and `tracker.js` are long**, but each has one topic. A split of `update.py` before its first use on a real server has more risk than benefit.

## Steps

1. Save this plan as `docs/plans/0012-shared-helpers.plan.md`. Add 0012 to the order in `CLAUDE.md`. Write ADR 0011 "Shared helpers are modules by topic". You accept the ADR.
2. For each part, one after the other: a Sonnet agent does the change, Opus reviews it, the Sonnet agent fixes the findings, then a pull request.
   - Parts 1 and 3: code review and a separate security review. **You look at them before the merge**, because they touch login, backup and updates.
   - Part 2: one combined review. I merge it when all checks are green, if the look of the page is the same.
3. Each part updates the architecture text in `CLAUDE.md`, with the rule: look for a helper before you write a new one.

## Verification

- All backend, browser, server, backup and update tests pass. **What they check does not change.** Only imports and setup may change, for example `login.SCRYPT` in `tests/conftest.py`. The reviewers check this.
- Part 1: a script sends the same requests to the old and the new app. Status, headers and body must be equal (apart from time and cookie values).
- Part 2: screenshots before and after are equal, on iPhone and desktop, in light and dark mode.
- Part 3: `ci/backup_test.py`, `ci/update_test.py` with all its interruptions, and `ci/server_test.py` on both Ubuntu versions. The reviewer also checks that file rights, and writing on Windows, are as before.
- `uv run pytest`, `ruff`, `mypy`, `npm run lint`, `npm run typecheck`. All 8 pipeline checks are green, and the browser job passes 3 times for each pull request.
