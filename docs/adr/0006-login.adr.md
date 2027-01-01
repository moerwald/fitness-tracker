# ADR 0006: How the login works

- **Status:** Accepted
- **Date:** 2027-01-01

## Context

One password protects all data (ADR 0002). The app will be public, and the user wants to stay logged in on the phone, to log out single or all devices, and to change the password on the server.

## Decision

- The password is stored only as a salted hash in the database, made with scrypt from Python's standard library.
- After the login, the browser gets a cookie with a long random value. The database stores only a hash of this value, with the time of the last visit.
- The cookie cannot be read by JavaScript (`HttpOnly`), is not sent by other websites (`SameSite=Strict`), and is sent only over HTTPS when the app is opened over HTTPS (`Secure`).
- All addresses under `/api` need the login, except logging in itself. The page without data (HTML, CSS, JavaScript) is public.

## Alternatives

- Basic authentication of the browser or the web server: no "Überall abmelden", and an ended login would interrupt typing.
- Signed tokens (JWT) without storage: a single device could not be logged out.
- A login service of another company: one more dependency and account for a single user.

## Consequences

- No new library is needed.
- Whoever can read the database file sees the data anyway, but not the password.
- A backup contains the hash of the password. It must be kept as safe as the data.
