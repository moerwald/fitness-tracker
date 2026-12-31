"""What the routes get from FastAPI: the database, the clock and the path ids."""

import sqlite3
from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import date, datetime
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import Depends, Path, Request

TIME_ZONE = "Europe/Berlin"

# The upper limit is SQLite's largest integer.
type Id = Annotated[int, Path(ge=1, le=2**63 - 1)]

type Connect = Callable[[], AbstractContextManager[sqlite3.Connection]]


def _database(request: Request) -> Connect:
    connect: Connect = request.app.state.connect
    return connect


# `with database() as conn:` is one transaction. It is opened in the route and
# not here, so that it is committed before the answer is built.
type Database = Annotated[Connect, Depends(_database)]


def _now(request: Request) -> datetime:
    clock: Callable[[], datetime] = request.app.state.clock
    return clock()


type Now = Annotated[datetime, Depends(_now)]


# The server's clock may run in UTC, where the day changes 1 or 2 hours later than
# in Berlin (TRAINING-4).
def berlin_day(now: datetime) -> date:
    return now.astimezone(ZoneInfo(TIME_ZONE)).date()


def _today(now: Now) -> date:
    return berlin_day(now)


type Today = Annotated[date, Depends(_today)]
