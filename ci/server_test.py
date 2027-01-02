"""Tests the scripts of a server (specification 0007), above all that nobody gets
locked out. They change the system, so they run only in a throwaway container:

    docker build -t server-test -f ci/server_test.Dockerfile ci   # Ubuntu 26.04
    # Ubuntu 24.04: add --build-arg RELEASE=noble
    docker run --rm --network none -v "$PWD:/repo:ro" server-test \\
        python3 /repo/ci/server_test.py

Bash, sshd, ssh-keygen, git, apt's configuration, age and the Python of the
server are real. Docker, cosign, Tailscale, the firewall, systemctl, apt-get and curl
are fakes that note what they are asked. For the backup (part 2), a small
storage and message service run in this container. The way through a storage
with Object Lock is tested by ci/backup_test.py, updates with a real Docker by
ci/update_test.py.
"""

import fcntl
import hashlib
import http.server
import json
import os
import pwd
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import termios
import threading
import time
import unittest
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

SOURCE = Path(__file__).resolve().parent.parent
REPO = Path("/opt/fitness-tracker")
FAKE = Path("/tmp/fake")
BIN = Path("/usr/local/sbin")  # first in PATH
NAME = "fitness.tail1234.ts.net"
TAILSCALE_IPS = ["100.101.102.103", "fd7a:115c:a1e0::1234"]
SSH_OURS = Path("/etc/ssh/sshd_config.d/00-fitness-tracker.conf")
SSH_PROVIDER = Path("/etc/ssh/sshd_config.d/50-cloud-init.conf")
SSHD_CONFIG = Path("/etc/ssh/sshd_config")
APT_CONFIG = Path("/etc/apt/apt.conf.d/52fitness-tracker")
JOURNAL_CONFIG = Path("/etc/systemd/journald.conf.d/50-fitness-tracker.conf")
KEYS = Path("/root/.ssh/authorized_keys")
PROOF = Path("/tmp/fitness-tracker-ssh-test")
OS_RELEASE = Path("/etc/os-release")
SSHD_EXTRA = Path("/etc/ssh/sshd_config.d/60-extra.conf")
QUESTION = "Close the server for the internet? [yes/no]"
COMMANDS = ("apt-get", "curl", "docker", "ip", "systemctl", "tailscale", "ufw")
# These only tell something about the server, and their calls are not noted.
QUESTIONS = ("dpkg-query", "hostname")
PUBLIC_IP = "203.0.113.7"
UNITS = Path("/etc/systemd/system")
SERVICE = UNITS / "fitness-tracker-nightly.service"
TIMER = UNITS / "fitness-tracker-nightly.timer"
BACKUP_CONFIG = Path("/etc/fitness-tracker/backup.json")
BACKUP_COMMAND = Path("/usr/local/bin/fitness-tracker-backup")
RESTORE_COMMAND = Path("/usr/local/bin/fitness-tracker-restore")
VERSION_COMMAND = Path("/usr/local/bin/fitness-tracker-version")
UPDATE_COMMAND = Path("/usr/local/bin/fitness-tracker-update")
COSIGN = Path("/usr/local/lib/fitness-tracker/cosign")
UPDATE_STATE = Path("/var/lib/fitness-tracker")
RECOVER_SERVICE = UNITS / "fitness-tracker-recover.service"
RECOVER_TIMER = UNITS / "fitness-tracker-recover.timer"
# What the fake curl downloads as cosign: it accepts every image.
FAKE_COSIGN = "#!/bin/sh\nexit 0\n"
DPKG_LOCKS = ("/var/lib/dpkg/lock-frontend", "/var/lib/dpkg/lock")
LISTS_LOCK = "/var/lib/apt/lists/lock"

# One program for all fake commands.
FAKE_PROGRAM = f"""#!/usr/bin/python3
import json, os, sys, time
from pathlib import Path

fake = Path("{FAKE}")
name, args = Path(sys.argv[0]).name, sys.argv[1:]
state = json.loads((fake / "state.json").read_text())
if name == "dpkg-query":
    for package in state["installed"]:
        print("installed " + package)
    sys.exit(1)  # as for a package that it does not know
if name == "hostname":
    sys.exit(print("{PUBLIC_IP} "))
with (fake / "calls").open("a") as calls:
    calls.write(" ".join([name, *args]) + "\\n")

def save():
    (fake / "state.json").write_text(json.dumps(state))

if name == "apt-get":
    if state["apt_error"]:
        sys.exit("E: Unable to locate package " + state["apt_error"])
    if state["real_update"] and args[0] == "update":
        # With no sources, so that it does not try the network.
        nothing = ["-o", "Dir::Etc::SourceList=/dev/null"]
        nothing += ["-o", "Dir::Etc::SourceParts=-"]
        os.execv("/usr/bin/apt-get", ["apt-get", *nothing, *args])
elif name == "curl":
    if "--output" in args:
        target = Path(args[args.index("--output") + 1])
        cosign = target.name == "cosign.new"
        target.write_text({FAKE_COSIGN!r} if cosign else "# downloaded\\n")
    else:
        env = Path("{REPO}/.env").read_text().splitlines()
        asked = args[args.index("--header") + 1].removeprefix("Host: ")
        if not state["app_answers"] or "FITNESS_TRACKER_HOST=" + asked not in env:
            sys.exit(22)
        print("<title>Fitness-Tracker</title>")
elif name == "docker":
    if args[:1] == ["compose"] and state.get("compose_fails"):
        sys.exit("docker compose fails")
    if args[:3] == ["buildx", "imagetools", "inspect"]:
        if not state["registry"]:
            sys.exit("no route to host")
        print("sha256:" + "b" * 64)
    if args[:2] == ["image", "inspect"]:
        # The published image is the one that runs: nothing to install.
        labels = {{"io.github.moerwald.fitness-tracker.build": "0",
                  "io.github.moerwald.fitness-tracker.server-files": "1"}}
        print(json.dumps([{{"Id": "sha256:" + "a" * 64,
                           "Config": {{"Labels": labels}}}}]))
    if args[-1:] == ["snapshot"]:
        sys.stdout.buffer.write((fake / "database").read_bytes())
elif name == "tailscale":
    if args == ["serve", "status", "--json"]:
        print(json.dumps(state["serve_config"]))
    elif args[:2] == ["status", "--json"]:
        if (fake / "slow").exists():
            time.sleep(1)
        running = state["tailscale"] == "Running"
        self = {{"DNSName": state["name"] + ".", "TailscaleIPs": {TAILSCALE_IPS!r}}}
        if state["key_expiry"]:
            self["KeyExpiry"] = state["key_expiry"]
        print(json.dumps({{
            "BackendState": state["tailscale"],
            "Self": self if running else {{}},
            "CertDomains": [state["name"]] if state["https"] else None,
        }}))
    elif args[:1] == ["up"]:
        print("To authenticate, visit: https://login.tailscale.com/a/example")
        state["tailscale"] = "Running"
        save()
elif name == "ufw":
    rules = state["rules"]
    if state.get("ufw_fails") == args[0]:
        sys.exit(1)
    if args == ["status", "verbose"]:
        if not state["active"]:
            print("Status: inactive")
        else:
            print("Status: active\\nLogging: off")
            print("Default: " + state["incoming"] + " (incoming), allow (outgoing)")
    elif args == ["show", "added"]:
        print("Added user rules (see 'ufw status' for running firewall):")
        print("\\n".join("ufw " + rule for rule in rules) or "(None)")
    elif args[:2] == ["default", "deny"] and args[2] == "incoming":
        state["incoming"] = "deny"
    elif args[0] == "allow":
        rule = " ".join(args)
        if rule not in rules:
            rules.append(rule)
    elif args[:2] == ["delete", "allow"]:
        rule = " ".join(args[1:])
        if rule in rules:
            rules.remove(rule)
    elif args == ["--force", "enable"]:
        state["active"] = True
    save()
"""


def run(
    *command: str, env: dict[str, str] | None = None, stdin: str = ""
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        input=stdin,
        env={**os.environ, **(env or {})},
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        timeout=60,
    )


def git(folder: Path, *args: str) -> str:
    result = run(
        "git", "-C", str(folder), "-c", "user.name=t", "-c", "user.email=", *args
    )
    assert result.returncode == 0, result.stdout
    return result.stdout.strip()


class Server(unittest.TestCase):
    """A fresh server with a key for root, on which nothing is set up yet."""

    def setUp(self) -> None:
        shutil.rmtree(FAKE, ignore_errors=True)
        shutil.rmtree(REPO, ignore_errors=True)
        FAKE.mkdir()
        self.state(
            tailscale="NeedsLogin",
            name=NAME,
            https=True,
            key_expiry=None,
            app_answers=True,
            registry=True,
            installed=[],
            apt_error="",
            real_update=False,
            serve_config=None,
            active=False,
            incoming="allow",
            rules=[],
        )
        (BIN / "fake").write_text(FAKE_PROGRAM)
        (BIN / "fake").chmod(0o755)
        for name in (*COMMANDS, *QUESTIONS):
            (BIN / name).unlink(missing_ok=True)
            (BIN / name).symlink_to(BIN / "fake")
        shutil.copytree(SOURCE / "server", REPO / "server")
        shutil.copytree(
            SOURCE / "fitness_tracker",
            REPO / "fitness_tracker",
            ignore=shutil.ignore_patterns("__pycache__"),
        )
        shutil.copy(SOURCE / "compose.yaml", REPO)
        checksum = hashlib.sha256(FAKE_COSIGN.encode()).hexdigest()
        (REPO / "server/cosign.sha256").write_text(checksum + "\n")
        shutil.rmtree(UPDATE_STATE, ignore_errors=True)
        shutil.rmtree(COSIGN.parent, ignore_errors=True)
        added = [SSH_OURS, SSH_PROVIDER, SSHD_EXTRA, APT_CONFIG, JOURNAL_CONFIG, PROOF]
        added += [SERVICE, TIMER, BACKUP_CONFIG, BACKUP_COMMAND, RESTORE_COMMAND]
        added += [RECOVER_SERVICE, RECOVER_TIMER, VERSION_COMMAND, UPDATE_COMMAND]
        for file in added:
            file.unlink(missing_ok=True)
        self.addCleanup(OS_RELEASE.write_text, OS_RELEASE.read_text())
        self.addCleanup(SSHD_CONFIG.write_text, SSHD_CONFIG.read_text())
        shutil.rmtree(KEYS.parent, ignore_errors=True)
        KEYS.parent.mkdir(mode=0o700)
        key = Path(tempfile.mkdtemp()) / "key"
        run("ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key))
        self.public_key = key.with_suffix(".pub").read_text()
        KEYS.write_text(self.public_key)

    def state(self, **values: Any) -> dict[str, Any]:
        file = FAKE / "state.json"
        state: dict[str, Any] = json.loads(file.read_text()) if file.exists() else {}
        if values:
            file.write_text(json.dumps({**state, **values}))
        return {**state, **values}

    def calls(self, start: str = "") -> list[str]:
        file = FAKE / "calls"
        lines = file.read_text().splitlines() if file.exists() else []
        return [line for line in lines if line.startswith(start)]

    def password_login(self) -> str:
        result = run("/usr/sbin/sshd", "-T", "-C", "user=root,host=a,addr=192.0.2.1")
        lines = result.stdout.splitlines()
        return next(x for x in lines if x.startswith("passwordauthentication"))

    def assert_firewall_untouched(self) -> None:
        self.assertFalse(self.state()["active"])
        self.assertEqual([], self.calls("ufw --force"))
        self.assertEqual([], self.calls("ufw default"))

    def assert_closed(self) -> None:
        state = self.state()
        self.assertTrue(state["active"])
        self.assertEqual("deny", state["incoming"])
        self.assertEqual(["allow in on tailscale0"], state["rules"])

    def setup_script(
        self, *answers: str, env: dict[str, str] | None = None
    ) -> subprocess.CompletedProcess[str]:
        stdin = "".join(f"{answer}\n" for answer in answers)
        return run("bash", str(REPO / "server/setup.sh"), env=env, stdin=stdin)

    def start_setup(self) -> "Session":
        return Session()


class Session:
    """The setup in a terminal: answers are typed when it asks."""

    def __init__(self) -> None:
        self.output = Path(tempfile.mkdtemp()) / "output"
        with self.output.open("w") as out:
            self.process = subprocess.Popen(
                ["bash", str(REPO / "server/setup.sh")],
                stdin=subprocess.PIPE,
                stdout=out,
                stderr=subprocess.STDOUT,
                text=True,
                start_new_session=True,
            )

    def text(self) -> str:
        return self.output.read_text()

    def wait_for(self, expected: str, times: int = 1) -> None:
        deadline = time.monotonic() + 30
        while self.text().count(expected) < times:
            running = self.process.poll() is None
            assert running and time.monotonic() < deadline, self.text()
            time.sleep(0.02)

    def type(self, line: str) -> None:
        assert self.process.stdin
        self.process.stdin.write(f"{line}\n")
        self.process.stdin.flush()

    def end(self) -> int:
        assert self.process.stdin
        self.process.stdin.close()
        return self.process.wait(timeout=30)


def ssh_login(server_address: str, client: str = "100.64.0.2") -> None:
    """The user logs in at this address of the server and runs the command."""
    connection = f"{client} 50000 {server_address} 22"
    command = "/usr/local/bin/fitness-tracker-ssh-test"
    result = run(command, env={"SSH_CONNECTION": connection})
    assert result.returncode == 0, result.stdout


def hold(seconds: float, *locks: str) -> "subprocess.Popen[str]":
    """Another program, such as Ubuntu's own updates, holds these locks."""
    script = (
        "import fcntl, sys, time\n"
        "files = [open(path, 'a') for path in sys.argv[2:]]\n"
        "for file in files: fcntl.lockf(file, fcntl.LOCK_EX)\n"
        "print('held', flush=True)\n"
        "time.sleep(float(sys.argv[1]))\n"
    )
    holder = subprocess.Popen(
        ["/usr/bin/python3", "-c", script, str(seconds), *locks],
        stdout=subprocess.PIPE,
        text=True,
    )
    assert holder.stdout and holder.stdout.readline() == "held\n"
    holder.stdout.close()
    return holder


def pending_update() -> None:
    """As after an update that was interrupted while it tried the new version."""
    version = {"ref": "fitness-tracker:id-a", "id": "sha256:" + "a" * 64, "build": 1}
    state = {"phase": "trial", "old": version, "new": version, "kept": "kept"}
    UPDATE_STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    (UPDATE_STATE / "update.json").write_text(json.dumps(state))


def hold_flock(seconds: int, lock: str) -> "subprocess.Popen[str]":
    """As a running update holds its lock."""
    holder = subprocess.Popen(
        ["flock", lock, "sh", "-c", f"echo held; sleep {seconds}"],
        stdout=subprocess.PIPE,
        text=True,
    )
    assert holder.stdout and holder.stdout.readline() == "held\n"
    holder.stdout.close()
    return holder


class ChecksBeforeAnyChange(Server):
    def assert_nothing_changed(
        self, result: subprocess.CompletedProcess[str], message: str
    ) -> None:
        self.assertNotEqual(0, result.returncode, result.stdout)
        self.assertIn(message, result.stdout)
        self.assertEqual([], self.calls())
        for file in (SSH_OURS, APT_CONFIG, JOURNAL_CONFIG, REPO / ".env"):
            self.assertFalse(file.exists(), file)

    def test_host_5_only_ubuntu_lts(self) -> None:
        for release in (
            'ID=debian\nVERSION="13 (trixie)"\nVERSION_ID="13"\n',
            'ID=ubuntu\nVERSION="26.10 (Stonking)"\nVERSION_ID="26.10"\n',
            'ID=ubuntu\nVERSION="22.04 LTS (Jammy)"\nVERSION_ID="22.04"\n',
        ):
            with self.subTest(release):
                OS_RELEASE.write_text(release)
                self.assert_nothing_changed(self.setup_script(), "Ubuntu LTS")

    def test_host_5_only_as_root(self) -> None:
        result = run("setpriv", "--reuid=nobody", "--regid=nogroup", "--clear-groups",
                     "bash", str(REPO / "server/setup.sh"))  # fmt: skip

        self.assert_nothing_changed(result, "as root")

    def test_host_5_stops_without_an_ssh_key(self) -> None:
        forced = f'no-pty,command="echo no" {self.public_key}'
        for content in (None, "", "# a comment\n", "ssh-ed25519 broken\n", forced):
            with self.subTest(content=content):
                KEYS.unlink(missing_ok=True)
                if content is not None:
                    KEYS.write_text(content)
                self.assert_nothing_changed(self.setup_script(), "no SSH key")

    def test_host_5_stops_if_sshd_would_ignore_the_key(self) -> None:
        for path in (KEYS, KEYS.parent):
            with self.subTest(path=path):
                mode = path.stat().st_mode
                path.chmod(mode | 0o022)
                self.assert_nothing_changed(self.setup_script(), "sshd ignores")
                path.chmod(mode)

    def test_host_5_with_sudo_the_key_of_that_user_counts(self) -> None:
        if not any(user.pw_name == "anna" for user in pwd.getpwall()):
            run("useradd", "--create-home", "anna")

        result = self.setup_script(env={"SUDO_USER": "anna"})

        self.assert_nothing_changed(result, "no SSH key for anna")

    def test_host_5_ubuntus_own_docker_stops_it_before_any_change(self) -> None:
        self.state(installed=["docker.io", "docker-compose-v2"])

        result = self.setup_script("yes")

        command = "apt-get remove docker.io docker-compose-v2"
        self.assert_nothing_changed(result, command)

    def test_host_5_a_match_block_that_allows_passwords_stops_it(self) -> None:
        config = SSHD_CONFIG.read_text()
        included = Path("/etc/ssh/extra-in-match")
        included.write_text("PasswordAuthentication yes\n")
        for extra in (
            "Match User anna\n  PasswordAuthentication yes\n",
            'match Address 10.0.0.0/8\n  passwordauthentication="yes"\n',
            "Match User anna\n  KbdInteractiveAuthentication yes # why\n",
            "Match User anna\n  Include extra-in-match\n",
            "Match all\n  PasswordAuthentication yes\n",
        ):
            for file in (SSHD_CONFIG, SSHD_EXTRA):
                with self.subTest(extra=extra, file=file):
                    before = config if file == SSHD_CONFIG else ""
                    file.write_text(before + extra)
                    result = self.setup_script("yes")
                    self.assert_nothing_changed(result, "'Match' block")
                    SSHD_CONFIG.write_text(config)
                    SSHD_EXTRA.unlink(missing_ok=True)

    def test_host_5_a_harmless_match_block_is_no_problem(self) -> None:
        SSHD_EXTRA.write_text(
            "# Match User anna\nMatch User anna\n  PasswordAuthentication no\n"
            "Match all\n  X11Forwarding no\n"
        )

        result = self.setup_script("no")

        self.assertIn("NOT closed", result.stdout)
        self.assertIn("no", self.password_login())


class WaitingForApt(Server):
    def test_host_5_waits_while_dpkg_is_locked(self) -> None:
        holder = hold(4, *DPKG_LOCKS)
        self.addCleanup(holder.wait)

        result = self.setup_script("no")

        self.assertIn("Waiting for Ubuntu's own updates", result.stdout)
        self.assertIn("NOT closed", result.stdout)  # it went on to the end

    def test_host_5_waits_while_the_package_lists_are_locked(self) -> None:
        self.state(real_update=True)
        holder = hold(4, LISTS_LOCK)
        self.addCleanup(holder.wait)

        result = self.setup_script("no")

        self.assertIn("Waiting for Ubuntu's own updates", result.stdout)
        self.assertIn("NOT closed", result.stdout)

    def test_host_5_gives_up_waiting_after_the_limit(self) -> None:
        holder = hold(40, *DPKG_LOCKS)
        self.addCleanup(holder.wait)
        self.addCleanup(holder.kill)

        result = self.setup_script("yes", env={"LOCK_WAIT_SECONDS": "3"})

        self.assertNotEqual(0, result.returncode)
        self.assertIn("still holds the lock", result.stdout)
        self.assertEqual([], self.calls("apt-get"))

    def test_host_5_an_error_of_apt_is_not_tried_again(self) -> None:
        self.state(apt_error="ufw")

        result = self.setup_script("yes")

        self.assertNotEqual(0, result.returncode)
        self.assertIn("Unable to locate package ufw", result.stdout)
        self.assertNotIn("Waiting", result.stdout)
        self.assertEqual(1, len(self.calls("apt-get")))


class SshOnlyWithKey(Server):
    def test_host_5_passwords_are_switched_off_also_against_the_provider(self) -> None:
        SSH_PROVIDER.write_text("PasswordAuthentication yes\n")
        self.assertIn("yes", self.password_login())

        self.setup_script("no")

        self.assertIn("no", self.password_login())
        self.assertTrue(self.calls("systemctl try-reload-or-restart ssh"))

    def test_host_5_says_so_if_passwords_cannot_be_switched_off(self) -> None:
        config = SSHD_CONFIG.read_text()
        SSHD_CONFIG.write_text(f"PasswordAuthentication yes\n{config}")

        result = self.setup_script("yes")

        self.assertNotEqual(0, result.returncode)
        self.assertIn("SSH was not changed", result.stdout)
        self.assertFalse(SSH_OURS.exists())
        self.assert_firewall_untouched()

    def test_host_5_a_broken_ssh_configuration_is_not_reloaded(self) -> None:
        SSH_PROVIDER.write_text("NoSuchSetting yes\n")

        result = self.setup_script("yes")

        self.assertNotEqual(0, result.returncode)
        self.assertFalse(SSH_OURS.exists())
        self.assertEqual([], self.calls("systemctl try-reload"))
        self.assert_firewall_untouched()


class Firewall(Server):
    def test_host_5_no_keeps_the_server_open(self) -> None:
        for answers in (("no",), ("",), ("Ja",), ()):  # (): no terminal
            with self.subTest(answers=answers):
                result = self.setup_script(*answers)

                self.assertEqual(1, result.returncode, result.stdout)
                self.assertIn("NOT closed", result.stdout)
                self.assert_firewall_untouched()

    def test_host_5_only_yes_closes_also_after_a_login(self) -> None:
        for answer in ("no", "", "Ja", "n"):
            with self.subTest(answer=answer):
                setup = self.start_setup()
                setup.wait_for(QUESTION)
                ssh_login(TAILSCALE_IPS[0])
                setup.type(answer)

                self.assertEqual(1, setup.end(), setup.text())
                self.assert_firewall_untouched()

    def test_host_5_a_login_of_the_server_to_itself_does_not_count(self) -> None:
        for client in (*TAILSCALE_IPS, "127.0.0.1", "::1", PUBLIC_IP):
            with self.subTest(client):
                setup = self.start_setup()
                setup.wait_for(QUESTION)
                ssh_login(TAILSCALE_IPS[0], client=client)
                setup.type("yes")
                setup.wait_for(QUESTION, times=2)

                self.assertEqual(1, setup.end(), setup.text())
                self.assert_firewall_untouched()

    def test_host_5_asks_again_if_the_firewall_is_off(self) -> None:
        # The rule is there, but the firewall is not on, or lets everything in.
        for active, incoming in ((False, "deny"), (True, "allow")):
            with self.subTest(active=active, incoming=incoming):
                rules = ["allow in on tailscale0"]
                self.state(active=active, incoming=incoming, rules=rules)

                result = self.setup_script("no")

                self.assertIn(QUESTION, result.stdout)
                self.assertEqual(1, result.returncode, result.stdout)

    def test_host_5_yes_stands_if_the_window_closes_right_after_it(self) -> None:
        master, terminal = os.openpty()
        process = subprocess.Popen(
            ["bash", str(REPO / "server/setup.sh")],
            stdin=terminal,
            stdout=terminal,
            stderr=terminal,
            start_new_session=True,
            # This terminal controls it: closing it sends SIGHUP.
            preexec_fn=lambda: fcntl.ioctl(0, termios.TIOCSCTTY, 0),
        )
        os.close(terminal)
        shown = b""
        while QUESTION.encode() not in shown:
            shown += os.read(master, 4096)
        ssh_login(TAILSCALE_IPS[0])
        (FAKE / "slow").touch()
        asked = len(self.calls("tailscale status"))
        os.write(master, b"yes\n")
        deadline = time.monotonic() + 30
        while len(self.calls("tailscale status")) == asked:  # now it checks
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.02)

        os.close(master)
        process.wait(timeout=30)

        self.assert_closed()

    def test_host_5_yes_alone_is_not_enough(self) -> None:
        result = self.setup_script("yes", "yes")

        self.assertEqual(1, result.returncode, result.stdout)
        self.assertIn("no login through Tailscale", result.stdout)
        self.assert_firewall_untouched()

    def test_host_5_a_login_at_the_public_address_does_not_count(self) -> None:
        setup = self.start_setup()
        setup.wait_for(QUESTION)
        ssh_login("203.0.113.7")
        setup.type("yes")
        setup.wait_for(QUESTION, times=2)

        self.assert_firewall_untouched()
        self.assertEqual(1, setup.end())
        self.assert_firewall_untouched()

    def test_host_5_a_login_of_an_earlier_run_does_not_count(self) -> None:
        PROOF.write_text(f"100.64.0.2 5 {TAILSCALE_IPS[0]} 22\n")

        result = self.setup_script("yes")

        self.assertIn("no login through Tailscale", result.stdout)
        self.assert_firewall_untouched()

    def test_host_2_closed_after_a_login_through_tailscale(self) -> None:
        for address in TAILSCALE_IPS:
            with self.subTest(address):
                self.state(active=False, incoming="allow", rules=["allow OpenSSH"])
                setup = self.start_setup()
                setup.wait_for(QUESTION)
                self.assertFalse(self.state()["active"])  # not before the answer
                ssh_login(address)
                setup.type("yes")

                self.assertEqual(0, setup.end(), setup.text())
                self.assert_closed()
                ufw = self.calls("ufw")
                # The way in is open before the rest is shut.
                self.assertLess(
                    ufw.index("ufw allow in on tailscale0"),
                    ufw.index("ufw --force enable"),
                )

    def test_host_5_a_second_run_changes_nothing_that_is_closed(self) -> None:
        self.state(active=True, incoming="deny", rules=["allow in on tailscale0"])

        result = self.setup_script()

        self.assertEqual(0, result.returncode, result.stdout)
        self.assertNotIn(QUESTION, result.stdout)
        self.assert_closed()
        self.assertEqual([], self.calls("ufw --force"))

    def test_host_5_a_second_run_asks_again_if_ssh_was_opened(self) -> None:
        rules = ["allow in on tailscale0", "allow 22/tcp"]
        self.state(active=True, incoming="deny", rules=rules)

        result = self.setup_script("no")

        self.assertIn(QUESTION, result.stdout)
        self.assertEqual(rules, self.state()["rules"])

    def test_host_2_says_so_if_other_rules_keep_it_open(self) -> None:
        self.state(rules=["limit 22/tcp"])
        setup = self.start_setup()
        setup.wait_for(QUESTION)
        ssh_login(TAILSCALE_IPS[0])
        setup.type("yes")

        self.assertEqual(1, setup.end(), setup.text())
        self.assertIn("NOT fully closed", setup.text())

    def test_host_5_not_enabled_if_the_way_through_tailscale_fails(self) -> None:
        self.state(ufw_fails="allow")
        setup = self.start_setup()
        setup.wait_for(QUESTION)
        ssh_login(TAILSCALE_IPS[0])
        setup.type("yes")

        self.assertNotEqual(0, setup.end(), setup.text())
        self.assertFalse(self.state()["active"])
        self.assertEqual([], self.calls("ufw --force"))

    def test_host_5_an_interrupted_run_can_be_run_again(self) -> None:
        for interruption in (signal.SIGINT, signal.SIGHUP, signal.SIGKILL):
            with self.subTest(interruption.name):
                setup = self.start_setup()
                setup.wait_for(QUESTION)
                os.killpg(setup.process.pid, interruption)  # also: the window closed
                setup.end()
                self.assert_firewall_untouched()

        setup = self.start_setup()
        setup.wait_for(QUESTION)
        ssh_login(TAILSCALE_IPS[0])
        setup.type("yes")
        self.assertEqual(0, setup.end(), setup.text())
        self.assert_closed()


class Setup(Server):
    def test_host_5_installs_and_starts_the_app(self) -> None:
        result = self.setup_script("no")

        self.assertEqual([f"FITNESS_TRACKER_HOST={NAME}"], env_lines())
        self.assertIn(f"https://{NAME}", result.stdout)
        self.assertEqual(["tailscale up --qr"], self.calls("tailscale up"))
        self.assertEqual(
            ["tailscale serve --bg http://127.0.0.1:8000"],
            self.calls("tailscale serve --"),
        )
        self.assertEqual([], self.calls("tailscale funnel"))
        self.assertTrue(self.calls("docker compose up --build --detach"))
        self.assertTrue(any("docker-compose-plugin" in x for x in self.calls()))

    def test_host_2_warns_while_a_funnel_makes_something_public(self) -> None:
        on = {f"{NAME}:8443": True}
        for config in ({"AllowFunnel": on}, {"Foreground": {"1": {"AllowFunnel": on}}}):
            with self.subTest(config=config):
                self.state(serve_config=config)

                result = self.setup_script("no")

                self.assertIn(f"PUBLIC on the internet: {NAME}:8443", result.stdout)
        self.state(serve_config={"AllowFunnel": {f"{NAME}:443": False}, "TCP": {}})
        self.assertNotIn("Funnel is on", self.setup_script("no").stdout)

    def test_host_4_docker_and_tailscale_start_with_the_server(self) -> None:
        self.setup_script("no")

        for service in ("docker", "tailscaled"):
            call = f"systemctl enable --now {service}"
            self.assertIn(call, self.calls("systemctl"))

    def test_host_5_a_second_run_loses_nothing(self) -> None:
        self.setup_script("no")
        with (REPO / ".env").open("a") as env:
            env.write("FITNESS_TRACKER_PORT=8000\n")
        (FAKE / "calls").unlink()

        result = self.setup_script("no")

        self.assertIn("NOT closed", result.stdout)
        self.assertEqual(
            ["FITNESS_TRACKER_PORT=8000", f"FITNESS_TRACKER_HOST={NAME}"], env_lines()
        )
        self.assertEqual([], self.calls("tailscale up"))
        # Nothing that could remove the volume with the data.
        for call in self.calls("docker"):
            self.assertNotRegex(call, r"\b(down|rm|volume|prune)\b")

    def test_host_5_stops_before_the_firewall_without_https(self) -> None:
        self.state(https=False)

        result = self.setup_script("yes")

        self.assertIn("HTTPS is not switched on", result.stdout)
        self.assertEqual([], self.calls("tailscale serve"))
        self.assert_firewall_untouched()

    def test_host_5_stops_before_the_firewall_if_the_app_does_not_answer(self) -> None:
        self.state(app_answers=False)

        result = self.setup_script("yes", env={"APP_WAIT_SECONDS": "2"})

        self.assertNotEqual(0, result.returncode)
        self.assertIn("does not answer", result.stdout)
        self.assert_firewall_untouched()

    def test_host_6_security_updates_with_restart_at_night(self) -> None:
        self.setup_script("no")

        # Read the configuration with the code of unattended-upgrades itself.
        script = (
            "import apt_pkg, runpy; apt_pkg.init();"
            "u = runpy.run_path('/usr/bin/unattended-upgrade');"
            "print(u['get_allowed_origins']());"
            "c = apt_pkg.config;"
            "print(c.find_b('Unattended-Upgrade::Automatic-Reboot'),"
            " c.find('Unattended-Upgrade::Automatic-Reboot-Time'),"
            " c.find('APT::Periodic::Unattended-Upgrade'))"
        )
        result = run("python3", "-c", script)
        self.assertEqual(0, result.returncode, result.stdout)
        self.assertIn("site=pkgs.tailscale.com", result.stdout)
        self.assertIn("site=download.docker.com", result.stdout)
        codename = run("bash", "-c", ". /etc/os-release; echo $VERSION_CODENAME")
        self.assertIn(f"a={codename.stdout.strip()}-security", result.stdout)
        self.assertIn("True 02:30 1", result.stdout)

    def test_host_6_docker_and_tailscale_update_without_questions(self) -> None:
        self.setup_script("no")

        # Asks unattended-upgrades itself: which packages it takes, and whether
        # it would leave one out because of a question about a file.
        script = """
import apt_pkg, runpy, types
apt_pkg.init()
u = runpy.run_path("/usr/bin/unattended-upgrade")
allowed = u["get_allowed_origins"]()
for site in ("download.docker.com", "pkgs.tailscale.com", "packages.example.com"):
    package = types.SimpleNamespace(
        site=site, origin="x", label="x", archive="x", codename="x",
        component="stable", trusted=True)
    print(site, u["is_allowed_origin"](package, allowed))
print("asks", u["dpkg_conffile_prompt"]())
print(apt_pkg.config.value_list("DPkg::Options"))
"""
        result = run("python3", "-c", script)

        self.assertEqual(0, result.returncode, result.stdout)
        self.assertIn("download.docker.com True", result.stdout)
        self.assertIn("pkgs.tailscale.com True", result.stdout)
        self.assertIn("packages.example.com False", result.stdout)
        self.assertIn("asks False", result.stdout)
        self.assertIn("'--force-confdef', '--force-confold'", result.stdout)

    def test_host_6_warns_while_the_access_to_tailscale_ends(self) -> None:
        self.state(key_expiry="2027-06-30T12:00:00Z")

        result = self.setup_script("", "no")  # Enter, after the warning

        self.assertIn("ends on 2027-06-30", result.stdout)
        self.assertIn("Disable key expiry", result.stdout)
        self.state(key_expiry=None)
        self.assertNotIn("Disable key expiry", self.setup_script("no").stdout)

    def test_host_19_installs_cosign_with_the_expected_checksum(self) -> None:
        self.setup_script("no")

        self.assertEqual(FAKE_COSIGN, COSIGN.read_text())
        self.assertEqual("755 0", rights(COSIGN))

    def test_host_19_a_wrong_download_of_cosign_is_not_installed(self) -> None:
        (REPO / "server/cosign.sha256").write_text("0" * 64 + "\n")

        result = self.setup_script("no")

        self.assertIn("wrong checksum", result.stdout)
        self.assertIn("no update gets installed", result.stdout)
        self.assertEqual([], list(COSIGN.parent.glob("*")))
        self.assertIn("NOT closed", result.stdout)  # the setup went on

    def test_host_22_an_interrupted_update_is_finished_by_itself(self) -> None:
        self.setup_script("no")

        self.assertIn(
            "systemctl enable --now fitness-tracker-nightly.timer"
            " fitness-tracker-recover.timer",
            self.calls("systemctl"),
        )
        service = RECOVER_SERVICE.read_text().splitlines()
        self.assertIn(
            "ExecStart=/usr/bin/python3 -B -m fitness_tracker.update recover", service
        )
        self.assertIn(f"WorkingDirectory={REPO}", service)
        self.assertIn("OnBootSec=1min", RECOVER_TIMER.read_text().splitlines())
        verify = run("systemd-analyze", "verify", str(RECOVER_TIMER))
        self.assertEqual(0, verify.returncode, verify.stdout)
        self.assertNotIn("fitness-tracker", verify.stdout)
        # Without an interrupted update it does nothing.
        (FAKE / "calls").unlink()
        command = ("python3", "-B", "-m", "fitness_tracker.update", "recover")
        result = subprocess.run(command, cwd=REPO, capture_output=True, text=True)
        self.assertEqual((0, ""), (result.returncode, result.stdout))
        self.assertEqual([], self.calls())

    def test_host_18_a_second_run_does_not_build_over_a_published_version(
        self,
    ) -> None:
        """A build from the code could be older than what a night has installed."""
        self.setup_script("no")
        with (REPO / ".env").open("a") as env:
            env.write("FITNESS_TRACKER_IMAGE=fitness-tracker:id-abc\n")
        (FAKE / "calls").unlink()

        self.setup_script("no")

        self.assertEqual(
            ["docker compose up --detach --no-build"], self.calls("docker compose")
        )
        self.assertIn("FITNESS_TRACKER_IMAGE=fitness-tracker:id-abc", env_lines())

    def test_host_8_the_journal_is_limited(self) -> None:
        self.setup_script("no")

        self.assertEqual("[Journal]\nSystemMaxUse=200M\n", JOURNAL_CONFIG.read_text())


def env_lines() -> list[str]:
    return (REPO / ".env").read_text().splitlines()


class Update(Server):
    """HOST-7 and HOST-20, with a real repository in place of GitHub."""

    def setUp(self) -> None:
        super().setUp()
        self.github = Path(tempfile.mkdtemp())
        (REPO / ".gitignore").write_text(".env\n")
        git(REPO, "init", "-q", "-b", "main")
        git(REPO, "add", ".")
        git(REPO, "commit", "-q", "-m", "first")
        git(self.github, "init", "-q", "--bare", "-b", "main")
        git(REPO, "remote", "add", "origin", str(self.github))
        git(REPO, "push", "-q", "origin", "main")
        (REPO / ".env").write_text(f"FITNESS_TRACKER_HOST={NAME}\n")
        # A newer version on GitHub, also of the scripts.
        other = Path(tempfile.mkdtemp())
        git(other, "clone", "-q", str(self.github), ".")
        with (other / "server/common.sh").open("a") as common:
            common.write('echo "these are the new scripts"\n')
        (other / "new").write_text("new")
        git(other, "add", ".")
        git(other, "commit", "-q", "-m", "second")
        git(other, "push", "-q", "origin", "main")
        # The app answers, as the command checks at its end.
        self.app = FakeApp()
        self.addCleanup(self.app.server_close)
        self.addCleanup(self.app.shutdown)

    def update(self, **env: str) -> subprocess.CompletedProcess[str]:
        port = str(self.app.server_address[1])
        env = {"APP_WAIT_SECONDS": "2", "FITNESS_TRACKER_PORT": port, **env}
        return run("bash", str(REPO / "server/update.sh"), env=env)

    def pulls(self) -> list[str]:
        """Also the questions for the newest digest."""
        found = self.calls("docker")
        return [x for x in found if " pull " in x or "imagetools" in x]

    def test_host_20_the_newest_scripts_and_the_published_image(self) -> None:
        result = self.update()

        self.assertEqual(0, result.returncode, result.stdout)
        self.assertEqual("second", git(REPO, "log", "-1", "--format=%s"))
        self.assertIn("these are the new scripts", result.stdout)
        image = "ghcr.io/moerwald/fitness-tracker"
        # The tag only to ask for the newest digest, then only that (HOST-19).
        asked = (
            "docker buildx imagetools inspect --format {{.Manifest.Digest}}"
            f" {image}:latest"
        )
        by_digest = f"docker pull {image}@sha256:{'b' * 64}"
        self.assertEqual([asked, by_digest], self.pulls())
        self.assertTrue((REPO / ".env").exists())
        for call in self.calls("docker"):
            self.assertNotRegex(
                call, r"\bdown\b|volume (rm|prune)|compose build|--build "
            )
        # The server files of an existing server get what part 3 needs.
        self.assertEqual(REPO / "server/update.sh", VERSION_COMMAND.resolve())
        self.assertTrue(RECOVER_TIMER.exists())
        self.assertTrue(COSIGN.exists())
        # What the app of this server was built from, before the code moved.
        self.assertEqual("1\n", (UPDATE_STATE / "built").read_text())
        self.assertIn("NO BACKUP is configured", result.stdout)

    def test_host_20_an_unreachable_registry_changes_nothing(self) -> None:
        self.state(registry=False)

        result = self.update()

        self.assertNotEqual(0, result.returncode)
        self.assertIn("Nothing changed, the app keeps running", result.stdout)
        self.assertEqual([], self.calls("docker compose stop"))

    def test_host_20_a_failed_backup_stops_the_update(self) -> None:
        values = dict.fromkeys(
            ("daily_bucket", "monthly_bucket", "key_id", "application_key"), "x"
        )
        nothing = "http://127.0.0.1:1"
        values |= {"endpoint": nothing, "public_key": "age1x"}
        BACKUP_CONFIG.parent.mkdir(exist_ok=True)
        BACKUP_CONFIG.write_text(json.dumps(values))

        result = self.update(BACKUP_WAIT_FACTOR="0.01")

        self.assertNotEqual(0, result.returncode)
        self.assertIn("nothing was installed", result.stdout)
        self.assertEqual([], self.pulls())

    def test_host_22_a_failed_backup_with_a_pending_update_says_so(self) -> None:
        values = dict.fromkeys(
            ("daily_bucket", "monthly_bucket", "key_id", "application_key"), "x"
        )
        values |= {"endpoint": "http://127.0.0.1:1", "public_key": "age1x"}
        BACKUP_CONFIG.parent.mkdir(exist_ok=True)
        BACKUP_CONFIG.write_text(json.dumps(values))
        pending_update()
        self.state(compose_fails=True)

        result = self.update(BACKUP_WAIT_FACTOR="0.01")

        self.assertNotEqual(0, result.returncode)
        self.assertIn("the app may be stopped", result.stdout.lower())
        self.assertNotIn("keeps running", result.stdout.partition("STOPPED:")[2])

    def test_host_21_the_files_do_not_change_under_a_running_update(self) -> None:
        holder = hold_flock(6, "/run/fitness-tracker.lock")
        self.addCleanup(holder.wait)
        command = subprocess.Popen(
            ["bash", str(REPO / "server/update.sh")],
            env={**os.environ, "APP_WAIT_SECONDS": "2"},
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self.addCleanup(command.wait)
        time.sleep(3)

        self.assertEqual("first", git(REPO, "log", "-1", "--format=%s"))
        command.wait(60)
        self.assertEqual("second", git(REPO, "log", "-1", "--format=%s"))

    def test_host_21_the_night_changes_no_server_file(self) -> None:
        self.setup_script("no")
        head = git(REPO, "rev-parse", "HEAD")
        compose = (REPO / "compose.yaml").read_text()
        units = [path.read_text() for path in (SERVICE, TIMER, RECOVER_SERVICE)]
        backup_of(FAKE / "database", self)

        run(str(REPO / "server/nightly.sh"))

        self.assertEqual(head, git(REPO, "rev-parse", "HEAD"))
        self.assertEqual("", git(REPO, "status", "--porcelain"))
        self.assertEqual(compose, (REPO / "compose.yaml").read_text())
        after = [path.read_text() for path in (SERVICE, TIMER, RECOVER_SERVICE)]
        self.assertEqual(units, after)

    def test_host_7_without_the_code_nothing_happens(self) -> None:
        shutil.rmtree(self.github)

        result = self.update()

        self.assertNotEqual(0, result.returncode)
        self.assertIn("Could not get the code", result.stdout)
        self.assertIn("Nothing changed", result.stdout)
        self.assertEqual([], self.calls("docker"))

    def assert_update_refused(self, reason: str) -> None:
        head = git(REPO, "rev-parse", "HEAD")

        result = self.update()

        self.assertNotEqual(0, result.returncode, result.stdout)
        self.assertIn(reason, result.stdout)
        self.assertIn("Nothing changed", result.stdout)
        self.assertEqual(head, git(REPO, "rev-parse", "HEAD"))
        self.assertEqual([], self.calls("docker"))

    def test_host_7_stops_at_a_file_that_was_changed_here(self) -> None:
        compose = REPO / "compose.yaml"
        changed = compose.read_text() + "# mine\n"
        for staged in (False, True):
            with self.subTest(staged=staged):
                compose.write_text(changed)
                if staged:
                    git(REPO, "add", "compose.yaml")

                self.assert_update_refused("were changed here")

                self.assertEqual(changed, compose.read_text())

    def test_host_7_stops_at_commits_that_are_not_in_main(self) -> None:
        (REPO / "mine").write_text("mine")
        git(REPO, "add", "mine")
        git(REPO, "commit", "-q", "-m", "mine")
        self.assert_update_refused("not in origin/main")
        # Also on the local main, while something else is checked out.
        git(REPO, "checkout", "-q", "--detach", "HEAD~1")
        self.assert_update_refused("not in origin/main")
        self.assertEqual("mine", git(REPO, "log", "-1", "--format=%s", "main"))

    def test_host_7_says_so_if_a_file_is_in_the_way(self) -> None:
        (REPO / "new").write_text("mine")

        self.assert_update_refused("Could not switch")

        self.assertEqual("mine", (REPO / "new").read_text())


def backup_of(database: Path, test: Server) -> None:
    """A configured backup, to a storage and message service in this container."""
    service = StorageAndMessages()
    test.addCleanup(service.server_close)
    test.addCleanup(service.shutdown)
    script = (
        "import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]);"
        "from fitness_tracker import db; db.migrate(Path(sys.argv[2]))"
    )
    run("python3", "-B", "-c", script, str(REPO), str(database))
    folder = Path(tempfile.mkdtemp())
    run("age-keygen", "-o", str(folder / "key"))
    public = run("age-keygen", "-y", str(folder / "key")).stdout.strip()
    BACKUP_CONFIG.parent.mkdir(exist_ok=True)
    BACKUP_CONFIG.write_text(
        json.dumps(
            {
                "endpoint": service.url,
                "daily_bucket": "daily",
                "monthly_bucket": "monthly",
                "key_id": "id",
                "application_key": os.urandom(20).hex(),
                "public_key": public,
                "ping_url": f"{service.url}/ping/backup",
            }
        )
    )


class FakeApp(http.server.ThreadingHTTPServer):
    """Answers as a working app without a password does."""

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), FakeAppAnswer)
        threading.Thread(target=self.serve_forever, daemon=True).start()


class FakeAppAnswer(http.server.BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        page = self.path == "/"
        self.send_response(200 if page else 401)
        self.end_headers()
        text = "<title>Fitness-Tracker</title>" if page else '{"password_missing":true}'
        self.wfile.write(text.encode())

    def log_message(self, format: str, *args: object) -> None:
        pass


class StorageAndMessages(http.server.ThreadingHTTPServer):
    """Takes uploads, says that they are locked, and notes the pings."""

    def __init__(self, port: int = 0) -> None:
        self.files: list[tuple[str, str, bytes]] = []
        self.pings: list[str] = []
        self.texts: list[str] = []  # what came with a ping
        super().__init__(("127.0.0.1", port), StorageAnswer)
        self.url = f"http://127.0.0.1:{self.server_address[1]}"
        threading.Thread(target=self.serve_forever, daemon=True).start()


class StorageAnswer(http.server.BaseHTTPRequestHandler):
    server: StorageAndMessages

    def answer(self, text: str, **headers: str) -> None:
        self.send_response(200)
        for name, value in headers.items():
            self.send_header(name.replace("_", "-"), value)
        self.end_headers()
        self.wfile.write(text.encode())

    def do_POST(self) -> None:
        text = self.rfile.read(int(self.headers["content-length"]))
        self.server.pings.append(self.path)
        self.server.texts.append(text.decode())
        self.answer("OK")

    def do_PUT(self) -> None:
        bucket, name = self.path.split("?")[0].strip("/").split("/", 1)
        data = self.rfile.read(int(self.headers["content-length"]))
        self.server.files.append((bucket, name, data))
        self.answer("", x_amz_version_id=str(len(self.server.files)))

    def do_GET(self) -> None:
        path, _, query = self.path.partition("?")
        if path.startswith("/ping"):
            self.server.pings.append(path)
            self.answer("OK")
        elif "retention=" in query:
            until = "<RetainUntilDate>2999-01-01T00:00:00Z</RetainUntilDate>"
            self.answer(f"<Retention>{until}</Retention>")
        elif "versionId=" in query:
            number = int(query.partition("versionId=")[2])
            self.send_response(200)
            self.end_headers()
            self.wfile.write(self.server.files[number - 1][2])
        else:
            entries = "".join(
                f"<Version><Key>{escape(name)}</Key><VersionId>{number}</VersionId>"
                f"<Size>{len(data)}</Size>"
                "<LastModified>2027-01-01T00:00:00.000Z</LastModified></Version>"
                for number, (bucket, name, data) in enumerate(self.server.files, 1)
                if f"/{bucket}" == path
            )
            self.answer(f"<ListVersionsResult>{entries}</ListVersionsResult>")

    def log_message(self, format: str, *args: object) -> None:
        pass


def in_terminal(command: list[str], dialog: list[tuple[str, str]]) -> tuple[int, str]:
    """Types each answer when its question is shown."""
    master, terminal = os.openpty()
    process = subprocess.Popen(
        command,
        stdin=terminal,
        stdout=terminal,
        stderr=terminal,
        start_new_session=True,
        preexec_fn=lambda: fcntl.ioctl(0, termios.TIOCSCTTY, 0),
    )
    os.close(terminal)
    shown, seen = b"", 0
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if select.select([master], [], [], 0.05)[0]:
            try:
                piece = os.read(master, 4096)
            except OSError:
                break
            if not piece:
                break
            shown += piece
        elif process.poll() is not None:
            break
        if dialog and (at := shown.find(dialog[0][0].encode(), seen)) >= 0:
            seen = at + 1
            time.sleep(0.2)  # until the echo is off
            os.write(master, f"{dialog.pop(0)[1]}\n".encode())
    code = process.wait(timeout=30)
    os.close(master)
    return code, shown.decode(errors="replace")


class Backup(Server):
    def setUp(self) -> None:
        super().setUp()
        self.service = StorageAndMessages()
        self.addCleanup(self.service.server_close)
        self.addCleanup(self.service.shutdown)
        script = (
            "import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]);"
            "from fitness_tracker import db; db.migrate(Path(sys.argv[2]));\n"
            "with db.connect(Path(sys.argv[2])) as conn:\n"
            "    conn.execute(\"INSERT INTO body_weight VALUES (1, '2027-01-01', 80)\")"
        )
        database = str(FAKE / "database")
        result = run("python3", "-B", "-c", script, str(REPO), database)
        self.assertEqual(0, result.returncode, result.stdout)
        folder = Path(tempfile.mkdtemp())
        run("age-keygen", "-o", str(folder / "key"))
        lines = (folder / "key").read_text().splitlines()
        self.identity = lines[-1]
        self.recipient = run("age-keygen", "-y", str(folder / "key")).stdout.strip()
        # Made for this run, and typed without being shown.
        self.storage_key = os.urandom(20).hex()
        self.ping = f"/ping/{os.urandom(8).hex()}"
        self.update_ping = f"/ping/{os.urandom(8).hex()}"

    def answers(self, **changes: str) -> list[tuple[str, str]]:
        values = {
            "Endpoint": self.service.url,
            "Bucket for the daily": "daily",
            "Bucket for the monthly": "monthly",
            "ID of the storage key": "keyid",
            "Storage key (": self.storage_key,
            "Public key": self.recipient,
            "Ping address": self.service.url + self.ping,
            "'failed'": f"{self.service.url}{self.ping}/fail",
            "Second ping address": self.service.url + self.update_ping,
            "'failed', update": f"{self.service.url}{self.update_ping}/fail",
        }
        names = {"endpoint": "Endpoint", "public_key": "Public key"}
        values.update({names[name]: value for name, value in changes.items()})
        return list(values.items())

    def setup_with_backup(self, **changes: str) -> tuple[int, str]:
        dialog = [(QUESTION, "no"), ("Set up the backup now?", "yes")]
        command = ["bash", str(REPO / "server/setup.sh")]
        return in_terminal(command, dialog + self.answers(**changes))

    def test_host_12_setup_asks_and_makes_one_backup_and_one_ping(self) -> None:
        code, output = self.setup_with_backup()

        self.assertIn("The backup is done.", output)
        self.assertEqual(1, code, output)  # the firewall was left open
        self.assertEqual([self.ping], self.service.pings)
        buckets = [bucket for bucket, _, _ in self.service.files]
        self.assertEqual(["daily", "monthly"], buckets)
        data = self.service.files[0][2]
        self.assertTrue(data.startswith(b"age-encryption.org/v1"))
        self.assertNotIn(b"SQLite", data)
        # Without being shown, and in a file that only root can read.
        self.assertNotIn(self.storage_key, output)
        self.assertNotIn(self.ping, output)
        self.assertEqual("600 0", rights(BACKUP_CONFIG))
        self.assertEqual("700 0", rights(BACKUP_CONFIG.parent))
        self.assertIn(self.storage_key, BACKUP_CONFIG.read_text())
        for call in self.calls():
            self.assertNotIn(self.storage_key, call)
            self.assertNotIn(self.ping, call)
        # Not in a container of its own, whose output Docker would write to a log.
        [snapshot] = [x for x in self.calls("docker") if "snapshot" in x]
        self.assertIn("docker compose exec -T app", snapshot)
        self.assertEqual("", git_ignored_files())

    def test_host_12_a_second_run_keeps_the_settings_and_backs_up(self) -> None:
        self.setup_with_backup()
        before = BACKUP_CONFIG.read_text()

        result = self.setup_script("no")

        self.assertNotIn("Set up the backup now?", result.stdout)
        self.assertIn("The backup is done.", result.stdout)
        self.assertNotIn("NO BACKUP", result.stdout)
        self.assertEqual(before, BACKUP_CONFIG.read_text())
        self.assertEqual(2, len(self.service.pings))

    def test_host_12_an_existing_server_gets_the_backup(self) -> None:
        """A server of part 1: set up, closed, without anything of the backup."""
        self.state(active=True, incoming="deny", rules=["allow in on tailscale0"])
        dialog = [("Set up the backup now?", "yes")]

        code, output = in_terminal(
            ["bash", str(REPO / "server/setup.sh")], dialog + self.answers()
        )

        self.assertEqual(0, code, output)
        self.assertIn("The backup is done.", output)
        self.assertTrue(TIMER.exists())

    def test_host_12_without_a_backup_the_server_works_and_says_so(self) -> None:
        for answer in ("no", ""):
            result = self.setup_script("no", answer)

            self.assertIn("WARNING: NO BACKUP is configured", result.stdout)
            self.assertFalse(BACKUP_CONFIG.exists())
        night = run(str(REPO / "server/nightly.sh"))

        self.assertNotEqual(0, night.returncode)
        self.assertIn("NO BACKUP is configured", night.stdout)
        self.assertEqual([], [x for x in self.calls("docker") if "snapshot" in x])

    def test_host_12_the_nightly_job_and_the_commands_are_installed(self) -> None:
        self.setup_script("no")

        self.assertIn(
            "systemctl enable --now fitness-tracker-nightly.timer"
            " fitness-tracker-recover.timer",
            self.calls(),
        )
        self.assertIn("systemctl daemon-reload", self.calls())
        # The program that encrypts (HOST-13) is installed.
        installed = " ".join(self.calls("apt-get install")).split()
        self.assertIn("age", installed)
        self.assertIn(f"ExecStart={REPO}/server/nightly.sh", SERVICE.read_text())
        for limit in (
            "UMask=0077",
            "LimitCORE=0",
            "PrivateTmp=yes",
            "NoNewPrivileges=yes",
            "MemoryMax=512M",
            "MemorySwapMax=0",
        ):
            self.assertIn(limit, SERVICE.read_text().splitlines())
        # systemd itself reads the files.
        verify = run("systemd-analyze", "verify", str(SERVICE), str(TIMER))
        self.assertEqual(0, verify.returncode, verify.stdout)
        self.assertNotIn("fitness-tracker", verify.stdout)
        timer = TIMER.read_text()
        self.assertIn("Persistent=true", timer)
        [when] = [x for x in timer.splitlines() if x.startswith("OnCalendar=")]
        calendar = run("systemd-analyze", "calendar", when.removeprefix("OnCalendar="))
        self.assertIn("01:15:00 UTC", calendar.stdout)
        for command in (BACKUP_COMMAND, RESTORE_COMMAND):
            self.assertEqual(REPO / "server/backup.sh", command.resolve())

    def test_host_12_the_command_and_the_night_make_a_backup(self) -> None:
        self.setup_with_backup()

        night = str(REPO / "server/nightly.sh")
        for command, pings in (
            (str(BACKUP_COMMAND), [self.ping]),
            (night, [self.ping, self.update_ping]),  # the update has its own
        ):
            self.service.files.clear()
            self.service.pings.clear()
            result = run(command)

            self.assertEqual(0, result.returncode, result.stdout)
            self.assertEqual("daily", self.service.files[0][0])
            self.assertEqual(pings, self.service.pings)

    def test_host_12_a_database_that_is_not_sound_is_not_sent(self) -> None:
        self.setup_with_backup()
        self.service.files.clear()
        self.service.pings.clear()
        database = FAKE / "database"
        database.write_bytes(database.read_bytes()[:5000])

        result = run(str(BACKUP_COMMAND))

        self.assertNotEqual(0, result.returncode, result.stdout)
        self.assertEqual([], self.service.files)
        self.assertEqual([f"{self.ping}/fail"], self.service.pings)

    def test_host_16_restore_lists_asks_and_sends_into_the_app(self) -> None:
        self.setup_with_backup()
        dialog = [
            ("Number of the backup", "1"),
            ("Secret key of the backups", self.identity),
            ("[yes/no]", "yes"),
        ]

        code, output = in_terminal([str(RESTORE_COMMAND)], dialog)

        self.assertEqual(0, code, output)
        self.assertIn("daily", output)
        self.assertNotIn(self.identity, output)
        [replace] = [x for x in self.calls("docker compose run") if "replace" in x]
        self.assertNotIn("AGE-SECRET", replace)
        # The secret key is in no file of the server.
        found = run("grep", "-rlF", self.identity, "/etc", "/opt", "/var", "/root")
        self.assertEqual("", found.stdout)

    def test_host_23_setup_asks_for_a_second_ping_address(self) -> None:
        _, output = self.setup_with_backup()

        config = json.loads(BACKUP_CONFIG.read_text())
        self.assertEqual(self.service.url + self.update_ping, config["update_ping_url"])
        self.assertNotIn(self.update_ping, output)  # typed without being shown
        for call in self.calls():
            self.assertNotIn(self.update_ping, call)

    def test_host_23_the_night_sends_its_own_ok_for_the_update(self) -> None:
        self.setup_with_backup()
        self.service.pings.clear()

        night = run(str(REPO / "server/nightly.sh"))

        self.assertEqual(0, night.returncode, night.stdout)
        self.assertEqual([self.ping, self.update_ping], self.service.pings)
        self.assertNotIn(self.update_ping, night.stdout)

    def test_host_23_a_server_without_a_second_address_works_and_says_so(
        self,
    ) -> None:
        self.setup_with_backup()
        config = json.loads(BACKUP_CONFIG.read_text())
        del config["update_ping_url"], config["update_fail_url"]  # as from part 2
        BACKUP_CONFIG.write_text(json.dumps(config))
        self.service.pings.clear()

        night = run(str(REPO / "server/nightly.sh"))

        self.assertEqual(0, night.returncode, night.stdout)
        self.assertEqual([self.ping], self.service.pings)
        self.assertIn("no second ping address", night.stdout)

    def test_host_19_the_update_comes_after_the_backup(self) -> None:
        self.setup_with_backup()
        (FAKE / "calls").unlink()

        run(str(REPO / "server/nightly.sh"))

        calls = self.calls("docker")
        [snapshot] = [n for n, x in enumerate(calls) if "snapshot" in x]
        [pull] = [n for n, x in enumerate(calls) if x.endswith(":latest")]
        self.assertLess(snapshot, pull)

    def test_host_19_no_backup_no_update(self) -> None:
        self.setup_with_backup()
        (FAKE / "database").write_bytes(b"damaged")
        (FAKE / "calls").unlink()

        night = run(str(REPO / "server/nightly.sh"))

        self.assertNotEqual(0, night.returncode)
        self.assertIn("No backup, so no update", night.stdout)
        self.assertEqual([], self.calls("docker pull"))

    def test_host_22_no_restore_and_no_setup_while_an_update_is_pending(
        self,
    ) -> None:
        """It would later put older data over what they bring."""
        self.setup_with_backup()
        pending_update()
        self.state(compose_fails=True)  # so that "recover" cannot finish it
        (FAKE / "calls").unlink()

        dialog = [("Number of the backup", "")]  # never shown, if all is well
        code, output = in_terminal([str(RESTORE_COMMAND)], dialog)
        setup = self.setup_script("no")

        self.assertNotEqual(0, code, output)
        self.assertIn("An update is not finished", output)
        self.assertNotEqual(0, setup.returncode)
        self.assertIn("An update is not finished", setup.stdout)
        self.assertEqual([], [x for x in self.calls("docker") if "up --" in x])

    def test_host_20_a_new_env_file_of_the_setup_is_readable(self) -> None:
        command = f"umask 077; exec bash {REPO}/server/setup.sh"

        run("bash", "-c", command, stdin="no\n")

        self.assertEqual("644 0", rights(REPO / ".env"))

    def test_host_22_a_restore_waits_for_a_running_update(self) -> None:
        self.setup_with_backup()
        holder = hold_flock(3, "/run/fitness-tracker.lock")
        self.addCleanup(holder.wait)
        started = time.monotonic()

        code, output = in_terminal(
            [str(RESTORE_COMMAND)], [("Number of the backup", "")]
        )

        self.assertGreater(time.monotonic() - started, 2, output)
        self.assertIn("Nothing changed", output)

    def test_host_13_setup_refuses_the_secret_key(self) -> None:
        code, output = self.setup_with_backup(public_key=self.identity)

        self.assertEqual(1, code, output)
        self.assertIn("SECRET key", output)
        self.assertFalse(BACKUP_CONFIG.exists())
        self.assertEqual([], self.service.files)
        self.assertIn("WARNING: NO BACKUP is configured", output)

    def test_host_15_a_first_backup_that_fails_is_said_and_the_rest_stays(
        self,
    ) -> None:
        self.state(active=True, incoming="deny", rules=["allow in on tailscale0"])
        dialog = [("Set up the backup now?", "yes")]
        dialog += self.answers(endpoint="http://127.0.0.1:1")

        code, output = in_terminal(
            ["env", "BACKUP_WAIT_FACTOR=0.01", "bash", str(REPO / "server/setup.sh")],
            dialog,
        )

        self.assertEqual(1, code, output)
        self.assertIn("The backup FAILED", output)
        self.assertEqual([f"{self.ping}/fail"], self.service.pings)
        # How to go on, at the end of the output.
        end = output.partition("THE BACKUP DOES NOT WORK YET")[2]
        self.assertIn("fitness-tracker-backup configure", end)
        self.assertTrue(TIMER.exists())
        self.assertTrue(self.calls("docker compose up --build --detach"))


def rights(path: Path) -> str:
    status = path.stat()
    return f"{status.st_mode & 0o777:o} {status.st_uid}"


def git_ignored_files() -> str:
    """Compiled Python in the code folder, which the commands must not write."""
    return " ".join(str(x) for x in REPO.rglob("*.pyc"))


if __name__ == "__main__":
    if not Path("/.dockerenv").exists():
        sys.exit(f"These tests change the system. Run them in a container:\n{__doc__}")
    unittest.main(verbosity=2)
