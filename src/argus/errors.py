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
