# ADR 0004: One container, built and tested by GitHub Actions

- **Status:** Proposed
- **Date:** 2026-12-30

## Context

The app will run on a small rented server (ADR 0003). Every change should be tested in the same form in which it will run there. The code is on GitHub.

## Decision

- The app runs in one Docker container with backend and page together.
- SQLite is a file and not a server, so there is no database container. The file is on a Docker volume.
- GitHub Actions builds the image and runs all checks against it.

## Consequences

- What was tested is what will run on the server.
- The volume must be part of the backup (hosting, 0007).
- The pipeline depends on GitHub. The single checks can also be run locally.
