# Plan 0002: Progress chart

- **Status:** Implemented
- **Specification:** [0002-progress.spec.md](../specs/0002-progress.spec.md)

## Goal

The user sees in a chart for each exercise how their strength grows over time.

## Decisions by the user

- The chart can show three values: heaviest set, volume and most reps. There is no estimated one-rep maximum.
- The time range can be chosen: 3 months, 1 year or everything.
- The chart has its own tab, so the training page stays short.
- There are no extra numbers such as the change since the start or a personal best.

## Not in scope

- Body weight: plan 0003
- Comparing several exercises in one chart

## Approach

Needs the training feature (0001). The chart is drawn with Chart.js (ADR 0001), stored in the repository. Then the usual workflow: implementation, code review, security review.
