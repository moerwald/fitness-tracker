# Plan 0003: Body weight

- **Status:** Implemented
- **Specification:** [0003-body-weight.spec.md](../specs/0003-body-weight.spec.md)

## Goal

The user logs their body weight and sees in a chart how it changes over time.

## Decisions by the user

- There is one value per day. A new value replaces the old one, after a question.
- Body weight is part of the tab "Fortschritt" and is chosen there like an exercise. There is no third tab.
- Only the weight and the date are entered: no note and no body fat.
- There is no target weight.

## Not in scope

- Export: plan 0004
- Body mass index or other calculated values

## Approach

Needs the progress chart (0002) and uses its chart and time ranges. The values get their own database table. Then the usual workflow: implementation, code review, security review.
