# ADR 0009: Encrypted backups with age, kept by Object Lock

- **Status:** Accepted
- **Date:** 2027-01-01

## Context

Specification 0007, part 2: every night an encrypted backup goes to Backblaze B2 in the EU. The server can only add backups, also when somebody has broken into it. One is kept for each of the last 30 days and 12 months.

A key without `deleteFiles` is not enough for this. With `writeFiles` a file can be hidden (`b2_hide_file`) or overwritten, and a lifecycle rule then deletes the old version.

## Decision

- **Format:** one file is the SQLite database, made with SQLite's backup function, checked, and encrypted with `age` from Ubuntu for one X25519 public key.
- **Two buckets** with Object Lock and a default retention in governance mode: daily 30 days, monthly 366 days. Lifecycle rules delete files after that. The monthly bucket gets the first successful backup of each month (UTC) that holds a workout or a body weight.
- **Key of the server:** `listFiles`, `readFiles`, `writeFiles`, `readFileRetentions`. After each upload the server asks for the lock of the file, and reports a failure without it.
- **Protocol:** the S3-compatible API, with a small client in the standard library. No SDK and no rclone.
- **Program:** Python, as the app. It runs on the server outside of the container, and on the own computer.

## Alternatives

- **One bucket:** it has one default retention, so daily and monthly backups would be locked for the same time, or the server would need the right to set retentions.
- **Compliance mode:** nobody could delete the files before the time ends, also not the user, who pays for them.
- **The native API of B2:** no signing, but no test storage speaks it. With S3 the pipeline tests against versitygw, which has Object Lock.
- **rclone or the b2 tool:** one more program, on the server and on the own computer, with its own configuration of the keys.
- **Post-quantum keys of age:** Ubuntu's age cannot use them.

## Consequences

- Without the secret key, which only the user has, nobody can read the backups.
- Whoever has broken into the server can still add backups, also forged ones, and stop new ones. After a break-in, take one from before it: the list goes by the time of the upload, not by the name.
- Anyone with the public key can make a file that decrypts. A restore therefore takes only a database whose tables, indexes, triggers and views are those of the app.
- The owner of the Backblaze account can delete everything. That account needs a second factor.
- The key of the server is created with the command line tool of Backblaze, because the website cannot limit the rights.
- The lifecycle rules cannot be tested in the pipeline, and no test reaches Backblaze itself.
- If age stops supporting X25519 keys, the server needs a newer age and a new key pair. Old backups stay readable with the old secret key.
