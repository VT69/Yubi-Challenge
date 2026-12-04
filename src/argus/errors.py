"""Exception hierarchy for Argus.

Every error raised on purpose by Argus code derives from ArgusError, so callers can
separate expected failures from programming errors.
"""


class ArgusError(Exception):
    """Base class for all Argus errors."""


class PolicyPackError(ArgusError):
    """A policy pack could not be loaded: unreadable file, bad YAML, or an invalid entry.

    The message always names the pack file and, where there is one, the policy id.
    """


class MonitorOrderError(ArgusError):
    """A temporal monitor was fed an event out of stream order, or after `finish()`.

    Monitors judge order, so an out-of-order stream would make every verdict meaningless: fail
    loudly instead of returning a wrong answer.
    """


class FrequencyConflictError(ArgusError):
    """A call_id was registered again with a different borrower or start time.

    A replay of the same call is fine (registration is idempotent); different data under the same
    id means corrupt input, and silently keeping either version would miscount INV-02.
    """
