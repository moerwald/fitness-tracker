# ADR 0011: Shared helpers are modules by topic

- **Status:** Proposed
- **Date:** 2027-01-02

## Context

Each feature was built by a new agent. So some code exists two or more times, such as the setup of a router, the header with the server time and the safe writing of a file. ADR 0005 gives each feature its own file, but does not say where shared code belongs.

## Decision

- Code that two or more features need is in a helper module. Each module has one topic, such as HTTP routing, database or files.
- A helper module holds functions. A class is used only where there is state to keep.
- There is no module for everything, such as `utils.py` or `helpers.js`. Only the tests have a `helpers.py` in each test folder.
- Code that only looks similar but follows different rules stays separate.
- Programs on the server import only helpers that use the standard library. `update_data.py` imports nothing of the app, so it keeps its own copies, and a test compares them.

## Not chosen

| Option | Why not |
|---|---|
| Classes with static methods, as in C# | Unusual in Python, and one more level without a benefit |
| One helper file for all | It grows without limit, and every file would depend on it |

## Consequences

- A shared rule is changed in one place.
- Before new code is written, somebody has to look for an existing helper.
- A change of a helper affects several features, so all tests have to run.
