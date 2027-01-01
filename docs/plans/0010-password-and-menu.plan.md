# Plan 0010: Password and menu in the app

- **Status:** Implemented
- **Specification:** [0010-password-and-menu.spec.md](../specs/0010-password-and-menu.spec.md)

## Goal

Small additions to the login (0005): I can change the password on my phone, find the logout without scrolling, and know that my input is safe when the login ends.

## Decisions by the user

- The password can also be changed in the app, with the old password. The command on the server stays, for the first password and for a forgotten one.
- The logout is at the top of the page, not at the bottom.
- The app says that my input is kept when the login ends while I am typing.

## Not in scope

- Resetting a forgotten password in the app
- A list of the devices that are logged in

## Approach

The new rules add to specification 0005, whose rules all stay valid. The decision record 0006 (how the login works) does not change, and neither does the database. Then the usual workflow: implementation, code review, security review.
