# Specification 0013: Burger menu

- **Status:** Implemented
- **Plan:** [0013-burger-menu.plan.md](../plans/0013-burger-menu.plan.md)

Source of each rule: **User** = decided by the user. **Proposal** = suggested by Claude and approved by the user with this specification.

It replaces the look and the opening of the menu in LOGIN-13 of [0010 (Password and menu)](0010-password-and-menu.spec.md).

### MENU-1: The symbol (User)

- **Given** I am logged in
- **Then** I see ☰ at the top right, next to the title, in every view. The word "Menü" is not visible.
- The symbol has no frame. The area for the finger is at least 44 × 44 px. The title line does not get higher. (Proposal)
- A screen reader still reads "Menü". (Proposal)

### MENU-2: The list (User)

- **When** I tap ☰
- **Then** a list opens directly below it with "Passwort ändern", "Abmelden" and "Überall abmelden"
- The list is fully on the screen, also on a screen that is 320 px wide and in landscape. (Proposal)
- The page behind it gets only a little darker. (Proposal)
- There is no gap between the entries. (User)

### MENU-3: Close it (User)

- **When** I tap beside the list, or press Escape
- **Then** the list closes, and nothing else happens: the tap does not press a button behind it
- **When** I tap ☰ two times quickly
- **Then** the list stays open (Proposal)

### MENU-4: The rest stays (Proposal)

- The three entries do the same as before, also their questions and messages.
- When the login ends, the list closes (LOGIN-7).
