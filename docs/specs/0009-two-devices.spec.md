# Specification 0009: Workouts on two devices

- **Status:** Implemented
- **Plan:** [0009-two-devices.plan.md](../plans/0009-two-devices.plan.md)

This adds to TRAINING-6 and TRAINING-7. It works like WEIGHT-13 for body weight.

Source of each rule: **User** = decided by the user. **Proposal** = suggested by Claude and approved by the user with this specification.

### DEVICE-1: Change a workout that was changed on another device (Proposal)

- **Given** the page shows a workout with 40, 50 and 60 kg, and I have changed it to 40, 50 and 65 kg on another device in the meantime
- **When** I change the workout on this page and save
- **Then** nothing is changed, I see a message, and the history shows 40, 50 and 65 kg
- **Then** my input is still in the form, and I can save it again now that the history shows the current workout
- The date, the note and the list of sets take the current value if I did not change them. (User)
- The same is true if the date or the note was changed on the other device.

### DEVICE-2: Delete a workout that was changed on another device (Proposal)

- **Given** the workout was changed on another device in the meantime
- **When** I delete it on this page and confirm
- **Then** it is not deleted, I see a message, and the history shows the current workout

### DEVICE-3: The workout was deleted on another device (Proposal)

- **When** I was changing the workout, and it was deleted on the other device
- **Then** I see a message, and my input stays in the form as a new workout with the same date

### DEVICE-4: No message without a reason (Proposal)

- **When** I repeat a change that is already saved, for example after a lost connection
- **Then** there is no message about another device
- **When** the workout was not changed on another device
- **Then** changing and deleting work as before
