# fitness-tracker

A gym tracker for one person, made for the phone. You log one exercise at a time (date, weight and reps for each set, optional note), see the history of each exercise and a chart of your progress. You can also log your body weight, one value per day, and see how it changes. The text in the app is German.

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

**Do not use it for real data yet.** There is no backup of the server until part 2 of [specification 0007](docs/specs/0007-hosting.spec.md) is built: a broken or deleted server means lost data.

### Before: the accounts

Whoever can change `main` gets full control of the server with the next update. So first [lock `main`](#lock-main), and switch on a **second factor** for GitHub, for the provider of the server, and for the account with which you log in to Tailscale.

1. Create an account at Tailscale. It logs you in through another account (such as Google, Microsoft or GitHub). Use a private one, not a company address. Invite nobody, and do not share the server.
2. In the admin console, switch on **Device approval**: a new device gets in only after you approve it on the page [Machines](https://login.tailscale.com/admin/machines).
3. Install Tailscale on your iPhone and your computer, and log in.
4. On the page [DNS](https://login.tailscale.com/admin/dns): switch on **MagicDNS** and **HTTPS Certificates**.

### Order the server

- Ubuntu, the current LTS, on x86. A small one is enough; take at least 2 GB of memory, because it builds the app itself.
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

The script installs Docker and Tailscale, switches SSH to keys only, turns on automatic security updates, builds and starts the app and sets up HTTPS. It asks for no key or password. Running it again is safe. It stops for you:

1. **A link.** Open it to add the server to your network, and approve the server on the page [Machines](https://login.tailscale.com/admin/machines).
2. **Key expiry,** if it is on. In [Machines](https://login.tailscale.com/admin/machines): the server → "..." → **Disable key expiry**. Without this, the server drops out of your network after some months.
3. **The firewall.** On your computer, with Tailscale on, in a second terminal: `ssh root@<name>.<your-tailnet>.ts.net fitness-tracker-ssh-test`. When it says OK, type `yes` in the first window. Only then does the server close for the internet. Without this login, or with another answer, nothing is closed; run the script again later.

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

### Update the app

```sh
fitness-tracker-update
```

It gets the newest `main`, builds it and starts it. The data stays. If the build fails, the old version keeps running. It does nothing if files or commits were changed on the server. The last lines say what happened.

If the new version does not answer: look at the log, and run the command again once `main` is fixed. Going back to the old version by itself comes with part 3.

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

Without Docker: stop the app and copy the database file somewhere safe. To restore, stop the app and copy the file back.

## Checks

GitHub Actions runs these checks for every pull request and every change on `main` (`.github/workflows/pipeline.yml`). Once a week the last three and `build` run again on `main`.

| Check | What it does |
|---|---|
| `code` | lock file, Python, JavaScript, CSS, HTML and shell script lint, type checks for Python and JavaScript |
| `backend-tests` | `pytest` |
| `build` | builds the Docker image that the later checks use |
| `container` | the app starts, and a saved workout survives a new container and a crash; it works under the address of a server; the scripts of the server are tested |
| `browser` | iPhone size with WebKit, desktop size with Chromium. A failed run has the screenshots for download. |
| `secret-scan` | passwords, keys and tokens in the files and the history |
| `dependency-scan` | known problems in the Python libraries |
| `image-scan` | known problems and secrets in the image |

A known problem fails the check if a fixed version exists and it is "high" or "critical", or has no level yet. All others are warnings on the page of the run. `image-scan` also fails when the system in the image gets no security updates any more.

Not scanned, a known and accepted limit: the stored JavaScript libraries, and Python itself. Merge Dependabot's pull requests for a new Python version soon.

`secret-scan` also finds simple passwords written as quoted text, such as `password = "..."`. A finding stays as long as it is in the history.

GitHub stops the weekly run after 60 days without activity in the repository. To turn it on again: **Actions** → **pipeline** → **Enable workflow**.

Dependabot opens pull requests once a week, for versions that are at least 7 days old. Updated by hand: the versions of Node, uv and Python in `.github/workflows/pipeline.yml`, of the scanners in `ci/get_scanner.sh`, of ShellCheck in the workflow, and of the Ubuntu image in `ci/server_test.Dockerfile`. When Dependabot moves the image in the `Dockerfile` to a new Python version, change `UV_PYTHON` in the workflow too.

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
6. Turn on **Require status checks to pass**. With **Add checks**, add all eight: `code`, `backend-tests`, `build`, `container`, `browser`, `secret-scan`, `dependency-scan`, `image-scan`.
7. **Create**.

Add all eight: when `build` fails, GitHub skips the checks that need it, and a skipped check does not block a merge.

In a private repository, GitHub enforces rulesets only with a paid plan.

## License of included software

The page uses Alpine.js and Chart.js (both MIT). Their licenses are in `fitness_tracker/static/vendor/`.
