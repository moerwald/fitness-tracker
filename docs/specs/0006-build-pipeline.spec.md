# Specification 0006: Build pipeline

- **Status:** Implemented
- **Plan:** [0006-build-pipeline.plan.md](../plans/0006-build-pipeline.plan.md)

A **check** is one part of the pipeline that GitHub shows as passed or failed. The pipeline **passes** when all checks pass.

Source of each rule: **User** = decided by the user. **Proposal** = suggested by Claude and approved by the user with this specification.

## Start and result

### PIPELINE-1: When it runs (User)

- **When** a pull request is opened or gets new commits
- **Then** the pipeline runs for it
- **When** `main` changes
- **Then** the pipeline runs for `main`

### PIPELINE-2: Clear result (Proposal)

- **When** one check fails
- **Then** the pipeline fails, and GitHub shows which check failed
- **And** the other checks still run if they do not need the failed one
- **When** a newer commit is pushed to the same pull request
- **Then** the run for the older commit is stopped

## Code and backend

### PIPELINE-3: Code check (User)

- **When** the Python code breaks a lint or format rule
- **Then** the check fails
- **When** the JavaScript, HTML or CSS code has an error or breaks a lint rule
- **Then** the check fails. Stored libraries such as Alpine.js are not checked. (Proposal)
- **When** the lock file does not match the project file
- **Then** the check fails (Proposal)
- **When** a type check for Python or JavaScript finds an error
- **Then** the check fails. This part is built with plan 0008. (User)

### PIPELINE-4: Backend tests (User)

- **When** a backend test fails, or no backend test is found
- **Then** the check fails

## Container

### PIPELINE-5: Build the image (User)

- **When** the pipeline runs
- **Then** it builds one Docker image with backend and frontend
- **And** all later checks use exactly this image
- The app in the container does not run as administrator (root). (Proposal)
- The image contains no database and no passwords. (Proposal)

### PIPELINE-6: Start the app (User)

- **When** the image is built
- **Then** the pipeline starts a container from it
- **And** the page and the API answer within 30 seconds, otherwise the check fails

### PIPELINE-7: Data survives an update (User)

- **Given** a running container with its database on a Docker volume, and a saved workout
- **When** the container is removed and a new one is started with the same volume
- **Then** the workout is still there

### PIPELINE-8: Start it on your own computer (Proposal)

- **When** I run one documented command in the project folder
- **Then** the app runs in a container, with its database on a volume
- **And** until the login (0005) exists, only this computer can open it

## Browser

### PIPELINE-9: Browser tests (User)

The tests run against the started container:

- in iPhone size with WebKit, the browser engine of Safari, because the app is used on an iPhone (User)
- in desktop size with Chromium, the browser engine of Chrome (Proposal)

Each of the two runs has its own container of the same image, with its own data, and they run at the same time. (User)

They check:

- Add an exercise, log a workout and see it in the history (TRAINING-1)
- The form for the next workout starts with the last one (TRAINING-9)
- Adding an existing exercise suggests it, and it can be selected (TRAINING-12)
- Deleting an exercise asks first and then deletes it (TRAINING-14)
- In iPhone size, the page does not scroll sideways (Proposal)

**When** one of them fails, **then** the check fails, and a screenshot of the page can be downloaded from the run. (Proposal)

## Security

### PIPELINE-10: Security checks (User)

- **When** a Python library or the Docker image has a known security problem of level "high" or "critical", and a fixed version exists
- **Then** the check fails
- **When** a known security problem has no level yet, and a fixed version exists
- **Then** the check fails too, because new problems often have no level at first
- **When** the level is lower, or no fixed version exists
- **Then** it is shown as a warning, and the check passes
- **When** a password, key or token is found in the code
- **Then** the check fails (Proposal)
- The security checks also run once a week on `main`, because new problems become known without a code change. (Proposal)

Limits, known and accepted (User):

- Stored JavaScript libraries are not covered. They are checked and updated by hand (ADR 0001).
- Python itself is not covered, because the image contains it in a form that the scan does not recognize. Dependabot suggests new Python versions (PIPELINE-12), and these pull requests should be merged soon.

### PIPELINE-11: Lock on `main` (Proposal)

- **When** the pipeline of a pull request has not passed
- **Then** it cannot be merged
- **When** someone pushes directly to `main`
- **Then** GitHub refuses it
- The user turns this on in the GitHub settings. The README describes how.

### PIPELINE-12: Library updates (Proposal)

- **When** a new version of a Python library, the base of the Docker image or a GitHub action is available
- **Then** Dependabot opens a pull request once a week, and the pipeline tests it
- It is never merged automatically.

### PIPELINE-13: The pipeline itself is safe (Proposal)

- The pipeline can only read the repository. It cannot change code.
- It needs no passwords, so a pull request from a stranger cannot steal any.
- Actions of other providers are fixed to an exact version (commit), so they cannot change unnoticed.

## Not published (User)

### PIPELINE-14: No image outside the pipeline

- **When** the pipeline is finished
- **Then** the image is not published anywhere. This changes only with a new specification after the login (0005).
- The pipeline may store the image for one day to pass it from one check to the next.
