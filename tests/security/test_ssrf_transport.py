"""SSRF tests at the connection layer: the real security boundary.

A fake resolver stands in for a hostile DNS server, so DNS-rebinding scenarios
are reproduced deterministically without touching the network.
"""

import ssl
import threading

import httpcore
import httpx
import pytest
import trustme

from app.models.enums import ErrorKind
from app.monitoring.checker import run_check
from app.monitoring.safe_transport import PinnedNetworkBackend, build_client
from app.monitoring.url_policy import URLPolicy

STRICT_ALL_PORTS = URLPolicy(allowed_ports=frozenset(range(1, 65536)))


def _fixed(*ips: str):
    def resolver(host: str, port: int) -> list[str]:
        return list(ips)

    return resolver


class _RebindingResolver:
    """Answers with an outside address first, then with an internal one (classic rebinding)."""

    def __init__(self) -> None:
        self.calls = 0

    def __call__(self, host: str, port: int) -> list[str]:
        self.calls += 1
        return ["192.0.2.10"] if self.calls == 1 else ["127.0.0.1"]  # TEST-NET-1, unroutable


def test_hook_is_installed() -> None:
    """Fails loudly if an httpx/httpcore upgrade stops using our network backend."""
    client, backend = build_client(policy=STRICT_ALL_PORTS, timeout_seconds=1)
    pool = client._transport._pool  # type: ignore[attr-defined]
    assert isinstance(pool, httpcore.ConnectionPool)
    assert pool._network_backend is backend
    client.close()


@pytest.mark.parametrize(
    "addresses",
    [
        ("127.0.0.1",),
        ("10.0.0.7",),
        ("169.254.169.254",),
        ("::1",),
        ("::ffff:127.0.0.1",),
        ("fd00::1",),
        ("100.64.1.1",),
        ("0.0.0.0",),
        ("93.184.215.14", "10.0.0.1"),  # one bad address taints the whole answer
    ],
)
def test_internal_destinations_blocked_at_connect(target, addresses) -> None:
    hits = target.state.hits
    out = run_check(
        f"http://innocent.example:{target.port}/ok",
        policy=STRICT_ALL_PORTS,
        timeout_seconds=2,
        resolver=_fixed(*addresses),
    )
    assert (out.is_up, out.error_kind) == (False, ErrorKind.BLOCKED)
    assert target.state.hits == hits  # the server was never contacted


def test_hostname_resolving_to_loopback_never_reaches_server(target) -> None:
    hits = target.state.hits
    out = run_check(
        f"http://evil-rebind.example:{target.port}/ok",
        policy=STRICT_ALL_PORTS,
        timeout_seconds=2,
        resolver=_fixed("127.0.0.1"),
    )
    assert out.error_kind is ErrorKind.BLOCKED
    assert target.state.hits == hits


def test_resolves_once_and_dials_the_validated_ip(target) -> None:
    """The name is resolved exactly once per connection and that IP is dialed.

    With a lab policy (private allowed) the rebinding resolver's FIRST answer is
    what gets dialed; a second lookup by the HTTP client would have produced
    127.0.0.1, which is where the test server actually listens.
    """
    resolver = _RebindingResolver()
    lab = URLPolicy(allowed_ports=frozenset({target.port}), allow_private=True)
    client, backend = build_client(policy=lab, timeout_seconds=1.5, resolver=resolver)
    with client, pytest.raises(httpx.HTTPError):
        client.get(f"http://rebind.example:{target.port}/ok")
    assert resolver.calls == 1
    assert "127.0.0.1" not in backend.dialed


def test_custom_resolver_is_what_connects(target) -> None:
    """'pulse.test' does not exist in real DNS; reaching the server proves pinning."""
    lab = URLPolicy(allowed_ports=frozenset({target.port}), allow_private=True)
    out = run_check(
        f"http://pulse.test:{target.port}/ok",
        policy=lab,
        timeout_seconds=2,
        resolver=_fixed("127.0.0.1"),
    )
    assert (out.is_up, out.status_code) == (True, 200)


def test_redirect_to_metadata_service_is_not_followed(target) -> None:
    lab = URLPolicy(allowed_ports=frozenset({target.port}), allow_private=True)
    out = run_check(target.url("/redirect-internal"), policy=lab, timeout_seconds=2)
    assert out.status_code == 302  # recorded, never followed to 169.254.169.254


def test_url_layer_rejects_before_any_network_io() -> None:
    def exploding_resolver(host: str, port: int) -> list[str]:
        raise AssertionError("resolver must not be called")

    out = run_check(
        "http://169.254.169.254/latest/meta-data/",
        policy=URLPolicy(),
        timeout_seconds=1,
        resolver=exploding_resolver,
    )
    assert out.error_kind is ErrorKind.BLOCKED


def test_unix_sockets_refused() -> None:
    from app.monitoring.safe_transport import Deadline, DestinationBlockedError

    backend = PinnedNetworkBackend(URLPolicy(), Deadline(1), _fixed("1.1.1.1"))
    with pytest.raises(DestinationBlockedError):
        backend.connect_unix_socket("/var/run/docker.sock")


def test_proxy_environment_is_ignored(monkeypatch, target) -> None:
    """A proxy variable would route around the IP checks; it must be ignored."""
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:1")
    lab = URLPolicy(allowed_ports=frozenset({target.port}), allow_private=True)
    out = run_check(target.url("/ok"), policy=lab, timeout_seconds=2)
    assert out.is_up


# --- TLS: pinning to an IP must not weaken certificate checks --------------------
@pytest.fixture(scope="module")
def tls_target():
    import http.server

    ca = trustme.CA()
    cert = ca.issue_cert("pulse.test")

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *args: object) -> None:
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    cert.configure_cert(ctx)
    server.socket = ctx.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    client_ctx = ssl.create_default_context()
    ca.configure_trust(client_ctx)
    yield server.server_address[1], client_ctx
    server.shutdown()


def test_tls_verifies_hostname_not_ip(tls_target) -> None:
    port, client_ctx = tls_target
    lab = URLPolicy(allowed_ports=frozenset({port}), allow_private=True)
    ok = run_check(
        f"https://pulse.test:{port}/",
        policy=lab,
        timeout_seconds=2,
        resolver=_fixed("127.0.0.1"),
        ssl_context=client_ctx,
    )
    assert ok.is_up
    wrong = run_check(
        f"https://other.test:{port}/",
        policy=lab,
        timeout_seconds=2,
        resolver=_fixed("127.0.0.1"),
        ssl_context=client_ctx,
    )
    assert wrong.error_kind is ErrorKind.TLS


def test_untrusted_certificate_rejected(tls_target) -> None:
    port, _ = tls_target
    lab = URLPolicy(allowed_ports=frozenset({port}), allow_private=True)
    out = run_check(
        f"https://pulse.test:{port}/", policy=lab, timeout_seconds=2, resolver=_fixed("127.0.0.1")
    )  # default trust store: test CA unknown
    assert out.error_kind is ErrorKind.TLS
