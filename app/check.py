"""Run `python -m app.check` to test your Gemini key from this terminal and see the real error."""
from __future__ import annotations

import sys

from .config import load_settings


def main() -> int:
    s = load_settings()
    if not (s.gemini_api_key or s.use_vertex):
        print("No GEMINI_API_KEY is set in this terminal. Set it, then run this again.")
        return 1
    key = s.gemini_api_key or ""
    print(f"Key found: {len(key)} characters, starts with '{key[:3]}'. Model: {s.model}")
    try:
        import google.genai as genai
        print("google-genai version:", getattr(genai, "__version__", "unknown"))
        client = genai.Client(vertexai=True) if s.use_vertex else genai.Client(api_key=key)
        reply = client.models.generate_content(model=s.model, contents="Reply with the single word OK.")
        print("SUCCESS. Gemini replied:", (reply.text or "").strip()[:80])
        return 0
    except Exception as exc:  # show everything: this is a local diagnostic
        print("FAILED:", type(exc).__name__, getattr(exc, "code", ""))
        print(str(exc)[:700])
        return 2


if __name__ == "__main__":
    sys.exit(main())
