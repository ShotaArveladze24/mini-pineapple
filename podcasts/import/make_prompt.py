#!/usr/bin/env python3
"""Writes PROMPT.md next to this file (python3 podcasts/import/make_prompt.py)."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import ai  # noqa: E402


def text() -> str:
    return f"""# Podcasts: the request for sites without a feed

Only needed when the Pi finds neither a feed nor audio links on a site, and Claude Code is not set up on the Pi.
Paste it into a Claude session with web search on, then import the answer in Podcasts → ⚙️ Settings.
The app's copy button gives this same text with your own sites. Answer format: [`template.json`](template.json).

~~~~text
{ai.build_prompt(["https://www.example.org/podcast"])}
~~~~
"""


if __name__ == "__main__":
    (HERE / "PROMPT.md").write_text(text(), encoding="utf-8")
    print("PROMPT.md written")
