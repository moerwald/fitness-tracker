"""Writing a file as a whole, and the time in the name of a kept one. Standard
library only: it runs on the server, in the app and on the own computer, also on
Windows. fitness_tracker.update_data has copies of its own."""

import os
from datetime import UTC, datetime
from pathlib import Path


def time_stamp() -> str:
    """Now, in UTC, for the name of a file that is kept."""
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%S.%fZ")


def write_whole(
    path: Path,
    content: bytes | str,
    *,
    unfinished_suffix: str,
    mode: int = 0o600,
    exact_mode: bool = False,
) -> None:
    """All or nothing, and the content is on the disk before it gets the name.
    The name itself is safe from a power cut only after sync_folder().

    The file is written under the name of `path` plus `unfinished_suffix`, which
    stays behind after an interruption. The umask can take rights away from
    `mode`; with `exact_mode` the file gets exactly these (not on Windows).
    Text is written as UTF-8, with the line ends of this computer."""
    unfinished = path.with_name(path.name + unfinished_suffix)
    # A new file of its own: never one that is there already, or where a link
    # points to, so that it never has wider rights than `mode`.
    unfinished.unlink(missing_ok=True)
    handle = os.open(unfinished, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    binary = isinstance(content, bytes)
    with open(
        handle, "wb" if binary else "w", encoding=None if binary else "utf-8"
    ) as file:
        if exact_mode:
            os.fchmod(file.fileno(), mode)
        file.write(content)
        file.flush()
        os.fsync(file.fileno())
    os.replace(unfinished, path)


def sync_folder(folder: Path) -> None:
    """Puts the names of the files in `folder` on the disk."""
    if os.name == "nt":  # Windows cannot open a folder
        return
    handle = os.open(folder, os.O_RDONLY)
    try:
        os.fsync(handle)
    finally:
        os.close(handle)
