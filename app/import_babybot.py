"""Import care data from the BabyBot project.

Usage (on the Pi, from the mini-pineapple folder):
    .venv/bin/python -m app.import_babybot /var/lib/babybot/babybot.db
Running it twice does not create duplicates.
"""

import sys

from .care import import_babybot
from .db import SessionLocal, init_db


def main() -> None:
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(1)
    init_db()
    with SessionLocal() as s:
        counts = import_babybot(s, sys.argv[1])
    print("Imported:", ", ".join(f"{k}: {v}" for k, v in counts.items()))


if __name__ == "__main__":
    main()
