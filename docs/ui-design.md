# INCIVRA interface design

## Direction: "observatory"

A deep ink band (Abyss `#0B1228`) carries the logo and the single statement that
matters, the state of the fleet, over faint orbital rings. The rings are the brand
motif and take the colour of that state: brass when healthy, amber when failing,
coral when down. Below the band is a quiet vellum workspace (`#EEF0F5`, dark scheme
`#070B1A`). Only three things are coloured: brass (brand ornament and the main action
on the band), state colours (always paired with a shape and a word), and indigo
(things you can click).

## Logo

A lowercase "i": the stem is a capsule, the dot is a satellite on a ring. It reads as
an incident marker and as an observatory. The wordmark is INCIVRA set in
Bricolage Grotesque with wide tracking. Source: `app/templates/partials/mark.html`
(inline, themeable) and `app/static/favicon.svg`.

## Type

Headlines and figures: Bricolage Grotesque (variable weight 200 to 800, width 75 to 100),
set condensed for numbers and headlines. Reading text: Instrument Sans (variable).
Both are self-hosted woff2 (SIL OFL), so the strict CSP (`font-src 'self'`) holds.

## Structure

- Top bar, breadcrumb and hero share one full-bleed ink surface (`.topbar`, `.crumbs`, `.hero`).
- Hero: the fleet or monitor condition as a sentence, plus four facts.
- Panels: monitors table with a 60-check strip per monitor, incidents timeline, check history.
- Sign-in uses the band for the whole screen.

## Quality floor

Responsive down to 360 px (the table becomes stacked rows), visible keyboard focus
(brass on the band, indigo elsewhere), light and dark schemes, reduced motion respected,
status never conveyed by colour alone. No page-load animation: the hero is re-rendered
every 15 s, so motion would replay.
