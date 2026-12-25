#!/usr/bin/env python3
"""Writes PROMPT.md next to this file: the request with the default criteria (python3 fundscout/import/make_prompt.py).
In the app, "Copy the request" gives the same text with today's date and the Admin's current criteria."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import funding  # noqa: E402

DATE = "YYYY-MM-DD"


def text() -> str:
    crit = {"topics": list(funding.DEFAULT_TOPICS), "keywords": [], "excluded": [], "min_usd": funding.DEFAULT_MIN_USD,
            "max_usd": funding.DEFAULT_MAX_USD, "lang": "en"}
    return f"""# Funding Scout: the request for another AI session

Paste this into a Claude session with web search on. It saves a JSON file in the format
[`template.json`](template.json) ([JSON Schema](funding-scout.schema.json)), which you then upload in
Funding Scout → 📥 Import. The app's "📋 Copy the request" button gives this same text with today's date and the
criteria the Admin has set (topics, keywords, minimum and maximum amount); this copy has the default criteria, and
YYYY-MM-DD stands for today's date.

~~~~text
{funding.build_prompt(crit, DATE)}
~~~~
"""


if __name__ == "__main__":
    (HERE / "PROMPT.md").write_text(text(), encoding="utf-8")
    print("PROMPT.md written")
