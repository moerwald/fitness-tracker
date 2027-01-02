"""Sets or changes the password (LOGIN-8). On the server:

    uv run python -m fitness_tracker.set_password
    docker compose exec app python -m fitness_tracker.set_password

It asks twice and shows nothing while you type. For scripts, --stdin reads it
from the first line of standard input. It is never an argument, which would stay
in the history and show in the list of processes.
"""

import getpass
import sqlite3
import sys
import warnings

from fitness_tracker import db
from fitness_tracker.passwords import MAX_LENGTH, normalised, set_password


def _ask() -> str:
    with warnings.catch_warnings():
        # Without a terminal, getpass would show what is typed.
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            first = getpass.getpass("New password: ")
            second = getpass.getpass("The same again: ")
        except getpass.GetPassWarning:
            sys.exit("No terminal, so the password would be visible. Nothing changed.")
        except (EOFError, KeyboardInterrupt):
            sys.exit("\nNothing changed.")
        except UnicodeDecodeError:
            sys.exit("The password is not valid UTF-8. Nothing changed.")
    if normalised(first) != normalised(second):
        sys.exit("The two inputs differ. Nothing changed.")
    return first


def _from_stdin() -> str:
    try:
        # Enough to see that a line is too long.
        line = sys.stdin.readline(MAX_LENGTH + 3)
    except UnicodeDecodeError:
        sys.exit("The password is not valid UTF-8. Nothing changed.")
    return line.removesuffix("\n").removesuffix("\r")


def main() -> None:
    if sys.argv[1:] not in ([], ["--stdin"]):
        # The arguments are not repeated: one could be a password.
        sys.exit(__doc__)
    password = _from_stdin() if sys.argv[1:] else _ask()
    path = db.path_from_env()
    try:
        db.migrate(path)
        with db.connect(path) as conn:
            set_password(conn, password)
    except ValueError as error:
        sys.exit(f"{error} Nothing changed.")
    # Busy, not a database, no rights to it, or from a newer version of the app.
    except (sqlite3.Error, OSError, RuntimeError) as error:
        sys.exit(f"The database {path} cannot be used: {error}. Nothing changed.")
    print(f"The password is set in {path}. All devices are logged out.")


if __name__ == "__main__":
    main()
