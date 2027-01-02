# Specification 0001: Training

- **Status:** Implemented
- **Plan:** [0001-training.plan.md](../plans/0001-training.plan.md)

A **workout** is one exercise done on one day, with one or more sets. A **set** is a weight in kg and a number of reps.

Source of each rule: **User** = decided by the user. **Proposal** = suggested by Claude and approved by the user with this specification.

## Workouts

### TRAINING-1: Log a workout (User)

- **Given** the exercise "Latzug" exists
- **When** I log 3 sets for today: 40, 50 and 60 kg, each with 15 reps
- **Then** the history of "Latzug" shows a workout with today's date and these 3 sets in this order

### TRAINING-2: Same exercise twice on one day (User)

- **Given** I logged a workout for "Latzug" today
- **When** I log another workout for "Latzug" today
- **Then** the history shows both workouts separately

### TRAINING-3: Allowed weights (User)

- **When** I log a set with 0 kg (for example pull-ups) or with a decimal weight such as 62.5 kg
- **Then** the workout is saved with exactly this weight
- **When** I type a weight with a comma or a point
- **Then** both are the decimal sign: "62,5" and "62.5" are 62.5 kg, and "1.000" is 1 kg
- **When** I log a set with a weight below 0 kg or above 1000 kg
- **Then** nothing is saved and I see an error

### TRAINING-4: Allowed dates (User)

- **When** I open the form for a new workout
- **Then** today's date is filled in
- **When** I log a workout with a date in the past
- **Then** it is saved with that date
- **When** I log a workout with a date in the future, or change a workout to such a date
- **Then** nothing is saved and I see an error

### TRAINING-5: A workout must be complete and realistic (User)

- **When** I log a workout without any set or with more than 50 sets, or a set without weight, with less than 1 rep or with more than 1000 reps
- **Then** nothing is saved and I see an error

### TRAINING-6: Change a workout (Proposal)

- **Given** a saved workout
- **When** I change its date, sets or note and save
- **Then** the history shows only the new values

### TRAINING-7: Delete a workout (Proposal)

- **Given** a saved workout
- **When** I delete it and confirm
- **Then** it is gone for good, and all other workouts stay

### TRAINING-8: History (User)

- Each exercise has its own history. There is no history for all exercises together, except the list of one day in the calendar (0011).

- **Given** workouts on several days
- **When** I open the history
- **Then** the newest day is at the top, and within one day the workout that was logged last is at the top

### TRAINING-22: The history in steps of 10 (User)

- **Given** an exercise with 25 workouts
- **When** I select it
- **Then** the server sends only the newest 10, and I see them. Below them are the text "10 von 25 Trainings" and the button "Mehr anzeigen".
- **When** I tap it
- **Then** the server sends only the next 10, and they appear below the others. The text is now "20 von 25 Trainings".
- **When** no older workout is left
- **Then** the button is not there, and the text is "25 von 25 Trainings" (Proposal)
- **Given** an exercise with 10 workouts or fewer
- **Then** I see neither the text nor the button, because all workouts are there (Proposal)
- **When** there is no connection
- **Then** I see a message. The list and my input stay, and I can tap again. (Proposal)
- **When** I select a different exercise
- **Then** I see its newest 10 again (Proposal)

### TRAINING-23: The list does not get shorter by itself (Proposal)

In these cases the server can send more than 10 workouts in one answer.

- **When** I have opened more workouts, and then save, change or delete one
- **Then** I still see at least as many as before, if there are enough
- **When** I save a workout with an old date
- **Then** the list goes down to this workout, so that I can see it (TRAINING-1, TRAINING-6)
- **When** I tap an old workout in the calendar
- **Then** the list goes down to this workout (CALENDAR-6)

### TRAINING-9: A new workout starts with the last one (User)

- **Given** the newest workout of "Latzug" has the sets 40, 50 and 60 kg, each with 15 reps
- **When** I open the form for a new workout of "Latzug"
- **Then** it is filled with these 3 sets, today's date and an empty note
- **Given** "Latzug" has no workout yet
- **Then** the form has 3 sets with 15 reps each and no weight (Proposal)

### TRAINING-10: Notes (User)

- The note field is one line high when it is empty, and grows with the text. In iPhone size, a new workout with 3 sets and no note then fits on the screen together with the save button.
- **When** I save a workout with a note of up to 2000 characters, also with several lines
- **Then** the history shows the note with its line breaks
- **When** I save a workout without a note
- **Then** it is saved, and the history shows no note
- **When** the note has more than 2000 characters
- **Then** nothing is saved and I see an error

### TRAINING-17: Training past midnight (User)

- **Given** I started to type a new workout before midnight
- **When** I save it after midnight, also if I left the app in between
- **Then** it has the date of the day when I started to type
- **Given** the form was opened before midnight and I have not typed anything yet
- **When** I start to type after midnight
- **Then** the form has the new day's date
- A date that I chose myself is never changed.

### TRAINING-18: Unsaved input (User)

- **Given** I typed something in the form and did not save it
- **When** I select another exercise or open another workout to change it
- **Then** the app asks first if the input should be dropped
- **When** I say no
- **Then** I stay in the form, and all my input is still there
- **When** I changed nothing in the form
- **Then** the app does not ask

## Exercises

### TRAINING-11: Add an exercise (Proposal)

- **When** I add an exercise with a name of 1 to 80 characters
- **Then** it is in the list, without spaces at the start and end of the name, and it is selected
- **When** the name is empty, has only spaces or is longer than 80 characters
- **Then** nothing is saved and I see an error

### TRAINING-12: The exercise already exists (User)

- **Given** the exercise "Latzug" exists
- **When** I add "latzug" or " LATZUG "
- **Then** no new exercise is created, and the app suggests the existing "Latzug"
- **When** I accept the suggestion
- **Then** "Latzug" is selected, and I can log a workout
- The database itself refuses a second exercise with the same name, also if two requests arrive at the same moment.
- Upper and lower case never matter, also for umlauts: "Überzug" and "überzug" are the same. "ß" and "ss" are the same too: "Fußheben" and "Fussheben" are one exercise.

### TRAINING-13: Rename an exercise (User)

- **Given** the exercise "Latzgu" with workouts
- **When** I rename it to "Latzug"
- **Then** it has the new name and keeps all its workouts
- **When** I change only upper and lower case, for example "latzug" to "Latzug"
- **Then** this works too (Proposal)
- **When** another exercise already has the new name
- **Then** nothing is changed and I see an error. The two exercises are not merged. (Proposal)
- The rules for names in TRAINING-11 also apply here. (Proposal)

### TRAINING-14: Delete an exercise (User)

- **Given** the exercise "Latzug" with workouts
- **When** I delete it and confirm
- **Then** the exercise and all its workouts are gone for good, and other exercises stay

## Stored data

### TRAINING-19: Data survives a restart (User)

- **Given** a saved workout
- **When** the app is stopped and started again
- **Then** the workout is still there

### TRAINING-20: A newer database is not touched (User)

- **Given** a database that was written by a newer version of the app
- **When** an older version of the app starts with it
- **Then** the app stops with an error and changes nothing in the database

### TRAINING-21: Place of the database (User)

- **When** the environment variable `FITNESS_TRACKER_DB` is set
- **Then** the app stores its data in this file, and creates the folder if it is missing

## General

### TRAINING-15: Language (User)

- All text and error messages are in German. Numbers and dates are shown in German form, for example 62,5 and 30.12.2026.

### TRAINING-16: What "today" means (Proposal)

- "Today" is the current day in the time zone Europe/Berlin, also if the server runs in another time zone.
