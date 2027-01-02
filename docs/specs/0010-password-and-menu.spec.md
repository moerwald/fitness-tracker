# Specification 0010: Password and menu in the app

- **Status:** Implemented
- **Plan:** [0010-password-and-menu.plan.md](../plans/0010-password-and-menu.plan.md)

Source of each rule: **User** = decided by the user. **Proposal** = suggested by Claude and approved by the user with this specification.

The rules continue those of [0005 (Login)](0005-login.spec.md), which all stay valid. LOGIN-8 is about the command on the server; LOGIN-16 adds a second way.

## Menu

### LOGIN-13: The menu at the top (User)

- **Given** I am logged in
- **Then** I see the symbol ☰ at the top right, next to the title, in every view
- **When** I tap it
- **Then** a list shows "Passwort ändern", "Abmelden" and "Überall abmelden"
- The details are in [0013 (Burger menu)](0013-burger-menu.spec.md), which changed this rule.
- The two buttons at the bottom of the page are gone.
- The title line does not get higher, so that a new workout still fits on the screen (TRAINING-10). (Proposal)

## The login ends

### LOGIN-14: My input is safe (User)

- **Given** I have unsaved input
- **When** my login has ended and the app asks for the password
- **Then** I see above the password field: "Nicht gespeichert. Deine Eingaben sind nach dem Anmelden noch da."
- **Given** I have no unsaved input
- **Then** this text is not there (Proposal)

### LOGIN-15: An action that was not carried out (Proposal)

- **Given** my login has ended
- **When** I delete something, tap "Überall abmelden" or try to save, and then log in again
- **Then** I see "Die letzte Aktion wurde nicht ausgeführt."

## Change the password in the app

### LOGIN-16: "Passwort ändern" (User)

- **When** I enter the old password once and the new one twice
- **Then** only the new password works, and I see "Passwort geändert."
- **And** all other devices are logged out, and this device stays logged in
- A copy of this device's login ends only with "Überall abmelden".
- **When** the old password is wrong
- **Then** nothing is changed, and I see "Das alte Passwort ist falsch."
- **When** the new password has less than 12 characters, or the two inputs differ
- **Then** nothing is changed, and I see an error (Proposal)
- The password manager of the iPhone can fill in the old password and save the new one. (Proposal)
- The passwords are not visible while I type them, and never in a log. (Proposal)

### LOGIN-17: Wrong old passwords (User)

- A wrong old password counts like a wrong password at the login. Both share the count and the waiting time of LOGIN-4.
- **When** there is a waiting time
- **Then** the password cannot be changed in the app, and I see how long I have to wait. This device stays logged in.
- An error in the new password does not count. An empty password does not count, here and at the login. (Proposal)

### LOGIN-18: The connection is lost while changing (Proposal)

- **When** the answer of the server gets lost
- **Then** I see that the password may have been changed already, and not that it failed
- **And** I can log in with the password that is valid then: the new one if it was changed, otherwise the old one
