"""Hub texts in English, Italian and Spanish.

The templates stay plain English HTML: Mini Pineapple's AutoTranslate turns their static text into
lookups when they are compiled (app/i18n.py). Python messages use t("..."). Catalogues:
hub/locales/it.json and es.json; check them with:  python -m hub.i18n_check
"""

import json
from contextvars import ContextVar
from pathlib import Path

from markupsafe import Markup

LANGUAGES = {"en": "English", "it": "Italiano", "es": "Español"}
SHORT = {"en": "EN", "it": "IT", "es": "ES"}
_DIR = Path(__file__).parent / "locales"
CATALOG: dict[str, dict[str, str]] = {
    code: json.loads((_DIR / f"{code}.json").read_text(encoding="utf-8")) if (_DIR / f"{code}.json").exists() else {}
    for code in LANGUAGES if code != "en"
}
_current: ContextVar[str] = ContextVar("hub_lang", default="en")


def get_lang() -> str:
    return _current.get()


def use(code: str):
    return _current.set(code if code in LANGUAGES else "en")


def reset(token) -> None:
    _current.reset(token)


def pick(cookie: str | None, accept_language: str | None) -> str:
    """The language cookie, else the browser's first known language, else English."""
    if cookie in LANGUAGES:
        return cookie
    for part in (accept_language or "").split(","):
        code = part.split(";")[0].strip().lower()[:2]
        if code in LANGUAGES:
            return code
    return "en"


def _lookup(text: str) -> str:
    return CATALOG.get(_current.get(), {}).get(text) or text


def N_(text: str) -> str:
    """Marks a text for the catalogues; it is translated where it is shown (e.g. app descriptions)."""
    return text


def t(text: str, /, **kw) -> str:
    """Translate (plain text, for Python code)."""
    out = _lookup(text)
    return out.format(**kw) if kw else out


def tm(text, /, **kw) -> Markup:
    """Translate for templates: the catalogue text is trusted, the arguments are escaped (unless Markup)."""
    if text is None:
        return Markup("")
    out = Markup(_lookup(str(text)))
    return out.format(**kw) if kw else out


def js(text: str, /, **kw) -> Markup:
    """A translated JavaScript string literal for an HTML attribute, e.g. onsubmit="return confirm(...)"."""
    s = t(text, **kw).replace("\\", "\\\\").replace("'", "\\'").replace("\n", " ")
    return Markup("'") + Markup.escape(s) + Markup("'")
