"""Phase 5 tests are offline. Any attempt to open a network socket fails the test."""
import socket

import pytest


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    monkeypatch.setenv("PANELSIGHT_LIVE_TESTS", "0")
    original_connect = socket.socket.connect
    original_socketpair = socket.socketpair

    def guard(*args, **kwargs):
        raise AssertionError("Phase 5 tests must not use the network")

    # Windows implements socketpair using a short-lived loopback connection.
    # asyncio needs it for its internal wakeup socket.
    def local_socketpair(*args, **kwargs):
        with monkeypatch.context() as local:
            local.setattr(socket.socket, "connect", original_connect)
            return original_socketpair(*args, **kwargs)

    monkeypatch.setattr(socket, "socketpair", local_socketpair)
    monkeypatch.setattr(socket.socket, "connect", guard)
    monkeypatch.setattr(socket.socket, "connect_ex", guard)
    monkeypatch.setattr(socket, "create_connection", guard)
