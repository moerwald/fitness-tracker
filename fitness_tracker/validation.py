import math
import re
import unicodedata
from datetime import date

from fitness_tracker.errors import ApiError

MAX_NAME_LENGTH = 80
MAX_NOTE_LENGTH = 2000
MAX_WEIGHT = 1000
MAX_REPS = 1000
MAX_SETS = 50  # also in static/app.js
MAX_FORM_ID_LENGTH = 100


def _is_text(value: object) -> bool:
    if not isinstance(value, str):
        return False
    try:
        value.encode()  # fails for lone surrogates, which SQLite cannot store
    except UnicodeEncodeError:
        return False
    return True


def parse_name(value: object) -> str:
    name = unicodedata.normalize("NFC", value).strip() if _is_text(value) else ""
    # Control, format, separator and mark characters alone show nothing.
    if all(unicodedata.category(char)[0] in "CZM" for char in name):
        raise ApiError("Bitte einen Namen für die Übung eingeben.")
    if len(name) > MAX_NAME_LENGTH:
        raise ApiError(f"Der Name darf höchstens {MAX_NAME_LENGTH} Zeichen haben.")
    return name


def name_key(name: str) -> str:
    return unicodedata.normalize("NFC", name.casefold())


def parse_day(value: object, today: date) -> str:
    try:
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
            raise ValueError
        day = date.fromisoformat(value)
    except (TypeError, ValueError):
        raise ApiError("Bitte ein gültiges Datum eingeben.") from None
    if day > today:
        raise ApiError("Das Datum darf nicht in der Zukunft liegen.")
    return value


def parse_note(value: object) -> str:
    if value is None:
        return ""
    if not _is_text(value):
        raise ApiError("Die Notiz ist ungültig.")
    note = value.replace("\r\n", "\n")
    if len(note) > MAX_NOTE_LENGTH:
        raise ApiError(f"Die Notiz darf höchstens {MAX_NOTE_LENGTH} Zeichen haben.")
    return note if note.strip() else ""


def _parse_weight(value: object, number: int) -> float:
    # Not math.isfinite for whole numbers: huge ones overflow it.
    if type(value) not in (int, float) or (
        type(value) is float and not math.isfinite(value)
    ):
        raise ApiError(f"Satz {number}: Bitte ein Gewicht in kg eingeben.")
    if value < 0:
        raise ApiError(f"Satz {number}: Das Gewicht darf nicht unter 0 kg liegen.")
    if value > MAX_WEIGHT:
        raise ApiError(f"Satz {number}: Erlaubt sind höchstens {MAX_WEIGHT} kg.")
    return float(value) + 0.0  # turns -0.0 into 0.0


def _parse_reps(value: object, number: int) -> int:
    if type(value) is not int or value < 1:
        raise ApiError(
            f"Satz {number}: Bitte die Wiederholungen als ganze Zahl ab 1 eingeben."
        )
    if value > MAX_REPS:
        raise ApiError(
            f"Satz {number}: Erlaubt sind höchstens {MAX_REPS} Wiederholungen."
        )
    return value


def parse_sets(value: object) -> list[tuple[float, int]]:
    if not isinstance(value, list) or not value:
        raise ApiError("Ein Training braucht mindestens einen Satz.")
    if len(value) > MAX_SETS:
        raise ApiError(f"Ein Training darf höchstens {MAX_SETS} Sätze haben.")
    result = []
    for number, item in enumerate(value, 1):
        if not isinstance(item, dict):
            raise ApiError(f"Satz {number} ist ungültig.")
        weight = _parse_weight(item.get("weight"), number)
        result.append((weight, _parse_reps(item.get("reps"), number)))
    return result


def parse_form_id(value: object) -> str | None:
    """Optional ID of the filled form, so that a repeated request stores nothing."""
    if value is None:
        return None
    if not _is_text(value) or not 0 < len(value) <= MAX_FORM_ID_LENGTH:
        raise ApiError("Die Anfrage ist ungültig.")
    return value
