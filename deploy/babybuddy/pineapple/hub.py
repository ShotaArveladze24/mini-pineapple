"""Sign-in through the Pineapple Hub.

The hub proxies every request to Baby Buddy and adds X-Hub-Secret (the secret it wrote into the app folder's .env as
HUB_SECRET), X-Hub-User (Telegram ID, 0 for the hub admin without one), X-Hub-Name and X-Hub-Admin, and
X-Hub-Lang when the person chose a language in the hub. With HUB_SECRET set:

* HubGateMiddleware refuses every request without the right secret (403), so only the hub reaches Baby Buddy;
* HubLoginMiddleware signs the request in as the Baby Buddy user "hub-<telegram id>", created the first time.
  Everybody the hub lets in is a full Baby Buddy user (a "superuser" in Baby Buddy's terms: can record feedings,
  sleep, etc.); the hub admin is also staff (Baby Buddy's settings and users pages). A language chosen in the hub
  becomes the person's Baby Buddy language.
"""

import hmac
import os
import re
from urllib.parse import unquote, urlsplit

from django.contrib.auth import get_user_model, login
from django.http import HttpResponseForbidden

SECRET = os.environ.get("HUB_SECRET", "")
LANGUAGES = {"it": "it", "es": "es", "en": "en-GB"}  # the hub's codes in Baby Buddy's own list
_USER_RE = re.compile(r"^\d{1,20}$")


class HubGateMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not SECRET:
            return self.get_response(request)
        got = request.META.get("HTTP_X_HUB_SECRET", "")
        if not hmac.compare_digest(got.encode(), SECRET.encode()):
            response = HttpResponseForbidden("Open this app from the Pineapple Hub.")
            response["X-Hub-Required"] = "1"
            return response
        # The hub is reached over HTTPS but talks plain HTTP to us: use the page's scheme for the CSRF check
        source = request.META.get("HTTP_ORIGIN") or request.META.get("HTTP_REFERER") or ""
        parts = urlsplit(source)
        if parts.scheme == "https" and parts.netloc == request.META.get("HTTP_HOST"):
            request.META["wsgi.url_scheme"] = "https"
        return self.get_response(request)


class HubLoginMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        telegram_id = request.META.get("HTTP_X_HUB_USER", "")
        if SECRET and _USER_RE.match(telegram_id):
            self._sign_in(request, telegram_id)
            self._speak(request)
        return self.get_response(request)

    @staticmethod
    def _speak(request):
        """Baby Buddy's language middleware, later in the chain, reads it from the person's settings."""
        wanted = LANGUAGES.get(request.META.get("HTTP_X_HUB_LANG", ""))
        settings = getattr(request.user, "settings", None)
        if wanted and settings is not None and settings.language[:2] != wanted[:2]:
            settings.language = wanted
            settings.save()

    @staticmethod
    def _sign_in(request, telegram_id):
        username = "hub-admin" if telegram_id == "0" else f"hub-{telegram_id}"
        admin = request.META.get("HTTP_X_HUB_ADMIN") == "1"
        name = unquote(request.META.get("HTTP_X_HUB_NAME", ""))[:150]
        current = request.user if request.user.is_authenticated else None
        if current is not None and current.username == username and current.is_staff == admin:
            return
        User = get_user_model()
        user, created = User.objects.get_or_create(username=username, defaults={"first_name": name})
        if created:
            user.set_unusable_password()
        changed = created
        if not user.is_superuser or user.is_staff != admin:
            user.is_superuser = True
            user.is_staff = admin
            changed = True
        if name and user.first_name != name:
            user.first_name = name
            changed = True
        if changed:
            user.save()
        login(request, user, backend="django.contrib.auth.backends.ModelBackend")
        request._cached_user = user
