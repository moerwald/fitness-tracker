"""Running a command, for the test tools in this folder."""

import os
import subprocess
from pathlib import Path


def run(
    *command: str,
    env: dict[str, str] | None = None,
    stdin: str | None = "",
    cwd: Path | None = None,
    timeout: float | None = None,
    stderr: int | None = subprocess.STDOUT,
    check: bool = False,
) -> subprocess.CompletedProcess[str]:
    """`env` adds to this environment. `stdin` None: that of this program.
    `stderr`: STDOUT puts it into the output, PIPE keeps it apart, None leaves
    it on the terminal."""
    return subprocess.run(
        command,
        input=stdin,
        env={**os.environ, **(env or {})},
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=stderr,
        text=True,
        timeout=timeout,
        check=check,
    )
