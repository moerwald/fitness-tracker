"""Start the built image with compose.yaml and check it.

    python3 ci/container.py check   # PIPELINE-5 to 8 and HOST-11, then removes all
    python3 ci/container.py start   # leaves the app running for browser tests
    python3 ci/container.py stop    # removes it, with its test data

It uses its own project name and port 8765, so your own app and its data stay
untouched. "start second" and "stop second" do the same for a second test app
on port 8766 with its own data, so that two browser runs can run at the same
time.
The image "fitness-tracker" must exist (docker build -t fitness-tracker .).
"""

import http.cookiejar
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any

SECOND = sys.argv[2:] == ["second"]
PROJECT = "fitness-tracker-check-second" if SECOND else "fitness-tracker-check"
IMAGE = "fitness-tracker"
PORT = "8766" if SECOND else "8765"  # not 8000, where your own app runs
URL = f"http://127.0.0.1:{PORT}"
# An address as on a server (HOST-3). The app of "check" gets it in between.
SERVER_NAME = "fitness.tail1234.ts.net"
# The password of the test app. The app itself has none until one is set.
TEST_PASSPHRASE = "only for the test app"
START_SECONDS = 30
STATIC = Path(__file__).resolve().parent.parent / "fitness_tracker" / "static"


# Keeps the session cookie. No proxy: the app is on this computer.
BROWSER = urllib.request.build_opener(
    urllib.request.ProxyHandler({}),
    urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),
)


# Empty: the app as on the own computer, also when .env of this folder names one.
server_name = ""


def run(*command: str, stdin: str | None = None) -> str:
    env = {**os.environ, "FITNESS_TRACKER_PORT": PORT}
    env["FITNESS_TRACKER_HOST"] = server_name
    result = subprocess.run(
        command, check=True, input=stdin, stdout=subprocess.PIPE, text=True, env=env
    )
    return result.stdout.strip()


def compose(*args: str, stdin: str | None = None) -> str:
    return run("docker", "compose", "-p", PROJECT, *args, stdin=stdin)


def request(path: str, body: dict[str, Any] | None = None) -> tuple[str, str]:
    """Content type and text of the answer. Any error status raises."""
    data = None if body is None else json.dumps(body).encode()
    headers = {"Content-Type": "application/json"}
    call = urllib.request.Request(URL + path, data=data, headers=headers)
    with BROWSER.open(call, timeout=5) as response:
        return response.headers["Content-Type"], response.read().decode()


def answers() -> bool:
    """PIPELINE-6: the page with its files."""
    content_type, page = request("/")
    if not content_type.startswith("text/html") or "Fitness-Tracker" not in page:
        return False
    if "/static/style.css" in page:
        request("/static/style.css")
    # Every module of the page, also those that only other modules import.
    for script in STATIC.rglob("*.js"):
        request(f"/static/{script.relative_to(STATIC).as_posix()}")
    return True


def up() -> None:
    deadline = time.monotonic() + START_SECONDS
    compose("up", "--detach", "--no-build")
    problem = "the answer is not the app's"
    while time.monotonic() < deadline:
        try:
            if answers():
                return
        except (OSError, ValueError) as error:
            problem = str(error)
        time.sleep(0.5)
    fail(f"The app did not answer within {START_SECONDS} seconds: {problem}")


def start() -> None:
    """Starts the app, sets the password of the test app and logs in."""
    up()
    try:
        request("/api/exercises")
        fail("The API answers without a login.")
    except urllib.error.HTTPError as error:
        if error.code != 401:
            raise
    command = ("python", "-m", "fitness_tracker.set_password", "--stdin")
    compose("exec", "-T", "app", *command, stdin=f"{TEST_PASSPHRASE}\n")
    request("/api/login", {"password": TEST_PASSPHRASE})
    if not isinstance(json.loads(request("/api/exercises")[1]), list):
        fail("The API does not answer after the login.")
    print("The page and the API answer.")


def fail(message: str) -> None:
    print(compose("logs"))
    sys.exit(message)


def check_image() -> None:
    """PIPELINE-5 and 8."""
    if compose("exec", "-T", "app", "stat", "-c", "%u", "/proc/1") == "0":
        fail("The app runs as root.")
    found = run(
        *("docker", "run", "--rm", "--network", "none", "--user", "0"),
        *("--entrypoint", "find", IMAGE),
        *("/", "-xdev", "-name", "*.db", "-o", "-name", "*.sqlite*"),
        *("-o", "-name", ".env"),
    )
    if found:
        fail(f"The image contains a database or secrets file:\n{found}")
    address = compose("port", "app", "8000")
    if address != f"127.0.0.1:{PORT}":
        fail(f"The port is published on {address}, not only on this computer.")
    print("Not root, no database in the image, only this computer can open it.")


def check_data_survives() -> str:
    """PIPELINE-7: a new container with the same volume. Returns the address of
    the saved workout."""
    name = f"Check {uuid.uuid4().hex}"
    exercise = json.loads(request("/api/exercises", {"name": name})[1])
    workouts = f"/api/exercises/{exercise['id']}/workouts"
    date = json.loads(request(f"/api/exercises/{exercise['id']}/template")[1])["date"]
    sets = [{"weight": 62.5, "reps": 15}]
    body = {"date": date, "note": "kept", "sets": sets, "form_id": uuid.uuid4().hex}
    request(workouts, body)
    saved = json.loads(request(workouts)[1])
    if len(saved) != 1 or saved[0]["sets"] != sets:
        fail(f"The workout was not saved: {saved}")

    old = compose("ps", "--quiet", "app")
    compose("down")  # removes the container, keeps the volume
    if compose("ps", "--all", "--quiet", "app"):
        fail("The old container was not removed.")
    up()  # the password and the session are still there (LOGIN-3)
    if compose("ps", "--quiet", "app") == old:
        fail("The container was not replaced.")
    try:
        kept = json.loads(request(workouts)[1])
    except urllib.error.HTTPError:  # not even the exercise is there
        kept = None
    if kept != saved:
        fail("The workout is gone after the container was replaced.")
    print("The workout is still there in the new container.")
    return workouts


def status(
    path: str, headers: dict[str, str], body: dict[str, Any] | None = None
) -> tuple[int, str, str]:
    """Status, cookie and text of an answer, with headers that BROWSER and its
    cookies would not send."""
    data = None if body is None else json.dumps(body).encode()
    headers = {"Content-Type": "application/json", **headers}
    call = urllib.request.Request(URL + path, data=data, headers=headers)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(call, timeout=5) as response:
            cookie = response.headers["Set-Cookie"] or ""
            return response.status, cookie, response.read().decode()
    except urllib.error.HTTPError as error:
        return error.code, "", ""


def check_own_computer() -> None:
    """HOST-10: without an address, no other name than this computer's."""
    if status("/", {"Host": SERVER_NAME})[0] != 400:
        fail("Without a setting the app answers under another name.")
    if status("/", {"Host": f"localhost:{PORT}"})[0] != 200:
        fail("The app does not answer under localhost.")


def check_server_address(workouts: str) -> str:
    """HOST-3: the app with an address, asked as Tailscale Serve passes requests
    on. Returns the cookie of a login at the address."""
    global server_name
    server_name = SERVER_NAME
    up()  # compose replaces the container, because the setting changed
    at_address = {
        "Host": SERVER_NAME,
        "Origin": f"https://{SERVER_NAME}",
        "Sec-Fetch-Site": "same-origin",
        "X-Forwarded-Host": SERVER_NAME,
        "X-Forwarded-Proto": "https",
        "X-Forwarded-For": "100.64.0.2",
    }
    if (code := status(workouts, at_address)[0]) != 401:
        fail(f"The address does not ask for a login, but answers {code}.")
    body = {"password": TEST_PASSPHRASE}
    code, cookie, _ = status("/api/login", at_address, body)
    attributes = cookie.lower().split("; ")
    if code != 204 or "secure" not in attributes:
        fail(f"The login at the address: status {code}, cookie {attributes[1:]}")
    session = cookie.split(";")[0]
    if status(workouts, {**at_address, "Cookie": session})[0] != 200:
        fail("The address does not answer after the login.")
    if status("/", {"Host": "other.tail1234.ts.net"})[0] != 400:
        fail("The app answers under a name that is not its own.")
    if status("/", {"Host": f"127.0.0.1:{PORT}"})[0] != 200:
        fail("The app does not answer on the server itself.")
    print("The address works, its cookie is Secure, other names are refused.")
    return session


def check_restart(workouts: str, session: str) -> None:
    """HOST-4: after a crash the app starts again by itself. After a restart of
    the server Docker follows the same rule."""
    container = compose("ps", "--quiet", "app")
    rule = "{{.HostConfig.RestartPolicy.Name}}"
    if run("docker", "inspect", "--format", rule, container) != "unless-stopped":
        fail("Docker would not start the app after a restart of the server.")
    headers = {"Host": SERVER_NAME, "Cookie": session}
    before = status(workouts, headers)
    compose("exec", "-T", "app", "sh", "-c", "kill 1")  # the app ends by itself
    deadline = time.monotonic() + START_SECONDS
    restarts = ("docker", "inspect", "--format", "{{.RestartCount}}", container)
    while time.monotonic() < deadline:
        if run(*restarts) != "0":
            try:
                if status(workouts, headers) == before:
                    print("After a crash: started again, data and login still there.")
                    return
            except OSError:
                pass
        time.sleep(0.5)
    fail("The app did not start again with its data and the login.")


def check_file_rights() -> None:
    """HOST-8, also for a database that could be read by everyone before."""
    database = "/data/fitness-tracker.db"

    def rights() -> str:
        return compose("exec", "-T", "app", "stat", "-c", "%a %u", "/data", database)

    if rights() != "700 10001\n600 10001":
        fail(f"Others could read the database: {rights()}")
    compose("exec", "-T", "app", "chmod", "644", database)
    compose("restart", "app")
    up()
    if rights() != "700 10001\n600 10001":
        fail(f"An existing database stays readable for others: {rights()}")
    print("Only the user of the app can read the database.")


def check_logs(session: str) -> None:
    """HOST-8: no password, cookie or content of a workout in the logs."""
    logs = compose("logs", "app")
    secrets = (TEST_PASSPHRASE, session.split("=")[1], "kept", "62.5", "Check ")
    if "/api/login" not in logs:
        sys.exit("The logs do not show the requests, so this check says nothing.")
    if found := [secret for secret in secrets if secret in logs]:
        sys.exit(f"The logs contain {len(found)} secret or private values.")
    print("The logs hold no password, cookie or workout.")


def stop() -> None:
    compose("down", "--volumes")


def check() -> None:
    stop()  # an old volume would hide problems with a new one
    try:
        start()
        check_image()
        check_own_computer()
        workouts = check_data_survives()
        session = check_server_address(workouts)
        check_restart(workouts, session)
        check_file_rights()
        check_logs(session)
    finally:
        stop()


if __name__ == "__main__":
    commands = {"check": check, "start": start, "stop": stop}
    words = 2 if SECOND else 1
    if len(sys.argv) != 1 + words or sys.argv[1] not in commands:
        sys.exit(__doc__)
    if SECOND and sys.argv[1] == "check":  # it always uses the first app
        sys.exit(__doc__)
    commands[sys.argv[1]]()
