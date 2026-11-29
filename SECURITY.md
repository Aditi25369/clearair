# Security and privacy notes

## What is collected
Nothing is stored. A request carries a place (rounded to about 1 km), coarse household flags and an optional question. The server keeps no database or files; logs hold method, path, status, duration and a request id, never user text.

## Third parties
- **Open-Meteo** receives rounded coordinates or a city search text. No household data.
- **Google Gemini** (only if enabled) receives: place name (identifier patterns masked), today's air numbers, coarse household facts (for example "young children", "someone with a heart or lung condition"), commute mode and distance, and the question if asked (masked). No names, addresses or phone numbers are needed. Untick "Use AI" to avoid this entirely.

## Threat model

| Threat | Mitigation |
|---|---|
| Prompt injection via place name or question | Per-request random fence tag, "data not instructions" rule, injection patterns flagged, outputs schema-validated, only known action ids accepted |
| Hallucinated numbers or advice | Candidate actions come from a curated library; any AI text containing a number not in the supplied facts is replaced with built-in text and reported |
| Unsafe health guidance | No diagnosis or dosing; emergency-symptom and self-harm phrases bypass the AI and return urgent-help guidance; CO safety is a top-priority action when fuel heaters are used |
| XSS | CSP without `unsafe-inline`; UI builds the DOM from text nodes only (tested: no `innerHTML`) |
| SSRF | Outbound calls only to two fixed Open-Meteo hosts, redirects disabled, response size capped |
| Abuse and cost | Per-client rate limit, body cap, bounded fields, caches for air data and identical AI requests |
| Data leakage in errors | Generic 500s; 422s name fields, never values; docs endpoints disabled |
| Unauthorised use | Optional bearer token with constant-time comparison |
| Location privacy | Coordinates rounded before any outbound call; geolocation only on user click |

## Not covered
Rate limits are per process. Air data is third-party and unauthenticated. Run `pip-audit` before production. Sensitive health flags are coarse by design; do not type medical details into the question box.
