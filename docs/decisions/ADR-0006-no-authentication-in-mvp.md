# ADR-0006: No authentication in the MVP

- Status: Superseded by ADR-0007 (v0.2.0)
- Date: 2026-12-07

## Context

The specification limits this stage to a local, single-operator application.
Authentication done properly (password hashing, sessions, CSRF tokens, account
recovery, roles) is a substantial feature, and done badly it gives a false
sense of security.

## Decision

Ship without authentication, and make that explicit and hard to miss:

- bind to `127.0.0.1` in all documented commands;
- `TrustedHostMiddleware` with a localhost allow-list, against DNS rebinding;
- cross-site write protection, so a web page in the same browser cannot change monitors;
- a footer note in the UI and this ADR, the README and `docs/security.md`.

## Consequences

- Safe for local use by one person. **Not safe to expose on a network.**
- Before any shared deployment, add authentication: an identity-aware proxy
  (for example an ALB with OIDC, or oauth2-proxy) is the quickest option, or
  app-level sessions. This is a blocking item in `KNOWN_ISSUES.md`.
