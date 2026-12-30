# Plan 0001: Training

- **Status:** Approved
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

A first version of this feature is already in the code. After the specification is approved, the code is changed where it does not match, and backend tests are written from the rules. Then follow the code review and the security review.

Known differences between the code and the draft specification:

- Dates in the future are accepted (TRAINING-4, TRAINING-16).
- Notes are limited to 500 characters and one line (TRAINING-10).
- An existing exercise gives only an error, not a suggestion, and "Überzug" and "überzug" count as different (TRAINING-12).
- Exercises cannot be renamed (TRAINING-13).
