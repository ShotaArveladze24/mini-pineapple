"""Baby Buddy's own settings, plus: Italian by default, and sign-in through Pineapple Hub (pineapple/hub.py)."""

from babybuddy.settings.base import *  # noqa: F401,F403
from babybuddy.settings.base import MIDDLEWARE

# New people start in Italian (each person can change it in their Baby Buddy settings)
LANGUAGE_CODE = "it"

MIDDLEWARE = ["pineapple.hub.HubGateMiddleware"] + list(MIDDLEWARE)
MIDDLEWARE.insert(
    MIDDLEWARE.index("django.contrib.auth.middleware.AuthenticationMiddleware") + 1,
    "pineapple.hub.HubLoginMiddleware",
)
