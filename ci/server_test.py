"""Tests the scripts of a server (specification 0007), above all that nobody gets
locked out. They change the system, so they run only in a throwaway container:

    docker build -t server-test -f ci/server_test.Dockerfile ci
    docker run --rm --network none -v "$PWD:/repo:ro" server-test \\
        python3 /repo/ci/server_test.py

Bash, sshd, ssh-keygen, git and apt's configuration are real. Docker, Tailscale,
the firewall, systemd, apt-get and curl are fakes that note what they are asked.
"""

import json
import os
import pwd
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any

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
QUESTION = "Close the server for the internet? [yes/no]"
COMMANDS = ("apt-get", "curl", "docker", "ip", "systemctl", "tailscale", "ufw")

# One program for all fake commands.
FAKE_PROGRAM = f"""#!/usr/bin/python3
import json, sys
from pathlib import Path

fake = Path("{FAKE}")
name, args = Path(sys.argv[0]).name, sys.argv[1:]
with (fake / "calls").open("a") as calls:
    calls.write(" ".join([name, *args]) + "\\n")
state = json.loads((fake / "state.json").read_text())

def save():
    (fake / "state.json").write_text(json.dumps(state))

if name == "curl":
    if "--output" in args:
        Path(args[args.index("--output") + 1]).write_text("downloaded")
    else:
        env = Path("{REPO}/.env").read_text().splitlines()
        asked = args[args.index("--header") + 1].removeprefix("Host: ")
        if not state["app_answers"] or "FITNESS_TRACKER_HOST=" + asked not in env:
            sys.exit(22)
        print("<title>Fitness-Tracker</title>")
elif name == "docker":
    if args[:2] == ["compose", "build"] and state["build_fails"]:
        sys.exit(1)
elif name == "tailscale":
    if args[:2] == ["status", "--json"]:
        running = state["tailscale"] == "Running"
        self = {{"DNSName": state["name"] + ".", "TailscaleIPs": {TAILSCALE_IPS!r}}}
        if state["key_expiry"]:
            self["KeyExpiry"] = state["key_expiry"]
        print(json.dumps({{
            "BackendState": state["tailscale"],
            "Self": self if running else {{}},
            "CertDomains": [state["name"]] if state["https"] else None,
        }}))
    elif args == ["up"]:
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
            build_fails=False,
            active=False,
            incoming="allow",
            rules=[],
        )
        (BIN / "fake").write_text(FAKE_PROGRAM)
        (BIN / "fake").chmod(0o755)
        for name in COMMANDS:
            (BIN / name).unlink(missing_ok=True)
            (BIN / name).symlink_to(BIN / "fake")
        shutil.copytree(SOURCE / "server", REPO / "server")
        shutil.copy(SOURCE / "compose.yaml", REPO)
        for file in (SSH_OURS, SSH_PROVIDER, APT_CONFIG, JOURNAL_CONFIG, PROOF):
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


def ssh_login(server_address: str) -> None:
    """The user logs in at this address of the server and runs the command."""
    connection = f"100.64.0.2 50000 {server_address} 22"
    command = "/usr/local/bin/fitness-tracker-ssh-test"
    result = run(command, env={"SSH_CONNECTION": connection})
    assert result.returncode == 0, result.stdout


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
        self.assertEqual(["tailscale up"], self.calls("tailscale up"))
        self.assertEqual(
            ["tailscale serve --bg http://127.0.0.1:8000"],
            self.calls("tailscale serve"),
        )
        self.assertEqual([], self.calls("tailscale funnel"))
        self.assertTrue(self.calls("docker compose up --build --detach"))
        self.assertTrue(any("docker-compose-plugin" in x for x in self.calls()))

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
        self.assertIn("a=resolute-security", result.stdout)
        self.assertIn("True 02:30 1", result.stdout)

    def test_host_6_warns_while_the_access_to_tailscale_ends(self) -> None:
        self.state(key_expiry="2027-06-30T12:00:00Z")

        result = self.setup_script("", "no")  # Enter, after the warning

        self.assertIn("ends on 2027-06-30", result.stdout)
        self.assertIn("Disable key expiry", result.stdout)
        self.state(key_expiry=None)
        self.assertNotIn("Disable key expiry", self.setup_script("no").stdout)

    def test_host_8_the_journal_is_limited(self) -> None:
        self.setup_script("no")

        self.assertEqual("[Journal]\nSystemMaxUse=200M\n", JOURNAL_CONFIG.read_text())


def env_lines() -> list[str]:
    return (REPO / ".env").read_text().splitlines()


class Update(Server):
    """HOST-7, with a real repository in place of GitHub."""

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
        # A newer version on GitHub.
        other = Path(tempfile.mkdtemp())
        git(other, "clone", "-q", str(self.github), ".")
        (other / "new").write_text("new")
        git(other, "add", "new")
        git(other, "commit", "-q", "-m", "second")
        git(other, "push", "-q", "origin", "main")

    def update(self) -> subprocess.CompletedProcess[str]:
        return run(
            "bash", str(REPO / "server/update.sh"), env={"APP_WAIT_SECONDS": "2"}
        )

    def test_host_7_runs_the_newest_main_and_keeps_the_data(self) -> None:
        result = self.update()

        self.assertEqual(0, result.returncode, result.stdout)
        self.assertEqual("second", git(REPO, "log", "-1", "--format=%s"))
        docker = self.calls("docker")
        self.assertLess(
            docker.index("docker compose build --pull --no-cache"),
            docker.index("docker compose up --detach"),
        )
        self.assertTrue((REPO / ".env").exists())
        for call in docker:
            self.assertNotRegex(call, r"\b(down|rm|volume)\b")

    def test_host_7_a_failed_build_keeps_the_old_version_running(self) -> None:
        self.state(build_fails=True)

        result = self.update()

        self.assertNotEqual(0, result.returncode)
        self.assertIn("OLD version keeps running", result.stdout)
        self.assertEqual(
            ["docker compose build --pull --no-cache"], self.calls("docker")
        )

    def test_host_7_without_the_code_nothing_happens(self) -> None:
        shutil.rmtree(self.github)

        result = self.update()

        self.assertNotEqual(0, result.returncode)
        self.assertIn("Nothing changed", result.stdout)
        self.assertEqual([], self.calls("docker"))

    def test_host_7_says_so_if_the_new_version_does_not_answer(self) -> None:
        self.state(app_answers=False)

        result = self.update()

        self.assertNotEqual(0, result.returncode)
        self.assertIn("new version does not answer", result.stdout)
        self.assertNotIn("Updated.", result.stdout)


if __name__ == "__main__":
    if not Path("/.dockerenv").exists():
        sys.exit(f"These tests change the system. Run them in a container:\n{__doc__}")
    unittest.main(verbosity=2)
