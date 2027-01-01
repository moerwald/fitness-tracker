# Plan 0009: Workouts on two devices

- **Status:** Implemented
- **Specification:** [0009-two-devices.spec.md](../specs/0009-two-devices.spec.md)

## Goal

A page that is out of date does not overwrite or delete a workout that was changed on another device in the meantime. Body weight already has this protection (WEIGHT-13).

## Not in scope

- Renaming or deleting a whole exercise from a page that is out of date
- Updating all open pages at once

## Approach

As for body weight: when I change or delete a workout, the page also sends the workout that it has shown. The server compares it with the stored one and refuses if they differ. The database does not change. Then the usual workflow: implementation, code review, security review.
