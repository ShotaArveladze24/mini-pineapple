"""Funding Scout, trends: the request for an AI session that looks for topics where funding is growing (starting from
the work of BDT, ITU's Telecommunication Development Bureau, the secretariat of ITU-D) and for opportunities in them, the format of the JSON file it saves
(funding-trends/1) and the checks made on it.

Published under fundscout/import/ too: PROMPT-TRENDS.md, trends-template.json and funding-trends.schema.json.
"""
import re

import funding
from funding import ImportProblem, fold

FORMAT = "funding-trends/1"
TEMPLATE_URL = f"{funding.RAW}/trends-template.json"
SCHEMA_URL = f"{funding.RAW}/funding-trends.schema.json"
PROMPT_URL = funding.PROMPT_URL.replace("PROMPT.md", "PROMPT-TRENDS.md")
MAX_TRENDS = 60
MAX_OPPS = 15

# What BDT works on: the priorities of the Baku Action Plan (WTDC-25, 2026-2029), its thematic areas and the themes
# of its regional initiatives. The Admin can change this list in Settings.
DEFAULT_AREAS = (
    "Affordable and meaningful connectivity", "Network and digital infrastructure",
    "Digital transformation, services and applications", "Policy and regulatory environment",
    "Digital inclusion of women and girls, youth and persons with disabilities",
    "Digital skills and capacity development", "Cybersecurity and trust", "Digital innovation ecosystems and SMEs",
    "Artificial intelligence and emerging technologies", "Emergency telecommunications and early warnings",
    "Spectrum management and digital broadcasting", "Climate change, e-waste and circular economy",
    "ICT data and statistics", "Resource mobilization and partnerships",
    "Least developed, landlocked and small island countries")
ITU_PAGES = (
    ("ITU-D home page", "https://www.itu.int/en/ITU-D/Pages/default.aspx"),
    ("ITU-D priorities", "https://www.itu.int/itu-d/sites/priorities/"),
    ("BDT Highlights, issued about every month", "https://www.itu.int/itu-d/sites/bdt-highlights/"),
    ("BDT news", "https://www.itu.int/en/ITU-D/Pages/itu-d-news.aspx"),
    ("BDT impact stories", "https://www.itu.int/itu-d/sites/digital-impact-unlocked/"),
    ("BDT projects", "https://www.itu.int/itu-d/sites/projects/home/projects/"),
    ("BDT partnerships", "https://www.itu.int/itu-d/sites/partnerships/home/partnerships/"),
    ("Regional initiatives 2026-2029", "https://www.itu.int/en/ITU-D/Pages/regional-initiatives-2026-2029.aspx"),
    ("Partner2Connect", "https://www.itu.int/partner2connect/"))

ORIGINS = ("bdt", "new")
MOMENTUM = ("emerging", "rising", "steady", "falling")
KINDS = ("open_call", "upcoming_call", "fund", "partnership", "signal")


def build_prompt(criteria: dict, areas: list[str], followed: list[str], dismissed: list[str]) -> str:
    """The request, without a date: it can be scheduled and run many times."""
    lang = funding.LANGS.get(criteria.get("lang") or "en", "English")
    excluded = [x for x in criteria.get("excluded") or [] if x]
    lo, hi = criteria.get("min_usd") or 0, criteria.get("max_usd") or 0
    lines = [
        "Search the web for trending topics in development funding, and for funding opportunities in them, and give "
        'me the result as a JSON file for my app "Funding Scout".',
        "",
        funding.TODAY_RULE,
        "Who it is for: BDT, the Telecommunication Development Bureau of ITU (it runs ITU-D, ITU's development sector), "
        "alone or with partners. Only BDT, not the whole of ITU: leave out what belongs to the Radiocommunication Bureau "
        "(ITU-R: spectrum regulation, satellite filings), the Standardization Bureau (ITU-T: technical standards) and the General "
        "Secretariat, unless BDT has a part in it (it does help countries manage "
        "their spectrum). BDT applies as ITU, a UN specialised agency.",
        "",
        "Step 1. See what BDT is working on now. Read these pages, and follow their links "
        "to news, projects, reports and events of the last 6 months:",
        *[f"- {name}: {url}" for name, url in ITU_PAGES],
        "If a page does not open, look for the same content with web search on itu.int, and say so in the summary.",
        "",
        "Areas to watch:",
        *[f"- {a}" for a in areas],
        "",
        "Step 2. Find where funding is moving. For these areas, compare the last 6 months with the 6 to 12 months "
        "before, using: new calls and funds; new strategies, budgets and pledges of donors (governments, EU, "
        "development banks, multilateral funds, foundations, companies); replenishments and summits; funding data "
        "(OECD, donors' own figures). Look for signs of less money as well.",
        "",
        "Step 3. Go beyond the list. Find at least 5 other topics that BDT's pages do not put forward but where "
        "donors are putting money and BDT's work on digital development could contribute (origin \"new\"). "
        "Neighbouring fields count: health, education, climate, food, humanitarian action, finance, jobs, governance.",
        "",
        "Step 4. For each topic, find what BDT could go for: calls open now, calls announced or expected, "
        "standing funds and programmes, partnerships, and signals (a donor that announced money, with no call yet).",
    ]
    if followed:
        lines += ["", "Topics I already follow (report on them only if something changed): " + "; ".join(followed) + "."]
    if dismissed:
        lines += ["", "Topics I am not interested in, leave them out: " + "; ".join(dismissed) + "."]
    if excluded:
        lines += ["", "Leave out anything about: " + ", ".join(excluded) + "."]
    lines += [
        "",
        f"Preferred size: from {funding.usd(lo)} to {funding.usd(hi)} per project or grant. Larger or smaller ones may "
        "be listed when they matter for the trend.",
        "",
        "Rules:",
        "- 10 to 20 topics, strongest first. A topic is specific enough to search calls for it (\"AI skills for public "
        "servants\", not \"AI\"). name: in English, at most 60 characters, and the same words at every run for the same "
        "topic, so that the app can follow it over time.",
        "- origin: \"bdt\" when BDT works on it, \"new\" when you found it elsewhere. areas: the areas above it "
        "belongs to, written exactly as above (an empty list if none).",
        "- momentum: \"emerging\" (few donors, recent), \"rising\", \"steady\" or \"falling\". score: 1 to 5, how "
        "promising it is for BDT (money available, fit, competition, timing).",
        f"- why: two to four sentences in {lang} on what changed and how you can tell, with figures when there are any.",
        "- evidence: 2 to 5 sources that you actually opened, each with title, publisher, url and date. No topic "
        "without at least one source. Keep facts apart from your own judgement.",
        "- keywords: 3 to 8 words to search calls with. funders: who is putting money in it.",
        "- opportunities: up to 8 per topic. kind: \"open_call\", \"upcoming_call\", \"fund\", \"partnership\" or "
        "\"signal\". fit: one sentence on why it suits BDT. The other fields are as in the calls of Funding "
        "Scout: apply_url is the page of the call or programme, not a news article; deadline is YYYY-MM-DD or null; "
        "amounts are per grant in USD or null; un_eligibility is \"eligible\", \"likely\" or \"unclear\". Leave out "
        "calls that are closed or that exclude UN or international organisations.",
        "- Never guess a link, an amount or a date: write null when it is not stated. An empty list of opportunities is "
        "better than an uncertain one.",
        f"- summary: five to eight sentences in {lang}: the strongest trends, what is new, where money is shrinking, "
        "and the three opportunities to look at first.",
        "",
        f'Output: exactly the structure of this template (fetch it), "format": "{FORMAT}":',
        TEMPLATE_URL,
        f"(JSON Schema: {SCHEMA_URL})",
        "Save it as a file named funding-trends-YYYY-MM-DD.json (today's date) containing only the JSON. If you cannot "
        "create files, answer with only the JSON in one ```json block.",
    ]
    return "\n".join(lines)


# ------------------------------------------------------------------ reading an imported file

def is_trends(data) -> bool:
    return isinstance(data, dict) and (isinstance(data.get("trends"), list)
                                       or str(data.get("format") or "").startswith("funding-trends"))


def trend_key(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", fold(name)).strip()


def _text(v, n: int) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip()[:n]


def _list(v, limit: int, n: int) -> list[str]:
    out = []
    for x in (v if isinstance(v, list) else [])[:limit]:
        x = _text(x, n)
        if x and x not in out:
            out.append(x)
    return out


def clean_opportunity(raw, name: str, excluded: list[str], today: str) -> dict | None:
    if not isinstance(raw, dict):
        return None
    c, _ = funding.clean_call({**raw, "topics": [name]}, {"excluded": excluded}, today)
    if not c:
        return None  # closed, excluded, or without a title or funder
    kind = _text(raw.get("kind"), 20).lower().replace(" ", "_")
    return c | {"kind": kind if kind in KINDS else "signal", "fit": _text(raw.get("fit"), 500)}


def clean_trend(raw, excluded: list[str], today: str) -> dict | None:
    if not isinstance(raw, dict):
        return None
    name = _text(raw.get("name"), 60)
    key = trend_key(name)
    if not key or re.match(r"example\b", name, re.I):
        return None
    evidence = []
    for e in (raw.get("evidence") if isinstance(raw.get("evidence"), list) else [])[:8]:
        url = funding._url(e.get("url")) if isinstance(e, dict) else ""
        if url:
            evidence.append({"title": _text(e.get("title"), 200) or url, "publisher": _text(e.get("publisher"), 100),
                             "url": url, "date": funding._date(e.get("date"))})
    try:
        score = min(5, max(1, round(float(raw.get("score")))))
    except (TypeError, ValueError, OverflowError):
        score = None
    opps = raw.get("opportunities") if isinstance(raw.get("opportunities"), list) else []
    found = {}
    for o in opps[:MAX_OPPS]:
        o = clean_opportunity(o, name, excluded, today)
        if o:
            found.setdefault(o["key"], o)
    pick = lambda k, allowed, default: v if (v := _text(raw.get(k), 20).lower()) in allowed else default
    return {"key": key, "name": name, "origin": pick("origin", ORIGINS, "new"), "areas": _list(raw.get("areas"), 8, 80),
            "momentum": pick("momentum", MOMENTUM, "steady"), "score": score, "why": _text(raw.get("why"), 2000),
            "evidence": evidence, "keywords": _list(raw.get("keywords"), 10, 80),
            "funders": _list(raw.get("funders"), 15, 120), "opportunities": list(found.values())}


def parse_import(data: dict, criteria: dict, today: str) -> dict:
    items = data.get("trends")
    if not isinstance(items, list):
        raise ImportProblem("no_trends")
    notes, found = [], {}
    if data.get("format") not in (None, FORMAT):
        notes.append(f"format {str(data.get('format'))[:30]!r} (expected {FORMAT})")
    for raw in items[:MAX_TRENDS]:
        t = clean_trend(raw, criteria.get("excluded") or [], today)
        if t:
            found.setdefault(t["key"], t)
    if len(items) > len(found):
        notes.append(f"{len(items) - len(found)} left out: examples, repeated or without a name")
    unsourced = sum(1 for t in found.values() if not t["evidence"])
    if unsourced:
        notes.append(f"{unsourced} without a source")
    return {"trends": list(found.values()), "count": len(items), "notes": notes,
            "opportunities": sum(len(t["opportunities"]) for t in found.values()),
            "summary": str(data.get("summary") or "").strip()[:4000],
            "generated_by": str(data.get("generated_by") or "")[:80],
            "searched_at": str(data.get("searched_at") or "")[:40]}
