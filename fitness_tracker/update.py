"""Updates of a server (specification 0007, part 3, ADR 0010).

    python3 -m fitness_tracker.update night     # after the backup of the night
    python3 -m fitness_tracker.update now       # fitness-tracker-update
    python3 -m fitness_tracker.update recover   # finish an interrupted update
    python3 -m fitness_tracker.update clean     # delete old kept data
    python3 -m fitness_tracker.update version   # fitness-tracker-version

It runs on the server as root, from the files that are already there: never code
of the new image or of main (HOST-21). Standard library, docker and cosign only.

An update keeps its phase in a file, so that "recover" can finish it after a
crash or a restart. The app is stopped from the copy of the data until the new
version is accepted, and the check of the new version runs on a port that only
this server can reach: nobody can save something that going back would lose.

    keeping    nothing of the data has changed   -> start the old version
    trial      the new version has had the data  -> put back data and version
    reverting  putting back                      -> the same, again
    accepted   the new version passed            -> start it
    start-old  the data is back                  -> start the old version

From "accepted" and "start-old" on, people use the app: its data is not replaced
anymore, except if the new version never answered and nothing was saved.
"""

import fcntl
import hashlib
import json
import os
import re
import secrets
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fitness_tracker import backup, db

PROJECT = Path(__file__).resolve().parent.parent

# The tests set these. On a server none of them is set.
REGISTRY_IMAGE = os.environ.get("FITNESS_TRACKER_REGISTRY_IMAGE") or (
    "ghcr.io/moerwald/fitness-tracker"
)
LOCAL_IMAGE = os.environ.get("FITNESS_TRACKER_LOCAL_IMAGE") or "fitness-tracker"
STATE = Path(os.environ.get("FITNESS_TRACKER_STATE_DIR") or "/var/lib/fitness-tracker")
LOCK = Path(os.environ.get("FITNESS_TRACKER_LOCK") or "/run/fitness-tracker.lock")
COSIGN = os.environ.get("FITNESS_TRACKER_COSIGN") or (
    "/usr/local/lib/fitness-tracker/cosign"
)
# Empty: any free port.
TRIAL_PORT = os.environ.get("FITNESS_TRACKER_TRIAL_PORT", "")
WAIT_SECONDS = int(os.environ.get("APP_WAIT_SECONDS") or 60)

# HOST-19: only what the pipeline of main has signed, after a push to main.
# ci/publish.sh asks the same of what it replaces.
PROOF = tuple((PROJECT / "server" / "proof").read_text(encoding="utf-8").split())

# Labels of the image. The build number is the number of commits of main, the
# other one the version of the server files that the image needs (HOST-21).
BUILD_LABEL = "io.github.moerwald.fitness-tracker.build"
SERVER_LABEL = "io.github.moerwald.fitness-tracker.server-files"
REVISION_LABEL = "org.opencontainers.image.revision"

# As in sessions.py, which needs libraries that the server does not have.
COOKIE = "fitness_session"

KEEP_DAYS = 7
# Free space that an update needs, besides three times the database.
FREE_BYTES = int(os.environ.get("FITNESS_TRACKER_FREE_BYTES") or 200_000_000)
# The most that one answer of the app and one look at it may be.
ANSWER_BYTES = 8_000_000
ATTEMPT_SECONDS = 30
# The answer of "compare" that only saving can cause.
SAVED = "the rows of the table"
PULL_SECONDS = 600
VERIFY_SECONDS = 180
DOCKER_SECONDS = 180
RUN_COMMAND = "Run on the server: fitness-tracker-update"


class Failed(Exception):
    """The update failed. The text goes to the log and to the e-mail: it is
    fixed. What the image or the app said goes into `detail`, for the log."""

    def __init__(self, text: str, detail: str = "") -> None:
        super().__init__(text)
        self.detail = detail


class Unreachable(Exception):
    """No new image could be asked for. Nothing was changed."""


class CommandError(Exception):
    """Docker or cosign could not do their work: says nothing about a version."""


@dataclass
class Version:
    ref: str  # a local tag that stays on this image
    id: str
    build: int
    digest: str = ""  # empty: built on this server
    revision: str = ""
    at: str = ""


def say(text: str) -> None:
    # An image can write anything: no control characters for the terminal.
    text = "".join(x if x.isprintable() or x in "\n\t" else "?" for x in text)
    try:
        print(text, flush=True)
    except OSError:  # the window is gone: the update goes on
        sys.stdout = open(os.devnull, "w")  # noqa: SIM115


# Files.


def describe(error: Exception) -> str:
    """Without the paths that an OSError can hold."""
    if isinstance(error, OSError):
        return f"{type(error).__name__}: {error.strerror}"
    return str(error)


def _write(path: Path, text: str, mode: int = 0o600) -> None:
    """All or nothing, and on the disk when this returns."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    unfinished = path.with_name(path.name + ".new")
    handle = os.open(unfinished, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with open(handle, "w", encoding="utf-8") as file:
        os.fchmod(file.fileno(), mode)  # whatever the umask is
        file.write(text)
        file.flush()
        os.fsync(file.fileno())
    os.replace(unfinished, path)
    folder = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(folder)
    finally:
        os.close(folder)


def _read(name: str) -> Any:
    try:
        return json.loads((STATE / name).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None


def _save(name: str, value: Any) -> None:
    _write(STATE / name, json.dumps(value, indent=2))


def env_value(name: str) -> str:
    """As compose reads it: the environment wins over .env."""
    if name in os.environ:
        return os.environ[name]
    try:
        lines = (PROJECT / ".env").read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return ""
    found = [x.partition("=")[2] for x in lines if x.startswith(f"{name}=")]
    return found[-1] if found else ""


def set_image(ref: str) -> None:
    """The image that compose.yaml starts. The other lines of .env stay."""
    path = PROJECT / ".env"
    name = "FITNESS_TRACKER_IMAGE="
    try:
        before = path.read_text(encoding="utf-8")
        mode = path.stat().st_mode & 0o777
    except FileNotFoundError:
        before, mode = "", 0o644
    lines = [x for x in before.splitlines() if not x.startswith(name)] + [name + ref]
    text = "".join(f"{x}\n" for x in lines)
    # Nothing to write is nothing that a full disk can stop.
    if text != before:
        _write(path, text, mode)


# Docker.


def run(
    command: list[str], timeout: int, stdin: str = "", image: str = ""
) -> subprocess.CompletedProcess[str]:
    env = {**os.environ}
    env.setdefault("TUF_ROOT", str(STATE / "sigstore"))
    if image:
        env["FITNESS_TRACKER_IMAGE"] = image
    try:
        return subprocess.run(
            command,
            cwd=PROJECT,
            env=env,
            input=stdin,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout,
            # A closed window or Ctrl-C must not reach it in the middle.
            start_new_session=True,
        )
    except subprocess.TimeoutExpired:
        raise CommandError(
            f"{' '.join(command[:3])} took more than {timeout} seconds"
        ) from None
    except OSError as error:
        raise CommandError(
            f"{command[0]} cannot be started: {error.strerror}"
        ) from None


def docker(
    *args: str, timeout: int = DOCKER_SECONDS, stdin: str = "", image: str = ""
) -> str:
    result = run(["docker", *args], timeout, stdin, image)
    if result.returncode:
        say(result.stderr[-2000:])
        raise CommandError(f"docker {' '.join(args[:2])} failed")
    return result.stdout.strip()


def compose(*args: str, image: str = "") -> str:
    return docker("compose", *args, image=image)


def project() -> str:
    return os.environ.get("COMPOSE_PROJECT_NAME") or "fitness-tracker"


def _once(image: str, *args: str, stdin: str = "") -> str:
    """A container of `image` with the data of the app, and with the kept copies.
    Only these steps mount those: no version that is tried or used can."""
    kept = f"{project()}-kept:/kept"
    once = ["run", "--rm", "--no-deps", "-T", "--volume", kept]
    return docker("compose", *once, *args, stdin=stdin, image=image)


def prepare_kept(image: str) -> None:
    """A new volume belongs to root: the data steps run as the app's user."""
    chown = ["--user", "0:0", "--cap-add", "CHOWN", "--entrypoint", "chown", "app"]
    _once(image, *chown, "10001:10001", "/kept")


def data_step(image: str, *args: str) -> str:
    """update_data.py in a container of `image`."""
    script = (PROJECT / "fitness_tracker" / "update_data.py").read_text("utf-8")
    return _once(image, "--entrypoint", "python", "app", "-", *args, stdin=script)


def inspect(ref: str) -> dict[str, Any]:
    found: dict[str, Any] = json.loads(docker("image", "inspect", ref))[0]
    return found


# What runs.


def built_here() -> int:
    """The build number of an image that this server built: setup.sh and
    update.sh note it, otherwise it is the code that is checked out."""
    try:
        return int((STATE / "built").read_text())
    except (FileNotFoundError, ValueError):
        pass
    result = run(["git", "rev-list", "--count", "HEAD"], 30)
    return int(result.stdout) if result.returncode == 0 else 0


def local_ref(image_id: str) -> str:
    return f"{LOCAL_IMAGE}:id-{image_id.removeprefix('sha256:')[:12]}"


def current(note: bool = True) -> Version:
    image = inspect(env_value("FITNESS_TRACKER_IMAGE") or LOCAL_IMAGE)
    installed = _read("installed.json")
    if installed and installed["current"]["id"] == image["Id"]:
        return Version(**installed["current"])
    # Built on this server. A tag of its own, so that it stays for going back.
    version = Version(local_ref(image["Id"]), image["Id"], built_here())
    if not note:
        return version
    docker("image", "tag", image["Id"], version.ref)
    # Noted now: later the code may have moved on from what it was built from.
    record(version, None)
    return version


def record(version: Version, previous: Version | None) -> None:
    before = asdict(previous) if previous else None
    _save("installed.json", {"current": asdict(version), "previous": before})


# Whether a version answers.


def address() -> str:
    return f"http://127.0.0.1:{env_value('FITNESS_TRACKER_PORT') or '8000'}"


def _body(response: Any) -> str:
    body: bytes = response.read(ANSWER_BYTES + 1)
    if len(body) > ANSWER_BYTES:
        raise ValueError("the answer is too long")
    return body.decode(errors="replace")


def _get(url: str, cookie: str = "") -> tuple[int, str]:
    headers = {"Host": env_value("FITNESS_TRACKER_HOST") or "127.0.0.1"}
    if cookie:
        headers["Cookie"] = f"{COOKIE}={cookie}"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(urllib.request.Request(url, headers=headers), timeout=5) as r:
            return r.status, _body(r)
    except urllib.error.HTTPError as error:
        return error.code, _body(error)


@contextmanager
def within(seconds: float) -> Iterator[None]:
    """One limit for all of it: a timeout of a socket is only for one read."""

    def late(*_: object) -> None:
        raise TimeoutError

    before = signal.signal(signal.SIGALRM, late)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, before)


def problem_of(url: str, token: str = "") -> str:
    """Why this is not a working app, or "". The page and its files, and, with a
    login of its own, what is read from the database. No password is needed."""
    try:
        with within(ATTEMPT_SECONDS):
            status, page = _get(f"{url}/")
            if status != 200 or "Fitness-Tracker" not in page:
                return f"the page answers {status}"
            for file in re.findall(r'(?:src|href)="(/static/[^"]+)"', page):
                if _get(url + file)[0] != 200:
                    return f"{file} is missing"
            # A cookie makes the app read its database.
            status, text = _get(f"{url}/api/exercises", "not-a-session")
            if status != 401:
                return f"without a login the app answers {status}"
            # Without a password nobody can log in, and there is no data.
            if not token or json.loads(text).get("password_missing"):
                return ""
            paths = ["/api/exercises", "/api/body-weights"]
            for path in paths:
                status, text = _get(url + path, token)
                if status != 200:
                    return f"{path} answers {status}"
                if path == "/api/exercises" and (found := json.loads(text)):
                    paths.append(f"/api/exercises/{found[0]['id']}/workouts")
    except Exception as error:  # whatever a version answers
        return f"no usable answer ({type(error).__name__})"
    return ""


def wait_until_it_answers(url: str, token: str = "", container: str = "") -> str:
    deadline = time.monotonic() + WAIT_SECONDS
    while True:
        if container:
            state = run(
                ["docker", "inspect", "-f", "{{.State.Running}}", container], 30
            )
            if state.returncode:
                raise CommandError("docker inspect failed")
            if state.stdout.strip() != "true":
                return "it does not start"
        problem = problem_of(url, token)
        if not problem or time.monotonic() > deadline:
            return problem
        time.sleep(1)


def trial_name() -> str:
    return f"{project()}-trial"


def remove_trial() -> None:
    run(["docker", "rm", "--force", trial_name()], DOCKER_SECONDS)


def inspect_state(name: str) -> list[str]:
    """Id, status, exit code, whether it ran out of memory."""
    state = "{{.Id}} {{.State.Status}} {{.State.ExitCode}} {{.State.OOMKilled}}"
    return docker("inspect", "--format", state, name).split()


def own_fault(name: str, since: str, must_have_started: bool) -> None:
    """A version is only bad if its program ended by itself, or does not answer
    while Docker is stable. Otherwise: CommandError."""
    ident, status, code, out_of_memory = inspect_state(name)
    if status == "created":
        if code in ("126", "127"):  # its program cannot be started
            return
        raise CommandError("docker could not start the container of the app")
    window = ["--since", since, "--until", str(int(time.time()) + 1)]
    this = ["--filter", f"container={ident}", "--format", "{{.Action}}"]
    events = set(docker("events", *window, *this).split())
    if (
        events & {"kill", "stop", "oom"}
        or out_of_memory == "true"
        or (status == "exited" and code in ("137", "143"))
        # Docker forgets what happened when it restarts.
        or (must_have_started and "start" not in events)
    ):
        raise CommandError("the app was stopped from outside, or with Docker")


def try_out(new: Version, old: Version, kept: str) -> str:
    """Why the new version must not be used, or "". It gets the real data, on a
    port that Tailscale Serve does not pass on."""
    token = secrets.token_urlsafe(32)
    hashed = hashlib.sha256(token.encode()).hexdigest()
    data_step(old.ref, "session-add", hashed)
    remove_trial()
    publish = f"127.0.0.1:{TRIAL_PORT}:8000"
    once = ["run", "--detach", "--no-deps", "--name", trial_name()]
    since = str(int(time.time()) - 1)
    try:
        compose(*once, "--publish", publish, "app", image=new.ref)
        where = docker("port", trial_name(), "8000/tcp").splitlines()
    except CommandError:
        where = []  # why, own_fault() finds out
    if where:
        problem = wait_until_it_answers(f"http://{where[0]}", token, trial_name())
    else:
        problem = "it does not start"
    if problem:
        logs = run(["docker", "logs", "--tail", "30", trial_name()], DOCKER_SECONDS)
        say(logs.stdout + logs.stderr)
        own_fault(trial_name(), since, must_have_started=True)
        if not where and inspect_state(trial_name())[1] == "running":
            raise CommandError("docker does not say where the app listens")
    run(["docker", "stop", "--time", "20", trial_name()], DOCKER_SECONDS)
    remove_trial()
    if not problem:
        found = data_step(old.ref, "compare", kept, str(len(db.MIGRATIONS)))
        problem = "" if found == "same" else found
    if not problem:
        data_step(old.ref, "session-remove", hashed)
    return problem


# The update, and going back (HOST-22).


def save_phase(state: dict[str, Any], phase: str) -> None:
    state["phase"] = phase
    _save("update.json", state)


def note_phase(state: dict[str, Any], phase: str) -> None:
    """While going back: a full disk must not stop that. The phase before leads
    to the same steps again."""
    try:
        save_phase(state, phase)
    except OSError as error:
        say(f"The phase was not noted: {describe(error)}")


def done() -> None:
    (STATE / "update.json").unlink(missing_ok=True)


def mark_bad(version: Version) -> None:
    bad = _read("bad.json") or []
    if version.digest not in bad:
        _save("bad.json", [*bad, version.digest][-20:])


def start_old(state: dict[str, Any]) -> str:
    """Starts the old version on the data that is there, and says how that went.
    If docker fails, the phase stays and "recover" tries again."""
    old = Version(**state["old"])
    noted = True
    try:
        set_image(old.ref)
    except OSError as error:
        # The app runs all the same, and "recover" writes it later.
        say(f".env was not written: {describe(error)}")
        noted = False
    compose("up", "--detach", "--no-build", image=old.ref)
    problem = wait_until_it_answers(address())
    if noted:
        done()
    if problem:
        say(f"The old version: {problem}.")
        return "The OLD version does not answer either."
    if kept := state.get("replaced"):
        return (
            "The old version runs again, with the data from before the update. The"
            f" database that was there is kept as {kept}."
        )
    return "The old version runs again, with all data."


def put_back(state: dict[str, Any]) -> str:
    old = Version(**state["old"])
    note_phase(state, "reverting")
    remove_trial()
    compose("stop", "app", image=old.ref)
    # Names the file in which it has kept what it replaced.
    if replaced := data_step(old.ref, "restore", state["kept"]):
        state["replaced"] = replaced
        say(f"The database that was there is kept as {replaced}")
    note_phase(state, "start-old")
    return start_old(state)


def finish(state: dict[str, Any]) -> None:
    """Starts the accepted version."""
    new, old = Version(**state["new"]), Version(**state["old"])
    since = str(int(time.time()) - 1)
    set_image(new.ref)
    compose("up", "--detach", "--no-build")
    problem = wait_until_it_answers(address())
    if problem:
        container = compose("ps", "--all", "--quiet", "app")
        own_fault(container, since, must_have_started=False)
        compose("stop", "app")
        accepted = f"{state['kept']}_accepted"
        found = data_step(old.ref, "compare", accepted, str(len(db.MIGRATIONS)))
        if not found.startswith(SAVED):
            # Nothing was saved: it is as it was, or damaged. Back to before.
            say(f"The new version: {problem}. Its data: {found}.")
            mark_bad(new)
            after = put_back(state)
            raise Failed(f"The new version does not answer. {after}", problem)
        # Something was saved with it: going back would lose that.
        compose("up", "--detach", "--no-build")
    new.at = datetime.now(UTC).isoformat(timespec="seconds")
    record(new, old)
    done()
    if problem:
        raise Failed(
            "The new version does not answer. It stays, because data was saved"
            " with it. Look at: docker compose logs app",
            problem,
        )


def switch(old: Version, new: Version) -> None:
    prepare_kept(old.ref)
    # Before the app is stopped.
    if data_step(old.ref, "room", str(FREE_BYTES)) != "ok":
        raise Failed("The disk is nearly full, so nothing was changed. See: df -h")
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S.%fZ")
    state: dict[str, Any] = {
        "old": asdict(old),
        "new": asdict(new),
        "kept": f"fitness-tracker.db.before-update-{stamp}",
    }
    save_phase(state, "keeping")
    try:
        say("Stopping the app and keeping its data")
        compose("stop", "app", image=old.ref)
        data_step(old.ref, "keep", state["kept"])
        save_phase(state, "trial")
        say("Trying the new version, which nobody else can reach yet")
        try:
            problem = try_out(new, old, state["kept"])
        except (CommandError, OSError):
            raise
        except Exception as error:  # what a version does must not be a surprise
            problem = f"its check stopped with {type(error).__name__}"
        if problem:
            mark_bad(new)
            after = put_back(state)
            raise Failed(
                f"The new version was not installed: its check failed. {after} It"
                " is not tried again at night.",
                problem,
            )
        data_step(old.ref, "keep", f"{state['kept']}_accepted")
        save_phase(state, "accepted")
        say("Starting the new version")
        finish(state)
    except (CommandError, OSError) as error:
        say(describe(error))
        after = recover_pending()
        if after:  # empty: the new version runs after all
            raise Failed(
                f"The update did not finish: {describe(error)}. {after}"
            ) from None


def recover_pending() -> str:
    """Finishes an interrupted update. Says what it did, "" if there was none or
    the new version now runs."""
    state = _read("update.json")
    if not state:
        return ""
    say(f"An update was interrupted (phase {state['phase']}). Finishing it.")
    try:
        match state["phase"]:
            case "keeping" | "start-old":
                remove_trial()
                return start_old(state)
            case "trial" | "reverting":
                return put_back(state)
            case "accepted":
                finish(state)
                return ""
    except (CommandError, OSError) as error:
        return f"It will be tried again in some minutes: {describe(error)}."
    raise Failed(f"{STATE / 'update.json'} has an unknown phase.")


# Looking for a new version.


def newest() -> str:
    """The digest of the newest published image, without loading it. From here on
    only the digest counts, never the tag."""
    command = ["docker", "buildx", "imagetools", "inspect"]
    command += ["--format", "{{.Manifest.Digest}}", f"{REGISTRY_IMAGE}:latest"]
    try:
        result = run(command, VERIFY_SECONDS)
    except CommandError as error:
        raise Unreachable(f"{error}.") from None
    found = re.fullmatch(r"sha256:[0-9a-f]{64}", result.stdout.strip())
    if result.returncode or not found:
        say(result.stderr[-2000:])
        raise Unreachable(
            f"The newest image could not be asked for at {REGISTRY_IMAGE} (see"
            " above). Is GitHub reachable, and the package public?"
        )
    return found.group()


def verify(ref: str) -> None:
    """Fails closed: any error, also of the network, refuses the image."""
    result = run([COSIGN, "verify", *PROOF, ref], VERIFY_SECONDS)
    if result.returncode:
        say(result.stderr[-2000:])
        raise Failed(
            "The newest image is NOT proven to be made by the pipeline of main, so"
            " it was not installed. See: journalctl -u fitness-tracker-nightly"
        )


def server_version() -> int:
    return int((PROJECT / "server" / "version").read_text())


def look_and_install(by_hand: bool) -> bool:
    """True if the night leaves out the newest version, which failed before."""
    old = current()
    digest = newest()
    if digest == old.digest:
        say("The newest version already runs.")
        return False
    if not by_hand and digest in (_read("bad.json") or []):
        say("The newest version failed before. fitness-tracker-update tries it again.")
        return True
    ref = f"{REGISTRY_IMAGE}@{digest}"
    verify(ref)
    docker("pull", ref, timeout=PULL_SECONDS)
    image = inspect(ref)
    found = image["Config"].get("Labels") or {}
    number = re.compile(r"[0-9]{1,9}")
    if not number.fullmatch(found.get(BUILD_LABEL, "")):
        raise Failed("The newest image has no build number. It was not installed.")
    revision = found.get(REVISION_LABEL, "")
    new = Version(
        local_ref(image["Id"]),
        image["Id"],
        int(found[BUILD_LABEL]),
        digest,
        revision if re.fullmatch(r"[0-9a-f]{40}", revision) else "",
    )
    if new.build < old.build:
        say(
            f"The newest published version ({new.build}) is older than the one that"
            f" runs ({old.build}). Nothing to do."
        )
        return False
    needs = found.get(SERVER_LABEL, "")
    if not number.fullmatch(needs) or int(needs) > server_version():
        raise Failed(
            "The newest version needs newer server files, so it was not installed."
            f" {RUN_COMMAND}"
        )
    docker("image", "tag", ref, new.ref)
    if new.id == old.id:
        # The same image under another digest. The one before it stays.
        before = (_read("installed.json") or {}).get("previous")
        new.at = old.at  # what runs has not changed
        record(new, Version(**before) if before else None)
        say("The newest version already runs.")
        return False
    say(f"New version {new.build} ({new.revision[:7]})")
    switch(old, new)
    say(f"Installed version {new.build}. The app answers.")
    return False


def clean() -> None:
    """HOST-24. Only when no update is pending: going back needs both."""
    if _read("update.json"):
        return
    now = current()
    installed = _read("installed.json")
    previous = installed["previous"] if installed else None
    keep = {now.id, previous["id"] if previous else now.id}
    data_step(now.ref, "clean", str(KEEP_DAYS))
    listing = ["image", "ls", "--no-trunc", "--digests", "--format"]
    columns = "{{.Repository}} {{.Tag}} {{.Digest}} {{.ID}}"
    for name in (LOCAL_IMAGE, REGISTRY_IMAGE):
        for line in docker(*listing, columns, name).splitlines():
            repository, tag, digest, image_id = line.split()
            if image_id in keep:
                continue
            if tag != "<none>":
                run(["docker", "image", "rm", f"{repository}:{tag}"], DOCKER_SECONDS)
            elif digest != "<none>":
                run(["docker", "image", "rm", f"{repository}@{digest}"], DOCKER_SECONDS)
    # Earlier builds of this server without a tag. Only the app's.
    docker("image", "prune", "--force", "--filter", f"label={SERVER_LABEL}")


def tidy() -> None:
    """clean(), whose failure says nothing about the update."""
    try:
        clean()
    except (CommandError, OSError) as error:
        say(
            "NOTE: old images and old kept data were not deleted this time:"
            f" {describe(error)}."
        )


# The message service (HOST-23).


def report(problem: str) -> None:
    """The OK, or 'failed' with a fixed text without data, to the second address."""
    try:
        config = backup.load_config()
    except backup.BackupError as error:
        say(str(error))
        return
    url = config and (config.update_fail_url if problem else config.update_ping_url)
    if not url:
        say(
            "NOTE: no second ping address is set, so no e-mail is sent about"
            " updates. Set it with: fitness-tracker-backup configure"
        )
        return
    backup.ping(url, problem)


def update(by_hand: bool) -> bool:
    """As look_and_install()."""
    after = recover_pending()
    if after:
        raise Failed(f"An update was interrupted. {after}")
    try:
        held_back = look_and_install(by_hand)
        if by_hand:
            # Also brings a changed compose.yaml.
            compose("up", "--detach", "--no-build")
            if problem := wait_until_it_answers(address()):
                raise Failed("The app does not answer.", problem)
            note_unpublished()
    finally:
        tidy()  # also when nothing new could be installed
    return held_back


def note_unpublished() -> None:
    head = run(["git", "rev-parse", "HEAD"], 30).stdout.strip()
    revision = current().revision
    if head and revision != head:
        say(
            f"NOTE: the app runs commit {revision[:7] or '(built here)'}, but main is"
            f" at {head[:7]}. Its image may not be published yet: checks still run,"
            " or one is red."
        )


def version() -> None:
    """Only reads."""
    now = current(note=False)
    if now.digest:
        say(f"Version {now.build}, commit {now.revision[:7]}, installed {now.at}")
        say(f"Image: {REGISTRY_IMAGE}@{now.digest}")
    else:
        say(f"Version {now.build}, built on this server")
    say(f"Server files: {server_version()}")
    problem = problem_of(address())
    say(f"The app answers: {'no, ' + problem if problem else 'yes'}")
    if bad := _read("bad.json"):
        say("Failed, not tried again at night: " + ", ".join(bad))
    if _read("update.json"):
        say("An update is not finished.")


@contextmanager
def locked(wait: bool) -> Iterator[bool]:
    """Only one of update, recover, restore and setup at a time."""
    with open(LOCK, "a") as file:
        try:
            fcntl.flock(file, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
        except BlockingIOError:
            yield False
            return
        yield True


def main() -> None:
    match sys.argv[1:]:
        case ["version"]:
            version()
            return
        case ["night" | "now" | "recover" | "clean" as command]:
            pass
        case _:
            sys.exit(__doc__)
    for number in (signal.SIGHUP, signal.SIGINT, signal.SIGQUIT):
        signal.signal(number, signal.SIG_IGN)
    with locked(wait=command in ("night", "now")) as got:
        if not got:
            return  # an update runs: nothing to recover, nothing to clean
        problem = detail = ""
        held_back = False
        try:
            if command == "clean":
                tidy()
                return
            if command == "recover":
                if not (after := recover_pending()):
                    return
                problem = f"An update was interrupted. {after}"
            else:
                held_back = update(by_hand=command == "now")
        except Unreachable as error:
            say(f"{error} Nothing changed, the app keeps running.")
            sys.exit(1)
        except Failed as error:
            problem, detail = str(error), error.detail
        except (CommandError, OSError) as error:
            problem = f"The update did not run: {describe(error)}."
        except Exception as error:
            # Only its kind: a message could hold something secret.
            problem = f"The update stopped with an error: {type(error).__name__}."
        if problem:
            say(f"The update FAILED: {problem}")
            if detail:
                say(f"Why: {detail}")
        # No OK and no second "failed": the check stays red until this version
        # or a newer one is installed (HOST-23).
        if not held_back:
            report(problem)
        if problem:
            sys.exit(1)


if __name__ == "__main__":
    main()
