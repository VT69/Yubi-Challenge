"""Exception hierarchy for Argus.

Every error raised on purpose by Argus code derives from ArgusError, so callers can
separate expected failures from programming errors.
"""


class ArgusError(Exception):
    """Base class for all Argus errors."""
