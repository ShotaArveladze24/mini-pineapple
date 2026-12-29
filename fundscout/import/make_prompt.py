#!/usr/bin/env python3
"""Writes PROMPT.md and PROMPT-TRENDS.md next to this file: the two requests with the default criteria
(python3 fundscout/import/make_prompt.py). In the app, the "Copy" buttons give them with the Admin's criteria."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import funding  # noqa: E402
import trends  # noqa: E402

CRITERIA = {"topics": list(funding.DEFAULT_TOPICS), "keywords": [], "excluded": [], "min_usd": funding.DEFAULT_MIN_USD,
            "max_usd": funding.DEFAULT_MAX_USD, "lang": "en"}


def page(title: str, template: str, schema: str, extra: str, prompt: str) -> str:
    return f"""# Funding Scout: {title}

Paste this into a Claude session with web search on, or schedule it there: it carries no date, each run uses its own.
It saves a JSON file in the format [`{template}`]({template}) ([JSON Schema]({schema})), which you then upload in
Funding Scout → 📥 Import. The app's copy button gives this same text with the criteria the Admin has set{extra};
this copy has the default ones.

~~~~text
{prompt}
~~~~
"""


def texts() -> dict:
    return {
        "PROMPT.md": page("the request for calls", "template.json", "funding-scout.schema.json",
                          " (topics, keywords,\nminimum and maximum amount)", funding.build_prompt(CRITERIA)),
        "PROMPT-TRENDS.md": page("the request for trends", "trends-template.json", "funding-trends.schema.json",
                                 " (areas to watch, topics\nfollowed or hidden)",
                                 trends.build_prompt(CRITERIA, list(trends.DEFAULT_AREAS), [], []))}


if __name__ == "__main__":
    for name, content in texts().items():
        (HERE / name).write_text(content, encoding="utf-8")
        print(f"{name} written")
