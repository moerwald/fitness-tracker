# Plan 0006: Build pipeline

- **Status:** Implemented
- **Specification:** [0006-build-pipeline.spec.md](../specs/0006-build-pipeline.spec.md)
- **Decision record:** [0004-container-and-pipeline.adr.md](../adr/0004-container-and-pipeline.adr.md)

## Goal

Every change is checked automatically on GitHub: code style, tests, the Docker container with the running app, and security.

## Decisions by the user

- It runs for every pull request and every change on `main`.
- Serious security problems that have a fix stop the merge. All others are only a warning.
- There are a few browser tests, based on the specifications.
- The Docker image is not published before the login (0005) exists.

## In scope

- GitHub Actions workflow for backend and frontend
- Docker image of the app, with the database on a volume
- Browser tests against the running container
- Security checks and Dependabot

## Not in scope

- Publishing the image: after the login (0005)
- Installing the app on the server, HTTPS and backups: hosting (0007)

## Approach

1. Training (0001) must be finished first, so there is code to build and test.
2. Then the usual workflow: implementation, code review, security review.
3. The user turns on the lock for `main` in the GitHub settings (PIPELINE-11).
