"""Baby Buddy's own settings, plus: Italian by default, sign-in through Pineapple Hub (pineapple/hub.py) and the
📖 Guida per neogenitori (pineapple/guide.py, at /guida/)."""

from pathlib import Path

from babybuddy.settings.base import *  # noqa: F401,F403
from babybuddy.settings.base import MIDDLEWARE, TEMPLATES

# New people start in Italian (each person can change it in their Baby Buddy settings)
LANGUAGE_CODE = "it"

MIDDLEWARE = ["pineapple.hub.HubGateMiddleware"] + list(MIDDLEWARE)
MIDDLEWARE.insert(
    MIDDLEWARE.index("django.contrib.auth.middleware.AuthenticationMiddleware") + 1,
    "pineapple.hub.HubLoginMiddleware",
)

ROOT_URLCONF = "pineapple.urls"
TEMPLATES[0]["DIRS"] = [str(Path(__file__).resolve().parent / "templates"), *TEMPLATES[0]["DIRS"]]
