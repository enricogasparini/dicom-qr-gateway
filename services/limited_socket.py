"""A socket that gives up on a PACS that stops part way through a message.

pynetdicom sends and receives without a time limit once a message has begun, so such
a PACS would hold a request for ever. Each part that the PACS takes or sends restarts
the limit, so a slow PACS can keep going, until the gateway gives up on the association.
"""

from __future__ import annotations

import select
import socket
import struct
import sys
import time
from collections.abc import Callable
from typing import Any

# Send only what fits, instead of waiting inside the call. Windows has no such flag.
_DONT_WAIT = getattr(socket, "MSG_DONTWAIT", 0)

# How often to check whether the PACS has taken more data.
_CHECK_SECS = 0.5

# How long to wait before another try when the system has no memory for a send.
_PAUSE_SECS = 0.01


def limit_transfers(
    event: Any, limit: float, on_timeout: Callable[[], None], has_ended: Callable[[], bool]
) -> None:
    """Handle EVT_CONN_OPEN: limit each send and receive on the connection.

    pynetdicom has no setting for this, so put another socket in place of its own.
    """
    transport = event.assoc.dul.socket
    transport.socket = LimitedSocket(transport.socket.detach(), limit, on_timeout, has_ended)


class LimitedSocket(socket.socket):
    """A blocking socket whose transfers fail if the peer does nothing for ``limit`` seconds."""

    def __init__(
        self,
        fileno: int,
        limit: float,
        on_timeout: Callable[[], None],
        has_ended: Callable[[], bool] = lambda: False,
    ) -> None:
        super().__init__(fileno=fileno)
        self._has_ended = has_ended
        self._limit = limit
        self._on_timeout = on_timeout

    def send(self, data: bytes, flags: int = 0) -> int:  # type: ignore[override]
        """Send all the data."""
        view = memoryview(data)
        sent = 0
        while sent < len(view):
            self._wait_until_writable()
            try:
                sent += super().send(view[sent:], flags | _DONT_WAIT)
            except BlockingIOError:  # the system is short of memory for the moment
                time.sleep(_PAUSE_SECS)
        return sent

    def recv(self, size: int, flags: int = 0) -> bytes:
        """Receive part of a message. pynetdicom calls this only once one has begun."""
        since = time.monotonic()
        self._check_not_ended()
        while not select.select([self], [], [], min(_CHECK_SECS, self._limit))[0]:
            self._check_not_ended()
            if time.monotonic() - since >= self._limit:
                self._on_timeout()
                raise TimeoutError("the peer stopped part way through a message")
        return super().recv(size, flags)

    def _check_not_ended(self) -> None:
        """Stop once pynetdicom has given up, because it waits for this thread to end."""
        if self._has_ended():
            raise TimeoutError("the association has ended")

    def _wait_until_writable(self) -> None:
        # Do not check for the end here. pynetdicom gives up first and sends its abort or
        # its answer to a release a moment later, and the PACS must still get that.
        waiting = self._bytes_waiting()
        since = time.monotonic()
        while not select.select([], [self], [], min(_CHECK_SECS, self._limit))[1]:
            self._check_not_ended()
            left = self._bytes_waiting()
            if left < waiting:
                since = time.monotonic()
            elif time.monotonic() - since >= self._limit:
                self._on_timeout()
                raise TimeoutError("the peer took no data")
            waiting = left

    def _bytes_waiting(self) -> int:
        """Return how much sent data the peer has not acknowledged, where the system says."""
        if sys.platform == "win32":  # pragma: no cover
            return 0
        import fcntl
        import termios

        (count,) = struct.unpack("i", fcntl.ioctl(self, termios.TIOCOUTQ, bytes(4)))
        return int(count)
