# Plan 0013: Burger menu

- **Status:** Implemented
- **Specification:** [0013-burger-menu.spec.md](../specs/0013-burger-menu.spec.md)

## Goal

At the top right, the app has a button with the word "Menü". You want the usual burger symbol (☰) there. The menu then also opens as people expect it: as a list below the symbol, not as a window in the middle of the screen.

## Decisions by the user

- The symbol ☰ replaces the word "Menü". The entries stay the same. The tabs Training, Fortschritt and Kalender stay visible.
- The menu opens as a list directly below ☰, at the top right. A tap beside it closes it. The entry "Abbrechen" goes away.

## Approach

Only the page changes. No change of the server, the database or a library.

- **`fitness_tracker/static/index.html`:** the button gets three lines as a small inline SVG and `aria-label="Menü"`. The symbol is not a text character, because fonts draw that differently. The row "Abbrechen" goes away.
- **Keep the `<dialog>` with `showModal()`.** It already blocks the page behind it, handles Escape and the focus, and `closeDialogs()` in `account.js` closes it when the login ends.
- **`account.js`:** `openMenu()` puts the list below the button, with the position of the button on the screen. It sets the position by script, as `fit()` in `tracker.js` does, because the security rules of the page forbid inline styles. A tap on the background calls `closeMenu()`.
- **Double tap:** reuse `ignoreTaps()` and `fresh` from `tracker.js`, so that the second tap does not close the list at once.
- **`style.css`:** the look of the symbol and of the list, in light and dark mode. The other dialogs stay as they are.
- **README:** the texts "Menü" → "…" name the symbol ☰.

## Steps

1. Pull request 20 (backup and update programs) comes first. It waits for your answer.
2. Save this plan and the specification as `docs/plans/0013-burger-menu.plan.md` and `docs/specs/0013-burger-menu.spec.md`. Change LOGIN-13. Add 0013 to the order in `CLAUDE.md`, before the iPhone icon.
3. A Sonnet agent builds it with browser tests from the rules.
4. One combined Opus review, because the feature is small and changes only the look. The Sonnet agent fixes the findings.
5. Pull request with screenshots. **You look at it before the merge**, because the look changes.

## Verification

- Browser tests on iPhone (WebKit) and desktop (Chromium): all rules above, each entry, tap beside the list over a button behind it, double tap, Escape and focus, end of the login while the list is open, 320 px and landscape.
- The existing tests in `browser_tests/test_login.py` find the button by its name "Menü", so they stay. Only the check for "Abbrechen" changes.
- Screenshots in light and dark mode.
- `npm run lint`, `npm run typecheck`, `uv run pytest`. All 8 pipeline checks are green, and the browser job passes 3 times.
