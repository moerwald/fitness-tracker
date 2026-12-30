# ADR 0005: Code structure and type checks

- **Status:** Accepted
- **Date:** 2026-12-30

## Context

ADR 0001 decides which libraries are used, but not how. Several features are still to come: progress chart, body weight, export and login. Fresh agents write the code, and they need clear patterns to follow, or every feature will look different.

After the training feature (0001), all routes are in one Python function, input checks are written by hand, and the page has one JavaScript file with more than 400 lines.

How the parts work together:

```
Browser                         Server
+---------------------+  JSON   +------------------+  SQL   +----------+
| HTML + Alpine.js    | ------> | Python (FastAPI) | -----> |  SQLite  |
| shows the page      | <------ | checks the rules | <----- |  file    |
+---------------------+         +------------------+        +----------+
```

JavaScript never accesses the database. Every rule is checked in Python, even if the page checks it too.

## Decision

### Python

- One router file per feature.
- Pydantic models describe all input and output. Error messages for the user stay in German.
- FastAPI's dependency system provides the database connection and the clock.
- Plain SQL without an ORM, as before.
- mypy in strict mode checks all Python code.

### JavaScript

- One ES module per topic, for example server access, form and dates.
- Types are written as JSDoc comments and checked by the TypeScript compiler, which only checks and creates no files. The code stays plain JavaScript.
- Alpine.js and no build step, as before.

## Not chosen

| Area | Option | Why not |
|---|---|---|
| Python | An ORM such as SQLAlchemy | More code than it saves with a few small tables |
| JavaScript | React, Vue or Svelte | Too heavy for this app, and they usually need a build step |
| JavaScript | TypeScript files | Need a build step |

## Consequences

- New features get their own files, so agents and reviewers have less to read.
- Type mistakes are found before the merge.
- There are more files, and TypeScript is one more development tool. It is not part of the app.
