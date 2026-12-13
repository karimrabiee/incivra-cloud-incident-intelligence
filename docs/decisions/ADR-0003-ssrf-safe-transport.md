# ADR-0003: SSRF protection at the connection layer

- Status: Accepted
- Date: 2026-12-07

## Context

Users submit URLs that the server fetches. Without controls, a monitor for
`http://169.254.169.254/` reads cloud instance credentials, and
`http://10.0.0.5/admin` probes the internal network. Checking the URL text is
not enough:

1. A public-looking name can resolve to a private address.
2. **DNS rebinding:** if the app resolves the name to check it and the HTTP
   library resolves it again to connect, a hostile DNS server can return a
   public address the first time and a private one the second.
3. Redirects can point to internal addresses.
4. Proxy environment variables can send the request elsewhere.

## Options

| Option | Verdict |
|---|---|
| Validate URL text only | Fails cases 1 and 2 |
| Resolve, validate, then pass the IP in the URL with a `Host` header | Breaks TLS: SNI and certificate checks would use the IP |
| Egress proxy (e.g. Smokescreen) | Strong, and a good *additional* layer when deployed; too heavy for a local MVP |
| **Custom httpcore network backend that resolves once, validates all answers and dials the validated IP** | Closes 1 and 2 and keeps TLS correct |

## Decision

`PinnedNetworkBackend` subclasses httpcore's `SyncBackend`. In
`connect_tcp(host, port)` it resolves the name (bounded by the check deadline),
refuses the connection if **any** address is non-public, and connects to the
validated IPs in order, moving to the next one only if a connection is refused.
After connecting it confirms the socket's peer is the address it validated. httpcore then calls `start_tls(server_hostname=host)` on the
returned stream, so SNI and certificate verification use the original name.
The stream is wrapped so every read and write respects one total deadline.

The client uses `follow_redirects=False`, `trust_env=False`, `retries=0`, and
never reads the body. A new client is built for each check, so no connection
is reused across checks.

## Consequences

- The backend is attached through `httpx.HTTPTransport._pool`, a private
  attribute. `httpx` (>=0.28,<0.30) and `httpcore` (>=1.0.5,<1.1) are pinned,
  and `test_hook_is_installed` plus the connect-time tests fail if an upgrade
  breaks the hook. Every httpx/httpcore upgrade must be reviewed against this ADR.
- Rejecting a mixed DNS answer (one public and one private address) can mark a
  misconfigured but working site as blocked. That is deliberate.
- Defence in depth is still recommended when deployed: network egress rules,
  and IMDSv2 with hop limit 1 on AWS.
