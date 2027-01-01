# Specification 0003: Body weight

- **Status:** Implemented
- **Plan:** [0003-body-weight.plan.md](../plans/0003-body-weight.plan.md)

"Today" is the day in Europe/Berlin (TRAINING-16).

Source of each rule: **User** = decided by the user. **Proposal** = suggested by Claude and approved by the user with this specification.

## Place

### WEIGHT-1: Part of the progress tab (User)

- **When** I open the selection in the tab "Fortschritt"
- **Then** "Körpergewicht" is at the top, clearly separated from the exercises (separation: Proposal)
- **When** I choose it
- **Then** I see the form, the chart and the history of my body weight, in this order. The choice of the value (PROGRESS-4) is not shown. (Proposal)
- "Körpergewicht" can be chosen even if there is no exercise yet. (Proposal)

### WEIGHT-2: The training tab stays as it is (Proposal)

This adds to PROGRESS-1 and PROGRESS-2:

- "Körpergewicht" is not in the selection of the tab "Training".
- **Given** "Latzug" is selected in "Training"
- **When** I choose "Körpergewicht" in "Fortschritt" and go back to "Training"
- **Then** "Latzug" is still selected there
- **When** I open "Fortschritt" again
- **Then** I see "Körpergewicht", until I select an exercise in one of the tabs

## Enter values

### WEIGHT-3: Enter the body weight (User)

- **When** I enter 82,4 kg for today and save
- **Then** the history shows 82,4 kg with today's date

### WEIGHT-4: One value per day (User)

- **Given** 82,4 kg is saved for today
- **When** I enter 81,9 kg for today and save
- **Then** the app asks if the old value should be replaced, and shows both values
- **When** I say yes
- **Then** the history shows only 81,9 kg for today
- **When** I say no
- **Then** 82,4 kg stays, and my input is still in the form
- **When** I enter the same value that is already saved
- **Then** the app does not ask, and nothing changes (Proposal)

### WEIGHT-5: The form at the start (Proposal)

- **When** I open the form
- **Then** today's date is filled in, and the weight is empty

### WEIGHT-6: Allowed values (Proposal)

- **When** I enter a weight from 20 to 400 kg, with up to 2 decimal places
- **Then** it is saved with exactly this value. A comma and a point are both the decimal sign, as in TRAINING-3.
- **When** the weight is missing, is no number, is outside this range or has more decimal places
- **Then** nothing is saved and I see an error

### WEIGHT-7: Allowed dates (Proposal)

- **When** I choose today or a date in the past
- **Then** the value is saved with this date
- **When** the date is missing or in the future
- **Then** nothing is saved and I see an error

## History

### WEIGHT-8: Order (Proposal)

- The newest day is at the top.
- **When** there is no value yet
- **Then** I see "Noch kein Körpergewicht." and no chart

### WEIGHT-9: Change a value (Proposal)

- **Given** a saved value
- **When** I change its weight or date and save
- **Then** the history shows only the new weight and date
- **When** the new date already has another value
- **Then** the app asks as in WEIGHT-4. If I say yes, the other value is replaced. If I say no, nothing changes.
- **When** the new date already has the same weight
- **Then** the app does not ask, and one value remains (User)

### WEIGHT-10: Delete a value (Proposal)

- **Given** a saved value
- **When** I delete it and confirm
- **Then** it is gone for good, and all other values stay

## Chart

### WEIGHT-11: Chart (User)

- The chart shows one point per day with the body weight in kg.
- The time range (PROGRESS-6 and 7), reading a point (PROGRESS-8), the distances (PROGRESS-9) and few or missing data in a range (PROGRESS-10) work as for exercises. (Proposal)
- **When** I save, change or delete a value
- **Then** the chart shows the new state at once (Proposal)

## General

### WEIGHT-12: Input, language and phone (Proposal)

- Input that was started before midnight and unsaved input are handled as in TRAINING-17 and TRAINING-18.
- **When** I select an exercise in the tab "Training" while I have unsaved input for the body weight
- **Then** the app does not ask, and my input is still there when I choose "Körpergewicht" again (User)
- All text, numbers and dates are German (TRAINING-15).
- In iPhone size, the page does not scroll sideways, also in dark mode.

### WEIGHT-13: Changed on another device (User)

- **Given** the page shows 82,4 kg for a day, and I have changed this value to 80 kg on another device in the meantime
- **When** I change or delete the value on this page
- **Then** nothing is changed or deleted, I see a message, and the history shows 80 kg
- The same is true if the date of the value was changed on the other device.
- **When** I was changing the value
- **Then** my input is still in the form, and I can save it again now that I have seen the current value (Proposal)
- **When** I was changing the value, and it was deleted on the other device
- **Then** I see a message, and my input stays in the form as a new value (User)
- **When** I repeat a change that is already saved, for example after a lost connection
- **Then** there is no message about another device (Proposal)
