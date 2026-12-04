"""Shared test configuration: Hypothesis profiles and a network block.

Select a Hypothesis profile with HYPOTHESIS_PROFILE=ci (default: dev).
"""

import os
import socket
from collections.abc import Iterator
from typing import Any

import pytest
from hypothesis import HealthCheck, settings

settings.register_profile(
    "dev",
    max_examples=50,
    derandomize=True,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow],
)
settings.register_profile(
    "ci",
    max_examples=300,
    derandomize=True,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow],
)
settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "dev"))


class NetworkBlockedError(RuntimeError):
    """Raised when a test tries to open a network connection."""


def _is_unix_socket(sock: socket.socket) -> bool:
    return hasattr(socket, "AF_UNIX") and sock.family == socket.AF_UNIX


@pytest.fixture(autouse=True)
def block_network(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Fail any test that opens an internet socket. Unix sockets (used locally) stay allowed."""
    real_connect = socket.socket.connect
    real_connect_ex = socket.socket.connect_ex

    def guarded_connect(self: socket.socket, address: Any) -> None:
        if _is_unix_socket(self):
            real_connect(self, address)
            return
        raise NetworkBlockedError(f"network access blocked in tests: {address!r}")

    def guarded_connect_ex(self: socket.socket, address: Any) -> int:
        if _is_unix_socket(self):
            return real_connect_ex(self, address)
        raise NetworkBlockedError(f"network access blocked in tests: {address!r}")

    def guarded_create_connection(address: Any, *args: Any, **kwargs: Any) -> socket.socket:
        raise NetworkBlockedError(f"network access blocked in tests: {address!r}")

    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
    monkeypatch.setattr(socket.socket, "connect_ex", guarded_connect_ex)
    monkeypatch.setattr(socket, "create_connection", guarded_create_connection)
    yield


@pytest.fixture(scope="session")
def engine() -> Iterator[Any]:
    """The real engine, inline, loaded once per session (tests/engine_harness.py)."""
    from tests.engine_harness import inline_engine

    with inline_engine() as loaded:
        yield loaded
