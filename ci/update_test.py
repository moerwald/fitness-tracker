"""Updates of a server from end to end (specification 0007, part 3, HOST-25):

    docker build -t fitness-tracker .
    docker build -t server-test-noble --build-arg RELEASE=noble \\
        -f ci/server_test.Dockerfile ci
    python3 ci/update_test.py            # needs docker; removes all

The scripts of the server run in that Ubuntu, never on this computer, with the
real Docker, compose, app and cosign, and a test registry. Test versions are
made from the built image and published with ci/publish.sh, as the pipeline does.
Faked: the storage and the message service, systemctl, and GitHub. The real proof
of origin needs a run of the pipeline on GitHub: here cosign signs and verifies
with a key pair of the test instead, and the test checks that the server asks for
exactly the identity of the pipeline of main.

It uses ports 8994 to 8999 and its own compose project.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

SOURCE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SOURCE))

from ci import processes, web  # noqa: E402

# registry 3. Updated by hand.
REGISTRY = (
    "registry@sha256:b16f50434f3fc0f545c4b340b166b0d80f229c027859729bff1407396d006586"
)
REGISTRY_PORT, APP_PORT, SERVICE_PORT, TRIAL_PORT, CLOSED_PORT = (
    8994,
    8995,
    8996,
    8997,
    8999,
)
PROJECT = "fitness-tracker-update-test"
TOOL = "fitness-tracker-update-test-server"
LOCAL = "fitness-tracker-update-test"  # in place of "fitness-tracker"
PUBLISHED = f"127.0.0.1:{REGISTRY_PORT}/app"
HOST = "fitness.tail1234.ts.net"
PHRASE = "only for the update test"
URL = f"http://127.0.0.1:{APP_PORT}"

WORK = Path("/tmp/update-test")
REPO = WORK / "repository"  # the checkout of the server
STATE = WORK / "state"
BIN = WORK / "bin"
KEYS = WORK / "keys"

# What the server must ask of an image (HOST-19), written down here a second time.
IDENTITY = [
    "--certificate-identity",
    "https://github.com/moerwald/fitness-tracker/.github/workflows/pipeline.yml"
    "@refs/heads/main",
    "--certificate-oidc-issuer",
    "https://token.actions.githubusercontent.com",
    "--certificate-github-workflow-repository",
    "moerwald/fitness-tracker",
    "--certificate-github-workflow-ref",
    "refs/heads/main",
    "--certificate-github-workflow-trigger",
    "push",
]

# A docker that can cut the power: KILL="before:<words>" or "after:<words>" ends
# the update at the first command with these words. FAIL="<words>" lets such a
# command fail, FAIL_ONCE only the first one. FAULT="kill" or "stop" ends the
# container of the check from outside. It notes every command, and at the start
# of the check of a new version whether somebody could save something.
DOCKER = f"""#!/usr/bin/python3
import os, signal, socket, subprocess, sys
line = " ".join(sys.argv[1:])
open("{WORK}/docker-calls", "a").write(line + "\\n")
once = os.environ.get("FAIL_ONCE")
if once and once in line and not os.path.exists("{WORK}/killed"):
    open("{WORK}/killed", "w").close()
    sys.exit("failed, as the test wants")
if os.environ.get("FAIL") and os.environ["FAIL"] in line:
    sys.exit("failed, as the test wants")
when, _, words = os.environ.get("KILL", "").partition(":")
hit = words and words in line and not os.path.exists("{WORK}/killed")
def kill():
    open("{WORK}/killed", "w").close()
    os.kill(os.getppid(), signal.SIGKILL)
    sys.exit(1)
if hit and when == "before":
    kill()
code = subprocess.run(["/usr/local/bin/docker", *sys.argv[1:]]).returncode
if line.startswith("port ") and os.environ.get("FAULT"):
    subprocess.run(["/usr/local/bin/docker", os.environ["FAULT"], sys.argv[2]])
if line.startswith("port "):
    with socket.socket() as probe:
        refused = probe.connect_ex(("127.0.0.1", {APP_PORT}))
        open("{WORK}/reachable", "a").write("shut\\n" if refused else "open\\n")
if hit and when == "after":
    kill()
sys.exit(code)
"""

# cosign, with a key of the test in place of the identity that only GitHub gives.
COSIGN = f"""#!/usr/bin/python3
import os, sys
real, keys = "/cosign/cosign", "{KEYS}"
os.environ.update(COSIGN_PASSWORD="", TUF_ROOT="{WORK}/tuf")
args = sys.argv[1:]
open("{WORK}/cosign-calls", "a").write(" ".join(args) + "\\n")
if args[0] == "sign":
    key = keys + "/" + os.environ.get("SIGN_AS", "main") + ".key"
    os.execv(real, [real, "sign", "--key", key, "--tlog-upload=false",
                    "--use-signing-config=false", *args[1:]])
if args[:-1] != ["verify", *{IDENTITY!r}] or "@sha256:" not in args[-1]:
    sys.exit("not the identity of the pipeline of main: " + " ".join(args))
if os.environ.get("VERIFY_FAILS"):
    sys.exit("no connection, as the test wants")
os.execv(real, [real, "verify", "--key", keys + "/main.pub",
                "--insecure-ignore-tlog", args[-1]])
"""

# A version that starts only once: its check passes, the real start does not.
ONLY_ONCE = """import os
if os.path.exists("/data/started"):
    raise SystemExit("no second start")
open("/data/started", "w").close()
os.execv("/app/.venv/bin/uvicorn", ["uvicorn", "--factory",
    "fitness_tracker.app:create_app", "--host", "0.0.0.0", "--port", "8000"])
"""
# A version that loses a workout when it starts.
DAMAGES = """import os, sqlite3
with sqlite3.connect("/data/fitness-tracker.db") as conn:
    conn.execute("DELETE FROM workout_set")
os.execv("/app/.venv/bin/uvicorn", ["uvicorn", "--factory",
    "fitness_tracker.app:create_app", "--host", "0.0.0.0", "--port", "8000"])
"""
# A version that deletes all that it can reach.
WIPES = """import os, pathlib
for folder in ("/data", "/kept"):
    for file in pathlib.Path(folder).glob("*"):
        file.unlink()
os.execv("/app/.venv/bin/uvicorn", ["uvicorn", "--factory",
    "fitness_tracker.app:create_app", "--host", "0.0.0.0", "--port", "8000"])
"""
# Its check passes. At the real start it destroys the database and ends.
BREAKS = """import os
if os.path.exists("/data/started"):
    with open("/data/fitness-tracker.db", "r+b") as file:
        file.write(b"x" * 200)
    raise SystemExit("broken")
open("/data/started", "w").close()
os.execv("/app/.venv/bin/uvicorn", ["uvicorn", "--factory",
    "fitness_tracker.app:create_app", "--host", "0.0.0.0", "--port", "8000"])
"""
KINDS = {
    "good": "",
    "cannot-start": 'CMD ["/nothing-there"]',
    "wipes": 'COPY wipes.py /app/start.py\nCMD ["python", "/app/start.py"]',
    "breaks": 'COPY breaks.py /app/start.py\nCMD ["python", "/app/start.py"]',
    "does-not-start": 'CMD ["false"]',
    "damages": 'COPY damages.py /app/start.py\nCMD ["python", "/app/start.py"]',
    "starts-once": 'COPY once.py /app/start.py\nCMD ["python", "/app/start.py"]',
    # Serves the page, but cannot read the exercises.
    "answers-wrong": "USER 0\nRUN sed -i 's/FROM exercise/FROM no_such_table/'"
    " /app/fitness_tracker/exercises.py\nUSER 10001",
    "migrates": "USER 0\nCOPY migration.py /tmp/\n"
    "RUN cat /tmp/migration.py >> /app/fitness_tracker/db.py\nUSER 10001",
}
# A new table, as a later version of the app may add one.
MIGRATION = 'MIGRATIONS.append(("CREATE TABLE extra (x)",))'


def check(condition: object, message: object) -> None:
    if not condition:
        raise AssertionError(message)


def run(
    *command: str,
    env: dict[str, str] | None = None,
    stdin: str = "",
    cwd: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    return processes.run(*command, env=env, stdin=stdin, cwd=cwd, timeout=180)


def must(*command: str, **options: Any) -> str:
    result = run(*command, **options)
    check(result.returncode == 0, f"{command}: {result.stdout}")
    return result.stdout.strip()


def docker(*args: str, **options: Any) -> str:
    # Not the one that can cut the power.
    return must("/usr/local/bin/docker", *args, **options)


def compose(*args: str, **options: Any) -> str:
    return docker("compose", *args, cwd=REPO, **options)


# The versions.


def push_as_latest(server: "Server", label: str, signed: bool) -> None:
    """An image whose build number is `label`, put there past publish.sh."""
    tag = server.image_of("good", label)
    docker("tag", tag, f"{PUBLISHED}:latest")
    output = docker("push", f"{PUBLISHED}:latest")
    if signed:
        digest = output.split("digest: ")[1].split()[0]
        must(str(BIN / "cosign"), "sign", "--yes", f"{PUBLISHED}@{digest}")


def in_kept(script: str) -> str:
    """Python in a container with the volume of the kept copies."""
    volume = f"{PROJECT}-kept:/kept"
    once = ["run", "--rm", "--volume", volume, "--entrypoint", "python"]
    return docker(*once, "fitness-tracker", "-c", script)


def kept_files() -> list[str]:
    return in_kept("import os; print(*os.listdir('/kept'))").split()


def docker_calls() -> str:
    """Since the last call of this."""
    file = WORK / "docker-calls"
    calls = file.read_text() if file.exists() else ""
    file.unlink(missing_ok=True)
    return calls


def latest() -> str:
    output = docker("pull", f"{PUBLISHED}:latest")
    return output.split("Digest: ")[1].split()[0]


# The app of the server.

BROWSER = web.browser()


def request(path: str, body: dict[str, Any] | None = None) -> Any:
    with web.send(BROWSER, URL + path, body, timeout=5) as response:
        text = response.read().decode()
    return json.loads(text) if text else None


def data() -> Any:
    exercises = request("/api/exercises")
    workouts = [request(f"/api/exercises/{x['id']}/workouts") for x in exercises]
    return [exercises, workouts, request("/api/body-weights")]


def wait_for_app() -> None:
    answers = web.wait_for(URL + "/", BROWSER, error_counts=False)
    check(answers, "the app does not answer")


def container() -> str:
    return compose("ps", "--quiet", "app")


def running() -> str:
    """The build number of the version that runs, "" for one built here."""
    label = '{{index .Config.Labels "io.github.moerwald.fitness-tracker.build"}}'
    wait_for_app()
    return docker("inspect", "--format", label, container()).replace("<no value>", "")


# The server.


class Server:
    wanted: Any = None  # the data before any update

    def __init__(self) -> None:
        # Here, not at the top: it needs Unix, and this runs only in the container.
        from ci.server_test import StorageAndMessages

        self.build_number = 10  # of the last version that was made
        self.service = StorageAndMessages(SERVICE_PORT)

    def image_of(self, kind: str, build: int | str, needs: int = 1) -> str:
        folder = Path(tempfile.mkdtemp(dir=WORK))
        (folder / "damages.py").write_text(DAMAGES)
        (folder / "once.py").write_text(ONLY_ONCE)
        (folder / "wipes.py").write_text(WIPES)
        (folder / "breaks.py").write_text(BREAKS)
        (folder / "migration.py").write_text(f"\n{MIGRATION}\n")
        (folder / "Dockerfile").write_text(f"FROM fitness-tracker\n{KINDS[kind]}\n")
        name = "io.github.moerwald.fitness-tracker"
        tag = f"{LOCAL}-version"
        labels = (
            f"{name}.build={build}",
            f"{name}.server-files={needs}",
            f"org.opencontainers.image.revision={self.build_number:040x}",
        )
        options = [x for label in labels for x in ("--label", label)]
        docker(
            *("build", "--quiet", "--provenance=false", "--tag", tag),
            *options,
            str(folder),
        )
        return tag

    def publish(
        self, kind: str, build: int = 0, needs: int = 1, sign_as: str = "main"
    ) -> str:
        """A new version, as the pipeline publishes one. Returns its digest."""
        if not build:
            self.build_number += 1
            build = self.build_number
        tag = self.image_of(kind, build, needs)
        env = {"COSIGN": str(BIN / "cosign"), "SIGN_AS": sign_as}
        output = must(str(SOURCE / "ci/publish.sh"), tag, PUBLISHED, env=env)
        return output.split("digest: ")[1].split()[0]

    def update(self, *command: str, **env: str) -> tuple[int, str]:
        """The night, or another command of fitness_tracker.update."""
        (WORK / "killed").unlink(missing_ok=True)
        if command == ("night",):
            result = run("bash", str(REPO / "server/nightly.sh"), env=env)
        else:
            module = ("python3", "-B", "-m", "fitness_tracker.update")
            result = run(*module, *command, env=env, cwd=REPO)
        return result.returncode, result.stdout

    def pings(self) -> list[str]:
        """What the second ping address got since the last call."""
        found = [x for x in self.service.pings if x.startswith("/ping/update")]
        self.service.pings.clear()
        return found

    def state(self, name: str) -> Any:
        file = STATE / name
        return json.loads(file.read_text()) if file.exists() else None

    def assert_all_is_there(self, what: str = "") -> None:
        """All data, and still logged in: the same cookie as before."""
        wait_for_app()
        try:
            found = data()
        except urllib.error.HTTPError as error:
            check(False, f"{what}: logged out or broken ({error.code})")
        check(found == self.wanted, f"{what}: other data: {found}")
        check(not self.state("update.json"), f"{what}: the update is not finished")
        sessions = "select count(*) from session"
        script = (
            "import sqlite3; c = sqlite3.connect('/data/fitness-tracker.db');"
            f"print(c.execute('{sessions}').fetchone()[0])"
        )
        count = compose("exec", "-T", "app", "python", "-c", script)
        check(count == "1", f"{what}: a login of the check is left: {count}")


def fill() -> None:
    compose(
        *("exec", "-T", "app", "python", "-m", "fitness_tracker.set_password"),
        "--stdin",
        stdin=f"{PHRASE}\n",
    )
    request("/api/login", {"password": PHRASE})
    exercise = request("/api/exercises", {"name": "Latzug"})
    sets = [{"weight": 40, "reps": 15}, {"weight": 52.5, "reps": 12}]
    body = {"date": "2026-12-14", "note": "äöü", "sets": sets}
    path = f"/api/exercises/{exercise['id']}/workouts"
    request(path, {**body, "form_id": uuid.uuid4().hex})
    request("/api/body-weights", {"date": "2026-12-20", "weight": 80.5})


# The checks. The server starts as one of part 1 and 2: the app built there.


def test_host_18_publish_moves_latest_only_forwards(server: Server) -> None:
    first = server.publish("good", build=5)
    check(latest() == first, "the first version is not published")
    newer = server.publish("good", build=7)
    check(latest() == newer, "a newer version is not published")
    # A run of an older commit that ends later, or is started again.
    server.publish("good", build=6)
    check(latest() == newer, "an older version replaced a newer one")
    # The same commit, built again, such as for fixes of the base image.
    again = server.publish("answers-wrong", build=7)
    check(latest() == again, "a rebuild of the newest commit is not published")
    calls = (WORK / "cosign-calls").read_text()
    check(f"sign --yes {PUBLISHED}@{again}" in calls, "signed another image")


def test_host_18_publish_believes_only_what_main_signed(server: Server) -> None:
    pwned = WORK / "pwned"
    # Bash arithmetic would run this.
    hostile = f"x[$(touch {pwned})]"
    for label, signed in (
        (hostile, False),
        (hostile, True),
        ("9999999999999999999999", True),
        ("abc", True),
        ("1000000", False),  # a good number, but not from main
    ):
        push_as_latest(server, label, signed)
        new = server.publish("good")
        check(not pwned.exists(), f"{label}: a label was run")
        check(latest() == new, f"{label}, signed {signed}: not published over it")


def test_host_18_publish_stops_if_it_cannot_check_latest(server: Server) -> None:
    before = latest()
    tag = server.image_of("good", 1)
    env = {"COSIGN": str(BIN / "cosign"), "VERIFY_FAILS": "1"}
    result = run(str(SOURCE / "ci/publish.sh"), tag, PUBLISHED, env=env)
    check(result.returncode != 0, result.stdout)
    check(latest() == before, "an older version replaced 'latest' without a check")


def test_host_20_the_command_updates_a_server_of_part_2(server: Server) -> None:
    """Also: without a backup it says so, and goes on (HOST-19 is for the night)."""
    server.publish("good")
    config = WORK / "backup.json"
    config.rename(WORK / "no-backup")
    code, output = run_command()
    (WORK / "no-backup").rename(config)
    check(code == 0, output)
    check("NO BACKUP is configured" in output, output)
    check("no second ping address" in output, output)
    check(running() == str(server.build_number), output)
    server.assert_all_is_there("first update")
    check(
        server.state("installed.json")["current"]["build"] == server.build_number,
        output,
    )
    # The server files are in place.
    check(Path("/etc/systemd/system/fitness-tracker-recover.timer").exists(), output)


def run_command() -> tuple[int, str]:
    """fitness-tracker-update, with a folder in place of GitHub."""
    (WORK / "killed").unlink(missing_ok=True)
    # As on a server: the check of the new version takes any free port.
    env = {"FITNESS_TRACKER_TRIAL_PORT": ""}
    result = run("bash", str(REPO / "server/update.sh"), env=env)
    return result.returncode, result.stdout


def test_host_19_the_night_installs_a_good_version_after_the_backup(
    server: Server,
) -> None:
    server.pings()
    server.service.files.clear()
    (WORK / "reachable").unlink(missing_ok=True)
    server.publish("good")
    code, output = server.update("night")
    check(code == 0, output)
    check(server.service.files, "no backup before the update")
    check(output.index("The backup is done.") < output.index("New version"), output)
    check(running() == str(server.build_number), output)
    # HOST-22: nobody could save while the new version was tried.
    check((WORK / "reachable").read_text() == "shut\n", "the app could be reached")
    server.assert_all_is_there("night")
    check(server.pings() == ["/ping/update"], "no OK for the update")


def test_host_23_the_command_shows_the_version_and_when(server: Server) -> None:
    code, output = server.update("version")
    installed = server.state("installed.json")["current"]
    check(code == 0, output)
    check(f"Version {server.build_number}" in output, output)
    check(installed["at"] and installed["at"] in output, output)
    check(installed["digest"] in output, output)
    # The command only reads.
    noted = STATE / "installed.json"
    text = noted.read_text()
    noted.unlink()
    code, output = server.update("version")
    check(code == 0 and not noted.exists(), f"it wrote: {output}")
    noted.write_text(text)


def test_host_19_nothing_new_keeps_the_app_running(server: Server) -> None:
    before = container()
    docker_calls()
    verified = (WORK / "cosign-calls").read_text()
    code, output = server.update("night")
    check(code == 0, output)
    check(container() == before, "the app was replaced without a new version")
    # Only the digest is asked for.
    check("pull " not in docker_calls(), "an image was loaded")
    check((WORK / "cosign-calls").read_text() == verified, "checked again")
    check(server.pings() == ["/ping/update"], "no OK although all is well")


def test_host_19_an_unreachable_registry_keeps_the_app_running(
    server: Server,
) -> None:
    before = container()
    closed = f"127.0.0.1:{CLOSED_PORT}/app"
    code, output = server.update("night", FITNESS_TRACKER_REGISTRY_IMAGE=closed)
    check(code != 0 and "Nothing changed" in output, output)
    check(container() == before, "the app was stopped")
    check(server.pings() == [], "OK or failed, although nothing is known")
    server.assert_all_is_there("unreachable")


def test_host_19_without_a_backup_of_this_night_nothing_is_installed(
    server: Server,
) -> None:
    server.publish("good")
    before = container()
    config = WORK / "backup.json"
    good = config.read_text()
    broken = {**json.loads(good), "endpoint": f"http://127.0.0.1:{CLOSED_PORT}"}
    config.write_text(json.dumps(broken))
    code, output = server.update("night")
    config.write_text(good)
    check(code != 0 and "No backup, so no update" in output, output)
    check(container() == before, "installed without a backup")
    check(server.pings() == [], "the update reported although it did not run")


def assert_refused(server: Server, what: str, message: str) -> None:
    before = container()
    code, output = server.update("night")
    check(code != 0 and message in output, f"{what}: {output}")
    check(container() == before, f"{what}: the app was replaced or stopped")
    check(server.pings() == ["/ping/update/fail"], f"{what}: no 'failed'")
    server.assert_all_is_there(what)


def test_host_19_an_image_that_is_not_from_main_is_not_installed(
    server: Server,
) -> None:
    # Signed, but by another identity. The stand-in for it is another key.
    server.publish("good", sign_as="other")
    docker_calls()
    assert_refused(server, "other signer", "NOT proven")
    # Checked before it is loaded.
    check(f"pull {PUBLISHED}@" not in docker_calls(), "loaded without proof")
    # Not signed at all.
    tag = server.image_of("good", server.build_number + 1)
    docker("tag", tag, f"{PUBLISHED}:latest")
    docker("push", "--quiet", f"{PUBLISHED}:latest")
    assert_refused(server, "unsigned", "NOT proven")


def test_host_18_an_older_published_version_does_not_replace_a_newer_one(
    server: Server,
) -> None:
    # Somebody points "latest" at an older image with a good signature.
    older = server.publish("good", build=2)
    docker("pull", f"{PUBLISHED}@{older}")
    docker("tag", f"{PUBLISHED}@{older}", f"{PUBLISHED}:latest")
    docker("push", "--quiet", f"{PUBLISHED}:latest")
    before = container()
    code, output = server.update("night")
    check(code == 0 and "older than the one that runs" in output, output)
    check(container() == before, "an older version was installed")
    server.pings()


def test_host_21_newer_server_files_are_asked_for_and_nothing_changes(
    server: Server,
) -> None:
    server.publish("good", needs=2)
    server.service.texts.clear()
    assert_refused(server, "needs newer files", "needs newer server files")
    [text] = server.service.texts
    check("fitness-tracker-update" in text, f"the e-mail does not say what: {text}")


def bad_version(server: Server, kind: str, message: str) -> None:
    old = running()
    digest = server.publish(kind)
    code, output = server.update("night")
    check(code != 0 and message in output, f"{kind}: {output}")
    check("The old version runs again" in output, output)
    check(running() == old, f"{kind}: not the old version")
    server.assert_all_is_there(kind)
    check(server.pings() == ["/ping/update/fail"], f"{kind}: no 'failed'")
    check(digest in server.state("bad.json"), f"{kind}: not noted as bad")


def test_host_22_a_version_that_does_not_start(server: Server) -> None:
    bad_version(server, "does-not-start", "does not start")


def test_host_22_a_version_whose_program_cannot_be_started(server: Server) -> None:
    bad_version(server, "cannot-start", "does not start")


def test_host_22_a_version_that_deletes_all_it_can_reach(server: Server) -> None:
    # Also the place in the volume of the app where copies could be.
    bad_version(server, "wipes", "the rows of the table")


def test_host_22_a_version_that_destroys_the_data_at_its_real_start(
    server: Server,
) -> None:
    before = set(kept_files())
    bad_version(server, "breaks", "does not answer")
    new = set(kept_files()) - before
    check([x for x in new if x.endswith("_replaced")], f"damaged file gone: {new}")
    compose("exec", "-T", "app", "rm", "/data/started")


def test_host_22_a_fault_of_docker_is_not_a_bad_version(server: Server) -> None:
    server.pings()
    old = running()
    digest = server.publish("good")
    running_check = "{{.State.Running}} " + f"{PROJECT}-trial"
    for what, env in (
        ("killed from outside", {"FAULT": "kill"}),
        ("stopped with docker", {"FAULT": "stop"}),
        ("inspect fails", {"FAIL": running_check}),
    ):
        code, output = server.update("night", **env)
        check(code != 0 and "did not finish" in output, f"{what}: {output}")
        check(running() == old, f"{what}: not the old version")
        server.assert_all_is_there(what)
        check(server.pings() == ["/ping/update/fail"], f"{what}: no 'failed'")
        check(digest not in (server.state("bad.json") or []), f"{what}: noted bad")
    code, output = server.update("night")
    check(code == 0 and running() == str(server.build_number), f"not tried: {output}")
    server.pings()


def test_host_22_a_failed_command_after_the_check_is_made_up_for(
    server: Server,
) -> None:
    server.pings()
    server.publish("good")
    code, output = server.update("night", FAIL_ONCE="compose up --detach")
    check(code == 0 and running() == str(server.build_number), output)
    check("did not finish" not in output, f"says it failed: {output}")
    check(server.pings() == ["/ping/update"], "the new version runs: OK")


def test_host_24_a_failed_cleaning_is_not_a_failed_update(server: Server) -> None:
    server.pings()
    server.publish("good")
    code, output = server.update("night", FAIL="image ls")
    check(code == 0 and running() == str(server.build_number), output)
    check("not deleted this time" in output, output)
    check(server.pings() == ["/ping/update"], "the update went well")


def test_host_22_a_nearly_full_disk_keeps_the_app_running(server: Server) -> None:
    server.pings()
    server.publish("good")
    before = container()
    code, output = server.update("night", FITNESS_TRACKER_FREE_BYTES=str(10**15))
    check(code != 0 and "nearly full" in output, output)
    check(container() == before, "the app was stopped")
    check(server.pings() == ["/ping/update/fail"], "no 'failed'")
    server.assert_all_is_there("full disk")


def test_host_22_recover_starts_the_old_version_without_writing_env(
    server: Server,
) -> None:
    old = running()
    server.publish("good")
    server.update("night", KILL="after:compose stop app")
    # As on a full disk: .env cannot be written. Nothing in it has to change.
    (REPO / ".env.new").mkdir()
    code, output = server.update("recover")
    (REPO / ".env.new").rmdir()
    check(running() == old, output)
    server.assert_all_is_there("no writing")
    server.pings()


def test_host_22_what_was_saved_during_a_pending_update_is_kept(
    server: Server,
) -> None:
    server.publish("good")
    server.update("night", KILL="after:port ")
    # Somebody starts the app by hand, and uses it.
    compose("up", "--detach", "--no-build")
    wait_for_app()
    request("/api/body-weights", {"date": "2026-12-28", "weight": 79.5})
    before = set(kept_files())
    code, output = server.update("recover")
    new = [x for x in set(kept_files()) - before if x.endswith("_replaced")]
    check(len(new) == 1, f"nothing kept: {output}")
    check(f"kept as {new[0]}" in output and "all data" not in output, output)
    count = (
        "import sqlite3; c = sqlite3.connect('/kept/{}');"
        "print(c.execute('select count(*) from body_weight').fetchone()[0])"
    )
    check(in_kept(count.format(new[0])) == "2", "the new entry is not in the file")
    server.assert_all_is_there("saved while pending")
    server.pings()


def test_host_24_old_kept_data_goes_also_without_a_new_version(
    server: Server,
) -> None:
    old = plant_old_kept_data()
    closed = f"127.0.0.1:{CLOSED_PORT}/app"
    server.update("night", FITNESS_TRACKER_REGISTRY_IMAGE=closed)
    check(not [x for x in kept_files() if x.startswith(old)], "old kept data stays")
    plant_old_kept_data()
    server.publish("good", sign_as="other")
    server.update("night")
    check(not [x for x in kept_files() if x.startswith(old)], "stays after refusal")
    server.pings()


def plant_old_kept_data() -> str:
    old = "fitness-tracker.db.before-update-20200101T000000.000000Z"
    make = f"open('/kept/{old}', 'w').close();open('/kept/{old}_accepted','w').close()"
    in_kept(make)
    return old


def test_host_22_a_version_that_damages_the_data(server: Server) -> None:
    bad_version(server, "damages", "the rows of the table workout_set")


def test_host_22_a_version_that_does_not_answer_correctly(server: Server) -> None:
    bad_version(server, "answers-wrong", "/api/exercises answers 500")


def test_host_22_a_version_that_fails_only_at_its_real_start(server: Server) -> None:
    bad_version(server, "starts-once", "does not answer")
    compose("exec", "-T", "app", "rm", "/data/started")


def test_host_22_a_bad_version_is_not_tried_again_at_night(server: Server) -> None:
    server.publish("does-not-start")
    server.update("night")
    server.pings()
    before = container()
    code, output = server.update("night")
    check(code == 0 and "failed before" in output, output)
    check(container() == before, "tried again at night")
    check(server.pings() == [], "neither OK nor a second 'failed'")
    # By hand it is tried again.
    code, output = server.update("now")
    check(code != 0 and "Trying the new version" in output, output)
    server.assert_all_is_there("by hand")
    server.pings()


def test_host_23_no_ok_until_a_failed_version_or_a_newer_one_is_installed(
    server: Server,
) -> None:
    server.pings()
    server.publish("does-not-start")
    server.update("night")
    check(server.pings() == ["/ping/update/fail"], "no 'failed'")
    for night in (1, 2):
        code, output = server.update("night")
        check(code == 0 and server.pings() == [], f"night {night}: {output}")
    server.publish("good")  # a newer one
    for night in (1, 2):
        code, output = server.update("night")
        check(server.pings() == ["/ping/update"], f"night {night} after: {output}")
    # The same version, which works when tried by hand.
    digest = server.publish("good")
    (STATE / "bad.json").write_text(json.dumps([digest]))
    server.update("night")
    check(server.pings() == [], "OK although the newest version is not installed")
    code, output = server.update("now")
    check(code == 0 and running() == str(server.build_number), output)
    check(server.pings() == ["/ping/update"], "no OK after it was installed")
    server.update("night")
    check(server.pings() == ["/ping/update"], "no OK in the night after")
    server.assert_all_is_there("no OK")


def kill_and_recover(server: Server, kill: str, command: str, phase: str) -> None:
    """The power goes at this command. Then the timer runs "recover"."""
    code, output = server.update(command, KILL=kill)
    # -9, or 137 through the shell of the night.
    check(code in (-9, 137), f"{kill}: not interrupted: {code} {output}")
    state = server.state("update.json")
    check(state and state["phase"] == phase, f"{kill}: phase {state}")
    trial = run(
        "/usr/local/bin/docker",
        *("inspect", "--format", "{{.HostConfig.RestartPolicy.Name}}"),
        f"{PROJECT}-trial",
    )
    if trial.returncode == 0:  # a restart of the server must not bring it back
        check(trial.stdout.strip() == "no", f"{kill}: the check restarts: {trial}")
    code, output = server.update("recover")
    check("was interrupted" in output, f"{kill}: {output}")
    left = docker("ps", "--all", "--quiet", "--filter", f"name={PROJECT}-trial")
    check(not left, f"{kill}: the container of the check is left")


def test_host_22_killed_before_the_new_version_passed(server: Server) -> None:
    old = running()
    server.pings()
    server.publish("good")
    for kill, phase in (
        ("before:compose stop app", "keeping"),
        ("after:compose stop app", "keeping"),
        ("after:- keep fitness-tracker.db.before-update", "keeping"),
        ("before:run --detach", "trial"),
        ("after:port ", "trial"),  # the new version has had the data
    ):
        kill_and_recover(server, kill, "night", phase)
        check(running() == old, f"{kill}: not the old version")
        server.assert_all_is_there(kill)
        # HOST-23: an interrupted update is a failed one, not a bad version.
        check("/ping/update/fail" in server.pings(), f"{kill}: no 'failed'")
    code, output = server.update("night")
    check(code == 0 and running() == str(server.build_number), f"tried again: {output}")
    server.assert_all_is_there("after all the interruptions")


def test_host_22_killed_while_going_back(server: Server) -> None:
    old = running()
    server.publish("damages")
    for kill, phase in (
        ("before:- restore", "reverting"),
        ("after:- restore", "reverting"),
        ("before:compose up --detach", "start-old"),
    ):
        kill_and_recover(server, kill, "now", phase)
        check(running() == old, f"{kill}: not the old version")
        server.assert_all_is_there(kill)


def test_host_22_killed_after_the_new_version_passed(server: Server) -> None:
    for kill in ("before:compose up --detach", "after:compose up --detach"):
        server.publish("good")
        kill_and_recover(server, kill, "night", "accepted")
        check(running() == str(server.build_number), f"{kill}: not the new version")
        server.assert_all_is_there(kill)


def test_host_22_only_one_at_a_time(server: Server) -> None:
    import fcntl

    server.publish("good")
    server.update("night", KILL="after:compose stop app")
    with open(os.environ["FITNESS_TRACKER_LOCK"], "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        code, output = server.update("recover")
    check(code == 0 and output == "", f"recover ran during an update: {output}")
    server.update("recover")
    server.assert_all_is_there("lock")


def test_host_24_only_two_images_and_no_old_kept_data(server: Server) -> None:
    for _ in range(2):  # so that there is one older than the one before
        server.publish("good")
        code, output = server.update("night")
        check(code == 0, output)
    installed = server.state("installed.json")
    keep = {installed[x]["id"] for x in ("current", "previous")}
    found = set()
    for name in (LOCAL, PUBLISHED):
        listing = docker("image", "ls", "--no-trunc", "--format", "{{.ID}}", name)
        found |= set(listing.split())
    # The test holds two tags of its own, of the newest version.
    for tag in (f"{LOCAL}-version", f"{PUBLISHED}:latest"):
        run("/usr/local/bin/docker", "image", "rm", tag)
    check(found == keep, f"images: {found}, kept {keep}")
    old = plant_old_kept_data()
    server.update("night")
    files = kept_files()
    check(not [x for x in files if x.startswith(old)], f"old kept data: {files}")
    check([x for x in files if ".before-update-" in x], f"new kept data gone: {files}")


def test_host_21_a_new_migration_comes_with_newer_server_files(
    server: Server,
) -> None:
    """The backup on the server checks the database with its own schema."""
    server.pings()
    # The number was not raised: the check of the new version still notices.
    old = running()
    server.publish("migrates")
    code, output = server.update("night")
    check(code != 0 and "the database has schema" in output, output)
    check(running() == old, "installed, and the next backup would fail")
    server.assert_all_is_there("forgotten number")
    # With the number, and after fitness-tracker-update has brought the files.
    server.publish("migrates", needs=2)
    code, output = server.update("night")
    check(code != 0 and "needs newer server files" in output, output)
    (REPO / "server/version").write_text("2\n")
    with (REPO / "fitness_tracker/db.py").open("a") as schema:
        schema.write(f"\n{MIGRATION}\n")
    code, output = server.update("night")
    check(code == 0 and running() == str(server.build_number), output)
    server.assert_all_is_there("migration")
    code, output = server.update("night")  # its backup takes the new schema
    check(code == 0 and "The backup is done." in output, output)


def prepare(server: Server) -> None:
    """A server of part 1 and 2: the app is built there, and a backup works."""
    for folder in (REPO, BIN, KEYS, STATE):
        folder.mkdir(parents=True)
    for name in ("server", "fitness_tracker"):
        ignore = shutil.ignore_patterns("__pycache__")
        shutil.copytree(SOURCE / name, REPO / name, ignore=ignore)
    shutil.copy(SOURCE / "compose.yaml", REPO)
    (REPO / ".gitignore").write_text(".env\n")
    (REPO / ".env").write_text(f"FITNESS_TRACKER_HOST={HOST}\n")
    git = ("git", "-C", str(REPO), "-c", "user.name=t", "-c", "user.email=")
    must(*git, "init", "-q", "-b", "main")
    must(*git, "add", ".")
    must(*git, "commit", "-q", "-m", "first")
    github = WORK / "github.git"
    must("git", "init", "-q", "--bare", "-b", "main", str(github))
    must(*git, "remote", "add", "origin", str(github))
    must(*git, "push", "-q", "origin", "main")

    for name, text in (("docker", DOCKER), ("cosign", COSIGN)):
        (BIN / name).write_text(text)
    (BIN / "systemctl").write_text("#!/bin/sh\nexit 0\n")
    for file in BIN.iterdir():
        file.chmod(0o755)
    Path("/usr/local/lib/fitness-tracker").mkdir(parents=True, exist_ok=True)
    shutil.copy("/cosign/cosign", "/usr/local/lib/fitness-tracker/cosign")
    os.environ.update(
        PATH=f"{BIN}:{os.environ['PATH']}",
        COMPOSE_PROJECT_NAME=PROJECT,
        FITNESS_TRACKER_PORT=str(APP_PORT),
        FITNESS_TRACKER_TRIAL_PORT=str(TRIAL_PORT),
        FITNESS_TRACKER_REGISTRY_IMAGE=PUBLISHED,
        FITNESS_TRACKER_LOCAL_IMAGE=LOCAL,
        FITNESS_TRACKER_STATE_DIR=str(STATE),
        FITNESS_TRACKER_LOCK=str(WORK / "lock"),
        FITNESS_TRACKER_COSIGN=str(BIN / "cosign"),
        FITNESS_TRACKER_BACKUP_CONFIG=str(WORK / "backup.json"),
        APP_WAIT_SECONDS="10",
        VERIFY_AGAIN_SECONDS="0",
        BACKUP_WAIT_FACTOR="0.01",
    )
    for name in ("main", "other"):
        env = {"COSIGN_PASSWORD": ""}
        prefix = str(KEYS / name)
        must("/cosign/cosign", "generate-key-pair", "--output-key-prefix", prefix,
             env=env)  # fmt: skip
    must("age-keygen", "-o", str(WORK / "age"))
    url = f"http://127.0.0.1:{SERVICE_PORT}"
    config = {
        "endpoint": url,
        "daily_bucket": "daily",
        "monthly_bucket": "monthly",
        "key_id": "test",
        "application_key": uuid.uuid4().hex,
        "public_key": must("age-keygen", "-y", str(WORK / "age")),
        "ping_url": f"{url}/ping/backup",
        "fail_url": f"{url}/ping/backup/fail",
        "update_ping_url": f"{url}/ping/update",
        "update_fail_url": f"{url}/ping/update/fail",
    }
    (WORK / "backup.json").write_text(json.dumps(config))
    threading.Thread(target=server.service.serve_forever, daemon=True).start()

    docker(
        *("run", "--detach", "--name", f"{PROJECT}-registry"),
        *("--publish", f"127.0.0.1:{REGISTRY_PORT}:5000", REGISTRY),
    )
    docker("tag", "fitness-tracker", f"{LOCAL}:latest")
    compose("up", "--detach", "--no-build")
    wait_for_app()
    fill()
    server.wanted = data()


def remove_all() -> None:
    (WORK / "killed").unlink(missing_ok=True)
    docker_ = "/usr/local/bin/docker"
    run(docker_, "rm", "--force", f"{PROJECT}-trial", f"{PROJECT}-registry")
    if (REPO / "compose.yaml").exists():
        env = {"FITNESS_TRACKER_IMAGE": f"{LOCAL}:latest"}
        run(docker_, "compose", "-p", PROJECT, "down", "--volumes", cwd=REPO, env=env)
    run(docker_, "volume", "rm", f"{PROJECT}-kept")
    columns = "{{.Repository}}:{{.Tag}}"
    for name in (LOCAL, f"{LOCAL}-version", PUBLISHED):
        listed = run(docker_, "image", "ls", "--digests", "--format",
                     columns + " {{.Repository}}@{{.Digest}}", name)  # fmt: skip
        for reference in listed.stdout.split():
            if not reference.endswith("<none>"):
                run(docker_, "image", "rm", reference)


def inside() -> None:
    os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost"
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
        os.environ.pop(name, None)
    remove_all()
    server = Server()
    tests: list[Callable[[Server], None]] = [
        value for name, value in globals().items() if name.startswith("test_host_")
    ]
    only = sys.argv[2:]
    started = time.monotonic()
    try:
        prepare(server)
        for test in tests:
            if only and not any(word in test.__name__ for word in only):
                continue
            before = time.monotonic()
            try:
                test(server)
            except Exception:
                print(f"FAILED  {test.__name__}", flush=True)
                raise
            print(f"ok  {test.__name__} ({time.monotonic() - before:.0f}s)", flush=True)
    finally:
        remove_all()
    print(f"Updates work. {time.monotonic() - started:.0f} seconds.")


def outside() -> None:
    """Builds the server and runs this file in it."""
    base = os.environ.get("UPDATE_TEST_BASE", "server-test-noble")
    with tempfile.TemporaryDirectory() as folder:
        os.chmod(folder, 0o755)
        # The cosign of the server, by its own script (a download with checksum).
        subprocess.run(["sh", str(SOURCE / "server/get_cosign.sh"), folder], check=True)
        build = ["docker", "build", "--quiet", "--build-arg", f"BASE={base}"]
        build += ["--tag", TOOL, "--file", str(SOURCE / "ci/update_test.Dockerfile")]
        subprocess.run([*build, str(SOURCE / "ci")], check=True)
        command = ["docker", "run", "--rm", "--init", "--network", "host"]
        command += ["--name", TOOL]
        command += ["--volume", "/var/run/docker.sock:/var/run/docker.sock"]
        command += ["--volume", f"{SOURCE}:/repo:ro"]
        command += ["--volume", f"{folder}:/cosign:ro"]
        command += [TOOL, "python3", "-B", "/repo/ci/update_test.py", "--inside"]
        sys.exit(subprocess.run([*command, *sys.argv[1:]]).returncode)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--inside"]:
        if not Path("/.dockerenv").exists():
            sys.exit("--inside changes the system. Run it without, see above.")
        inside()
    else:
        outside()
