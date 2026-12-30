# ADR 0001: Lightweight stack without a build step

- **Status:** Accepted
- **Date:** 2026-12-30

## Context

The user wants a Python backend with a SQLite database, and an HTML page with a very lightweight JavaScript framework that can show charts.

## Decision

- Backend: FastAPI with Python's built-in `sqlite3`, no ORM
- Page: plain HTML with Alpine.js, charts with Chart.js
- Both JavaScript libraries are stored in the repository. There is no frontend build step.

## Consequences

- Little code and few dependencies; the page loads nothing from other servers.
- JavaScript libraries must be updated by hand.
- SQLite is one local file, so the app runs on one server only. That is enough for one user.
