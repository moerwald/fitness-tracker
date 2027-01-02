"""The base of all Pydantic models, and the checks that several features need.

The checks run before Pydantic's own type check, so that they alone decide what
is refused, and with which German message. `errors.read` turns their ValueError
into the answer.
"""

import re
from datetime import date
from typing import Annotated, TypeGuard

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    ValidationInfo,
    model_validator,
)


class Model(BaseModel):
    # Errors are logged, and must not carry what is stored.
    model_config = ConfigDict(strict=True, hide_input_in_errors=True)


class Saved(Model):
    """The answer to a save: the id of what is stored."""

    id: int


class InputModel(Model):
    """What a request sends. Other fields are ignored."""

    @model_validator(mode="before")
    @classmethod
    def missing_is_null(cls, value: object) -> object:
        # So that the check of a missing field runs too, and gives its message.
        if isinstance(value, dict):
            return {**dict.fromkeys(cls.model_fields), **value}
        return value


# The form of a stored day.
_STORED_DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


def is_text(value: object) -> TypeGuard[str]:
    if not isinstance(value, str):
        return False
    try:
        value.encode()  # fails for lone surrogates, which SQLite cannot store
    except UnicodeEncodeError:
        return False
    return True


def is_stored_day(value: object) -> TypeGuard[str]:
    """Whether it has the form of a stored day, as the page gets it from the server."""
    return isinstance(value, str) and _STORED_DAY.fullmatch(value) is not None


def _check_day(value: object, info: ValidationInfo) -> str:
    invalid = ValueError("Bitte ein gültiges Datum eingeben.")
    if not is_stored_day(value):
        raise invalid
    try:
        day = date.fromisoformat(value)
    except ValueError:
        raise invalid from None
    today = (info.context or {}).get("today")
    if today is None:  # not a ValueError: that would be taken for the user's mistake
        raise RuntimeError("A model with a Day needs `today` in its context.")
    if day > today:
        raise ValueError("Das Datum darf nicht in der Zukunft liegen.")
    return value


# A day up to today, as YYYY-MM-DD. Needs `today` in the validation context.
type Day = Annotated[str, BeforeValidator(_check_day)]
