"""Funding Scout: the request given to another AI session (with web search), the format of the JSON file it saves
(funding-scout/1) and the checks made on every imported call for funding.

The request and the file format are also published in this repository, under fundscout/import/: PROMPT.md (the request
with the default criteria), template.json and funding-scout.schema.json.
"""
import json
import re
import unicodedata
from datetime import date

RAW = "https://raw.githubusercontent.com/ShotaArveladze24/mini-pineapple/main/fundscout/import"
TEMPLATE_URL = f"{RAW}/template.json"
SCHEMA_URL = f"{RAW}/funding-scout.schema.json"
PROMPT_URL = "https://github.com/ShotaArveladze24/mini-pineapple/blob/main/fundscout/import/PROMPT.md"
FORMAT = "funding-scout/1"
MAX_ITEMS = 200

DEFAULT_TOPICS = ("Digital inclusion", "Digital Gender Divide", "ICT Accessibility", "Youth in Technology")
DEFAULT_MIN_USD = 200_000
DEFAULT_MAX_USD = 5_000_000

FUNDER_TYPES = ("foundation", "government", "multilateral", "development_bank", "eu", "private_company",
                "philanthropy", "ngo", "other")
UN_ELIGIBILITY = ("eligible", "likely", "unclear")
LANGS = {"en": "English", "it": "Italian", "fr": "French", "es": "Spanish", "de": "German"}


# the requests carry no date, so that they can be scheduled and run many times
TODAY_RULE = ("Today is the day you run this request (it may be scheduled: check the current date first, and use it "
              "wherever these instructions say \"today\").")


class ImportProblem(Exception):
    pass


def fold(text) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", str(text or "")) if not unicodedata.combining(c)).lower()


def usd(n) -> str:
    return f"{n:,.0f} USD".replace(",", "'")


# ------------------------------------------------------------------ the request

def build_prompt(criteria: dict) -> str:
    """The request for another AI session. criteria: topics, keywords, excluded, min_usd, max_usd, lang."""
    topics = [t for t in criteria.get("topics") or [] if t]
    keywords = [k for k in criteria.get("keywords") or [] if k]
    excluded = [k for k in criteria.get("excluded") or [] if k]
    lo, hi = criteria.get("min_usd") or 0, criteria.get("max_usd") or 0
    lang = LANGS.get(criteria.get("lang") or "en", "English")
    lines = [
        'Search the web for open calls for funding and give me the result as a JSON file for my app "Funding Scout".',
        "",
        TODAY_RULE,
        "Who applies: United Nations (UN) agencies, funds and programmes (for example UNDP, UNICEF, UN Women, ITU, "
        "UNESCO, UNFPA, UNHCR, WFP, ILO, UNIDO), alone or with partners.",
        "What I need: any type of entity that gives money to finance projects and to which a UN agency can apply: "
        "foundations, governments and their development agencies, multilateral and regional development banks, "
        "the European Union, vertical and pooled funds, private companies and their foundations, philanthropies, "
        "challenge funds and prize programmes.",
        "",
        "Topics (a call must match at least one):",
        *[f"- {t}" for t in topics],
    ]
    if keywords:
        lines += ["", "Keywords to search for as well: " + ", ".join(keywords) + "."]
    if excluded:
        lines += ["", "Leave out calls about: " + ", ".join(excluded) + "."]
    lines += [
        "",
        f"Grant size: from {usd(lo)} to {usd(hi)} per project or per grant. A call fits when the amount a single "
        "applicant can receive overlaps this range. Convert other currencies to USD at today's rate, and keep the "
        "original wording in amount_text.",
        "",
        "Rules:",
        "- Only calls that are open today or open later (rolling and annual calls included). Leave out calls whose "
        "deadline has passed.",
        "- Only calls that UN agencies can apply to, or where UN entities are listed among the eligible applicants or "
        "lead partners. Say how sure you are in un_eligibility: \"eligible\" (UN agencies or international "
        "organisations are named as eligible), \"likely\" (international organisations or non-profits in general may "
        "apply, nothing excludes the UN), \"unclear\" (the page does not say). Never include a call that excludes UN "
        "or international organisations.",
        "- Only what you actually read today on the funder's own pages or on an official call page. Never guess a "
        "link, an amount or a date: write null when a value is not stated.",
        "- apply_url: the page where the application is made or explained (the call page or the application portal), "
        "not a search page or a news article. info_url: the call's main page, if different.",
        "- funder_city and funder_country: where the funder is based (its headquarters).",
        "- deadline: the date of the next deadline as YYYY-MM-DD, or null if rolling or not stated; deadline_text: "
        "the deadline as the page states it (time and time zone included, or \"rolling\", \"expected in March 2027\").",
        "- amount_min_usd / amount_max_usd: per grant in USD, null if not stated. amount_text: the amount as written "
        "on the page, with its currency.",
        "- topics: the topics above that the call matches, written exactly as above.",
        "- One entry per call (not per funder): a funder with two open calls gives two entries. Earliest deadline "
        "first. Aim for 10 to 40 calls.",
        f"- summary: three to five sentences in {lang}: how many calls, the most promising ones, deadlines in the "
        "next 30 days, anything to watch out for.",
        "",
        f'Output: exactly the structure of this template (fetch it), "format": "{FORMAT}":',
        TEMPLATE_URL,
        f"(JSON Schema: {SCHEMA_URL})",
        "Save it as a file named funding-scout-YYYY-MM-DD.json (today's date) containing only the JSON. If you cannot "
        "create files, answer with only the JSON in one ```json block.",
    ]
    return "\n".join(lines)


# ------------------------------------------------------------------ reading an imported file

def parse_json(payload):
    """The object in an imported file or pasted answer (a ```json block, or the outermost {...})."""
    if isinstance(payload, (dict, list)):
        return payload
    text = str(payload or "")
    m = re.search(r"```(?:json)?\s*([\[{].*?[\]}])\s*```", text, re.S)
    chunks = ([m.group(1)] if m else []) + [text, text[text.find("{"):text.rfind("}") + 1]]
    for chunk in chunks:
        try:
            return json.loads(chunk)
        except ValueError:
            continue
    raise ImportProblem("not_json")


def _num(v):
    if v is None or v == "":
        return None
    if isinstance(v, str):
        v = re.sub(r"[^\d.]", "", v.replace("'", "").replace(",", ""))
    try:
        n = float(v)
    except (TypeError, ValueError):
        return None
    return n if n > 0 else None


def _date(v):
    m = re.match(r"^\s*(\d{4})-(\d{2})-(\d{2})", str(v or ""))
    if not m:
        return None
    try:
        return date(int(m[1]), int(m[2]), int(m[3])).isoformat()
    except ValueError:
        return None


def _url(v):
    u = str(v or "").strip()
    return u if re.match(r"^https?://[^\s/$.?#][^\s]*$", u, re.I) and len(u) <= 1000 else ""


def call_key(c: dict) -> str:
    """The same call seen in another file: its application page, else funder + title."""
    u = c["apply_url"] or c["info_url"]
    if u:
        u = re.sub(r"^https?://(www\.)?", "", u.lower()).split("#")[0]
        path, _, query = u.partition("?")
        query = "&".join(q for q in query.split("&") if q and not re.match(r"(utm_[a-z]+|fbclid|gclid)=", q))
        return "url:" + path.rstrip("/") + (f"?{query}" if query else "")
    return "name:" + re.sub(r"[^a-z0-9]+", " ", fold(f"{c['funder']} {c['title']}")).strip()


def clean_call(raw, criteria: dict, today: str):
    """(a checked call, None) or (None, why it is left out): not_a_call, expired, budget, excluded."""
    if not isinstance(raw, dict):
        return None, "not_a_call"
    text = lambda k, n=300: re.sub(r"\s+", " ", str(raw.get(k) or "")).strip()[:n] or None
    c = {"title": text("title", 250), "funder": text("funder", 160)}
    if not c["title"] or not c["funder"]:
        return None, "not_a_call"
    ftype = str(raw.get("funder_type") or "").strip().lower().replace(" ", "_")
    lo, hi = _num(raw.get("amount_min_usd")), _num(raw.get("amount_max_usd"))
    if lo and hi and lo > hi:
        lo, hi = hi, lo
    topics = raw.get("topics") if isinstance(raw.get("topics"), list) else []
    elig = str(raw.get("un_eligibility") or "").strip().lower()
    c.update({
        "funder_type": ftype if ftype in FUNDER_TYPES else "other",
        "funder_city": text("funder_city", 80), "funder_country": text("funder_country", 80),
        "apply_url": _url(raw.get("apply_url")), "info_url": _url(raw.get("info_url")),
        "deadline": _date(raw.get("deadline")), "deadline_text": text("deadline_text", 160),
        "amount_min_usd": lo, "amount_max_usd": hi, "amount_text": text("amount_text", 200),
        "topics": [re.sub(r"\s+", " ", str(t)).strip()[:60] for t in topics[:10] if str(t).strip()],
        "un_eligibility": elig if elig in UN_ELIGIBILITY else "unclear",
        "eligibility": text("eligibility", 1200), "regions": text("regions", 300),
        "description": text("description", 2000), "notes": text("notes", 800),
    })
    if c["info_url"] == c["apply_url"]:
        c["info_url"] = ""
    if c["deadline"] and c["deadline"] < today:
        return None, "expired"
    lo_ok, hi_ok = criteria.get("min_usd") or 0, criteria.get("max_usd") or float("inf")
    if (hi and hi < lo_ok) or (lo and lo > hi_ok):
        return None, "budget"
    hay = fold(" ".join(str(c[k] or "") for k in ("title", "description", "eligibility")))
    if any(re.search(rf"(?<![a-z0-9]){re.escape(fold(x))}(?![a-z0-9])", hay) for x in criteria.get("excluded") or []):
        return None, "excluded"
    c["key"] = call_key(c)
    return c, None


def parse_import(payload, criteria: dict, today: str) -> dict:
    """Read an imported file: the template's object, or a bare list of calls. Raises ImportProblem when unusable."""
    data = parse_json(payload)
    if isinstance(data, list):
        data = {"opportunities": data}
    items = data.get("opportunities") if isinstance(data, dict) else None
    if not isinstance(items, list):
        items = data.get("calls") if isinstance(data, dict) else None
    if not isinstance(items, list):
        raise ImportProblem("no_calls")
    notes, found, why = [], {}, {"not_a_call": 0, "expired": 0, "budget": 0, "excluded": 0, "example": 0}
    if data.get("format") not in (None, FORMAT):
        notes.append(f"format {str(data.get('format'))[:30]!r} (expected {FORMAT})")
    for raw in items[:MAX_ITEMS]:
        if isinstance(raw, dict) and (re.match(r"example\b", str(raw.get("funder") or ""), re.I) or re.match(
                r"https?://(www\.)?example\.(org|com|net)/", str(raw.get("apply_url") or ""), re.I)):
            why["example"] += 1  # the template's sample entries
            continue
        c, reason = clean_call(raw, criteria, today)
        if not c:
            why[reason] += 1
            continue
        found.setdefault(c["key"], c)
    left = sum(why.values())
    if left:
        notes.append(f"{left} left out: " + ", ".join(f"{n} {k.replace('_', ' ')}" for k, n in why.items() if n))
    return {"calls": list(found.values()), "count": len(items), "notes": notes,
            "summary": str(data.get("summary") or "").strip()[:3000],
            "generated_by": str(data.get("generated_by") or "")[:80],
            "searched_at": str(data.get("searched_at") or "")[:40]}


# ------------------------------------------------------------------ export

CSV_COLUMNS = ("title", "funder", "funder_type", "funder_city", "funder_country", "amount_text", "amount_min_usd",
               "amount_max_usd", "deadline", "deadline_text", "un_eligibility", "topics", "apply_url", "info_url",
               "eligibility", "regions", "description", "note")


def to_csv(calls: list[dict]) -> str:
    import csv
    import io
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(CSV_COLUMNS)
    for c in calls:
        row = []
        for k in CSV_COLUMNS:
            v = c.get(k)
            v = "; ".join(v) if isinstance(v, list) else ("" if v is None else v)
            v = str(v)
            row.append("'" + v if v[:1] in ("=", "+", "-", "@") else v)  # no formulas when opened in a spreadsheet
        w.writerow(row)
    return "\ufeff" + out.getvalue()  # the BOM lets Excel read the accents
