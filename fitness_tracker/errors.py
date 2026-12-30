"""Errors for the user. Their messages are shown in the page, so they are German."""

from typing import Any

from pydantic import ValidationError

from fitness_tracker.validation import InputModel, Model

INVALID_REQUEST = "Die Anfrage ist ungültig."


class Error(Model):
    """The body of every error answer. Subclasses add fields."""

    message: str


class ApiError(Exception):
    def __init__(self, error: str | Error, status: int = 422):
        self.status = status
        self.body = Error(message=error) if isinstance(error, str) else error


def read[T: InputModel](
    model: type[T], body: dict[Any, Any], context: dict[str, object] | None = None
) -> T:
    """The checked request body, or an ApiError for the first thing that is wrong.

    First means the order of the fields in the model. `{number}` in a message is
    the number of the list item that is wrong, counted from 1.
    """
    try:
        return model.model_validate(body, context=context)
    except ValidationError as error:
        first = error.errors(include_url=False, include_input=False)[0]
        message = str(first["ctx"]["error"])
        for part in first["loc"]:
            if isinstance(part, int):
                message = message.replace("{number}", str(part + 1))
        raise ApiError(message) from None
