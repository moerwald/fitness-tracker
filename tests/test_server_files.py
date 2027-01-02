"""The number of the server files (HOST-21). The night replaces only the app, so
an image says which version of these files it needs: a number in server/version
and in a label in the Dockerfile. A server with an older number does not install
the image, and asks for fitness-tracker-update.
"""

import hashlib
import re
from pathlib import Path

from fitness_tracker import sessions, update

PROJECT = Path(__file__).parent.parent
VERSION = int((PROJECT / "server/version").read_text())

# What runs on the server itself. fitness_tracker/db.py is one of them: the
# backup on the server checks the database with its schema, so a new migration
# needs newer server files.
FILES = [
    "compose.yaml",
    "fitness_tracker/__init__.py",
    "fitness_tracker/backup.py",
    "fitness_tracker/database_file.py",
    "fitness_tracker/db.py",
    "fitness_tracker/files.py",
    "fitness_tracker/s3.py",
    "fitness_tracker/terminal.py",
    "fitness_tracker/time_limit.py",
    "fitness_tracker/update.py",
    "fitness_tracker/update_data.py",
]

# The files of each number that was published.
PUBLISHED = {
    1: "b32da5fa7697268d30829ac3b430779905c2e92a97fd71b5b81ed8e0e507d8a8",
}


def fingerprint() -> str:
    whole = hashlib.sha256()
    server = sorted(
        f"server/{path.name}"
        for path in (PROJECT / "server").iterdir()
        if path.is_file() and path.name != "version"
    )
    for name in FILES + server:
        # Line ends of Windows are the same content.
        content = (PROJECT / name).read_bytes().replace(b"\r\n", b"\n")
        whole.update(f"{name}\0{len(content)}\0".encode() + content)
    return whole.hexdigest()


def test_host_21_changed_server_files_need_a_look_at_their_number() -> None:
    assert max(PUBLISHED) == VERSION, "server/version and PUBLISHED differ"
    assert PUBLISHED[VERSION] == fingerprint(), (
        "The files of the server have changed. Does a new image need the change,"
        " such as a new migration or another way to run the app? Then raise the"
        " number in server/version and in the label in the Dockerfile, and add"
        f" '{VERSION + 1}: \"{fingerprint()}\"' to PUBLISHED. If images also work"
        f" with the old files, replace the value of {VERSION} with it."
    )


def test_host_21_the_image_asks_for_the_number_of_these_files() -> None:
    dockerfile = (PROJECT / "Dockerfile").read_text()
    pattern = re.escape(update.SERVER_LABEL) + r'="(\d+)"'

    assert re.findall(pattern, dockerfile) == [str(VERSION)]


def test_host_22_the_check_of_a_new_version_uses_the_cookie_of_the_app() -> None:
    assert update.COOKIE == sessions.COOKIE
