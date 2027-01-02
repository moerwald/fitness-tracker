"""Reading what is typed. Standard library only: it runs on the server and on the own
computer."""

import getpass
import sys
import warnings


def as_utf8(text: str) -> str:
    """The text, or a UnicodeError. In some locales, and without a terminal,
    Python takes any bytes and fails only when they are used."""
    text.encode()
    return text


def hidden_input(prompt: str, what: str) -> str:
    """What is typed, without being shown, and not stripped. Otherwise the
    program ends; `what` names the input in the message."""
    with warnings.catch_warnings():
        # Without a terminal, getpass would show what is typed.
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            return as_utf8(getpass.getpass(prompt))
        except getpass.GetPassWarning:
            sys.exit(f"No terminal, so the {what} would be visible. Nothing changed.")
        except (EOFError, KeyboardInterrupt):
            sys.exit("\nNothing changed.")
        except UnicodeError:
            sys.exit(f"The {what} is not valid UTF-8. Nothing changed.")
