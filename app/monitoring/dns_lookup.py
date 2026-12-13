"""Bounded, coalescing DNS lookups.

``socket.getaddrinfo`` cannot be interrupted, so lookups run in a thread pool and a
check only waits until its own deadline. Three protections keep one tenant's dead or
hostile nameservers from starving everybody else's checks:

* Coalescing: concurrent lookups of the same (host, port) share one pool thread, so
  a name that never answers occupies at most one thread however many monitors or
  check cycles point at it.
* Saturation guard: once ``saturation`` lookups are in flight, new lookups fail fast
  instead of queueing behind threads that may be stuck for tens of seconds.
* Stale fallback: while saturated, the last known-good answer (at most ``stale_seconds``
  old) is used. It is only a fallback; normal lookups are never cached, so DNS-rebinding
  behaviour is unchanged. Every address is still validated against the SSRF policy
  before connecting.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor

logger = logging.getLogger(__name__)

Resolver = Callable[[str, int], list[str]]
_MAX_REMEMBERED = 2048


class ResolverBusyError(Exception):
    """Too many lookups are already in flight."""


class LookupManager:
    def __init__(self, pool_size: int, saturation: int, stale_seconds: float = 600.0) -> None:
        self._pool = ThreadPoolExecutor(max_workers=pool_size, thread_name_prefix="dns")
        self._saturation = saturation
        self._stale = stale_seconds
        self._lock = threading.Lock()
        self._inflight: dict[tuple, Future[list[str]]] = {}
        self._known_good: OrderedDict[tuple, tuple[float, list[str]]] = OrderedDict()

    @property
    def in_flight(self) -> int:
        with self._lock:
            return len(self._inflight)

    def lookup(self, resolver: Resolver, host: str, port: int) -> Future[list[str]]:
        """Return a future for the addresses. May raise ResolverBusyError."""
        key = (resolver, host.lower(), port)
        with self._lock:
            future = self._inflight.get(key)
            if future is not None:
                return future
            if len(self._inflight) >= self._saturation:
                remembered = self._known_good.get(key)
                if remembered and time.monotonic() - remembered[0] < self._stale:
                    logger.warning("DNS pool saturated; using last known-good answer for %s", host)
                    done: Future[list[str]] = Future()
                    done.set_result(list(remembered[1]))
                    return done
                logger.warning(
                    "DNS pool saturated (%d in flight); refusing %s", len(self._inflight), host
                )
                raise ResolverBusyError
            future = self._pool.submit(self._run, key, resolver, host, port)
            self._inflight[key] = future
            return future

    def _run(self, key: tuple, resolver: Resolver, host: str, port: int) -> list[str]:
        try:
            addresses = resolver(host, port)
            if addresses:
                with self._lock:
                    self._known_good[key] = (time.monotonic(), list(addresses))
                    self._known_good.move_to_end(key)
                    while len(self._known_good) > _MAX_REMEMBERED:
                        self._known_good.popitem(last=False)
            return addresses
        finally:
            with self._lock:
                self._inflight.pop(key, None)
