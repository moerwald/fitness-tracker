"""Start the built image with compose.yaml and check it.

    python3 ci/container.py check   # PIPELINE-5 to 8, then removes everything
    python3 ci/container.py start   # leaves the app running for browser tests
    python3 ci/container.py stop    # removes it, with its test data

It uses its own project name and port 8765, so your own app and its data stay
untouched. "start second" and "stop second" do the same for a second test app
on port 8766 with its own data, so that two browser runs can run at the same
time.
The image "fitness-tracker" must exist (docker build -t fitness-tracker .).
"""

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
START_SECONDS = 30
STATIC = Path(__file__).resolve().parent.parent / "fitness_tracker" / "static"


def run(*command: str) -> str:
    env = {**os.environ, "FITNESS_TRACKER_PORT": PORT}
    result = subprocess.run(
        command, check=True, stdout=subprocess.PIPE, text=True, env=env
    )
    return result.stdout.strip()


def compose(*args: str) -> str:
    return run("docker", "compose", "-p", PROJECT, *args)


def request(path: str, body: dict[str, Any] | None = None) -> tuple[str, str]:
    """Content type and text of the answer. Any error status raises."""
    data = None if body is None else json.dumps(body).encode()
    headers = {"Content-Type": "application/json"}
    # No proxy: the app is on this computer.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    call = urllib.request.Request(URL + path, data=data, headers=headers)
    with opener.open(call, timeout=5) as response:
        return response.headers["Content-Type"], response.read().decode()


def answers() -> bool:
    """PIPELINE-6: the page with its files and the API."""
    content_type, page = request("/")
    if not content_type.startswith("text/html") or "Fitness-Tracker" not in page:
        return False
    if "/static/style.css" in page:
        request("/static/style.css")
    # Every module of the page, also those that only other modules import.
    for script in STATIC.rglob("*.js"):
        request(f"/static/{script.relative_to(STATIC).as_posix()}")
    return isinstance(json.loads(request("/api/exercises")[1]), list)


def start() -> None:
    deadline = time.monotonic() + START_SECONDS
    compose("up", "--detach", "--no-build")
    problem = "the answer is not the app's"
    while time.monotonic() < deadline:
        try:
            if answers():
                print("The page and the API answer.")
                return
        except (OSError, ValueError) as error:
            problem = str(error)
        time.sleep(0.5)
    fail(f"The app did not answer within {START_SECONDS} seconds: {problem}")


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


def check_data_survives() -> None:
    """PIPELINE-7: a new container with the same volume."""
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
    start()
    if compose("ps", "--quiet", "app") == old:
        fail("The container was not replaced.")
    try:
        kept = json.loads(request(workouts)[1])
    except urllib.error.HTTPError:  # not even the exercise is there
        kept = None
    if kept != saved:
        fail("The workout is gone after the container was replaced.")
    print("The workout is still there in the new container.")


def stop() -> None:
    compose("down", "--volumes")


def check() -> None:
    stop()  # an old volume would hide problems with a new one
    try:
        start()
        check_image()
        check_data_survives()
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
