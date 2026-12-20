"""Phase 4 tests are offline. Any attempt to open a network socket fails the test."""
import socket

import pytest


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    monkeypatch.setenv("PANELSIGHT_LIVE_TESTS", "0")

    def guard(*args, **kwargs):
        raise AssertionError("Phase 4 tests must not use the network")

    monkeypatch.setattr(socket.socket, "connect", guard)
    monkeypatch.setattr(socket, "create_connection", guard)
