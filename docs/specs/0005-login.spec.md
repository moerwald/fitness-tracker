# Specification 0005: Login

- **Status:** Implemented
- **Plan:** [0005-login.plan.md](../plans/0005-login.plan.md)

Source of each rule: **User** = decided by the user. **Proposal** = suggested by Claude and approved by the user with this specification.

## Log in

### LOGIN-1: No data without a login (User)

- **Given** I am not logged in
- **When** I open the app
- **Then** I see only a field for the password and the button "Anmelden"
- **When** any program asks the server for data or wants to change data without a login
- **Then** the server refuses, and the answer contains no data
- This is also true for every feature that is added later. (Proposal)

### LOGIN-2: Log in (User)

- **When** I enter the right password
- **Then** I see the app as before
- **When** I enter a wrong password
- **Then** I see "Das Passwort ist falsch." and no data
- The password manager of the iPhone can fill in the password. (Proposal)

### LOGIN-3: Stay logged in (User)

- **Given** I logged in on this device
- **When** I open the app again within 90 days after my last visit
- **Then** I am still logged in, also after the app or the server was restarted
- **When** my last visit is more than 90 days ago
- **Then** I have to enter the password again

### LOGIN-4: Wrong passwords (User)

- **When** a wrong password was entered 5 times in a row
- **Then** nobody can log in for 1 minute, also with the right password, and I see how long I have to wait
- **When** the next password after the waiting time is wrong too
- **Then** the waiting time doubles each time, up to 1 hour (Proposal)
- **When** the right password is entered after the waiting time
- **Then** the count starts again at 0
- Devices that are already logged in are not affected.
- A restart of the app does not end the waiting time. (Proposal)

## Log out

### LOGIN-5: "Abmelden" (User)

- **When** I tap "Abmelden"
- **Then** this device is logged out and shows no data anymore, also not with the back button. Other devices stay logged in.
- **When** I have unsaved input
- **Then** the app asks first if it should be dropped (Proposal)

### LOGIN-6: "Überall abmelden" (User)

- **When** I tap "Überall abmelden" and confirm
- **Then** all devices are logged out, also this one

### LOGIN-7: The login ends while I am typing (User)

- **Given** I typed something and did not save it
- **When** my login has ended and I save
- **Then** nothing is saved, and the app asks for the password
- **When** I enter the right password
- **Then** my input is still there, and I can save it

## Password

### LOGIN-8: Set and change the password (User)

- **When** I run the command for the password on the server and enter a new password twice
- **Then** only the new password works, and all devices are logged out
- The command also ends a waiting time of LOGIN-4. (Proposal)
- **When** the password has less than 12 characters, or the two inputs differ
- **Then** nothing is changed and I see an error (Proposal)
- The password is not visible while I type it. It is never in the code, in a log or in the history of the command line. (Proposal)

### LOGIN-9: No password yet (Proposal)

- **Given** no password has been set
- **When** I open the app
- **Then** I see that a password must be set on the server first. Nobody can log in or see data.

## General

### LOGIN-10: Existing data (Proposal)

- **Given** a database of the version without login
- **When** I start the new version and set a password
- **Then** all workouts and body weights are still there

### LOGIN-11: The own computer (User)

- The login is also needed on the own computer and during development. There is no setting that turns it off.

### LOGIN-12: Other websites and stored pages (Proposal)

- Another website cannot read or change my data, also while I am logged in.
- The browser does not store answers with my data.
