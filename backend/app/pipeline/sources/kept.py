"""What was read from documents, kept between requests within a limit (#222).

Keys are the hash of a file's bytes, so a changed or replaced file is read
again whatever its size and time say. The hash is MD5, as the run's own record
of read documents is: two files made to share one would be shown for each
other, which is accepted on a trusted network.
"""

from __future__ import annotations

import threading
from collections import OrderedDict
from dataclasses import dataclass
from typing import Generic, TypeVar

T = TypeVar("T")


@dataclass
class _Entry(Generic[T]):
    value: T
    size: int
    # The last request that used it, which may not push it out.
    used_by: object


class KeptReadings(Generic[T]):
    """At most `limit` bytes of readings, the least recently used going first.
    Shared by every request; what is kept must not be changed."""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        self.size = 0
        self._entries: OrderedDict[str, _Entry[T]] = OrderedDict()
        self._lock = threading.Lock()

    def session(self) -> Session[T]:
        """What one request reads through."""
        return Session(self)

    def _get(self, key: str, session: object) -> T | None:
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return None
            entry.used_by = session
            self._entries.move_to_end(key)
            return entry.value

    def _put(self, key: str, value: T, size: int, session: object) -> None:
        with self._lock:
            if key in self._entries:
                return
            # A folder larger than the limit keeps what it read first: letting
            # it push out its own documents would leave none for its next read.
            room = self.limit - self.size
            going: list[str] = []
            for other, entry in self._entries.items():
                if room >= size:
                    break
                if entry.used_by is not session:
                    going.append(other)
                    room += entry.size
            if room < size:
                return
            for other in going:
                self.size -= self._entries.pop(other).size
            self._entries[key] = _Entry(value, size, session)
            self.size += size


class Session(Generic[T]):
    def __init__(self, kept: KeptReadings[T]) -> None:
        self._kept = kept

    def get(self, key: str) -> T | None:
        return self._kept._get(key, self)

    def put(self, key: str, value: T, size: int) -> None:
        self._kept._put(key, value, size, self)
