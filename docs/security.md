# Security

## Scope and the most important limitation

Since v0.2.0 INCIVRA is multi-user (ADR-0007, supersedes ADR-0006). Every
monitor, check result and incident belongs to one user; other users receive
`404` for it. TLS must be terminated in front of the app; the app does not serve HTTPS.

## Authentication and authorization

- **Passwords:** Argon2id (`argon2-cffi`), 12 to 128 characters, rehashed on login when parameters change. Users are created with the CLI; self-registration is off unless `INCIVRA_REGISTRATION_ENABLED=true`.
- **Sessions:** random 256-bit token in an `HttpOnly`, `SameSite=Strict`, `Secure` (default) cookie. Only the SHA-256 of the token is stored. Idle timeout 12 h, absolute 7 d, revoked on logout and on password change.
- **Login abuse:** failures are counted per username and per IP in PostgreSQL (shared by all processes); 5 failures lock the username for 15 minutes (10x that budget per IP). Unknown usernames are throttled identically and verified against a dummy hash, so responses and timing do not reveal which accounts exist.
- **Authorization:** every query is filtered by `owner_id`; a foreign object id returns `404`. Monitors without an owner (pre-0.2.0 data) are invisible until claimed.
- **CSRF:** `SameSite=Strict` cookie, `Origin`/`Sec-Fetch-Site` checks and JSON-only bodies, including on login and logout.
- **Quotas and limits:** per-user monitor quota, global monitor limit, request bodies capped at 16 KiB.
- **Not implemented:** self-service password reset (use `set-password`), MFA, roles/admin UI, per-endpoint API rate limits other than login.

Everything below protects the networks the server can reach and its users against hostile *input* and hostile *web pages*.

## Assets and threats

| Asset | Threat | Main control |
|---|---|---|
| Internal networks and cloud metadata reachable from the server | SSRF: a monitor URL pointing at `169.254.169.254`, `localhost`, `10.x`, or a public name that resolves to one | Two-layer URL and connection policy (below) |
| Monitor configuration | Cross-site request from a malicious page open in the same browser (CSRF) | `CrossSiteRequestMiddleware`, JSON-only bodies |
| Monitor configuration | DNS rebinding of the dashboard host name | `TrustedHostMiddleware` with an allow-list |
| Dashboard users | Script injection through monitor names, URLs or error text | Jinja2 auto-escaping, strict CSP without inline script or style, no `innerHTML` |
| Worker availability | Slow or huge responses, many hanging checks | 5 s total deadline, body never read, bounded thread pool, DNS pool |
| Database credentials | Leak through logs, errors or the repository | `SecretStr`, URL redaction in logs, generic 500 responses, `.env` git-ignored |
| Dependencies | Known-vulnerable or replaced packages | Upper-bounded versions, SHA-256 hashes in the lock files checked with `pip install --require-hashes` (image and CI), `pip-audit` |

## SSRF controls

The core problem: checking the IP of a host name and then calling
`httpx.get(url)` is not safe, because httpx resolves the name again when it
connects and a hostile DNS server can answer differently the second time.
INCIVRA closes that gap (ADR-0003).

**Layer 1: URL policy** (`app/monitoring/url_policy.py`), at create/update time
and again before every check:

- scheme `http` or `https` only; no user-info (`user:pass@`); no backslashes, spaces or control characters; at most 2048 characters
- port must be in `INCIVRA_ALLOWED_PORTS` (80, 443 by default), and an empty port (`host:`) is rejected
- host names must be syntactically valid (IDNA-checked, no empty labels); `localhost`, `*.localhost`, `*.local`, `*.internal` and single-label names are rejected
- IP literals, including legacy forms (`2130706433`, `0x7f.1`, `0177.0.0.1`), must be public
- IPv6 addresses that embed IPv4 (mapped `::ffff:`, NAT64 `64:ff9b::`, 6to4 `2002::`, compatible `::a.b.c.d`) are unwrapped and the embedded address is checked as well
- non-public means anything not globally routable: loopback, private, link-local, CGNAT `100.64/10`, multicast, reserved, documentation, benchmarking, `fec0::/10`, `192.88.99.0/24`, and so on

**Layer 2: connection** (`app/monitoring/safe_transport.py`), on every check:

- the name is resolved **once**, inside a custom httpcore network backend
- **every** returned address must be public, otherwise the check is `blocked` (a mixed answer is not "pick the good one")
- the socket connects to that exact validated IP
- TLS SNI and certificate verification still use the host name, so certificates are verified normally (tested with `trustme`: a wrong-name certificate fails)
- `follow_redirects=False`: a redirect to an internal address is recorded as a 3xx response and never followed
- `trust_env=False`: proxy variables from the environment are ignored
- the response body is never read; one 5 s deadline covers DNS, connect, TLS and headers

`INCIVRA_ALLOW_PRIVATE_TARGETS=true` disables the private-address rule. It
exists only so the test suite can monitor a local server. Never enable it on a
host that can reach a metadata endpoint or internal services.

## Web controls

- **Security headers** on every response, including errors: CSP
  `default-src 'self'; script-src 'self'; style-src 'self'; … frame-ancestors 'none'`,
  `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`,
  `Referrer-Policy: no-referrer`, `Permissions-Policy`,
  `Cross-Origin-Opener-Policy: same-origin`. API responses also get `Cache-Control: no-store`.
- **Cross-site requests:** POST/PUT/PATCH/DELETE are refused with `403` when
  `Sec-Fetch-Site` is `cross-site`, or when `Origin` doesn't match the request
  host. Bodies must be `application/json` (`415` otherwise), which an HTML form
  on another site cannot send without a CORS preflight. No CORS headers are
  ever sent.
- **Host header:** only `INCIVRA_ALLOWED_HOSTS` is accepted (`400` otherwise).
- **Input validation:** Pydantic schemas with `extra="forbid"`, length limits,
  interval bounds, the URL policy, and a limit of 200 monitors enforced under
  an advisory lock.
- **Errors:** unhandled exceptions are logged in full and return
  `{"detail":"Internal server error"}` without a stack trace.

## Logging

Logs are `key=value` lines on stdout. Monitor URLs are logged with credentials
and query strings removed (`redact_url`), because query strings often carry
tokens. The database URL is a `SecretStr` and never appears in logs or `repr`.

## Verification

Security behaviour is covered by automated tests, not only by review:

- `tests/unit/test_url_policy.py`: 78 cases of accepted and rejected URLs and IPs
- `tests/security/test_ssrf_transport.py`: the hook is installed; internal and mixed DNS answers are blocked at connect time; a name resolving to loopback never reaches the server; resolution happens once and the validated IP is dialled; redirects to the metadata service are not followed; Unix sockets and proxy environment variables are refused or ignored; TLS is verified against the host name, and an untrusted certificate fails
- `tests/integration/test_engine_and_incidents.py`: a server that sends its headers one byte at a time is stopped by the total deadline; a 50 MiB body is not downloaded
- `tests/security/test_http_security.py`: security headers (also on generic 500 responses), API responses not cached, cross-origin, cross-site, `Origin: null` and form-encoded writes refused, unknown host refused, HTML escaped

An independent review of the code was run before delivery. Its findings and
fixes are in [IMPLEMENTATION_LOG.md](project/IMPLEMENTATION_LOG.md).

## Residual risks

| Risk | Why it remains | Mitigation for later stages |
|---|---|---|
| No MFA, no self-service password reset, no API rate limit beyond login | Not required for the first deployment | Add when exposed to untrusted registrants |
| A legitimate public service can still be probed | Any public URL is a valid monitor by design | Per-user quota exists; add rate limits if registration is opened |
| DNS resolver load (now cross-user) | Resolution uses a bounded pool of 64 threads; one user's hostile names that never answer can delay other users' checks and cause false DOWN results | Async resolver, or per-host limits |
| Defence in depth on egress | Application-level checks are the only egress control in a local run | Network egress rules and IMDSv2 hop limit 1 (or blocking metadata) when deployed |
| Dependency on an httpx private attribute | The pinned transport hooks `HTTPTransport._pool` | Versions pinned; a test fails if the hook stops being used |
| Supply chain | Packages come from PyPI. A hash proves the file is the one that was locked, not that it was safe when it was locked | Hash-checked installs, `pip-audit`, Trivy image scan in CI; review every lock file change |

## Delivery pipeline and database credentials (0.5.1)
- **Script injection (fixed).** 0.5.0 pasted the `image_tag` input into a shell script after AWS sign-in. Now every typed or configured value is read from an environment variable, and `image_tag` must be a 40-character commit SHA. zizmor checks all workflows in CI.
- **Approval before apply.** Reviewers approve after the plan exists; the saved plan is hash-checked and applied as is; a guard blocks high-risk outcomes (ADR-0011).
- **Least privilege.** Plan roles are read-only and cannot be assumed by pull requests for production; the deploy role is assumable only from the approved GitHub Environment.
- **Database.** The API and worker connect as a role that can read and write rows but cannot change the schema (ADR-0012). No password is stored in Terraform state.
- **Residual risk.** A person who can merge to `main` and approve production can deploy anything: protect `main` and keep reviewers separate from authors. Dev and production share an AWS account.
