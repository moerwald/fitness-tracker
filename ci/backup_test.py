"""The backup from end to end (specification 0007, HOST-17), with the built image,
the real command and the real age:

    docker build -t fitness-tracker .
    python3 ci/backup_test.py            # needs docker and age; removes all

The storage is versitygw, which speaks the S3 protocol with Object Lock as
Backblaze B2 does. It shows that locked files survive a hide, an overwrite and a
delete. It cannot show the lifecycle rules, which delete old backups, or how
Backblaze itself behaves: both are on the list of checks in README.

It uses ports 8990 to 8993 and its own compose projects, so your own app and its
data stay untouched.
"""

import fcntl
import hashlib
import http.cookiejar
import http.server
import json
import os
import secrets
import select
import sqlite3
import subprocess
import sys
import tempfile
import termios
import threading
import time
import urllib.error
import urllib.request
import uuid
import xml.etree.ElementTree as ElementTree
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any

PROJECT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT))

from fitness_tracker.s3 import Storage, open_url  # noqa: E402

# Versity S3 Gateway 1.12.0. Updated by hand.
STORAGE_IMAGE = (
    "versity/versitygw@sha256:"
    "6c597c8e9f7aa4ea25ebc1c414349949d1b385a08eac84705e1ec2a876bb8158"
)
STORAGE_PORT, PING_PORT, APP_PORT, EMPTY_PORT = 8990, 8991, 8992, 8993
CLOSED_PORT = 8999  # nothing listens there
ENDPOINT = f"http://127.0.0.1:{STORAGE_PORT}"
DAILY, MONTHLY, UNLOCKED = "test-daily", "test-monthly", "test-unlocked"
# Made for each run: nothing of it is worth anything.
ROOT_ID, ROOT_KEY = "root" + secrets.token_hex(6), secrets.token_hex(20)
SERVER_ID, SERVER_KEY = "server" + secrets.token_hex(6), secrets.token_hex(20)
PING_PATH = f"/ping/{uuid.uuid4()}"

APP = "fitness-tracker-backup-app"
EMPTY = "fitness-tracker-backup-empty"
OLD_PHRASE = "the one of the backed up app"
NEW_PHRASE = "the one of the empty app"

pings: list[tuple[str, str, int]] = []  # method, path, length of the body


def check(condition: object, message: str) -> None:
    if not condition:
        sys.exit(f"FAILED: {message}")


def passed(message: str) -> None:
    print(f"ok  {message}", flush=True)


def run(*command: str, env: dict[str, str] | None = None, stdin: str = "") -> str:
    result = subprocess.run(
        command,
        input=stdin,
        env={**os.environ, **(env or {})},
        cwd=PROJECT,
        capture_output=True,
        text=True,
        timeout=120,
    )
    check(result.returncode == 0, f"{command[:4]}: {result.stdout}{result.stderr}")
    return result.stdout.strip()


# The message service.


class Ping(http.server.BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        length = int(self.headers.get("content-length") or 0)
        pings.append((self.command, self.path, length))
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"OK")

    do_POST = do_GET

    def log_message(self, format: str, *args: object) -> None:
        pass


# The storage.


def s3(
    who: Storage,
    method: str,
    path: str,
    query: dict[str, str] | None = None,
    body: bytes = b"",
    extra: dict[str, str] | None = None,
) -> tuple[int, str]:
    """Status and error code of one call, as whoever has this key."""
    request = who.request(method, path, query or {}, body, extra)
    try:
        with open_url(request, 20) as response:
            response.read()
            return response.status, ""
    except urllib.error.HTTPError as error:
        code = ElementTree.fromstring(error.read()).findtext("{*}Code", "")
        return error.code, code


def root() -> Storage:
    return Storage(ENDPOINT, ROOT_ID, ROOT_KEY)


def server() -> Storage:
    return Storage(ENDPOINT, SERVER_ID, SERVER_KEY)


def bucket(name: str, days: int) -> None:
    lock = {"x-amz-bucket-object-lock-enabled": "true"}
    check(s3(root(), "PUT", f"/{name}", extra=lock)[0] == 200, f"bucket {name}")
    if days:
        rule = (
            "<ObjectLockConfiguration><ObjectLockEnabled>Enabled</ObjectLockEnabled>"
            "<Rule><DefaultRetention><Mode>GOVERNANCE</Mode>"
            f"<Days>{days}</Days></DefaultRetention></Rule></ObjectLockConfiguration>"
        )
        query = {"object-lock": ""}
        status = s3(root(), "PUT", f"/{name}", query, rule.encode())
        check(status[0] == 200, f"default retention of {name}: {status}")
    # What the server's key may do. Also deleting by name, which only hides, as a
    # key of Backblaze with writeFiles can (b2_hide_file).
    policy = {
        "Version": "2012-10-17",
        "Statement": [
            {
                "Effect": "Allow",
                "Principal": {"AWS": [SERVER_ID]},
                "Action": [
                    "s3:PutObject",
                    "s3:GetObject",
                    "s3:GetObjectVersion",
                    "s3:ListBucket",
                    "s3:ListBucketVersions",
                    "s3:GetObjectRetention",
                    "s3:DeleteObject",
                ],
                "Resource": [f"arn:aws:s3:::{name}", f"arn:aws:s3:::{name}/*"],
            }
        ],
    }
    body = json.dumps(policy).encode()
    status = s3(root(), "PUT", f"/{name}", {"policy": ""}, body)
    check(status[0] in (200, 204), f"policy of {name}: {status}")


@contextmanager
def storage() -> Iterator[None]:
    container = run(
        *("docker", "run", "--detach", "--rm"),
        *("--publish", f"127.0.0.1:{STORAGE_PORT}:7070"),
        *("--env", f"ROOT_ACCESS_KEY={ROOT_ID}"),
        *("--env", f"ROOT_SECRET_KEY={ROOT_KEY}"),
        *("--entrypoint", "sh", STORAGE_IMAGE, "-c"),
        "mkdir /tmp/root /tmp/versions /tmp/iam && exec versitygw"
        " --iam-dir /tmp/iam posix --versioning-dir /tmp/versions /tmp/root",
    )
    try:
        wait_for(ENDPOINT)
        admin = ["docker", "exec", container, "versitygw", "admin"]
        admin += ["--access", ROOT_ID, "--secret", ROOT_KEY]
        admin += ["--endpoint-url", "http://127.0.0.1:7070", "create-user"]
        run(*admin, "--access", SERVER_ID, "--secret", SERVER_KEY, "--role", "user")
        bucket(DAILY, 30)
        bucket(MONTHLY, 366)
        bucket(UNLOCKED, 0)
        yield
    finally:
        run("docker", "stop", container)


def wait_for(url: str) -> None:
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2):
                return
        except urllib.error.HTTPError:
            return
        except OSError:
            time.sleep(0.2)
    sys.exit(f"FAILED: nothing answers at {url}")


# The apps.


class App:
    """A test app of compose.yaml with its own data, and a browser for it."""

    def __init__(self, project: str, port: int, phrase: str) -> None:
        self.url = f"http://127.0.0.1:{port}"
        self.env = {
            "COMPOSE_PROJECT_NAME": project,
            "FITNESS_TRACKER_PORT": str(port),
            "FITNESS_TRACKER_HOST": "",
        }
        self.phrase = phrase
        self.browser = self.new_browser()

    def new_browser(self) -> urllib.request.OpenerDirector:
        jar = http.cookiejar.CookieJar()
        return urllib.request.build_opener(
            urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(jar)
        )

    def compose(self, *args: str, stdin: str = "") -> str:
        return run("docker", "compose", *args, env=self.env, stdin=stdin)

    def start(self) -> None:
        self.compose("down", "--volumes")
        self.compose("up", "--detach", "--no-build")
        wait_for(self.url)
        command = ("python", "-m", "fitness_tracker.set_password", "--stdin")
        self.compose("exec", "-T", "app", *command, stdin=f"{self.phrase}\n")
        check(self.login(self.phrase) == 204, "login")

    def call(self, path: str, body: dict[str, Any] | None = None) -> tuple[int, str]:
        data = None if body is None else json.dumps(body).encode()
        headers = {"Content-Type": "application/json"}
        request = urllib.request.Request(self.url + path, data=data, headers=headers)
        try:
            with self.browser.open(request, timeout=10) as response:
                return response.status, response.read().decode()
        except urllib.error.HTTPError as error:
            return error.code, ""

    def login(self, phrase: str) -> int:
        return self.call("/api/login", {"password": phrase})[0]

    def get(self, path: str) -> Any:
        status, text = self.call(path)
        check(status == 200, f"{path}: {status}")
        return json.loads(text)

    def data(self) -> Any:
        """All exercises with their workouts, and all body weights."""
        exercises = self.get("/api/exercises")
        workouts = [self.get(f"/api/exercises/{x['id']}/workouts") for x in exercises]
        return [exercises, workouts, self.get("/api/body-weights")]

    def add_exercise(self, name: str) -> int:
        status, text = self.call("/api/exercises", {"name": name})
        check(status == 201, f"exercise: {status}")
        number: int = json.loads(text)["id"]
        return number

    def fill(self) -> None:
        for name in ("Latzug", "Beinpresse"):
            path = f"/api/exercises/{self.add_exercise(name)}/workouts"
            for day, weight in (("2026-11-02", 40), ("2026-12-14", 52.5)):
                sets = [{"weight": weight, "reps": 15}, {"weight": 60, "reps": 12}]
                body = {"date": day, "note": f"{name} äöü", "sets": sets}
                status = self.call(path, {**body, "form_id": uuid.uuid4().hex})[0]
                check(status == 201, f"workout: {status}")
        for day, weight in (("2026-11-01", 81.4), ("2026-12-20", 80.15)):
            value = {"date": day, "weight": weight, "replaces": None}
            status = self.call("/api/body-weights", value)[0]
            check(status in (200, 201), f"body weight: {status}")

    def files(self) -> list[str]:
        return self.compose("exec", "-T", "app", "ls", "/data").split()


# The command.


class Backup:
    """python3 -m fitness_tracker.backup, as fitness-tracker-backup runs it."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.config = folder / "backup.json"
        self.key = self.key_pair("key")
        recipient = run("age-keygen", "-y", str(folder / "key"))
        self.values = {
            "endpoint": ENDPOINT,
            "daily_bucket": DAILY,
            "monthly_bucket": MONTHLY,
            "key_id": SERVER_ID,
            "application_key": SERVER_KEY,
            "public_key": recipient,
            "ping_url": f"http://127.0.0.1:{PING_PORT}{PING_PATH}",
            "fail_url": f"http://127.0.0.1:{PING_PORT}{PING_PATH}/fail",
        }
        self.configure()

    def key_pair(self, name: str) -> str:
        """The secret line of a new pair."""
        run("age-keygen", "-o", str(self.folder / name))
        lines = (self.folder / name).read_text().splitlines()
        return next(line for line in lines if not line.startswith("#"))

    def configure(self, **changes: str) -> None:
        self.config.write_text(json.dumps({**self.values, **changes}))
        self.config.chmod(0o600)

    def env(self, app: App) -> dict[str, str]:
        return {
            **app.env,
            "FITNESS_TRACKER_BACKUP_CONFIG": str(self.config),
            "BACKUP_WAIT_FACTOR": "0.01",
        }

    def command(self, app: App, *args: str) -> tuple[int, str]:
        result = subprocess.run(
            [sys.executable, "-B", "-m", "fitness_tracker.backup", *args],
            cwd=PROJECT,
            env={**os.environ, **self.env(app)},
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=120,
        )
        output = result.stdout
        for hidden in (SERVER_KEY, PING_PATH, self.key):
            check(hidden not in output, f"the output of {args} shows a secret")
        return result.returncode, output

    def restore(
        self,
        app: App | None,
        number: int,
        identity: str,
        database: Path | None = None,
    ) -> tuple[int, str]:
        """In a terminal, as the user does it. Without an app: the database file
        of this computer, as with uv."""
        env = {"FITNESS_TRACKER_DB": str(database)} if database else {}
        env = {**os.environ, **self.env(app or App(APP, APP_PORT, "")), **env}
        docker = ["--docker"] if app else []
        command = [sys.executable, "-B", "-m", "fitness_tracker.backup", "restore"]
        dialog = (
            ("Number of the backup", str(number)),
            ("Secret key of the backups", identity),
            ("[yes/no]", "yes"),
        )
        code, output = in_terminal([*command, *docker], env, dialog)
        check(identity not in output, "the secret key is visible while typed")
        check(SERVER_KEY not in output, "the storage key is visible")
        return code, output


def in_terminal(
    command: list[str], env: dict[str, str], dialog: tuple[tuple[str, str], ...]
) -> tuple[int, str]:
    master, terminal = os.openpty()
    process = subprocess.Popen(
        command,
        cwd=PROJECT,
        env=env,
        stdin=terminal,
        stdout=terminal,
        stderr=terminal,
        start_new_session=True,
        preexec_fn=lambda: fcntl.ioctl(0, termios.TIOCSCTTY, 0),
    )
    os.close(terminal)
    shown = b""
    waiting = list(dialog)
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        if select.select([master], [], [], 0.1)[0]:
            try:
                piece = os.read(master, 4096)
            except OSError:  # the program is gone
                break
            if not piece:
                break
            shown += piece
        elif process.poll() is not None:
            break
        if waiting and waiting[0][0].encode() in shown:
            time.sleep(0.2)  # until the echo is off
            os.write(master, f"{waiting.pop(0)[1]}\n".encode())
    code = process.wait(timeout=30)
    os.close(master)
    return code, shown.decode(errors="replace")


# The checks.


def check_backup(backup: Backup, app: App) -> None:
    """HOST-12, 13, 14 and 15."""
    code, output = backup.command(app, "now", "--docker")
    check(code == 0, output)
    check(app.call("/api/exercises")[0] == 200, "the app does not answer")
    check(pings == [("GET", PING_PATH, 0)], f"the OK, without data: {pings}")
    [daily] = server().versions(DAILY, "")
    [monthly] = server().versions(MONTHLY, "")
    stored = server().get(daily)
    check(stored.startswith(b"age-encryption.org/v1"), "not encrypted with age")
    for readable in (b"SQLite format", b"Latzug", b"scrypt$"):
        check(readable not in stored, "the storage can read the backup")
    check(server().get(monthly) == stored, "the monthly backup differs")
    time.sleep(1)  # a name has the time to the second
    code, output = backup.command(app, "now", "--docker")
    check(code == 0, output)
    check(len(server().versions(DAILY, "")) == 2, "a second backup of the day")
    check(len(server().versions(MONTHLY, "")) == 1, "one backup of the month")
    passed("a backup of the running app: encrypted, locked, daily and monthly, ping")


def check_restore(backup: Backup, app: App, empty: App) -> None:
    """HOST-16 and 17: into an empty app."""
    wanted = app.data()
    check(empty.data()[0] == [], "the second app is not empty")
    old_cookie = empty.browser
    code, output = backup.restore(empty, 1, backup.key)
    check(code == 0, output)
    empty.browser = old_cookie
    check(empty.call("/api/exercises")[0] == 401, "a device stays logged in")
    check(empty.login(NEW_PHRASE) == 401, "the old password still works")
    check(empty.login(OLD_PHRASE) == 204, "the password of the backup fails")
    check(empty.data() == wanted, f"not the same data: {empty.data()}")
    kept = [name for name in empty.files() if ".before-restore-" in name]
    check(len(kept) == 1, f"the data that was there is not kept: {empty.files()}")
    passed("put back into an empty app: all workouts and body weights, logged out")


def check_refusals(backup: Backup, empty: App) -> None:
    """HOST-16: a wrong key and damaged files change nothing."""
    empty.add_exercise("after the restore")
    before = empty.data(), empty.files()

    def unchanged(what: str, result: tuple[int, str], message: str) -> None:
        code, output = result
        check(code != 0 and message in output, f"{what}: {output}")
        check("Nothing changed" in output, f"{what}: {output}")
        check((empty.data(), empty.files()) == before, f"{what}: data changed")

    other = backup.key_pair("other")
    unchanged("wrong key", backup.restore(empty, 1, other), "wrong, or the file")

    good = server().get(server().versions(DAILY, "")[0])  # the oldest name
    check(len(good) > 1000, "not the real backup")
    flipped = bytearray(good)
    flipped[-20] ^= 1
    # Newer names, so they are number 1 in the list.
    damaged = (
        ("one bit flipped", bytes(flipped), "2098"),
        ("cut off", good[: len(good) // 2], "2099"),
    )
    for what, data, year in damaged:
        server().put(DAILY, f"fitness-tracker-{year}-01-01T011500Z.db.age", data)
        unchanged(what, backup.restore(empty, 1, backup.key), "damaged")

    # Encrypted as it should be, but not a database inside.
    recipient = ("age", "--encrypt", "--recipient", backup.values["public_key"])
    sealed = subprocess.run(recipient, input=b"x" * 5000, capture_output=True)
    server().put(DAILY, "fitness-tracker-2100-01-01T011500Z.db.age", sealed.stdout)
    unchanged("no database", backup.restore(empty, 1, backup.key), "damaged")

    # Half a transfer into the app.
    half = hashlib.sha256(b"all of it").hexdigest() + "\nall of"
    result = subprocess.run(
        ["docker", "compose", "run", "--rm", "--no-deps", "-T", "app", "python"]
        + ["-m", "fitness_tracker.database_file", "replace"],
        cwd=PROJECT,
        env={**os.environ, **empty.env},
        input=half,
        capture_output=True,
        text=True,
    )
    check(result.returncode != 0 and "completely" in result.stderr, result.stderr)
    check((empty.data(), empty.files()) == before, "half a transfer changed data")
    passed("a wrong key, damaged files and half a transfer change nothing")


def check_locked_files(backup: Backup, app: App, folder: Path) -> None:
    """HOST-14: what somebody with the server's key can do."""
    wanted = app.data()
    old = {
        version.version_id: server().get(version)
        for name in (DAILY, MONTHLY)
        for version in server().versions(name, "")
    }
    first = min(server().versions(DAILY, ""), key=lambda v: v.name)
    uploaded = {
        version.version_id: version.uploaded
        for name in (DAILY, MONTHLY)
        for version in server().versions(name, "")
    }
    for name in (DAILY, MONTHLY):
        for version in server().versions(name, ""):
            path = f"/{name}/{version.name}"
            server().put(name, version.name, b"overwritten")
            check(s3(server(), "DELETE", path)[0] == 204, "hiding by name")
            for who in (server(), root()):
                query = {"versionId": version.version_id}
                status = s3(who, "DELETE", path, query)
                check(status[0] == 403, f"a locked version was deleted: {status}")
    # Nor can the lock be switched off or shortened by the server's key.
    query = {"versionId": first.version_id}
    bypass = {"x-amz-bypass-governance-retention": "true"}
    status = s3(server(), "DELETE", f"/{DAILY}/{first.name}", query, extra=bypass)
    check(status[0] == 403, f"the server can bypass the lock: {status}")
    off = (
        b"<ObjectLockConfiguration><ObjectLockEnabled>Enabled</ObjectLockEnabled>"
        b"</ObjectLockConfiguration>"
    )
    status = s3(server(), "PUT", f"/{DAILY}", {"object-lock": ""}, off)
    check(status[0] == 403, f"the server can change the retention: {status}")
    listed = {
        version.version_id: version
        for name in (DAILY, MONTHLY)
        for version in server().versions(name, "")
    }
    for version_id, data in old.items():
        check(version_id in listed, "a hidden version is not listed")
        check(server().get(listed[version_id]) == data, "a version has changed")
        when = listed[version_id].uploaded
        check(when == uploaded[version_id], "another time of upload")

    # The command finds them too: put the first real one back, here into a
    # database file as with uv.
    found = sorted(
        (v for name in (DAILY, MONTHLY) for v in server().versions(name, "")),
        key=lambda v: (v.uploaded, v.name),
        reverse=True,
    )
    number = next(n for n, v in enumerate(found, 1) if v.version_id == first.version_id)
    database = folder / "own-computer.db"
    code, output = backup.restore(None, number, backup.key, database)
    check(code == 0, output)
    check(database.stat().st_mode & 0o777 == 0o600, "others can read the database")
    with closing(sqlite3.connect(database)) as conn:
        sets = conn.execute("SELECT weight, reps FROM workout_set").fetchall()
        weights = conn.execute("SELECT day, weight FROM body_weight").fetchall()
    expected = [
        (each["weight"], each["reps"])
        for history in wanted[1]
        for workout in history
        for each in workout["sets"]
    ]
    check(sorted(sets) == sorted(expected), f"other sets: {sets}")
    check(len(expected) == 8 and len(weights) == 2, f"body weights: {weights}")
    passed("hidden and overwritten backups survive, are listed and can be put back")


def check_failures(backup: Backup, app: App) -> None:
    """HOST-14 and 15: a bucket without lock, a storage that cannot be reached."""
    failed = [("GET", f"{PING_PATH}/fail", 0)]
    cases: tuple[tuple[str, dict[str, str], str], ...] = (
        ("no lock", {"daily_bucket": UNLOCKED}, "NOT locked"),
        ("unreachable", {"endpoint": f"http://127.0.0.1:{CLOSED_PORT}"}, "reached"),
        ("wrong key", {"application_key": "x" * 40}, "refused"),
    )
    for what, changes, message in cases:
        backup.configure(**changes)
        pings.clear()
        code, output = backup.command(app, "now", "--docker")
        check(code != 0 and "FAILED" in output and message in output, output)
        check(pings == failed, f"{what}: only 'failed' is reported: {pings}")
        tries = output.count("trying again")
        check(tries == (3 if what == "unreachable" else 0), f"{what}: {tries} tries")
        check(app.call("/api/exercises")[0] == 200, f"{what}: the app is gone")
    backup.configure()
    passed("no lock, no connection, wrong storage key: 'failed', the app runs on")


def main() -> None:
    os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost"
    app = App(APP, APP_PORT, OLD_PHRASE)
    empty = App(EMPTY, EMPTY_PORT, NEW_PHRASE)
    pings_service = http.server.ThreadingHTTPServer(("127.0.0.1", PING_PORT), Ping)
    threading.Thread(target=pings_service.serve_forever, daemon=True).start()
    started = time.monotonic()
    try:
        with storage(), tempfile.TemporaryDirectory() as folder:
            app.start()
            app.fill()
            empty.start()
            backup = Backup(Path(folder))
            check_backup(backup, app)
            check_restore(backup, app, empty)
            check_refusals(backup, empty)
            check_failures(backup, app)
            check_locked_files(backup, app, Path(folder))
    finally:
        for each in (app, empty):
            each.compose("down", "--volumes")
        pings_service.shutdown()
    print(f"The backup works. {time.monotonic() - started:.0f} seconds.")


if __name__ == "__main__":
    main()
