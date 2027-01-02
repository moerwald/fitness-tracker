# fitness-tracker

A gym tracker for one person, made for the phone. You log one exercise at a time (date, weight and reps for each set, optional note), see the history of each exercise, a chart of your progress and a calendar of your training days. You can also log your body weight, one value per day, and see how it changes. The text in the app is German.

## Start

You need [uv](https://docs.astral.sh/uv/).

```sh
uv run uvicorn --factory fitness_tracker.app:create_app --host 127.0.0.1 --port 8000
```

Then open <http://127.0.0.1:8000>. Before you can log in, [set a password](#password).

Keep `--host 127.0.0.1`, so that only your own computer can reach the app. It speaks plain HTTP and is not made for the open internet. To use it on your phone, [set up a server](#server).

## Start in Docker

You need [Docker](https://docs.docker.com/get-docker/): Docker Desktop, or Docker Engine 28 or newer with Compose. Older versions can let other devices in your local network reach ports on `127.0.0.1`. In the project folder:

```sh
docker compose up --build -d
```

Then [set a password](#password) and open <http://127.0.0.1:8000>. Only your own computer can reach it, and it needs no Tailscale. Run the same command again after an update. `docker compose down` stops the app and keeps your data. **`docker compose down -v` deletes your data.**

To update with the newest security fixes, get the new code and run:

```sh
docker compose build --pull --no-cache && docker compose up -d
```

## Password

One password protects all data. The app has none until you set it, and until then nobody gets in. Set it for the first time, and change it later, with this command:

```sh
uv run python -m fitness_tracker.set_password                   # without Docker
docker compose exec app python -m fitness_tracker.set_password  # with Docker, while the app runs
```

It asks twice and shows nothing while you type. The password needs at least 12 characters. The command logs out all devices and ends a waiting time.

In the app you can change it under "Menü" → "Passwort ändern", with the old password. That logs out all other devices; the one you use stays logged in. If the answer gets lost, tap "Speichern" again. A forgotten password can only be set with the command. "Abmelden" and "Überall abmelden" are under "Menü" too.

A device stays logged in for 90 days after its last visit. After 5 wrong passwords in a row nobody can log in for a minute, and each further wrong one doubles the time, up to an hour. A wrong old password counts too. Devices that are logged in keep working.

If you use another database file (`FITNESS_TRACKER_DB`), set the variable for the command too: the password is stored in that file.

For scripts, `--stdin` reads the password from the first line of standard input. Do not write the password into the command itself: it would stay in the history of your command line.

## Server

The app on a small rented server, reachable only by your own devices through [Tailscale](https://tailscale.com), with HTTPS. It is not public, and no domain is needed.

**Use it for real data only when the [backup](#backup) is set up and its [check list](#check-the-backup) is done.** Without a backup, a broken or deleted server means lost data.

### Before: the accounts

Whoever can change `main` brings code into the app in the next night, and gets full control of the server with your next `fitness-tracker-update`. So first [lock `main`](#lock-main), and switch on a **second factor** for GitHub, for the provider of the server, and for the account with which you log in to Tailscale.

1. Create an account at Tailscale. It logs you in through another account (such as Google, Microsoft or GitHub). Use a private one, not a company address. Invite nobody, and do not share the server.
2. In the admin console, switch on **Device approval**: a new device gets in only after you approve it on the page [Machines](https://login.tailscale.com/admin/machines).
3. Install Tailscale on your iPhone and your computer, and log in.
4. On the page [DNS](https://login.tailscale.com/admin/dns): switch on **MagicDNS** and **HTTPS Certificates**.

### Order the server

- Ubuntu, the current LTS, on x86. A small one is enough; take at least 2 GB of memory, because the setup builds the app there.
- Add your SSH public key when you order it.
- **The name of the server says nothing private.** The address `https://<name>.<your-tailnet>.ts.net` is listed in the public register of certificates.

At Hetzner Cloud this is a server with an SSH key; any other provider with Ubuntu LTS and root access works the same way.

### Set it up

```sh
ssh root@<public IP of the server>
apt update && apt install -y git
git clone https://github.com/moerwald/fitness-tracker /opt/fitness-tracker
bash /opt/fitness-tracker/server/setup.sh
```

The script installs Docker and Tailscale, switches SSH to keys only, turns on automatic security updates, builds and starts the app, sets up HTTPS, [cosign](https://github.com/sigstore/cosign) and the nightly job. Running it again is safe. It stops for you:

1. **A link.** Open it to add the server to your network, and approve the server on the page [Machines](https://login.tailscale.com/admin/machines).
2. **Key expiry,** if it is on. In [Machines](https://login.tailscale.com/admin/machines): the server → "..." → **Disable key expiry**. Without this, the server drops out of your network after some months.
3. **The firewall.** On your computer, with Tailscale on, in a second terminal: `ssh root@<name>.<your-tailnet>.ts.net fitness-tracker-ssh-test`. When it says OK, type `yes` in the first window. Only then does the server close for the internet. Without this login, or with another answer, nothing is closed; run the script again later.
4. **The backup.** Answer `yes` once you have what [Backup](#backup) lists, otherwise `no` and run the script again later.

Then set the password on the server:

```sh
cd /opt/fitness-tracker && docker compose exec app python -m fitness_tracker.set_password
```

On the iPhone and the computer: switch Tailscale on and open `https://<name>.<your-tailnet>.ts.net`. The first time can take some seconds, because the certificate is fetched then. The iPhone can use only one VPN at a time.

**The firewall of the provider:** use it too, as a second wall, once the setup is done. At Hetzner: **Firewalls** → a firewall **without any inbound rule**, applied to the server. Tailscale needs no inbound rule.

### Check it

First run `reboot` on the server and wait two minutes, so that the checks also cover what a restart brings back.

- [ ] HOST-4: open the app: you are still logged in, and the data is there.
- [ ] HOST-1: iPhone on mobile data, Tailscale on: the address opens over HTTPS without a warning.
- [ ] HOST-2: iPhone with Tailscale off: the app does not open.
- [ ] HOST-2: computer with Tailscale off: `ssh root@<public IPv4>`, `ssh root@<public IPv6>`, `http://<public IPv4>:8000` and `https://<public IPv4>` get no answer (time out). `ping` may be answered until the firewall of the provider is on.
- [ ] HOST-2: on the server, `ufw status verbose` shows `deny (incoming)` and only the rule for `tailscale0`.

### Updates

A change that is merged into `main` is published as an image at `ghcr.io/moerwald/fitness-tracker`, only if all eight checks are green. GitHub gets no access to the server: the server asks for it.

**At night,** after the backup, the server installs a newer version. No backup, no update.

1. It checks that the pipeline of `main` has signed the image.
2. It stops the app and keeps the data.
3. It tries the new version where only the server can reach it: does it start, answer, and read the data, and is all data unchanged?
4. It starts the new version. The app is offline for a short time.

If the new version fails, the old version and the data from step 2 come back, you stay logged in, you get an e-mail, and the night does not try this version again ([a red update check](#a-red-update-check)). An update that a crash or a restart interrupts is finished or undone by itself within minutes.

The image gets the security fixes of its system when it is built. Without a change in `main`, get them by running the newest run of `main` again (**Actions** → **pipeline** → **Re-run all jobs**): the server installs the new build in the next night. GitHub allows a re-run for about 30 days; after that, merge a small change. The weekly scan checks an image that it builds anew, not the one that runs on your server.

The night replaces only the app. The scripts of the server, `compose.yaml` and the jobs change only with the command. A version that needs newer ones (such as a new database migration) is not installed: the e-mail asks you to run it.

```sh
fitness-tracker-update     # newest server files and newest published version, at once
fitness-tracker-version    # what runs, and since when
journalctl -u fitness-tracker-nightly -u fitness-tracker-recover   # what happened
```

The command goes through the same steps, also the backup, and it tries a failed version again. It builds nothing: if the image of the newest commit is not published yet (checks running or red), it installs the newest published one and says so. Without a configured backup it warns and goes on. It does nothing if files or commits were changed on the server. Do not run `docker compose up --build` on the server.

**Going back by hand,** if a version is wrong in a way that the check cannot see: revert the change on `main` (keep a database migration), so that a newer version is published. The data from before an update is kept for 7 days, in a volume of its own that no version of the app can reach. Putting it back loses what you saved since:

```sh
cd /opt/fitness-tracker
kept='--volume fitness-tracker-kept:/kept'
docker compose run --rm --no-deps -T $kept app ls /kept
docker compose run --rm --no-deps -T $kept app python -m fitness_tracker.database_file put-back /kept/<file>
```

A file that ends in `_replaced` is what going back found and replaced, if it was not the data from before: something was saved, or the database was damaged. The server keeps the running image and the one before.

**What a bad version could do.** The signature proves only that the pipeline of `main` made the image. Such an image has your whole database and access to the internet, and could probably reach your other devices in the Tailscale network, as the server itself can. So [lock `main`](#lock-main), and stop the server from opening connections to your devices: in the admin console of Tailscale, page **Access controls**, replace the rule that allows everything by

```json
"tagOwners": { "tag:fitness-server": ["autogroup:admin"] },
"grants": [{ "src": ["autogroup:member"], "dst": ["*"], "ip": ["*"] }]
```

and then give the server the tag: page **Machines** → the server → "..." → **Edit ACL tags**. Your devices still reach it. If your network has other rules or tagged devices, [look at them first](https://tailscale.com/docs/reference/examples/grants).

### A red update check

After a version failed, the server runs the old version, and the check stays red: the night sends neither OK nor another "failed", so Healthchecks.io sends no more e-mails, only the daily reminder. Nothing is broken on the server. What you can do:

- Look at why: `journalctl -u fitness-tracker-nightly`.
- Fix or revert the change on `main`. The next night installs the newer version and the check turns green.
- If the fault was not in the version: `fitness-tracker-update` tries it again.

Other failures, such as a version that needs newer server files, are tried again each night and turn the check green once they are gone. The e-mail says which one it is.

### Once, for updates

At GitHub, after the first merge with a green job `publish`: your profile → **Packages** → `fitness-tracker` → **Package settings** → **Change visibility** → **Public**. A new package is private, and the server has no login. (Public cannot be undone; the image holds no data and no key.)

**On a server that was set up before part 3:**

1. `fitness-tracker-update`: the old command, which builds `main` on the server one last time.
2. `fitness-tracker-update` again: the new one, which installs cosign and the jobs, and then the published version.
3. Create the second check ([below](#5-the-pings)) and run `fitness-tracker-backup configure`. Enter keeps the stored values.

On a server that was set up before the backup existed, also run `bash /opt/fitness-tracker/server/setup.sh` once.

**Check the updates** once, on the real server:

- [ ] `fitness-tracker-update` ends with "Done.", and `fitness-tracker-version` shows a commit and a time. This is the first real check of the signature.
- [ ] Merge a small change. The next morning `fitness-tracker-version` shows it, you are still logged in, the data is there, both checks on Healthchecks.io are green, and no e-mail came.
- [ ] `systemctl list-timers 'fitness-tracker*'` shows the nightly and the recover timer.
- [ ] Healthchecks.io: "Send Test Notification" of your e-mail integration arrives.

Ubuntu, Tailscale and Docker install their updates by themselves, once a day in the morning (UTC). If one needs a restart, the server restarts at 02:30 UTC. An update of Docker makes the app offline for a short time. The logs of the app: `cd /opt/fitness-tracker && docker compose logs app`.

If you rename the server or your network at Tailscale, run `setup.sh` again: the app answers only under the name that the script has stored in `.env`.

### Get in without Tailscale

Use the console on the website of the provider. At Hetzner: the server → the button **Console** (`>_`). It asks for the password of root, and a server that was ordered with an SSH key has none: set one with **Rescue** → **Reset root password**. This password works only at the console, not with SSH.

- Tailscale is logged out: `tailscale up`, and open the link.
- You need SSH over the internet: `ufw allow 22/tcp` (and an inbound rule in the firewall of the provider). It still works only with a key. To close it again, run `setup.sh`.
- Your SSH key is not accepted: fix `/root/.ssh/authorized_keys`.

## A lost phone

The app stays logged in on the phone, so the phone's own lock is the real protection. If you lose it, with a server:

1. Remove the phone at Tailscale: [Machines](https://login.tailscale.com/admin/machines) → the phone → "..." → "Remove". Then it cannot reach the server anymore.
2. At once end its sessions at the account with which you log in to Tailscale, and at GitHub. If the phone was unlocked, change those passwords too.
3. Look at the page Machines again, and remove every device that you do not know.
4. Set a new password of the app with the [command](#password) on the server. This also logs out all devices. If the phone was certainly locked, "Menü" → "Überall abmelden" on another device is enough.
5. If the phone had an SSH key, remove it from `/root/.ssh/authorized_keys` on the server.

Without a server, log out all devices (step 4). Make sure that you can reach all of this without the phone, for example without a second factor that only the phone has. A browser on the phone may fill in the saved password, so whoever finds it could change it.

If somebody else may have a copy of the login of your device, tap "Menü" → "Überall abmelden" on that device: this ends the copy too. Changing the password in the app does not.

## Data

All data is in one SQLite file, `data/fitness-tracker.db`. To use another file, set the environment variable `FITNESS_TRACKER_DB` to its path.

The file also holds a hash of the password and of each login. Keep a copy of it as safe as the data.

In Docker the file is on the volume `fitness-tracker_data`, separate from the `data/` folder. Other users of the computer cannot read the file.

## Backup

Every night at 01:15 UTC the server takes a copy of the database from the running app, checks it, encrypts it with [age](https://age-encryption.org) and sends it to [Backblaze B2](https://www.backblaze.com/cloud-storage). Then it reports OK to [Healthchecks.io](https://healthchecks.io), which sends an e-mail when no OK comes. A server that was off makes the backup when it is on again. If the app is down at night, there is no backup, and the e-mail comes.

The storage keeps every daily backup for 30 days, and for 12 months the first backup of each month that holds a workout or a body weight. The server has only the public key, so it cannot read them. Its storage key cannot delete them, and Object Lock keeps them also against hiding and overwriting. How and why: [ADR 0009](docs/adr/0009-backup.adr.md).

### 1. Accounts

- **Backblaze:** choose the region **EU Central** when you sign up. It cannot be changed later. Switch on a second factor (an authenticator app).
- **Backblaze, page Caps & Alerts:** set caps as a limit for the costs. A cap that is reached also stops the backups, and then the e-mail comes.
- **Healthchecks.io:** switch on a second factor.

### 2. Two buckets

Create two private buckets with **Object Lock enabled**, for example `<something>-daily` and `<something>-monthly`. Then set for each:

| | daily | monthly |
|---|---|---|
| Object Lock, default retention | **Governance**, 30 days | **Governance**, 366 days |
| Lifecycle rule (custom, empty prefix): hide after upload | 31 days | 367 days |
| Lifecycle rule: delete after hiding | 1 day | 1 day |

Governance mode means that the server cannot remove the lock, but you can, with your account. The lifecycle rules delete old backups; they skip files that are still locked. Note the **Endpoint** of the buckets (`s3.eu-central-….backblazeb2.com`).

### 3. The storage key of the server

The website cannot create a key this small (its "Read and Write" keys can delete). Use the command line tool of Backblaze on your own computer, **never on the server**:

```sh
uvx b2@5.0.4 account authorize   # asks for the master keyID and key (page "Application Keys")
uvx b2@5.0.4 key create --bucket <daily> --bucket <monthly> fitness-tracker-server listFiles,readFiles,writeFiles,readFileRetentions
uvx b2@5.0.4 account clear
```

`account authorize` prints the master key and a token: close the terminal afterwards, and do not store the master key (the website makes a new one when you need it again).

It prints the keyID and the key, which is shown only once. Keep both in your password manager. Never give this key more rights. If the storage refuses this key in the test backup (`AccessDenied` or another refusal), create it without the two `--bucket` (it then covers all buckets of the account).

### 4. The key pair of the backups

On your own computer, never on the server. Install age (Windows: `winget install --id FiloSottile.age`, macOS: `brew install age`, Ubuntu: `apt install age`), then:

```sh
age-keygen -pq=false   # age older than 1.3 does not know -pq: run age-keygen alone
```

`-pq=false`, because the age of Ubuntu on the server cannot use the newer kind of key. It prints a public key (`age1…`) and the secret key (`AGE-SECRET-KEY-1…`). Store **both** in your password manager, then close the terminal. Do not save them to a file.

**If you lose the secret key, nobody can read the backups anymore, not you and not Backblaze.**

### 5. The pings

On Healthchecks.io, create two checks, so that you see what failed. E-mail to you is on by default, but comes only when the state changes: also choose **Remind me daily** under Account Settings → Email Reports. Copy the ping URL of each.

- **Backup:** schedule **Cron** `15 1 * * *`, time zone **UTC**, grace time 3 hours.
- **Update:** schedule **Cron** `15 1 * * *`, time zone **UTC**, grace time 26 hours, so that one night without GitHub sends nothing: the OK does not come at the same minute each night, because the timer waits up to 5 minutes and the backup takes its time. A failed update is reported at once, and the e-mail shows one sentence about why. The night sends OK also when there is nothing new. After a failure, the next good night sends an "up" e-mail ([a red update check](#a-red-update-check)).

### 6. Set it up

`server/setup.sh` asks for the endpoint, the two buckets, the keyID, the key, the public key and the two ping URLs. The key and the URLs are not shown while you paste them. They are stored in `/etc/fitness-tracker/backup.json`, which only root can read. Then it makes a first backup. To change a value later: `fitness-tracker-backup configure`.

```sh
fitness-tracker-backup          # a backup at once
fitness-tracker-backup list     # what the storage holds
journalctl -u fitness-tracker-nightly   # what happened at night
```

### Put a backup back

On the server:

```sh
fitness-tracker-restore
```

The list shows when each file was **uploaded**, as the storage noted it. Only that time counts, not the name, which whoever uploads can choose.

Choose a backup from the list, paste the secret key (it is not shown and not stored) and type `yes`. A wrong key or a damaged file changes nothing. The data that was there is kept in a file next to the database. It does nothing while an update is not finished. All devices have to log in again, with the password that was valid when the backup was made.

**Never type the secret key on a server that you do not trust:** use a new server or your own computer. If you did, make a new key pair (step 4).

**On a new server:** set it up [as above](#6-set-it-up), with a new storage key (step 3) and your public key, then run `fitness-tracker-restore`. The list also has the backups of the old server. The first backup that setup makes is of the empty app, so choose an older one.

**On your own computer:** install age and check out the project. Then, in its folder, one of:

```sh
uv run python -m fitness_tracker.backup restore            # without Docker, into data/
docker compose build && uv run python -m fitness_tracker.backup restore --docker
```

It asks for the endpoint, the buckets, the keyID and the key, and stores none of them.

**The kept files** are not encrypted. On the server, list them, put one back, or delete them once you are sure:

```sh
cd /opt/fitness-tracker
docker compose exec app ls /data
docker compose run --rm --no-deps -T app python -m fitness_tracker.database_file put-back /data/<file>
docker compose exec app rm /data/<file>
```

Without Docker they are in `data/`: `uv run python -m fitness_tracker.database_file put-back data/<file>`.

Delete the kept files after about a week: they also hold the hashes of the password and of the sessions.

**After a break-in** into the server, whoever had it could read its storage key and ping address and add forged backups, but not change old ones. So:

1. Set up a new server and answer `no` to the backup.
2. Delete the old storage key at Backblaze. For reading the old buckets, create one with only `listFiles,readFiles` (step 3).
3. Run `fitness-tracker-restore` with the old buckets. Take a backup **uploaded before** the break-in. Then set a new password.
4. Create two new buckets (keep the old ones for reading), a new storage key, and new checks with new ping URLs.
5. Run `server/setup.sh` again. Take the public key from your password manager, not from the old server.

### Check the backup

Do this once, after the setup. Enter a workout or a body weight first: a backup of the empty app is not stored in the monthly bucket.

- [ ] `fitness-tracker-backup` ends with "The backup is done.", and the check on Healthchecks.io is green.
- [ ] Backblaze, both buckets: the file is there and has a lock date. The lifecycle rules are as in the table.
- [ ] A failure sends an e-mail: `cd /opt/fitness-tracker && docker compose stop app && fitness-tracker-backup; docker compose start app`.
- [ ] The server's key can do no more than step 3 gave it: on your computer, `uvx b2@5.0.4 account authorize` with the **master** key, then `uvx b2@5.0.4 key list --long`. The line of `fitness-tracker-server` ends with exactly `listFiles`, `readFiles`, `writeFiles`, `readFileRetentions`. Afterwards `uvx b2@5.0.4 account clear` and close the terminal.
- [ ] Put a real backup back: right after `fitness-tracker-backup`, run `fitness-tracker-restore` with the newest one. Log in, and the data is there. Do this again about twice a year.
- [ ] Next day: `fitness-tracker-backup list` shows a backup of the night.
- [ ] After five weeks: the daily bucket holds no file older than about 32 days (a day or so more is normal).

A copy by hand, without all of this: stop the app and copy the database file.

## Checks

GitHub Actions runs these checks for every pull request and every change on `main` (`.github/workflows/pipeline.yml`). Once a week `build` and the three scans run again on `main`.

| Check | What it does |
|---|---|
| `code` | lock file, Python, JavaScript, CSS, HTML and shell script lint, type checks for Python and JavaScript |
| `backend-tests` | `pytest` |
| `build` | builds the Docker image that the later checks use |
| `container` | the app starts, and a saved workout survives a new container and a crash; it works under the address of a server; the scripts of the server are tested; a backup goes into a test storage and back; updates, also bad ones, run with a test registry |
| `browser` | iPhone size with WebKit, desktop size with Chromium. A failed run has the screenshots for download. |
| `secret-scan` | passwords, keys and tokens in the files and the history |
| `dependency-scan` | known problems in the Python libraries |
| `image-scan` | known problems and secrets in the image |
| `publish` | only on `main`, after all others are green: publishes and signs the tested image |

A known problem fails the check if a fixed version exists and it is "high" or "critical", or has no level yet. All others are warnings on the page of the run. `image-scan` also fails when the system in the image gets no security updates any more.

Not scanned, a known and accepted limit: the stored JavaScript libraries, and Python itself. Merge Dependabot's pull requests for a new Python version soon.

`secret-scan` also finds simple passwords written as quoted text, such as `password = "..."`. A finding stays as long as it is in the history.

GitHub stops the weekly run after 60 days without activity in the repository. To turn it on again: **Actions** → **pipeline** → **Enable workflow**.

Dependabot opens pull requests once a week, for versions that are at least 7 days old. Updated by hand: the versions of Node, uv and Python in `.github/workflows/pipeline.yml`, of the scanners in `ci/get_scanner.sh`, of ShellCheck in the workflow, of the Ubuntu image in `ci/server_test.Dockerfile`, of the test storage in `ci/backup_test.py`, of the test registry and the docker command in `ci/update_test.py` and `ci/update_test.Dockerfile`, and of cosign in `server/get_cosign.sh` with `server/cosign.sha256`. When Dependabot moves the image in the `Dockerfile` to a new Python version, change `UV_PYTHON` in the workflow too.

A pull request can change the checks themselves. Before you merge one from someone else, look at its changes in `.github/`, `ci/` (also the scanner configuration), `Dockerfile` and the lock files (`uv.lock`, `package-lock.json`). Read the whole pull request before you run its checks on your own computer: they execute its code, and `npm run lint` executes the modules of the page too.

### Run them on your computer

```sh
uv run ruff check && uv run ruff format --check && uv run pytest
uv run --group browser mypy
npm ci && npm run lint && npm run typecheck   # needs Node 22.22 or 24.8 or newer
docker build -t fitness-tracker .
python3 ci/container.py check
docker build -t server-test -f ci/server_test.Dockerfile ci   # the scripts of the server
docker run --rm --network none -v "$PWD:/repo:ro" server-test python3 /repo/ci/server_test.py
python3 ci/backup_test.py   # Linux, with age installed
docker build -t server-test-noble --build-arg RELEASE=noble -f ci/server_test.Dockerfile ci
python3 ci/update_test.py   # updates, with a test registry (Linux)
```

Browser tests. They run only against the test app, which has its own port (8765) and data, so your own app can keep running.

```sh
uv run --group browser playwright install webkit chromium    # once
python3 ci/container.py start
uv run --group browser pytest browser_tests --browser webkit --device "iPhone 15"
uv run --group browser pytest browser_tests --browser chromium
python3 ci/container.py stop
```

## Lock `main`

Do this once, after the pipeline has run for the first time. GitHub only offers checks that it has seen.

1. Open the repository on GitHub: **Settings** → **Rules** → **Rulesets** → **New ruleset** → **New branch ruleset**.
2. **Ruleset Name:** `main`. **Enforcement status:** **Active**. Leave the **Bypass list** empty.
3. **Target branches** → **Add target** → **Include default branch**.
4. Keep **Restrict deletions** and **Block force pushes** on.
5. Turn on **Require a pull request before merging**. Keep **Required approvals** at `0`, because you cannot approve your own pull request.
6. Turn on **Require status checks to pass**. With **Add checks**, add all eight: `code`, `backend-tests`, `build`, `container`, `browser`, `secret-scan`, `dependency-scan`, `image-scan`. Not `publish`: it does not run for a pull request.
7. **Create**.

Add all eight: when `build` fails, GitHub skips the checks that need it, and a skipped check does not block a merge.

In a private repository, GitHub enforces rulesets only with a paid plan.

## License of included software

The page uses Alpine.js and Chart.js (both MIT). Their licenses are in `fitness_tracker/static/vendor/`.
