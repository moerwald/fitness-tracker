# Specification 0002: Progress chart

- **Status:** Implemented
- **Plan:** [0002-progress.plan.md](../plans/0002-progress.plan.md)

Workout and set mean the same as in specification 0001. "Today" is the day in Europe/Berlin (TRAINING-16).

Source of each rule: **User** = decided by the user. **Proposal** = suggested by Claude and approved by the user with this specification.

## Tabs

### PROGRESS-1: Own tab (User)

- **When** I open the app
- **Then** I see the tabs "Training", "Fortschritt" and "Kalender" (0011), and "Training" is open
- **When** I open "Fortschritt"
- **Then** I see the chart of the exercise that is selected in "Training"

### PROGRESS-2: Exercise and unsaved input (Proposal)

- **When** I select another exercise in one tab
- **Then** it is also selected in the other tab. Unsaved input is protected as in TRAINING-18.
- **When** I only change the tab
- **Then** the app does not ask, and unsaved input in the form is still there when I come back

## Values

### PROGRESS-3: One point per day (User)

- The chart has one point for each day with at least one workout. All sets of the day count, also from several workouts.
- **Given** these workouts of "Latzug" on 05.10.2026: first 40 kg × 15 and 60 kg × 10, later 50 kg × 12
- **Then** this day has one point, with these values:

| Value | Meaning | Result |
|---|---|---|
| Höchstgewicht | Highest weight of one set | 60 kg |
| Volumen | Weight × reps, added up over all sets | 1.800 kg |
| Meiste Wiederholungen | Highest number of reps in one set | 15 |

### PROGRESS-4: Choose the value (User)

- **When** I choose "Höchstgewicht", "Volumen" or "Meiste Wiederholungen"
- **Then** the chart shows this value, and only this one
- "Höchstgewicht" is chosen at the start. (Proposal)

### PROGRESS-5: Exercises without weight (Proposal)

- **Given** all sets of an exercise have 0 kg, for example pull-ups
- **Then** "Meiste Wiederholungen" is chosen at the start, because the other values are always 0

## Time range

### PROGRESS-6: Choose the time range (User)

- **When** I choose "3 Monate", "1 Jahr" or "Alles"
- **Then** the chart shows only the days in this range, counted back from today
- "Alles" is chosen at the start.
- The first day of the range counts too: on 30.12.2026, "3 Monate" starts on 30.09.2026. (Proposal)
- If the day does not exist, the range starts on the last day of that month: on 31.05.2026, "3 Monate" starts on 28.02.2026. (User)

### PROGRESS-7: The choice stays (Proposal)

- **When** I select another exercise or change the tab
- **Then** the time range stays the same. The value stays too, except for PROGRESS-5.
- **When** I open the app again
- **Then** both are back at the start value

## Chart

### PROGRESS-8: Reading the chart (User)

- **When** I tap a point or close to it
- **Then** I see its date and value, for example "05.10.2026" and "62,5 kg"
- The chart shows no other numbers besides the labels of the axes.

### PROGRESS-9: Real distances in time (Proposal)

- The oldest day is on the left. The distance between two points fits the time between them: a break of 4 weeks is 4 times as wide as a break of 1 week.
- The value axis does not have to start at 0, so small progress is visible too.

### PROGRESS-10: Little or no data (Proposal)

- **When** there is one day in the range
- **Then** the chart shows one point
- **When** the exercise has no workout
- **Then** I see "Noch kein Training." and no chart
- **When** there are workouts, but none in the chosen range
- **Then** I see "Kein Training in diesem Zeitraum."
- **When** the values cannot be loaded
- **Then** I see an error and can try again
- **When** the phone wakes up without a connection, and the chart is already open
- **Then** the chart stays, without an error (User)

### PROGRESS-11: Always up to date (Proposal)

- **When** I add, change or delete a workout and then open "Fortschritt"
- **Then** the chart shows the new state, without reloading the page

## General

### PROGRESS-12: Language and phone (Proposal)

- All text, numbers and dates are German (TRAINING-15).
- In iPhone size, the tabs, the choices and the whole chart fit on the screen without scrolling, also in dark mode.
