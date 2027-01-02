"""The backup of the database (specification 0007, part 2, ADR 0009).

    python3 -m fitness_tracker.backup now         # one backup, at once
    python3 -m fitness_tracker.backup list        # what the storage holds
    python3 -m fitness_tracker.backup restore     # put one back
    python3 -m fitness_tracker.backup configure   # storage, public key, ping

With --docker the app is the one of compose.yaml, otherwise the database file of
this computer (uv). On a server, fitness-tracker-backup and
fitness-tracker-restore call this.

It runs outside of the app, on the server as root: standard library and the
program age only. The storage key and the ping address are read from a file that
only root can read. They are never arguments and never printed, and neither is
the secret key of the backups, which is never written to a file.
"""

import getpass
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import urllib.request
import warnings
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

from fitness_tracker import database_file, db
from fitness_tracker.s3 import Storage, StorageError, Version, open_url, with_retries

PROJECT = Path(__file__).resolve().parent.parent
CONFIG = "/etc/fitness-tracker/backup.json"
CONFIG_SETTING = "FITNESS_TRACKER_BACKUP_CONFIG"

PREFIX = "fitness-tracker-"
SUFFIX = ".db.age"
STAMP = "%Y-%m-%dT%H%M%SZ"  # in UTC
MONTH = len(PREFIX) + len("2027-01")
# How far the time in a name may be from the time of the upload.
APART = timedelta(hours=1)

# How long a new file must at least be locked, a bit less than what README says
# to set (30 and 366 days).
DAILY_LOCK = timedelta(days=29)
MONTHLY_LOCK = timedelta(days=364)
# An upload of this month, made earlier, still has at least this much.
MONTHLY_LOCK_LEFT = timedelta(days=300)

# For the whole of one backup. The nightly job must end, whatever hangs.
LIMIT_SECONDS = 15 * 60
PING_SECONDS = 20

NOT_CONFIGURED = (
    "NO BACKUP is configured on this computer. Nothing is backed up.\n"
    "Set it up with: fitness-tracker-backup configure (README, Backup)"
)


class BackupError(Exception):
    """With a message for the user that holds nothing secret."""


class TimeLimit(BaseException):
    """Not an Exception, so that no retry takes it for an error of the network."""


@dataclass
class Config:
    endpoint: str
    daily_bucket: str
    monthly_bucket: str
    key_id: str
    application_key: str
    public_key: str = ""
    ping_url: str = ""
    fail_url: str = ""
    # For updates (HOST-23). Empty on a server from before.
    update_ping_url: str = ""
    update_fail_url: str = ""

    def storage(self) -> Storage:
        return Storage(self.endpoint, self.key_id, self.application_key)


def config_path() -> Path:
    return Path(os.environ.get(CONFIG_SETTING) or CONFIG)


def load_config() -> Config | None:
    try:
        return Config(**json.loads(config_path().read_text(encoding="utf-8")))
    except FileNotFoundError:
        return None
    except PermissionError:
        raise BackupError(f"Only root can read {config_path()}.") from None
    except (OSError, ValueError, TypeError):
        raise BackupError(
            f"{config_path()} is damaged. Delete it and run configure again."
        ) from None


def save_config(config: Config) -> None:
    path = config_path()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    unfinished = path.with_name(path.name + ".new")
    unfinished.unlink(missing_ok=True)
    handle = os.open(unfinished, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with open(handle, "w", encoding="utf-8") as file:
        json.dump(asdict(config), file, indent=2)
    os.replace(unfinished, path)


# The app.


def _in_app(
    how: list[str], action: str, stdin: bytes = b"", capture: bool = True
) -> subprocess.CompletedProcess[bytes]:
    """A command in a container of the app, with its data. `how`: docker compose
    exec or run."""
    command = ["docker", "compose", *how, "-T", "app"]
    command += ["python", "-m", "fitness_tracker.database_file", action]
    try:
        return subprocess.run(
            command,
            cwd=PROJECT,
            input=stdin,
            stdout=subprocess.PIPE if capture else None,
            stderr=subprocess.PIPE if capture else None,
        )
    except OSError as error:
        raise BackupError(f"docker cannot be started: {error.strerror}.") from None


def snapshot(docker: bool) -> bytes:
    """A consistent copy that is complete and sound (HOST-12)."""
    if docker:
        # In the running app: what a container of its own writes to its output,
        # Docker would keep in a log file, readable and not encrypted.
        result = _in_app(["exec"], "snapshot")
        if result.returncode:
            sys.stderr.write(result.stderr.decode(errors="replace")[-2000:])
            raise BackupError(
                "No copy of the database (error above). Does the app run?"
            )
        data = result.stdout
    else:
        data = database_file.snapshot(db.path_from_env())
    # Checked here, on exactly the bytes that are encrypted and sent.
    with database_file.checked(data):
        return data


def put_into_app(data: bytes, docker: bool) -> None:
    if not docker:
        database_file.replace_and_report(db.path_from_env(), data)
        return
    sys.stdout.flush()
    # A container of its own: also works while the app does not start, such as
    # with a damaged database. It gets the data on its input, which is not logged.
    once = ["run", "--rm", "--no-deps"]
    result = _in_app(once, "replace", database_file.framed(data), capture=False)
    if result.returncode:
        sys.exit(
            "Putting back did not finish, see above. The data of the app is either"
            " as before or, as a whole, that of the backup. Run this again."
        )


# Encryption.


def _age_program() -> str:
    program = shutil.which("age")
    if not program:
        raise BackupError("The program 'age' is not installed (README, Backup).")
    return program


def _age(*args: str, stdin: bytes) -> subprocess.CompletedProcess[bytes]:
    command = [_age_program(), *args]
    return subprocess.run(command, input=stdin, capture_output=True)


def encrypt(data: bytes, public_key: str) -> bytes:
    result = _age("--encrypt", "--recipient", public_key, stdin=data)
    if result.returncode:
        raise BackupError("age could not encrypt with the public key.")
    return result.stdout


def decrypt(data: bytes, identity: str) -> bytes:
    """`identity`: the secret key. It reaches age through a pipe only."""
    with tempfile.TemporaryDirectory() as folder:
        # The encrypted file. The decrypted data stays in memory.
        file = Path(folder) / "backup.age"
        file.write_bytes(data)
        result = _age(
            "--decrypt", "--identity", "-", str(file), stdin=f"{identity}\n".encode()
        )
    if result.returncode:
        # What age says can quote parts of the key.
        raise BackupError("The secret key is wrong, or the file is damaged.")
    return result.stdout


# The message service.


def ping(url: str, text: str = "") -> bool:
    """A request without any data (HOST-15); `text` only says why an update
    failed. The address is a secret, so nothing of an error is shown that could
    hold it."""

    def once() -> None:
        request = urllib.request.Request(url, data=text.encode() if text else None)
        with open_url(request, PING_SECONDS) as response:
            response.read()

    try:
        with_retries(once)
    except Exception as error:
        code = getattr(error, "code", type(error).__name__)
        print(f"The message service was not reached ({code}).")
        return False
    return True


# Make a backup.


def _locked_until(
    storage: Storage, bucket: str, name: str, version_id: str, moment: datetime
) -> bool:
    until = storage.locked_until(bucket, name, version_id)
    return until is not None and until >= moment


def _store(
    storage: Storage, bucket: str, name: str, data: bytes, moment: datetime
) -> None:
    version_id = storage.put(bucket, name, data)
    # Without the lock, whoever breaks into the server could delete it (HOST-14).
    if not _locked_until(storage, bucket, name, version_id, moment):
        raise BackupError(
            f"Stored in {bucket}, but NOT locked long enough: set the default"
            " retention of this bucket (README, Backup)."
        )
    print(f"Stored and locked: {bucket}/{name}")


def make_backup(
    config: Config, storage: Storage, data: bytes, moment: datetime
) -> None:
    """One file for today, and one for this month if it has none yet: a failed
    night is made up by the next one. Empty data is never the one of a month
    (HOST-14)."""
    encrypted = encrypt(data, config.public_key)
    name = f"{PREFIX}{moment.strftime(STAMP)}{SUFFIX}"
    _store(storage, config.daily_bucket, name, encrypted, moment + DAILY_LOCK)
    if not database_file.has_entries(data):
        print(
            "Nothing stored for the month: there is no workout and no body weight"
            " yet. The next backup with one makes it."
        )
        return
    bucket = config.monthly_bucket
    for old in storage.versions(bucket, name[:MONTH]):
        # The name alone could be that of a file that was uploaded long ago,
        # to keep this month without one.
        if f"{old.uploaded.astimezone(UTC):%Y-%m}" != f"{moment:%Y-%m}":
            continue
        left = moment + MONTHLY_LOCK_LEFT
        try:
            if _locked_until(storage, bucket, old.name, old.version_id, left):
                return
        except StorageError as error:
            # Not known to be locked, so it does not count. One such file must
            # not stop the backups of the month.
            print(f"{bucket}/{_printable(old.name)} does not count: {error}")
    _store(storage, bucket, name, encrypted, moment + MONTHLY_LOCK)


@contextmanager
def time_limit(seconds: int) -> Iterator[None]:
    if not hasattr(signal, "SIGALRM"):  # Windows
        yield
        return

    def stop(*_: object) -> None:
        raise TimeLimit

    before = signal.signal(signal.SIGALRM, stop)
    signal.alarm(seconds)
    try:
        yield
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, before)


def now(docker: bool) -> None:
    config = load_config()
    if config is None:
        sys.exit(NOT_CONFIGURED)
    problem = ""
    try:
        with time_limit(LIMIT_SECONDS):
            data = snapshot(docker)
            make_backup(config, config.storage(), data, datetime.now(UTC))
    except (BackupError, StorageError, database_file.Refused) as error:
        problem = str(error)
    except TimeLimit:
        problem = f"It took more than {LIMIT_SECONDS // 60} minutes."
    except KeyboardInterrupt:
        problem = "Interrupted."
    except Exception as error:
        # Only its kind: a message from a library could hold a key or an address.
        problem = f"Unexpected error: {type(error).__name__}."
    if problem:
        print(f"The backup FAILED: {problem}")
        if config.fail_url:
            ping(config.fail_url)
        sys.exit(1)
    if not ping(config.ping_url):
        sys.exit("The backup is stored, but the message service does not know it.")
    print("The backup is done.")


# Put one back.


def _input(prompt: str) -> str:
    try:
        return input(prompt).strip()
    except (EOFError, KeyboardInterrupt):
        sys.exit("\nNothing changed.")


def _hidden(prompt: str) -> str:
    """Typed without being shown."""
    with warnings.catch_warnings():
        # Without a terminal, getpass would show what is typed.
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            return getpass.getpass(prompt).strip()
        except getpass.GetPassWarning:
            sys.exit("No terminal, so the input would be visible. Nothing changed.")
        except (EOFError, KeyboardInterrupt):
            sys.exit("\nNothing changed.")


def ask_storage() -> Config:
    """On a computer without a configured backup. Nothing is stored."""
    print("The storage of the backups (README, Backup):")
    return Config(
        endpoint=_endpoint(_input("Address of the storage (endpoint): ")),
        daily_bucket=_input("Bucket with the daily backups: "),
        monthly_bucket=_input("Bucket with the monthly backups: "),
        key_id=_input("ID of the storage key: "),
        application_key=_hidden("Storage key: "),
    )


def _newest_first(item: tuple[str, Version]) -> tuple[datetime, str]:
    return item[1].uploaded, item[1].name


def stored(config: Config, storage: Storage) -> list[tuple[str, Version]]:
    """Newest upload first. Also versions that somebody has hidden or
    overwritten."""
    found = [
        (kind, version)
        for kind, bucket in (
            ("daily", config.daily_bucket),
            ("monthly", config.monthly_bucket),
        )
        for version in storage.versions(bucket, PREFIX)
    ]
    return sorted(found, key=_newest_first, reverse=True)


def _printable(name: str) -> str:
    """Whoever uploads chooses the name: it must not write on the screen."""
    return name if name.isprintable() else ascii(name)


def _uploaded(version: Version) -> str:
    return f"{version.uploaded.astimezone(UTC):%Y-%m-%d %H:%M} UTC"


def _name_fits(version: Version) -> bool:
    stamp = version.name.removeprefix(PREFIX).removesuffix(SUFFIX)
    try:
        named = datetime.strptime(stamp, STAMP).replace(tzinfo=UTC)
    except ValueError:
        return False
    return abs(version.uploaded - named) <= APART


def show(found: list[tuple[str, Version]]) -> None:
    print("Uploaded at (noted by the storage), newest first:")
    for number, (kind, version) in enumerate(found, 1):
        size = f"{version.size:>9} bytes"
        print(f"{number:4})  {_uploaded(version)}  {kind:7}  {size}")
        if not _name_fits(version):
            name = _printable(version.name)
            print(f"       WARNING: the name says another time: {name}")
            print("       Only the time of the upload counts.")


def list_backups() -> None:
    config = load_config() or ask_storage()
    found = stored(config, config.storage())
    show(found)
    if not found:
        print("The storage holds no backup.")


def restore(docker: bool) -> None:
    _age_program()  # before anything is typed
    config = load_config() or ask_storage()
    storage = config.storage()
    found = stored(config, storage)
    if not found:
        sys.exit("The storage holds no backup. Nothing changed.")
    show(found)
    answer = _input("\nNumber of the backup (Enter: stop): ")
    if not answer.isdecimal() or not 1 <= int(answer) <= len(found):
        sys.exit("Nothing changed.")
    version = found[int(answer) - 1][1]
    encrypted = storage.get(version)
    identity = _hidden("Secret key of the backups (AGE-SECRET-KEY-1...): ")
    if not identity.upper().startswith("AGE-SECRET-KEY-"):
        sys.exit("That is not a secret key of age. Nothing changed.")
    data = decrypt(encrypted, identity)
    with database_file.checked(data):
        pass
    chosen = f"the backup uploaded {_uploaded(version)}"
    question = f"Replace the data of the app with {chosen}? [yes/no] "
    if _input(question) != "yes":
        sys.exit("Nothing changed.")
    put_into_app(data, docker)


# Set up.


def _ask(prompt: str, before: str) -> str:
    keeps = f" [{before}]" if before else ""
    return _input(f"{prompt}{keeps}: ") or before


def _ask_hidden(prompt: str, before: str) -> str:
    keeps = " [Enter: keep the stored one]" if before else ""
    return _hidden(f"{prompt}{keeps}: ") or before


def _local(host: str | None) -> bool:
    return host in ("127.0.0.1", "localhost")


def _address(value: str, what: str) -> str:
    """Only over HTTPS, except to this computer (the tests)."""
    try:
        parts = urlsplit(value)
        host = parts.hostname
        parts.port  # noqa: B018 raises if it is not a number
    except ValueError:
        host, parts = None, urlsplit("")
    plain = parts.scheme == "http" and _local(host)
    if not host or not (parts.scheme == "https" or plain) or " " in value:
        sys.exit(f"{what} must be an address that starts with https://. Not saved.")
    return value


def _endpoint(value: str) -> str:
    if value and "://" not in value:
        value = f"https://{value}"  # as Backblaze shows it
    parts = urlsplit(_address(value, "The endpoint"))
    host = parts.hostname or ""
    if parts.path not in ("", "/") or parts.query:
        sys.exit("The endpoint is only a name, without a path. Not saved.")
    if host.endswith(".backblazeb2.com") and not host.startswith("s3.eu-central-"):
        sys.exit(
            "This is not the region EU: its endpoint starts with s3.eu-central-."
            " Not saved."
        )
    return f"{parts.scheme}://{parts.netloc}"


def _public_key(value: str) -> str:
    if value.upper().startswith("AGE-SECRET-KEY-"):
        sys.exit(
            "That is the SECRET key. It must never be on this server. It was typed"
            " here, so make a new pair and use its public key. Not saved."
        )
    if value.startswith("age1pq1"):
        sys.exit(
            "This is a post-quantum key, which the age of Ubuntu cannot use. Make"
            " a pair with: age-keygen -pq=false . Not saved."
        )
    if not re.fullmatch("age1[a-z0-9]+", value):
        sys.exit("The public key starts with age1. Not saved.")
    encrypt(b"test", value)  # its checksum is right
    return value


def _fail_url(ping_url: str, before: str, what: str) -> str:
    """Where 'failed' is reported. Healthchecks.io adds /fail to the address."""
    if not ping_url:
        return ""
    if urlsplit(ping_url).hostname == "hc-ping.com":
        return f"{ping_url.rstrip('/')}/fail"
    value = _ask_hidden(f"Its address for 'failed', {what} (Enter: none)", before)
    return _address(value, "The address for 'failed'") if value else ""


def configure() -> None:
    before = load_config() or Config("", "", "", "", "")
    print("Values of the backup (README, Backup). Enter keeps a stored value.")
    endpoint = _endpoint(
        _ask("Endpoint, such as s3.eu-central-003.backblazeb2.com", before.endpoint)
    )
    daily = _ask("Bucket for the daily backups", before.daily_bucket)
    monthly = _ask("Bucket for the monthly backups", before.monthly_bucket)
    for bucket in (daily, monthly):
        if not re.fullmatch("[A-Za-z0-9.-]{3,63}", bucket):
            sys.exit("A bucket name has letters, digits and '-'. Not saved.")
    if daily == monthly:
        sys.exit("Daily and monthly backups need two buckets. Not saved.")
    key_id = _ask("ID of the storage key (keyID)", before.key_id)
    key = _ask_hidden("Storage key (applicationKey)", before.application_key)
    if not key_id or not key or not (key_id + key).isascii():
        sys.exit("The storage key and its ID are needed. Not saved.")
    public_key = _public_key(
        _ask("Public key of the backups (age1...)", before.public_key)
    )
    ping_url = _address(
        _ask_hidden("Ping address of the message service", before.ping_url),
        "The ping address",
    )
    fail_url = _fail_url(ping_url, before.fail_url, "backup")
    update_url = _ask_hidden(
        "Second ping address, for updates (Enter: none)", before.update_ping_url
    )
    if update_url:
        update_url = _address(update_url, "The second ping address")
    if update_url == ping_url:
        sys.exit("Updates need a ping address of their own. Not saved.")
    update_fail_url = _fail_url(update_url, before.update_fail_url, "update")
    values = (endpoint, daily, monthly, key_id, key, public_key)
    save_config(Config(*values, ping_url, fail_url, update_url, update_fail_url))
    if not update_url:
        print("Without a second ping address no e-mail is sent about updates.")
    print(f"Saved in {config_path()}, which only you can read.")


def main() -> None:
    args = [arg for arg in sys.argv[1:] if arg != "--docker"]
    docker = "--docker" in sys.argv[1:]
    try:
        match args:
            case ["now"]:
                now(docker)
            case ["list"]:
                list_backups()
            case ["restore"]:
                restore(docker)
            case ["configure"]:
                configure()
            case _:
                # The arguments are not repeated: one could be a key.
                sys.exit(__doc__)
    except (BackupError, StorageError, database_file.Refused) as error:
        sys.exit(f"{error} Nothing changed.")
    except KeyboardInterrupt:
        sys.exit("\nInterrupted.")


if __name__ == "__main__":
    main()
