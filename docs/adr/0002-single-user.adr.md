# ADR 0002: One user with one password

- **Status:** Accepted
- **Date:** 2026-12-30

## Context

Only one person uses the app, but it will be reachable from the internet.

## Decision

There are no accounts. One password protects all data. It is set on the server and is never stored in the code.

## Consequences

- No registration, user management or password reset by email.
- Support for more users later would need a change of the data model.
