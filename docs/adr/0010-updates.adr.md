# ADR 0010: The server pulls signed images and goes back by itself

- **Status:** Proposed
- **Date:** 2027-01-02

## Context

Specification 0007, part 3: the server installs new versions at night. GitHub gets no access to it. It installs only images that the pipeline of `main` has made, a bad change in `main` must not get full control of the server by itself, and a bad version must not lose data.

## Decision

- **Publishing:** after all checks, a job of `pipeline.yml` pushes the tested image to `ghcr.io`, signs its digest, and only then moves the tag `latest`, and only to a higher build number (the number of commits).
- **Proof of origin:** cosign, keyless (Sigstore). The signature names the workflow file and `refs/heads/main`; the server asks for both. cosign is one file, pinned by checksum, installed with the server files. The server needs no account and no token. Any error refuses the image.
- **Server files:** the night replaces only the image. A number in `server/version` and in a label of the image says whether they fit.
- **Kept copies:** in a volume of their own, which only the data steps mount. A version that is tried or used cannot change what going back needs.
- **Try first:** the app is stopped and its data copied. The new image runs on a port of the server only, and its data is compared with the copy. Only then does it get the normal port. So data is put back while nobody could have saved. Later it is put back only if the new version does not answer and nothing was saved, or the database is damaged; the damaged file is kept.
- **Interruptions:** each phase is written to a file; a timer finishes an interrupted update.
- **Program:** Python with the standard library, as the backup. No agent such as Watchtower.

## Alternatives

- **GitHub artifact attestations:** the same signatures, but `gh` on the server to check them, which wants a login.
- **A signing key in the repository's secrets:** simpler to check, but a key that can be stolen and has to be changed by hand.
- **Watchtower or a pull by compose:** no check of the origin, and no going back with the data.
- **Going back with the night's backup:** it is older than the app's last save, and the server cannot decrypt it.

## Consequences

- Whoever can change `main`, or runs code in its pipeline, can publish a signed image. It runs in the container at night, but not as root on the server. There it has the whole database and access to the internet, and could probably reach other devices in the Tailscale network. The protection is the lock on `main` and the second factor; the README also recommends a rule in Tailscale so that the server cannot open connections to the other devices.
- Updates depend on GitHub and on the services of Sigstore. Signatures are listed in a public log.
- A new migration needs `fitness-tracker-update`, because the backup on the server checks the database with its own schema.
- A migration that changes or removes old rows or columns is refused by the check. Such a change needs a new check first.
- cosign is updated by hand.
