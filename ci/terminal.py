"""Typing into a command in a terminal, for the test tools in this folder.
Not for Windows."""

import fcntl
import os
import select
import subprocess
import termios
import time
from collections.abc import Sequence
from pathlib import Path


def in_terminal(
    command: list[str],
    dialog: Sequence[tuple[str, str]],
    *,
    env: dict[str, str] | None = None,
    cwd: Path | None = None,
    seconds: float = 60,
) -> tuple[int, str]:
    """Types each answer when its question is shown. Returns the exit code and
    all that was shown. `env` None: that of this program."""
    master, terminal = os.openpty()
    process = subprocess.Popen(
        command,
        cwd=cwd,
        env=env,
        stdin=terminal,
        stdout=terminal,
        stderr=terminal,
        start_new_session=True,
        preexec_fn=lambda: fcntl.ioctl(0, termios.TIOCSCTTY, 0),
    )
    os.close(terminal)
    shown, seen = b"", 0
    waiting = list(dialog)
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if select.select([master], [], [], 0.05)[0]:
            try:
                piece = os.read(master, 4096)
            except OSError:  # the program is gone
                break
            if not piece:
                break
            shown += piece
        elif process.poll() is not None:
            break
        if waiting and (at := shown.find(waiting[0][0].encode(), seen)) >= 0:
            seen = at + 1
            time.sleep(0.2)  # until the echo is off
            os.write(master, f"{waiting.pop(0)[1]}\n".encode())
    code = process.wait(timeout=30)
    os.close(master)
    return code, shown.decode(errors="replace")
