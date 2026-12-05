"""Interface translations: English source text -> Italian / Spanish (app/locales/*.json).

The English text itself is the key, so a missing translation simply shows English.
The web sets the language per request (household setting in Settings); the Telegram bot stays in English.
"""

from __future__ import annotations

import json
from contextvars import ContextVar
from datetime import date, datetime
from pathlib import Path

from markupsafe import Markup

LANGUAGES = {"en": "English", "it": "Italiano", "es": "Español"}
_DIR = Path(__file__).parent / "locales"
CATALOG: dict[str, dict[str, str]] = {
    code: json.loads((_DIR / f"{code}.json").read_text(encoding="utf-8")) if (_DIR / f"{code}.json").exists() else {}
    for code in LANGUAGES if code != "en"
}

_current: ContextVar[str] = ContextVar("lang", default="en")
site_language = "en"  # loaded from the database at startup, changed in Settings

WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
WEEKDAYS_SHORT = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December"]
MONTHS_SHORT = ["Jan", "Feb", "Mar", "Apr", "May ", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def get_lang() -> str:
    return _current.get()


def use(code: str):
    return _current.set(code if code in LANGUAGES else "en")


def set_site_language(code: str) -> None:
    global site_language
    site_language = code if code in LANGUAGES else "en"


CONTEXTS = ("todo|",)  # "todo|Next": the same English word translated differently in one place


def _lookup(text: str) -> str:
    found = CATALOG.get(_current.get(), {}).get(text)
    if found:
        return found
    return text.split("|", 1)[1] if text.startswith(CONTEXTS) else text


def t(text: str, /, **kw) -> str:
    """Translate (plain text, for Python code)."""
    out = _lookup(text)
    return out.format(**kw) if kw else out


def tn(singular: str, plural: str, n: int | float, **kw) -> str:
    return t(singular if n == 1 else plural, n=n, **kw)


def tm(text, /, **kw) -> Markup:
    """Translate for templates: the (trusted) catalogue text may contain HTML, arguments are escaped."""
    if text is None:
        return Markup("")
    out = Markup(_lookup(str(text)))
    return out.format(**kw) if kw else out


def tmn(singular: str, plural: str, n, **kw) -> Markup:
    return tm(singular if n == 1 else plural, n=n, **kw)


def fmt(value: date | datetime | None, pattern: str) -> str:
    """strftime with translated weekday and month names (%A %a %B %b)."""
    if value is None:
        return ""
    for code, names, idx in (("%A", WEEKDAYS, value.weekday()), ("%a", WEEKDAYS_SHORT, value.weekday()),
                             ("%B", MONTHS, value.month - 1), ("%b", MONTHS_SHORT, value.month - 1)):
        if code in pattern:
            pattern = pattern.replace(code, t(names[idx]).strip().replace("%", "%%"))
    return value.strftime(pattern)


def js(text: str, /, **kw) -> Markup:
    """A translated JavaScript string literal for use inside an HTML attribute, e.g. onsubmit="return confirm(...)"."""
    s = t(text, **kw).replace("\\", "\\\\").replace("'", "\\'").replace("\n", " ")
    return Markup("'") + Markup.escape(s) + Markup("'")


class LabelDict(dict):
    """A dict of English labels that hands out translated values (used by templates and the bot alike)."""

    def __getitem__(self, key):
        return t(super().__getitem__(key))

    def get(self, key, default=None):
        return self[key] if key in self else default

    def values(self):
        return [self[k] for k in self]

    def items(self):
        return [(k, self[k]) for k in self]


# ---------------------------------------------------------------- automatic template translation
# Static text in the HTML templates (text between tags, placeholder/title/aria-label/alt attributes and
# confirm('...') messages) is turned into _t("...") calls when a template is compiled, so the templates stay
# plain English HTML. Emoji, numbers and punctuation around the text are kept out of the lookup key.

import re  # noqa: E402

from jinja2.ext import Extension  # noqa: E402
from jinja2.lexer import Token  # noqa: E402

_ATTR = re.compile(r'\b(placeholder|title|aria-label|alt)="([^"{}<>]*)"')
_CONFIRM = re.compile(r"confirm\('((?:[^'\\]|\\.)*)'\)")
_CORE = re.compile(r"^([\W_]*)(.*?)([\W_]*)$", re.S)
_LETTER = re.compile(r"[^\W\d_]")
_TAG_START = re.compile(r"<[A-Za-z/!]")
KEEP = {"Mini Pineapple", "Telegram", "ml", "kg", "cm", "OK", "WHO", "P3", "P97", "C", "id", "mg", "ℹ", "P", "GB", "MB", "KB", "WhatsApp", "ics", "CSV"}  # same in every language


def split_text(s: str) -> tuple[str, str, str]:
    """'\n  🍼 Last feed: ' -> ('\n  🍼 ', 'Last feed', ': ').  The middle part is '' if it has no letters."""
    m = _CORE.match(s)
    pre, core, post = m.group(1), m.group(2), m.group(3)
    if core.count("(") > core.count(")") and post.startswith(")"):
        core, post = core + ")", post[1:]
    if not _LETTER.search(core) or core in KEEP or core.startswith(("http", "www.")):
        return s, "", ""
    return pre, " ".join(core.split()), post


class AutoTranslate(Extension):
    def filter_stream(self, stream):
        state = {"tag": False, "quote": None, "name": "", "raw": None, "code": False}
        for tok in stream:
            if tok.type != "data":
                yield tok
                continue
            for kind, value in self._pieces(tok.value, state):
                if kind == "lit":
                    if value:
                        yield Token(tok.lineno, "data", value)
                else:
                    yield Token(tok.lineno, "variable_begin", "{{")
                    yield Token(tok.lineno, "name", kind)
                    yield Token(tok.lineno, "lparen", "(")
                    yield Token(tok.lineno, "string", value)
                    yield Token(tok.lineno, "rparen", ")")
                    yield Token(tok.lineno, "variable_end", "}}")

    @staticmethod
    def _text(s):
        pre, core, post = split_text(s)
        return [("lit", pre), ("_t", core), ("lit", post)] if core else [("lit", s)]

    @staticmethod
    def _tag(chunk):
        out, pos = [], 0
        matches = sorted(list(_ATTR.finditer(chunk)) + list(_CONFIRM.finditer(chunk)), key=lambda m: m.start())
        for m in matches:
            if m.start() < pos:
                continue
            if m.re is _ATTR:
                pre, core, post = split_text(m.group(2))
                if not core:
                    continue
                vstart = m.start(2)
                out += [("lit", chunk[pos:vstart] + pre), ("_t", core), ("lit", post + chunk[m.end(2):m.end()])]
            else:
                msg = re.sub(r"\\(.)", r"\1", m.group(1))
                out += [("lit", chunk[pos:m.start()] + "confirm("), ("_js", msg), ("lit", ")")]
            pos = m.end()
        out.append(("lit", chunk[pos:]))
        return out

    def _pieces(self, text, st):
        out, i, n = [], 0, len(text)
        while i < n:
            if st["raw"]:  # inside <script> or <style>: leave untouched
                j = text.lower().find("</" + st["raw"], i)
                if j < 0:
                    out.append(("lit", text[i:]))
                    break
                out.append(("lit", text[i:j]))
                st["raw"], i = None, j
                continue
            if not st["tag"]:
                m = _TAG_START.search(text, i)
                j = m.start() if m else n
                out += [("lit", text[i:j])] if st["code"] else self._text(text[i:j])
                if not m:
                    break
                st["tag"], st["quote"] = True, None
                nm = re.match(r"<(/?[A-Za-z]+)", text[j:])
                st["name"] = nm.group(1).lower() if nm else ""
                if st["name"] in ("code", "/code"):  # commands like <code>/feed</code> stay as they are
                    st["code"] = st["name"] == "code"
                i = j
                continue
            # inside a tag: find its end, respecting quotes
            j = i
            while j < n:
                c = text[j]
                if st["quote"]:
                    if c == st["quote"]:
                        st["quote"] = None
                elif c in "\"'":
                    st["quote"] = c
                elif c == ">":
                    break
                j += 1
            if j < n:
                out += self._tag(text[i:j + 1])
                st["tag"] = False
                if st["name"] in ("script", "style"):
                    st["raw"] = st["name"]
                i = j + 1
            else:
                out += self._tag(text[i:])
                break
        return out


def N_(text: str) -> str:
    """Marks English text stored elsewhere (database, constants) as translatable; returns it unchanged."""
    return text


# Texts that templates translate from variables (menu, categories, chart titles, settings counters).
DYNAMIC = [
    "Home", "Diary", "Care", "Trends", "Growth", "Health", "Measurements", "Meds", "Vaccines", "Calendar", "Milestones", "Photos",
    "Docs", "Videos", "Knowledge", "Stock", "medical", "bureaucratic", "other", "Progresses",
    "Multimedia", "ToDo List", "Inbox", "Today", "todo|Next", "Search", "Favorites", "Projects",
    "Weight (kg)", "Length / height (cm)", "Head circumference (cm)",
    "measurements", "events", "videos", "articles", "photos", "care events", "documents",
]


def EXTRA_KEYS() -> list[str]:
    """Every translatable text that is not written literally as t("...") / in a template (for the catalogue check)."""
    from . import vaccines

    return DYNAMIC + WEEKDAYS + WEEKDAYS_SHORT + MONTHS + MONTHS_SHORT + vaccines.translatable_texts()
