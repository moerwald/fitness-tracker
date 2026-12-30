# ADR 0003: Small rented server

- **Status:** Accepted
- **Date:** 2026-12-30

## Context

The user wants to use the app on a phone at the gym. The alternative was a computer at home, reached over the private network Tailscale.

## Decision

The app runs on a small rented server.

## Consequences

- It is always on and reachable from everywhere, but has a monthly cost and needs a domain name.
- It is public, so login, HTTPS, backups and security reviews are required.
