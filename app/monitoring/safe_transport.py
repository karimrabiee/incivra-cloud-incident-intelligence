"""An httpx client that dials only addresses the SSRF policy has approved.

The usual "resolve the hostname, check the IP, then call httpx.get(url)" pattern
is unsafe: httpx resolves the name a second time when it connects, and a hostile
DNS server can answer differently the second time (DNS rebinding).

Here the resolution and the connection happen in ONE place, a custom httpcore
network backend:

1. resolve the hostname once (with a deadline),
2. refuse the connection if ANY returned address is not public,
3. open the TCP socket to that exact validated IP.

TLS is unaffected: httpcore calls ``start_tls(server_hostname=<original host>)``
on the stream we return, so SNI and certificate verification still use the
hostname, never the IP.

Every socket read and write is also clamped to a per-check deadline, so a server
that drips its headers slowly cannot hold a check beyond the configured timeout.

Coupling note: the backend is attached by giving httpx's HTTPTransport a
``httpcore.ConnectionPool`` built with ``network_backend=``. That uses one private
attribute of httpx (``HTTPTransport._pool``). httpx and httpcore are pinned in
pyproject.toml, and tests/security/test_ssrf_transport.py fails loudly if the
hook stops being used. See docs/decisions/ADR-0003-ssrf-safe-transport.md.
"""

from __future__ import annotations

import logging
import socket
import ssl
import time
import typing
from collections.abc import Callable, Iterable
from concurrent.futures import TimeoutError as FutureTimeout

import certifi
import httpcore
import httpx

from app.monitoring.dns_lookup import LookupManager, ResolverBusyError
from app.monitoring.url_policy import URLPolicy, URLPolicyError, check_ip

logger = logging.getLogger(__name__)

Resolver = Callable[[str, int], list[str]]

# getaddrinfo() has no timeout of its own, so lookups run in a bounded pool with
# coalescing and a saturation guard (see dns_lookup.py). Lookups stop being accepted
# at 48 of the 64 threads, which leaves headroom for names that are healthy.
DNS_POOL_SIZE = 64
DNS_SATURATION = 48
DNS = LookupManager(DNS_POOL_SIZE, DNS_SATURATION)

USER_AGENT = "INCIVRA/0.4 (availability check)"


class DestinationBlockedError(httpcore.ConnectError):
    """The destination resolved to an address the SSRF policy forbids."""


class DNSResolutionError(httpcore.ConnectError):
    """The hostname could not be resolved."""


def system_resolver(host: str, port: int) -> list[str]:
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP)
    addresses: list[str] = []
    for _family, _type, _proto, _canon, sockaddr in infos:
        ip = str(sockaddr[0])
        if ip not in addresses:
            addresses.append(ip)
    return addresses


class Deadline:
    def __init__(self, seconds: float) -> None:
        self._end = time.monotonic() + seconds

    def remaining(self) -> float:
        return self._end - time.monotonic()

    def clamp(self, timeout: float | None, exc: type[Exception]) -> float:
        left = self.remaining()
        if left <= 0:
            raise exc("check deadline exceeded")
        return left if timeout is None else min(timeout, left)


class _DeadlineStream(httpcore.NetworkStream):
    """Wraps a network stream so no single read or write outlives the deadline."""

    def __init__(self, inner: httpcore.NetworkStream, deadline: Deadline) -> None:
        self._inner = inner
        self._deadline = deadline

    def read(self, max_bytes: int, timeout: float | None = None) -> bytes:
        return self._inner.read(max_bytes, self._deadline.clamp(timeout, httpcore.ReadTimeout))

    def write(self, buffer: bytes, timeout: float | None = None) -> None:
        self._inner.write(buffer, self._deadline.clamp(timeout, httpcore.WriteTimeout))

    def close(self) -> None:
        self._inner.close()

    def start_tls(
        self,
        ssl_context: ssl.SSLContext,
        server_hostname: str | None = None,
        timeout: float | None = None,
    ) -> httpcore.NetworkStream:
        tls = self._inner.start_tls(
            ssl_context,
            server_hostname=server_hostname,
            timeout=self._deadline.clamp(timeout, httpcore.ConnectTimeout),
        )
        return _DeadlineStream(tls, self._deadline)

    def get_extra_info(self, info: str) -> typing.Any:
        return self._inner.get_extra_info(info)


class PinnedNetworkBackend(httpcore.SyncBackend):
    """Resolve once, validate every address, connect to the validated IP."""

    def __init__(self, policy: URLPolicy, deadline: Deadline, resolver: Resolver) -> None:
        self._policy = policy
        self._deadline = deadline
        self._resolver = resolver
        self.dialed: list[str] = []  # exposed for tests and logs

    def _resolve(self, host: str, port: int) -> list[str]:
        wait = self._deadline.clamp(None, httpcore.ConnectTimeout)
        try:
            future = DNS.lookup(self._resolver, host, port)
        except ResolverBusyError as exc:
            raise DNSResolutionError(
                "DNS resolver is busy; check skipped to protect other monitors"
            ) from exc
        try:
            addresses = future.result(timeout=wait)
        except FutureTimeout as exc:
            raise httpcore.ConnectTimeout("DNS resolution timed out") from exc
        except (socket.gaierror, UnicodeError) as exc:
            raise DNSResolutionError("host name could not be resolved") from exc
        if not addresses:
            raise DNSResolutionError("host name resolved to no addresses")
        return addresses

    def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
    ) -> httpcore.NetworkStream:
        addresses = self._resolve(host, port)
        try:
            # ALL addresses must pass: a mixed public/private answer is refused,
            # otherwise the OS could pick the private one.
            for address in addresses:
                check_ip(address, self._policy)
        except URLPolicyError as exc:
            logger.warning("blocked destination host=%s addresses=%s", host, addresses)
            raise DestinationBlockedError("destination resolves to a non-public address") from exc

        last_error: OSError | None = None
        for address in addresses:
            connect_timeout = self._deadline.clamp(timeout, httpcore.ConnectTimeout)
            try:
                sock = socket.create_connection(
                    (address, port), timeout=connect_timeout, source_address=None
                )
            except TimeoutError as exc:
                raise httpcore.ConnectTimeout("connection timed out") from exc
            except OSError as exc:
                last_error = exc
                continue
            for option in socket_options or ():
                sock.setsockopt(*option)  # pragma: no cover - httpx passes none by default
            peer = sock.getpeername()[0]
            if peer.split("%", 1)[0] != address.split("%", 1)[0]:  # pragma: no cover
                sock.close()
                raise DestinationBlockedError("connected peer does not match validated address")
            self.dialed.append(address)
            return _DeadlineStream(httpcore._backends.sync.SyncStream(sock), self._deadline)
        raise httpcore.ConnectError("connection refused or unreachable") from last_error

    def connect_unix_socket(self, *args: typing.Any, **kwargs: typing.Any) -> typing.NoReturn:
        raise DestinationBlockedError("unix sockets are not allowed")


def default_ssl_context() -> ssl.SSLContext:
    return ssl.create_default_context(cafile=certifi.where())


def build_client(
    *,
    policy: URLPolicy,
    timeout_seconds: float,
    resolver: Resolver = system_resolver,
    ssl_context: ssl.SSLContext | None = None,
) -> tuple[httpx.Client, PinnedNetworkBackend]:
    """Build a single-use client for one check.

    One client per check means no connection reuse between checks, so every check
    resolves and validates the destination afresh.
    """
    deadline = Deadline(timeout_seconds)
    backend = PinnedNetworkBackend(policy, deadline, resolver)
    context = ssl_context or default_ssl_context()
    transport = httpx.HTTPTransport(verify=context, trust_env=False, retries=0)
    transport._pool = httpcore.ConnectionPool(  # see "Coupling note" above
        ssl_context=context,
        max_connections=1,
        max_keepalive_connections=0,
        http1=True,
        http2=False,
        retries=0,
        network_backend=backend,
    )
    client = httpx.Client(
        transport=transport,
        timeout=httpx.Timeout(timeout_seconds),
        follow_redirects=False,
        trust_env=False,  # never route through a proxy from environment variables
        headers={"User-Agent": USER_AGENT, "Accept": "*/*"},
    )
    return client, backend
