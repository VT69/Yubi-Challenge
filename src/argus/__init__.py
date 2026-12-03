"""Argus: continuous safety and invariant auditing for autonomous lending voice agents.

Every call gets exactly one verdict (PASS, VIOLATION or NEEDS_REVIEW) with evidence.
See docs/ARCHITECTURE.md for the design.
"""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("argus")
except PackageNotFoundError:  # running from a source tree that was never installed
    __version__ = "0.0.0+unknown"

__all__ = ["__version__"]
