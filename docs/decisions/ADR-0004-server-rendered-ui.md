# ADR-0004: Server-rendered UI with Jinja2 and vanilla JavaScript

- Status: Accepted
- Date: 2026-12-07

## Context

The dashboard needs live-ish status, charts and a monitor form. The project's
focus is backend and operations; a front-end build chain would add maintenance
and supply-chain surface.

## Options

- **SPA (React/Vue + bundler):** rich, but adds Node tooling, a second dependency tree and a second deployable.
- **HTMX:** small, but its default patterns lean on inline attributes, and a strict CSP needs extra care.
- **Jinja2 pages + HTML fragments under `/ui/...` + about 300 lines of vanilla JS:** no build step, works with `script-src 'self'`.

## Decision

Render pages and fragments on the server. Charts are SVG built in Python. The
JS refreshes fragments every 15 s, opens dialogs, and sends JSON to the public
API. It never uses `innerHTML` with strings.

## Consequences

- One deployable, one dependency tree, strict CSP with no exceptions.
- The browser uses the same JSON API as any other client, so the API is exercised by the UI.
- Polling every 15 s is fine for a handful of viewers. Server-sent events would be the next step if needed.
