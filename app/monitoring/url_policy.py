"""SSRF policy: which URLs may be registered and which IP addresses may be dialed.

Two layers use this module:

* ``validate_monitor_url`` runs when a monitor is created or edited. It gives the
  user a clear error early, but it is NOT the security boundary: a hostname that
  looks harmless can resolve to an internal address later.
* ``check_ip`` runs inside ``safe_transport`` on every connection, against the
  address that is actually dialed. That is the security boundary.
"""

from __future__ import annotations

import ipaddress
import re
import socket
from dataclasses import dataclass, field
from urllib.parse import urlsplit

import httpx

IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address

# Hostnames that never point anywhere a public monitor should go.
_BLOCKED_HOSTNAMES = {"localhost", "localhost.localdomain", "ip6-localhost", "ip6-loopback"}
_BLOCKED_SUFFIXES = (".localhost", ".local", ".internal", ".localdomain", ".home.arpa", ".lan")

# NAT64 prefixes carry an IPv4 address in their last 32 bits (RFC 6052, RFC 8215).
_NAT64_PREFIXES = (
    ipaddress.IPv6Network("64:ff9b::/96"),
    ipaddress.IPv6Network("64:ff9b:1::/48"),
)
# Not covered by is_global on every supported Python version, so listed explicitly.
_EXTRA_BLOCKED_V4 = (
    ipaddress.IPv4Network("0.0.0.0/8"),
    ipaddress.IPv4Network("100.64.0.0/10"),  # carrier-grade NAT
    ipaddress.IPv4Network("192.0.0.0/24"),
    ipaddress.IPv4Network("192.88.99.0/24"),  # 6to4 relay anycast
    ipaddress.IPv4Network("198.18.0.0/15"),  # benchmarking
    ipaddress.IPv4Network("224.0.0.0/4"),  # multicast
    ipaddress.IPv4Network("240.0.0.0/4"),  # reserved + broadcast
)
_EXTRA_BLOCKED_V6 = (
    ipaddress.IPv6Network("fc00::/7"),  # unique local
    ipaddress.IPv6Network("fe80::/10"),  # link-local
    ipaddress.IPv6Network("fec0::/10"),  # site-local (deprecated, still deployed)
    ipaddress.IPv6Network("ff00::/8"),  # multicast
    ipaddress.IPv6Network("2001::/32"),  # Teredo
    ipaddress.IPv6Network("2001:db8::/32"),  # documentation
)

MAX_URL_LENGTH = 2048


class URLPolicyError(ValueError):
    """A URL or address is not allowed. The message is safe to show to users."""


@dataclass(frozen=True)
class URLPolicy:
    allowed_ports: frozenset[int] = field(default_factory=lambda: frozenset({80, 443}))
    allow_private: bool = False  # tests / isolated labs only


def _embedded_ipv4(ip: ipaddress.IPv6Address) -> ipaddress.IPv4Address | None:
    """Return an IPv4 address tunnelled inside an IPv6 one, if any."""
    if ip.ipv4_mapped is not None:
        return ip.ipv4_mapped
    if ip.sixtofour is not None:
        return ip.sixtofour
    for prefix in _NAT64_PREFIXES:
        if ip in prefix:
            return ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
    # IPv4-compatible (deprecated) ::a.b.c.d
    if int(ip) >> 32 == 0 and int(ip) > 1:
        return ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
    return None


def is_public_ip(ip: IPAddress) -> bool:
    """True only for addresses that are routable on the public internet."""
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.scope_id:
            return False
        inner = _embedded_ipv4(ip)
        if inner is not None:
            return is_public_ip(inner)
        if any(ip in net for net in _EXTRA_BLOCKED_V6):
            return False
    elif any(ip in net for net in _EXTRA_BLOCKED_V4):
        return False
    return bool(
        ip.is_global
        and not ip.is_multicast
        and not ip.is_reserved
        and not ip.is_loopback
        and not ip.is_link_local
        and not ip.is_unspecified
        and not ip.is_private
    )


def check_ip(ip_text: str, policy: URLPolicy) -> IPAddress:
    """Validate one resolved address; raise URLPolicyError if it may not be dialed."""
    try:
        ip = ipaddress.ip_address(ip_text.split("%", 1)[0])
    except ValueError as exc:
        raise URLPolicyError("resolved address is not a valid IP") from exc
    if policy.allow_private:
        return ip
    if not is_public_ip(ip):
        raise URLPolicyError(f"destination {ip} is not a public address")
    return ip


def _legacy_ipv4(host: str) -> ipaddress.IPv4Address | None:
    """Recognise numeric forms the OS resolver accepts: 2130706433, 0x7f.1, 0177.0.0.1."""
    if not host or not all(c in "0123456789abcdefxABCDEFX." for c in host):
        return None
    if not any(c.isdigit() for c in host):
        return None
    try:
        return ipaddress.IPv4Address(socket.inet_aton(host))
    except OSError:
        return None


_LABEL = re.compile(r"^(?!-)[a-z0-9-]{1,63}(?<!-)$")


def _check_host_syntax(url: str, host: str) -> None:
    """Reject host names the HTTP client could not connect to.

    The URL is parsed with the same library that later performs the request
    (httpx), so a URL accepted here cannot crash every check later on.
    """
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None
    if literal is not None or _legacy_ipv4(host) is not None:
        return  # numeric hosts are judged by the IP rules below, with clearer messages
    try:
        ascii_host = httpx.URL(url).raw_host.decode("ascii").rstrip(".").lower()
        for label in ascii_host.split("."):
            if label.startswith("xn--"):
                label.encode("ascii").decode("idna")  # malformed punycode raises
    except (httpx.InvalidURL, UnicodeError, ValueError) as exc:
        raise URLPolicyError("host name is not valid") from exc
    labels = ascii_host.split(".")
    if len(ascii_host) > 253 or not all(_LABEL.match(label) for label in labels):
        raise URLPolicyError("host name is not valid")
    if labels[-1].isdigit() and _legacy_ipv4(host) is None:
        raise URLPolicyError("host name is not valid")


def validate_monitor_url(raw: str, policy: URLPolicy) -> str:
    """Validate a user-supplied monitor URL and return it trimmed.

    Raises URLPolicyError with a user-facing message.
    """
    url = raw.strip()
    if not url:
        raise URLPolicyError("URL is required")
    if len(url) > MAX_URL_LENGTH:
        raise URLPolicyError(f"URL must be at most {MAX_URL_LENGTH} characters")
    if any(ord(c) < 0x21 or ord(c) == 0x7F for c in url) or "\\" in url:
        raise URLPolicyError("URL must not contain spaces, control characters or backslashes")
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as exc:
        raise URLPolicyError("URL is not valid") from exc
    scheme = parts.scheme.lower()
    if scheme not in {"http", "https"}:
        raise URLPolicyError("only http:// and https:// URLs are supported")
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        raise URLPolicyError("URLs with embedded credentials are not allowed")
    host = (parts.hostname or "").rstrip(".").lower()
    if not host:
        raise URLPolicyError("URL must include a host name")
    if parts.netloc.endswith(":"):
        raise URLPolicyError("URL has an empty port")
    _check_host_syntax(url, host)
    if port == 0:
        raise URLPolicyError("port 0 is not allowed")
    effective_port = port if port is not None else (443 if scheme == "https" else 80)
    if effective_port not in policy.allowed_ports:
        allowed = ", ".join(str(p) for p in sorted(policy.allowed_ports))
        raise URLPolicyError(f"port {effective_port} is not allowed (allowed: {allowed})")

    url = scheme + url[len(parts.scheme) :]  # canonical lower-case scheme
    if policy.allow_private:
        return url

    if host in _BLOCKED_HOSTNAMES or host.endswith(_BLOCKED_SUFFIXES):
        raise URLPolicyError("local and internal host names cannot be monitored")
    literal: IPAddress | None
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = _legacy_ipv4(host)
        if literal is not None:
            raise URLPolicyError("write IP addresses in standard dotted form") from None
    if literal is not None and not is_public_ip(literal):
        raise URLPolicyError("private, loopback and reserved addresses cannot be monitored")
    if literal is None and "." not in host:
        raise URLPolicyError("host name must be a fully qualified domain (e.g. example.com)")
    return url
