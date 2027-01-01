# Plan 0005: Login

- **Status:** Implemented
- **Specification:** [0005-login.spec.md](../specs/0005-login.spec.md)
- **Decision record:** [0006-login.adr.md](../adr/0006-login.adr.md)

## Goal

Nobody can see or change the data without the password. This is needed before the app is reachable from the internet (0007).

## Decisions by the user

- One password, no accounts (ADR 0002).
- A device stays logged in for 90 days after the last visit.
- After several wrong passwords there is a waiting time that gets longer. Devices that are logged in keep working.
- There are two buttons: "Abmelden" for this device and "Überall abmelden" for all devices.
- The password is changed only on the server, with one command. This logs out all devices.
- If the login ends while I am typing, the app asks for the password and keeps the input.
- The login is also needed on the own computer. There is no switch to turn it off.

## Not in scope

- HTTPS, the public server and the size limit for requests: plan 0007
- Login with Face ID or a second factor
- Changing or resetting the password in the app

## Approach

Everything under `/api` is locked in one central place, so that a new feature is protected without extra work. A test goes through all addresses of the app and expects a refusal without a login. Then the usual workflow: implementation, code review, security review.
