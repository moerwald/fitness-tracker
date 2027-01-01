# Plan 0007: Hosting

- **Status:** Draft (changed to Tailscale, to be approved again)
- **Specification:** [0007-hosting.spec.md](../specs/0007-hosting.spec.md), written part by part
- **Decision records:** [0003-hosting.adr.md](../adr/0003-hosting.adr.md), [0004-container-and-pipeline.adr.md](../adr/0004-container-and-pipeline.adr.md), [0008-tailscale.adr.md](../adr/0008-tailscale.adr.md)

## Goal

I open the app on my phone at the gym over HTTPS, and nobody else can reach it. The server makes backups, installs new versions by itself, and I get an e-mail when something goes wrong.

## Decisions by the user

- **Server:** a small Linux server at Hetzner.
- **Access:** only my own devices reach the server, through the private network of Tailscale. The app is not public, and no domain is needed.
- **Updates:** the server looks for a new version every night and installs it. GitHub gets no access to the server.
- **A bad update:** the server goes back to the old version and the old data by itself.
- **Backups:** encrypted, every night, in the storage of another provider. Kept: one for each of the last 30 days and one for each of the last 12 months.
- **Messages:** by e-mail, through a free service that waits for an OK from the server every night. It gets no data of the app.
- I know Linux and SSH, so short instructions with the commands are enough.

## What runs on the server

| Part | Task |
|---|---|
| Tailscale | The only way to the server, for the app and for SSH. HTTPS with a certificate that renews itself |
| App | The container from the pipeline, reachable only through Tailscale |
| Nightly job | Backup, update, clean up, then the OK to the e-mail service |

## The nightly job

1. Make a backup, encrypt it and send it to the storage.
2. Look for a new version. If there is none, stop here.
3. Stop the app and make a second backup, so that it contains everything.
4. Start the new version and check that it answers.
5. If it does not: put back the old version and the data of step 3, do not try this version again, and report the problem.

The same job can be started by hand, for example to install a new version at once.

## New versions

After a merge into `main`, and only if all checks are green, the pipeline publishes the image at GitHub. It is public like the code, and contains no data and no password.

Whoever can change `main` can bring code to the server. So two things are needed before the first start: the lock for `main` is on (README), and the GitHub account has a second factor.

## Work in four pull requests

1. **Server:** Tailscale, HTTPS, the address of the app, a setup script and instructions.
2. **Backup:** nightly backup, and one command that puts a backup back. Both are tested in the pipeline.
3. **Updates:** publishing the image, the nightly update and going back.
4. **Icon** for the home screen of the iPhone.

The app goes online after pull request 2, so that there is no day without a backup. Until pull request 3, the server builds the app from the code in `main`, and an update is one command.

## What the user does

- Before the start: order the server and the storage, and create the accounts for Tailscale and the e-mails. Instructions come with pull request 1. Nothing has to be bought before.
- Keep the key of the backups in the password manager. Without it nobody can read the backups, also not the user.
- Protect the account for Tailscale with a second factor: it is a key to the server.
- Put back a backup once as a test.

Keys and passwords stay with the user and on the server. They are never in the repository, in the pipeline or in the chat.

## Costs (to be checked before ordering)

Server about 6 to 7 euros per month without tax, storage less than 1 euro per month, Tailscale and the e-mail service free for personal use.

## Open points for the specification of the backup

- Which storage in the EU, and how to prevent that somebody who has broken into the server can also delete the backups.

## Not in scope

- A public address. It can be added later: ADR 0007 describes how.
- A second server, or an app that is never offline: an update takes the app offline for a short time at night
- Using the app without a connection
- Monitoring of speed or visitors
