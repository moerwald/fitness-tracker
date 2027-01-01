# Plan 0001: Training

- **Status:** Implemented
- **Specification:** [0001-training.spec.md](../specs/0001-training.spec.md)

## Goal

The user logs an exercise at the gym: date, weight and reps for each set, and an optional note. All workouts are kept in a history.

## In scope

- Add, rename and delete exercises
- Log, change and delete workouts
- Optional note per workout
- German text in this part of the app

## Not in scope

- Progress chart: plan 0002
- Training plans with several exercises: not wanted

## Approach

The feature is built new from the approved specification, together with the basic project setup. The backend tests are written from the rules. Then follow the code review and the security review.

Login comes later (0005), so until then the app must only be used on the local computer.
