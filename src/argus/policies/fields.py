"""Reusable field types for the policy schema: versions, event refs, lexicon paths, times.

Each type carries its own validator, so a bad value fails with a message that says what to write.
"""

import re
from datetime import time
from pathlib import PurePosixPath
from typing import Annotated

from pydantic import AfterValidator, BeforeValidator, Field, JsonValue, StrictInt, StrictStr

from argus.domain.enums import EventKind
from argus.normalize.timezone import load_zone

# semver.org 2.0.0: MAJOR.MINOR.PATCH, no leading zeros, optional -prerelease and +build.
_IDENT = r"(?:0|[1-9]\d*|\d*[a-zA-Z-][0-9a-zA-Z-]*)"
_SEMVER_RE = re.compile(
    rf"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    rf"(?:-{_IDENT}(?:\.{_IDENT})*)?(?:\+[0-9a-zA-Z-]+(?:\.[0-9a-zA-Z-]+)*)?"
)
_EVENT_REF_RE = re.compile(r"(event|signal)\.([a-z][a-z0-9_]*)")
_HHMM_RE = re.compile(r"([01]\d|2[0-3]):([0-5]\d)")
_PLATFORM_EVENTS = frozenset(kind.value for kind in EventKind)


def _check_semver(value: str) -> str:
    if _SEMVER_RE.fullmatch(value) is None:
        raise ValueError(f"{value!r} is not a semantic version (MAJOR.MINOR.PATCH, e.g. 1.0.0)")
    return value


def _check_event_ref(value: str) -> str:
    """`event.<kind>` names a platform event (EventKind); `signal.<name>` a derived signal."""
    match = _EVENT_REF_RE.fullmatch(value)
    if match is None:
        raise ValueError(f"{value!r} is not an event reference: use event.<kind> or signal.<name>")
    namespace, name = match.groups()
    if namespace == "event" and name not in _PLATFORM_EVENTS:
        raise ValueError(f"unknown platform event {value!r}; known: {sorted(_PLATFORM_EVENTS)}")
    return value


def _check_lexicon_path(value: str) -> str:
    """Lexicons are files next to the pack, so a path may not escape the pack directory."""
    path = PurePosixPath(value)
    escapes = path.is_absolute() or ".." in path.parts or re.match(r"[A-Za-z]:", value)
    if "\\" in value or escapes or path.suffix not in {".yaml", ".yml"}:
        raise ValueError(
            f"lexicon path {value!r} must be a relative .yaml path inside the pack directory, "
            "using '/' separators"
        )
    return value


def _check_signal_ref(value: str) -> str:
    """A review trigger is derived from text, so it is always a `signal.<name>` (DEC-26)."""
    if not value.startswith("signal."):
        raise ValueError(f"{value!r} must be a signal.<name>: review triggers are text-derived")
    return value


def _check_iana_zone(value: str) -> str:
    """Same check as INV-01 at run time: a key the pinned tzdata ships ("localtime" is not one)."""
    if load_zone(value) is None:
        raise ValueError(f"{value!r} is not a valid IANA time zone")
    return value


def unique[T](values: tuple[T, ...]) -> tuple[T, ...]:
    """Reject a tuple with repeated entries (a list in YAML that names something twice)."""
    if len(set(values)) != len(values):
        raise ValueError(f"duplicate entries in {list(values)}")
    return values


def _parse_clock_time(value: object) -> object:
    """Accept only a quoted 24-hour "HH:MM".

    YAML 1.1 reads an unquoted 19:00 as the base-60 integer 1140 (but 08:00 as a string), so an
    integer here almost always means a missing pair of quotes.
    """
    if isinstance(value, time):
        return value
    if isinstance(value, int) and not isinstance(value, bool):
        raise ValueError(
            f"got the integer {value}: YAML reads an unquoted time such as 19:00 as a base-60 "
            'number; quote it, e.g. "19:00"'
        )
    if not isinstance(value, str) or (match := _HHMM_RE.fullmatch(value)) is None:
        raise ValueError(f"{value!r} is not a 24-hour time in quoted HH:MM form")
    return time(int(match.group(1)), int(match.group(2)))


SemVer = Annotated[StrictStr, AfterValidator(_check_semver)]
EventRef = Annotated[StrictStr, AfterValidator(_check_event_ref)]
SignalRef = Annotated[EventRef, AfterValidator(_check_signal_ref)]
IanaZone = Annotated[StrictStr, AfterValidator(_check_iana_zone)]
LexiconPath = Annotated[StrictStr, AfterValidator(_check_lexicon_path)]
ClockTime = Annotated[time, BeforeValidator(_parse_clock_time)]
SnakeName = Annotated[StrictStr, Field(pattern=r"^[a-z][a-z0-9_]*$")]
Fraction = Annotated[float, Field(strict=True, gt=0.0, lt=1.0, allow_inf_nan=False)]
TurnCount = Annotated[StrictInt, Field(ge=1)]
FreeParams = dict[str, JsonValue]
