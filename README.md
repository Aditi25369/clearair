# ClearAir

**Breathe easier through smoggy winters.** ClearAir gives families, schools and communities a plan for today's air: when to go out, how to clean the air at home, what to change in how you cook, heat and travel, and **how much each choice actually changes** what you breathe.

General wellbeing information, not medical advice.

## What it does

1. **Reads your air.** Live PM2.5 for your city (Open-Meteo / CAMS, free, no key), or a sample scenario, or a reading you type in. Shows the next 24 hours, your cleanest and worst windows, and how far above the WHO guideline you are.
2. **Tailors the advice** to your household: children, older adults, heart or lung conditions, how draughty your home is, when you open windows, how you cook and heat, how you travel, your budget, and whether you plan for a family, a school or a community.
3. **Explains the direct impact.** A transparent exposure model estimates the PM2.5 you breathe over a typical day with and without the plan, with a range, a ranked list of which changes matter most, and the CO2 saved by greener commutes. Every assumption is shown.
4. **Answers questions** ("Can I burn leaves?", "Should we air the house?") from a curated advice library. Serious-symptom questions skip the AI and go straight to emergency guidance.
5. **Exports** a plan to download or print for the fridge, the school noticeboard or the residents' group. Advice can be written in 8 Indian languages by the AI.

## How the six judging parameters are addressed

| Parameter | What was done |
|---|---|
| **Problem statement alignment** | Location-aware (live air data + geocoding); low-emission **daily routines** (hour-by-hour schedule); **indoor air hacks** (ventilation timing, sealing, DIY filter box, purifier use, cooking, no incense or coils); **sustainable alternatives** (transit, carpool, clean cooking and heating, no open burning, community actions); **direct impact explained** with numbers and assumptions; built for **families and communities** (family, school, community modes, neighbour alert circles, clean-air rooms, school AQI protocol). |
| **Code quality** | Small single-purpose modules, full type hints, Pydantic contracts, no global state except two bounded caches, ruff-clean (`ruff check` in CI), a curated knowledge base kept as data, a pure and testable impact model. |
| **Security** | See SECURITY.md. Highlights: strict CSP with no inline script or style, no `innerHTML`, allow-listed outbound hosts only, coordinates rounded to about 1 km, nothing stored or logged, validation errors never echo input, rate limiting, optional bearer token, constant-time compare, prompt-injection fencing, and **AI output checks** (unknown action ids dropped, any number not present in the supplied data causes the text to be replaced). |
| **Efficiency** | Gzip responses, 15-minute air-data cache per 1 km cell, 30-minute cache of identical AI requests (saves calls and cost), automatic model fallback on 503/429, no front-end framework (about 31 KB of static files in total), and an offline path that needs no AI or network. Measured here: offline plan in about 3 ms, 15.6 KB raw and 5.2 KB gzipped. Live latency depends on Open-Meteo and Gemini. |
| **Testing** | 43 tests: AQI maths against EPA breakpoints, air-data parsing and caching with a mocked network, knowledge-selection rules, impact-model properties (plan never worse, no claims on clean days, ranges ordered), AI guard behaviour with a stub model (hallucinated numbers and ids, caching, fallback, prompt injection), emergency routing, API behaviour and security headers, log hygiene, and **accessibility checks including computed WCAG contrast for every colour pair in light and dark mode**. The UI was also driven end to end in a simulated browser. |
| **Accessibility** | Skip link, one h1, labelled controls (checked by test), 44 px touch targets, visible focus, full keyboard use, live regions announcing progress and results, charts with a text summary and a full data table, colour is never the only signal (labels and AQI numbers always shown), light and dark themes, reduced-motion support, `lang` set, print stylesheet, no auto-playing or time limits. |

## How the impact numbers work (and their limits)

The model estimates the PM2.5 a person **breathes** over a typical weekday, weighting each hour's air by breathing rate (exercise about 2.5 times resting), and by where you are (outdoors, in transit, at work or school, at home). Indoor air follows outdoor air with a lag; sealing, windows, a purifier or DIY filter box, an N95, timing outdoor exercise, and working from home each change a parameter. The result is run with weaker and stronger protection values to produce a **range**, and each lever is removed in turn to rank what matters most.

It is a planning estimate, not a measurement. It does **not** model indoor sources (cooking smoke, incense, coils), which can matter as much as outdoor air in some homes. Emission factors for commutes are rough typical values.

## Run it

```bash
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
export GEMINI_API_KEY=your_key      # optional; free key: https://aistudio.google.com/apikey
python -m app.check                 # optional: tests your key and prints the real error
uvicorn app.main:app --port 8080    # open http://localhost:8080
python -m pytest -q && ruff check app tests
```

Works without a key (curated advice, no AI wording) and without internet (sample scenarios or a typed-in AQI).

## Deploy

**Render (backend, serves the site too):** push to GitHub, New > Blueprint, pick the repo (`render.yaml`), paste `GEMINI_API_KEY`. Open the Render URL.
**Vercel (optional front door):** set the Render URL in the `rewrites` of `vercel.json`, import the repo, framework "Other".

## Honest limits

- **Air data is modelled, not measured.** For India, the free source is a coarse (tens of km) global model. Street-level air, especially in severe smog, can be considerably worse. A live-sensor source (for example CPCB) would be a worthwhile upgrade.
- AQI shown uses US EPA PM2.5 bands. India's CPCB bands differ, so PM2.5 is always shown too.
- The advice library is curated and conservative (about 30 actions, each with an evidence label), not a clinical guideline. It never gives medical advice.
- AI translations to other languages may contain mistakes; the numbers and action ids are protected by the checks, but wording is not guaranteed.
- The Gemini request path was built against the SDK and tested with a stub model and a connection error; it was not exercised against the live API in the build environment. Run `python -m app.check` once with your key.
- Rate limiting and caches are per process.

## Layout

```
app/  main.py (API)  planner.py (plan + AI merge)  impact.py (exposure model)  knowledge.py (advice library)
      airdata.py (Open-Meteo, samples)  aqi.py  qa.py  guard.py (AI output checks)  report.py  security.py
      llm.py (Gemini, model fallback)  retrieval.py  redact.py  static/ (UI)
tests/  43 tests    SECURITY.md    render.yaml  vercel.json  Dockerfile
```
