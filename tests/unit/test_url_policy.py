import ipaddress

import pytest

from app.monitoring.url_policy import (
    URLPolicy,
    URLPolicyError,
    check_ip,
    is_public_ip,
    validate_monitor_url,
)

POLICY = URLPolicy()


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com",
        "http://example.com/health?x=1",
        "https://api.example.co.uk:443/v1/status",
        "https://münchen.de/",
        "https://xn--mnchen-3ya.de/",
        "http://93.184.215.14/",
        "  https://example.com/padded  ",
    ],
)
def test_accepts_public_http_urls(url: str) -> None:
    assert validate_monitor_url(url, POLICY) == url.strip()


@pytest.mark.parametrize(
    ("url", "message"),
    [
        ("", "required"),
        ("ftp://example.com", "only http"),
        ("file:///etc/passwd", "only http"),
        ("gopher://example.com", "only http"),
        ("javascript:alert(1)", "only http"),
        ("https://user:pw@example.com", "credentials"),
        ("https://user@example.com", "credentials"),
        ("https://example.com:8080", "port 8080"),
        ("https://example.com:22", "port 22"),
        ("http://localhost", "local and internal"),
        ("http://LOCALHOST.", "local and internal"),
        ("http://app.localhost", "local and internal"),
        ("http://printer.local", "local and internal"),
        ("http://db.internal", "local and internal"),
        ("http://intranet", "fully qualified"),
        ("http://127.0.0.1", "private"),
        ("http://10.1.2.3", "private"),
        ("http://172.16.0.1", "private"),
        ("http://192.168.1.1", "private"),
        ("http://169.254.169.254/latest/meta-data", "private"),
        ("http://100.64.0.1", "private"),
        ("http://0.0.0.0", "private"),
        ("http://[::1]", "private"),
        ("http://[fd00::1]", "private"),
        ("http://[fe80::1]", "private"),
        ("http://[::ffff:127.0.0.1]", "private"),
        ("http://[::ffff:169.254.169.254]", "private"),
        ("http://[64:ff9b::a9fe:a9fe]", "private"),  # NAT64 of 169.254.169.254
        ("http://[2002:a00:1::]", "private"),  # 6to4 of 10.0.0.1
        ("http://2130706433", "dotted form"),  # 127.0.0.1 as a decimal
        ("http://0x7f.1", "dotted form"),
        ("http://0177.0.0.1", "dotted form"),
        ("http://exa mple.com", "spaces"),
        ("http://example.com\\@evil.com", "backslash"),
        ("https://" + "a" * 2050 + ".com", "at most"),
        # Regression (independent review, finding 2): URLs that used to crash every check.
        ("http://☃.com/", "not valid"),
        ("http://xn--zz.com/", "not valid"),
        ("http://xn--.com/", "not valid"),
        ("http://exa<mple.com", "not valid"),
        ("http://a..com", "not valid"),
        ("http://1.2.3.4.5", "not valid"),
        ("http://example.com:", "empty port"),
        # Regression (finding 4)
        ("http://[fec0::1]", "private"),
        ("http://192.88.99.1", "private"),
    ],
)
def test_rejects_unsafe_urls(url: str, message: str) -> None:
    with pytest.raises(URLPolicyError, match=message):
        validate_monitor_url(url, POLICY)


def test_custom_port_allowed_when_configured() -> None:
    policy = URLPolicy(allowed_ports=frozenset({443, 8443}))
    assert validate_monitor_url("https://example.com:8443/", policy)


def test_lab_policy_allows_loopback() -> None:
    policy = URLPolicy(allowed_ports=frozenset({8000}), allow_private=True)
    assert validate_monitor_url("http://127.0.0.1:8000/ok", policy)


@pytest.mark.parametrize(
    "ip",
    [
        "127.0.0.1",
        "10.0.0.1",
        "172.31.255.255",
        "192.168.0.1",
        "169.254.169.254",
        "100.64.0.1",
        "0.0.0.0",
        "224.0.0.1",
        "255.255.255.255",
        "198.18.0.1",
        "::1",
        "::",
        "fe80::1",
        "fc00::1",
        "ff02::1",
        "::ffff:10.0.0.1",
        "64:ff9b::7f00:1",
        "2002:7f00:1::",
        "2001::1",
        "2001:db8::1",
        "::127.0.0.1",
    ],
)
def test_non_public_ips(ip: str) -> None:
    assert not is_public_ip(ipaddress.ip_address(ip))
    with pytest.raises(URLPolicyError):
        check_ip(ip, POLICY)


@pytest.mark.parametrize("ip", ["93.184.215.14", "1.1.1.1", "8.8.8.8", "2606:4700::1111"])
def test_public_ips(ip: str) -> None:
    assert is_public_ip(ipaddress.ip_address(ip))
    check_ip(ip, POLICY)
