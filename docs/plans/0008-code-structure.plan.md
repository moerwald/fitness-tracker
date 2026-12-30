# Plan 0008: Code structure

- **Status:** Draft
- **Decision record:** [0005-code-structure.adr.md](../adr/0005-code-structure.adr.md)
- **Specification:** none. No rule changes, and the app behaves exactly as before. Specifications 0001 and 0006 stay the contract.

## Goal

The code follows ADR 0005 before more features are added.

## When

After the pull requests for training (0001) and the build pipeline (0006) are merged, and before the progress chart (0002). It gets its own pull request.

## Steps

1. **Python:** Pydantic models, one router per feature, dependencies for the database connection and the clock, mypy in strict mode.
2. **JavaScript:** split `app.js` into ES modules, add JSDoc types and the type check.
3. **Build pipeline:** the code check also runs both type checks. For this, PIPELINE-3 in specification 0006 gets one more sentence: "When a type check for Python or JavaScript finds an error, then the check fails."
4. **CLAUDE.md:** describe the new structure and the new commands.

## How we know that nothing changed

- All existing backend tests and browser tests pass. What they check is not changed. Only their setup may change, for example how the test clock is provided.
- The database keeps its structure, and existing data still works.
- The page looks the same: screenshots before and after are compared.

## Risks

- **Pydantic is more tolerant than the checks today.** By default it accepts the text "15" as the number 15, for example. The models must be strict, so nothing is accepted that was refused before.
- **Pydantic's own messages are English.** Every message that the user can see must stay German (TRAINING-15), and say what is wrong as clearly as today.
- **Load order:** ES modules load later than normal scripts. The page must register its component before Alpine.js starts.

## Not in scope

- New features, a new design or changes of the database
- Other libraries than Pydantic (already part of FastAPI), mypy and TypeScript

## Workflow

A Sonnet agent does the change, then follow the code review and the security review by two Opus agents.
