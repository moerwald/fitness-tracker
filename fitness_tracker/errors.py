"""Errors for the user. Their messages are shown in the page, so they are German."""

from typing import Any

from fastapi.responses import JSONResponse
from pydantic import ValidationError

from fitness_tracker.validation import InputModel, Model

INVALID_REQUEST = "Die Anfrage ist ungültig."


class Error(Model):
    """The body of every error answer. Subclasses add fields."""

    message: str


def _body(error: str | Error) -> Error:
    return Error(message=error) if isinstance(error, str) else error


def error_response(
    error: str | Error, status: int, headers: dict[str, str] | None = None
) -> JSONResponse:
    """The answer with an error, for what does not raise an ApiError."""
    return JSONResponse(_body(error).model_dump(), status, headers)


class ApiError(Exception):
    def __init__(
        self,
        error: str | Error,
        status: int = 422,
        headers: dict[str, str] | None = None,
    ):
        self.status = status
        self.headers = headers
        self.body = _body(error)


def read[T: InputModel](
    model: type[T], body: dict[Any, Any], context: dict[str, object] | None = None
) -> T:
    """The checked request body, or an ApiError for the first thing that is wrong.

    First means the order of the fields in the model. `{number}` in a message is
    the number of the list item that is wrong, counted from 1. What Pydantic
    refuses on its own has no German message: the request is just invalid.
    """
    try:
        return model.model_validate(body, context=context)
    except ValidationError as error:
        first = error.errors(include_url=False, include_input=False)[0]
        # Only our checks raise ValueError, and only theirs is a German message.
        if first["type"] != "value_error":
            raise ApiError(INVALID_REQUEST) from None
        message = str(first["ctx"]["error"])
        for part in first["loc"]:
            if isinstance(part, int):
                message = message.replace("{number}", str(part + 1))
        raise ApiError(message) from None
