# Specification 0011: Calendar

- **Status:** Implemented
- **Plan:** [0011-calendar.plan.md](../plans/0011-calendar.plan.md)

Workout and set mean the same as in specification 0001. "Today" is the day in Europe/Berlin (TRAINING-16).

Source of each rule: **User** = decided by the user. **Proposal** = suggested by Claude and approved by the user with this specification.

## Calendar

### CALENDAR-1: Own tab (User)

- **When** I open the app
- **Then** I see the tabs "Training", "Fortschritt" and "Kalender", and "Training" is open
- **When** I open "Kalender"
- **Then** I see a calendar with the workouts of all exercises
- **When** I only change the tab
- **Then** unsaved input in the forms is still there when I come back (Proposal)

### CALENDAR-2: Dot (User)

- **Given** I have a workout on 05.10.2026 and none on 06.10.2026
- **When** I see October 2026 in the calendar
- **Then** the 5th has a dot, and the 6th has none
- A day with several workouts also has one dot. (Proposal)
- Body weight makes no dot. (Proposal)

### CALENDAR-3: Month (Proposal)

- The calendar shows one month with its name, for example "Oktober 2026". The week starts on Monday.
- **When** I open "Kalender" for the first time after the start of the app
- **Then** I see the current month, and today has a mark
- **When** I tap the button for the month before or after
- **Then** I see that month. The selected day and its list stay.
- I can go back without a limit, but not to a month after the current one.
- Days after today cannot be selected.
- **When** I change the tab and come back
- **Then** the month and the selected day are the same as before

## Workouts of a day

### CALENDAR-4: List (User)

- **Given** on 05.10.2026 I logged "Latzug" with 40 and 50 kg, each with 15 reps, and after that "Kniebeuge" with a note
- **When** I tap 05.10.2026
- **Then** the day is marked as selected, and below the calendar I see the date and both workouts, each with the name of the exercise, its sets and its note
- The workout that was logged first is at the top. (Proposal)
- Two workouts of the same exercise are shown separately. (Proposal)

### CALENDAR-5: Day without a workout (Proposal)

- **When** I open "Kalender" for the first time after the start of the app
- **Then** today is selected
- **When** the selected day has no workout
- **Then** I see "Kein Training an diesem Tag."

### CALENDAR-6: Open a workout (User)

- **When** I tap a workout in the list
- **Then** the tab "Training" opens with the exercise of this workout, and the page shows this workout in the history (the scrolling is a Proposal)
- I change or delete a workout only there, not in the calendar.
- **Given** the form has unsaved input for another exercise
- **Then** the app asks first, as in TRAINING-18. If I say no, I stay in the calendar. (Proposal)
- **Given** the exercise is selected already
- **Then** the app does not ask, and the input in the form stays (Proposal)

## General

### CALENDAR-7: Always up to date (Proposal)

- **When** I add, change or delete a workout, or rename or delete an exercise, and then open "Kalender"
- **Then** the dots and the list show the new state, without reloading the page
- **When** the app comes back to the screen after midnight
- **Then** the mark is on the new day. The selected day stays.

### CALENDAR-8: Errors (Proposal)

- **When** the dots or the list cannot be loaded
- **Then** I see an error and can try again
- **When** the phone wakes up without a connection, and the calendar is already open
- **Then** the calendar and the list stay, without an error
- **When** the exercise of a workout that I tap was deleted on another device
- **Then** I see a message, and the app shows what is really there
- **When** the workout that I tap was deleted on another device, and its exercise still exists
- **Then** the tab "Training" opens with the exercise, and I see "Dieses Training gibt es nicht mehr." (User)
- **When** the server is asked for a day that does not exist, such as 30.02.2026
- **Then** it answers with an error in German

### CALENDAR-9: Login (Proposal)

- Without a login, the server gives no days and no workouts (0005).

### CALENDAR-10: Language and phone (Proposal)

- All text, numbers and dates are German (TRAINING-15).
- In iPhone size, the three tabs and a month with 6 weeks fit on the screen without scrolling, also in dark mode. The list below can be scrolled.
- I can use the calendar with the keyboard. A screen reader says the date of each day and if it has a workout.

## Changes of other specifications

Done with the approval of this specification:

- **TRAINING-8:** "There is no history for all exercises together" becomes "There is no history for all exercises together, except the list of one day in the calendar (0011)."
- **PROGRESS-1:** the tabs are "Training", "Fortschritt" and "Kalender".
