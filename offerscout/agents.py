"""The search agents of Offer Scout, the checks on what they bring back, and the Telegram digest.

Each agent is one request to an AI with live web search and its own brief (online shops delivering to Switzerland,
shops in Geneva, promotions). Two providers:
- Claude (Anthropic API, paid): official `anthropic` SDK, server-side web search + web fetch, JSON output schema.
- Gemini (Google AI Studio key, free tier): REST, Google Search grounding, JSON read from the answer.
The app never trusts a price blindly: every offer above the maximum is dropped, and the Pi opens each link itself to
see whether the page answers and shows that price (verified / not confirmed / unreachable).
"""
import ipaddress
import json
import os
import re
import socket
import urllib.error
import urllib.parse
import urllib.request

DELIVERY_ZIP = "1202"  # where the goods are delivered (Genève): used for delivery costs, dates and nearby stores
DELIVERY = f"{DELIVERY_ZIP} Genève, Switzerland"

AGENTS = {
    "online": {
        "icon": "🛒", "it": "Negozi online (consegna in Svizzera)", "en": "Online shops (delivery to Switzerland)",
        "es": "Tiendas en línea (entrega en Suiza)",
        "brief": (
            "You are the ONLINE SHOPS agent. Find offers in online shops that deliver to an address in Switzerland. "
            f"The delivery address is in {DELIVERY}: where a shop asks for a postcode, use {DELIVERY_ZIP}, and put the "
            "delivery cost and date for that postcode in 'delivery'. "
            "Besides the websites you must always check (listed in the rules), look at the other Swiss online shops "
            "(for example Galaxus, Digitec, Brack, Microspot, Interdiscount, "
            "MediaMarkt.ch, Fust, Conforama.ch, Manor, Melectronics, Steg, Mediamarkt, specialised appliance shops) "
            "and include a foreign shop only if its page says it delivers to Switzerland (then put the delivery and "
            "customs costs it states in 'delivery'). Open the product pages to read today's price. channel = online."),
    },
    "stores": {
        "icon": "📍", "it": "Negozi fisici a Ginevra", "en": "Physical shops in Geneva",
        "es": "Tiendas físicas en Ginebra",
        "brief": (
            "You are the GENEVA STORES agent. Find the product in physical shops located in the canton of Geneva, "
            "Switzerland (for example Fust, MediaMarkt, Interdiscount, Conforama, Manor, Melectronics and independent "
            "appliance dealers in Geneva). Never include shops in France or in another canton. For each offer give the "
            "store's street address in Geneva in 'store_address', say in 'availability' whether stock in that store "
            "is shown, and in 'notes' whether the price is the store price or the chain's online price. "
            f"When a chain has several stores with it, give the one nearest to {DELIVERY_ZIP} Genève that has it in stock. "
            "channel = store."),
    },
    "deals": {
        "icon": "🏷️", "it": "Promozioni e confronto prezzi", "en": "Promotions and price comparison",
        "es": "Promociones y comparación de precios",
        "brief": (
            "You are the DEALS agent. Look for promotions valid today: Swiss price comparison (toppreise.ch), daily "
            "deals (for example the Galaxus daily deal), discount, clearance, outlet and ex-display offers of Swiss "
            "retailers, and this week's flyers of shops in Geneva. Only offers that deliver to Switzerland "
            "(channel = online) or are in a shop in the canton of Geneva (channel = store, with its address). "
            "Put the normal price in 'regular_price_chf' when the page shows one."),
    },
}

OFFER_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["summary", "offers"],
    "properties": {
        "summary": {"type": "string"},
        "offers": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["title", "brand", "model", "price_chf", "regular_price_chf", "shop", "url", "channel",
                         "store_address", "availability", "delivery", "notes"],
            "properties": {
                "title": {"type": "string"},
                "brand": {"type": ["string", "null"]},
                "model": {"type": ["string", "null"]},
                "price_chf": {"type": "number"},
                "regular_price_chf": {"type": ["number", "null"]},
                "shop": {"type": "string"},
                "url": {"type": "string"},
                "channel": {"type": "string", "enum": ["online", "store"]},
                "store_address": {"type": ["string", "null"]},
                "availability": {"type": ["string", "null"]},
                "delivery": {"type": ["string", "null"]},
                "notes": {"type": ["string", "null"]},
            }}},
    },
}

SYSTEM = ("You are a careful shopping research agent for a household in Geneva, Switzerland. You search the web, open "
          "shop pages and report only offers you actually saw. You never invent a shop, a price or a link: when you "
          "cannot confirm a price, you leave the offer out. Prices are in Swiss francs (CHF) including VAT.")

LANGS = {"it": "Italian", "en": "English", "es": "Spanish", "fr": "French", "de": "German"}

# Estimates only (USD per million tokens, input/output); web search costs USD 10 per 1,000 searches.
CLAUDE_PRICES = {"claude-opus-5-6": (4, 20), "claude-opus-5-5": (4, 20), "claude-sonnet-5-6": (2, 10),
                 "claude-sonnet-5-5": (2, 10), "claude-haiku-5-5": (0.1, 0.5), "claude-fable-5-2": (8, 40)}
SEARCH_PRICE = 10 / 1000
FALLBACK_MODELS = ("claude-opus-5", "claude-sonnet-5", "claude-fable-5")  # these take server-side refusal fallbacks


class AgentError(Exception):
    pass


ALWAYS_SITES = ("galaxus.ch", "toppreise.ch", "noeletv.ch")  # the default list; the Admin changes it in Settings


def clean_sites(value) -> list[str]:
    """The websites to always check, as bare host names (scheme, www. and path removed), without repeats.
    Raises ValueError for something that is not a web address."""
    items = value.replace(",", "\n").splitlines() if isinstance(value, str) else list(value or [])
    out = []
    for item in items[:20]:
        host = re.sub(r"^[a-z]+://", "", str(item).strip().lower()).split("/")[0].split("?")[0]
        host = host.removeprefix("www.")
        if not host:
            continue
        if not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}", host):
            raise ValueError(item)
        if host not in out:
            out.append(host)
    return out


def sites_rule(sites) -> str:
    if not sites:
        return ""
    return (f"- Always check each of these websites for this product, every time, whatever else you search: "
            f"{', '.join(sites)}. Include every offer found on them that meets the requirements and the price range "
            "(for a price comparison site, the offers it lists, with the shop's own product page as url), and say in "
            "the summary, site by site, what each has or that it has nothing suitable today.")


def prompt_for(agent: str, watch: dict, today: str, lang: str, sites=ALWAYS_SITES) -> str:
    details = (watch.get("details") or "").strip()
    return "\n".join([
        f"Today is {today}.",
        f"Delivery address: {DELIVERY} (postcode {DELIVERY_ZIP}).",
        f"Product wanted: {watch['product']}",
        f"Requirements: {details}" if details else "",
        f"Price range: {watch.get('min_price') or 0:g} to {watch['max_price']:g} CHF including VAT "
        "(delivery costs go in 'delivery').",
        f"Excluded brands (never list them): {', '.join(watch.get('excluded_brands') or [])}"
        if watch.get("excluded_brands") else "",
        "",
        AGENTS[agent]["brief"],
        "",
        "Rules:",
        sites_rule(sites) if agent != "stores" else "",
        "- Only new products that meet the requirements, unless the requirements allow used ones.",
        f"- Only offers from {watch.get('min_price') or 0:g} to {watch['max_price']:g} CHF. Leave out anything "
        "outside this range" + (f" and every product of {', '.join(watch['excluded_brands'])}" if watch.get(
            "excluded_brands") else "") + ".",
        "- url: the product page at the shop, not a search or category page; \"\" for an in-store offer with no page.",
        "- One entry per shop and model, at most 12 entries, cheapest first. An empty list is a fine answer.",
        f"- summary: two or three sentences in {LANGS.get(lang, 'Italian')}: what you found, the price range, "
        "the best deal, and anything to watch out for.",
    ]).replace("\n\n\n", "\n\n").replace("\n\n- ", "\n- ")


# ------------------------------------------------------------------ providers

def run_claude(key: str, model: str, effort: str, agent: str, prompt: str) -> dict:
    """One agent = one Messages API request with server-side web search and fetch. Returns offers, summary, usage."""
    import anthropic  # in the app's venv (deploy/offerscout/install.sh)
    client = anthropic.Anthropic(api_key=key, max_retries=2, timeout=900)
    tools = [
        {"type": "web_search_20260318", "name": "web_search", "max_uses": 8,
         "user_location": {"type": "approximate", "city": "Geneva", "region": "Geneva", "country": "CH",
                           "timezone": "Europe/Zurich"}},
        {"type": "web_fetch_20260318", "name": "web_fetch", "max_uses": 8},
    ]
    messages = [{"role": "user", "content": prompt}]
    kwargs = {"model": model, "max_tokens": 16000, "system": SYSTEM, "tools": tools,
              "output_config": {"effort": effort, "format": {"type": "json_schema", "schema": OFFER_SCHEMA}}}
    if model.startswith(FALLBACK_MODELS):
        kwargs.update(betas=["server-side-fallback-2026-07-01"], fallbacks="default")
    usage = {"tokens_in": 0, "tokens_out": 0, "searches": 0, "fetches": 0}
    container = None
    retried = False
    resumes = 0
    while True:
        if container:
            kwargs["container"] = container
        try:
            r = client.beta.messages.create(messages=messages, **kwargs)
        except anthropic.AuthenticationError:
            raise AgentError("Anthropic: API key not accepted") from None
        except anthropic.PermissionDeniedError as e:
            raise AgentError(f"Anthropic: not allowed ({e.message})") from None
        except anthropic.NotFoundError:
            raise AgentError(f"Anthropic: model {model} not found") from None
        except anthropic.RateLimitError:
            raise AgentError("Anthropic: rate limit, still after retries") from None
        except anthropic.APIStatusError as e:
            raise AgentError(f"Anthropic: error {e.status_code}: {e.message}") from None
        except anthropic.APIConnectionError:
            raise AgentError("Anthropic: cannot reach the API") from None
        u = r.usage
        usage["tokens_in"] += (u.input_tokens or 0) + (getattr(u, "cache_read_input_tokens", 0) or 0) \
            + (getattr(u, "cache_creation_input_tokens", 0) or 0)
        usage["tokens_out"] += u.output_tokens or 0
        stu = getattr(u, "server_tool_use", None)
        if stu:
            usage["searches"] += getattr(stu, "web_search_requests", 0) or 0
            usage["fetches"] += getattr(stu, "web_fetch_requests", 0) or 0
        if getattr(r, "container", None) and getattr(r.container, "id", None):
            container = r.container.id
        if r.stop_reason == "pause_turn":  # the server's search loop paused: send it back unchanged to resume
            resumes += 1
            if resumes > 5:
                raise AgentError("Anthropic: the search was still paused after 5 resumes")
            messages.append({"role": "assistant", "content": r.content})
            continue
        if r.stop_reason == "schema_enforcement_failed" and not retried:
            retried = True  # discard it; a resend can succeed
            messages, container, resumes = [{"role": "user", "content": prompt}], None, 0
            kwargs.pop("container", None)
            continue
        if r.stop_reason == "refusal":
            raise AgentError("Anthropic: the model declined this search")
        if r.stop_reason != "end_turn":
            raise AgentError(f"Anthropic: the answer stopped early ({r.stop_reason})")
        texts = [b.text for b in r.content if b.type == "text"]
        if not texts:
            raise AgentError("Anthropic: no answer")
        try:
            data = json.loads(texts[-1])
        except ValueError:
            raise AgentError("Anthropic: the answer was not valid JSON") from None
        price_in, price_out = CLAUDE_PRICES.get(model, (0, 0))
        usage["cost_usd"] = round(usage["tokens_in"] / 1e6 * price_in + usage["tokens_out"] / 1e6 * price_out
                                  + usage["searches"] * SEARCH_PRICE, 4) if price_in else None
        return {"summary": data.get("summary", ""), "offers": data.get("offers", []), "usage": usage}


GEMINI_BASE = "https://generativelanguage.googleapis.com"


def _gemini_get(key: str, path: str) -> dict:
    base = os.environ.get("OFFERSCOUT_GEMINI_URL", GEMINI_BASE)
    req = urllib.request.Request(f"{base}/v1beta/{path}", headers={"x-goog-api-key": key})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read())


def gemini_models(key: str) -> list[str]:
    """The models this key may use for generateContent (raises AgentError if the key is refused)."""
    names, token = [], ""
    try:
        for _ in range(10):
            data = _gemini_get(key, "models?pageSize=1000" + (f"&pageToken={urllib.parse.quote(token)}" if token else ""))
            names += [m["name"].removeprefix("models/") for m in data.get("models", [])
                      if "generateContent" in (m.get("supportedGenerationMethods") or [])]
            token = data.get("nextPageToken") or ""
            if not token:
                break
    except urllib.error.HTTPError as e:
        raise AgentError(f"Gemini: key refused (error {e.code})" if e.code in (400, 401, 403)
                         else f"Gemini: error {e.code}") from None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
        raise AgentError(f"Gemini: cannot reach the API ({e})") from None
    return names


def best_flash(models: list[str]) -> str | None:
    """The model to use when the set one is gone: the "latest" Flash alias, else the newest stable Flash."""
    if "gemini-flash-latest" in models:
        return "gemini-flash-latest"
    skip = ("lite", "image", "tts", "audio", "live", "thinking", "exp", "preview", "embedding", "robotics", "computer")
    flash = [m for m in models if re.fullmatch(r"gemini-[\d.]+-flash(-\d+)?", m) and not any(s in m for s in skip)]
    version = lambda m: [int(x) for x in re.findall(r"\d+", m.split("-flash")[0])]
    return max(flash, key=version) if flash else None


def run_gemini(key: str, model: str, effort: str, agent: str, prompt: str) -> dict:
    """One agent = one generateContent request with Google Search grounding (JSON asked for in the prompt).
    If the set model no longer exists, the newest Flash model this key can use takes its place."""
    try:
        return _gemini_once(key, model, prompt)
    except _ModelGone:
        other = best_flash(gemini_models(key))
        if not other or other == model:
            raise AgentError(f"Gemini: model {model} not found and no Flash model to use instead") from None
        result = _gemini_once(key, other, prompt)
        result["usage"]["model"] = other
        return result


class _ModelGone(Exception):
    pass


def _gemini_once(key: str, model: str, prompt: str) -> dict:
    base = os.environ.get("OFFERSCOUT_GEMINI_URL", GEMINI_BASE)
    url = f"{base}/v1beta/models/{urllib.parse.quote(model)}:generateContent"
    body = {
        "systemInstruction": {"parts": [{"text": SYSTEM}]},
        "contents": [{"role": "user", "parts": [{"text": prompt + "\n\nAnswer with one JSON object only, in a ```json "
                                                 "block, that follows this JSON schema:\n" + json.dumps(OFFER_SCHEMA)}]}],
        "tools": [{"google_search": {}}],
        "generationConfig": {"temperature": 0.2},
    }
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "x-goog-api-key": key})
    try:
        with urllib.request.urlopen(req, timeout=300) as resp:
            data = json.loads(resp.read())
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise _ModelGone() from None
        detail = ""
        try:
            detail = json.loads(e.read()).get("error", {}).get("message", "")[:200]
        except ValueError:
            pass
        raise AgentError(f"Gemini: error {e.code} {detail}".strip()) from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise AgentError(f"Gemini: cannot reach the API ({e})") from None
    cands = data.get("candidates") or []
    if not cands:
        raise AgentError("Gemini: no answer (" + str(data.get("promptFeedback", {}).get("blockReason", "?")) + ")")
    text = "".join(p.get("text", "") for p in (cands[0].get("content") or {}).get("parts", []))
    parsed = parse_json_answer(text)
    if parsed is None:
        raise AgentError("Gemini: the answer was not valid JSON")
    um = data.get("usageMetadata") or {}
    queries = (cands[0].get("groundingMetadata") or {}).get("webSearchQueries") or []
    usage = {"tokens_in": um.get("promptTokenCount", 0), "tokens_out": um.get("candidatesTokenCount", 0),
             "searches": len(queries), "fetches": 0, "cost_usd": None}
    return {"summary": parsed.get("summary", ""), "offers": parsed.get("offers", []), "usage": usage}


PROVIDERS = {"claude": run_claude, "gemini": run_gemini}


def parse_json_answer(text: str):
    """The JSON object in an answer: in a ```json block, or the outermost {...}."""
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    for chunk in ([m.group(1)] if m else []) + [text[text.find("{"):text.rfind("}") + 1]]:
        try:
            value = json.loads(chunk)
        except ValueError:
            continue
        if isinstance(value, dict):
            return value
    return None


# ------------------------------------------------------------------ checks

def excluded_brand(offer, brands) -> str | None:
    """The excluded brand this offer is of (its brand field, or the brand as a word in its title), or None."""
    hay = f" {fold_ascii(str(offer['brand'] or ''))} | {fold_ascii(str(offer['title'] or ''))} ".lower()
    for b in brands or []:
        if re.search(rf"(?<![a-z0-9]){re.escape(fold_ascii(b).lower())}(?![a-z0-9])", hay):
            return b
    return None


def outside(raw, watch: dict) -> str | None:
    """Why a found offer is left out: "price" (outside the range), "brand" (excluded), or None."""
    try:
        price = float(raw.get("price_chf"))
    except (TypeError, ValueError, AttributeError):
        return None
    if price > watch["max_price"] or price < (watch.get("min_price") or 0):
        return "price"
    if excluded_brand({"brand": raw.get("brand"), "title": raw.get("title")}, watch.get("excluded_brands")):
        return "brand"
    return None


def clean_offer(raw, watch, agent: str):
    """A checked, trimmed offer, or None when it is unusable, outside the price range or of an excluded brand.
    watch: the product (max_price, min_price, excluded_brands), or just a maximum price."""
    if not isinstance(watch, dict):
        watch = {"max_price": watch}
    if not isinstance(raw, dict):
        return None
    try:
        price = float(raw.get("price_chf"))
    except (TypeError, ValueError):
        return None
    if not 0 < price <= watch["max_price"] or price < (watch.get("min_price") or 0):
        return None
    if excluded_brand({"brand": raw.get("brand"), "title": raw.get("title")}, watch.get("excluded_brands")):
        return None
    text = lambda k, n=200: re.sub(r"\s+", " ", str(raw.get(k) or "")).strip()[:n] or None
    url = (raw.get("url") or "").strip()
    if not re.match(r"^https?://[^\s/$.?#][^\s]*$", url, re.I) or len(url) > 1000:
        url = ""
    try:
        regular = float(raw.get("regular_price_chf")) if raw.get("regular_price_chf") is not None else None
    except (TypeError, ValueError):
        regular = None
    channel = raw.get("channel") if raw.get("channel") in ("online", "store") else (
        "store" if agent == "stores" else "online")
    offer = {"title": text("title", 200) or "?", "brand": text("brand", 60), "model": text("model", 80),
             "price": round(price, 2), "regular_price": regular if regular and regular > price else None,
             "shop": text("shop", 80) or "?", "url": url, "channel": channel,
             "store_address": text("store_address", 200), "availability": text("availability", 160),
             "delivery": text("delivery", 160), "notes": text("notes", 400), "agent": agent}
    offer["key"] = offer_key(offer)
    return offer


def offer_key(o: dict) -> str:
    """The same offer seen again (another day, another agent): shop + model, else the page."""
    norm = lambda s: re.sub(r"[^a-z0-9]", "", (s or "").lower())
    if o.get("model") and len(norm(o["model"])) >= 3:
        return f"{norm(o['shop'])}|{norm(o['model'])}|{o['channel']}"
    if o.get("url"):
        u = urllib.parse.urlsplit(o["url"])
        return f"url|{u.netloc.lower().removeprefix('www.')}{u.path.rstrip('/')}"
    return f"{norm(o['shop'])}|{norm(o['title'])}|{o['channel']}"


def _public(host: str) -> bool:
    if os.environ.get("OFFERSCOUT_ALLOW_LOCAL") == "1":  # tests only
        return True
    try:
        infos = socket.getaddrinfo(host, None)
    except (socket.gaierror, UnicodeError):
        return False
    return bool(infos) and all(ipaddress.ip_address(i[4][0].split("%")[0]).is_global for i in infos)


class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        u = urllib.parse.urlsplit(newurl)
        if u.scheme not in ("http", "https") or not u.hostname or not _public(u.hostname):
            raise urllib.error.URLError("redirect to a private address")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_OPENER = urllib.request.build_opener(_SafeRedirect)
UA = "Mozilla/5.0 (X11; Linux aarch64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"


def price_patterns(price: float) -> list[str]:
    whole = int(price)
    cents = round((price - whole) * 100)
    groups = [f"{whole:,}".replace(",", sep) for sep in ("'", "’", " ", "\u202f", ".", "")] if whole >= 1000 else [str(whole)]
    out = []
    for g in dict.fromkeys(groups):
        g = re.escape(g)
        if cents:
            out.append(rf"(?<![\d'’.,]){g}[.,]{cents:02d}(?!\d)")
        else:
            out.append(rf"(?<![\d'’.,]){g}(?:[.,](?:00|-|–)|\.—|(?![\d.,]))")
    return out


def verify(url: str, price: float) -> str:
    """The Pi opens the shop page: 'found' (the price is on it), 'not_found', 'unreachable' or 'none' (no page)."""
    if not url:
        return "none"
    u = urllib.parse.urlsplit(url)
    if u.scheme not in ("http", "https") or not u.hostname or not _public(u.hostname):
        return "unreachable"
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html,*/*;q=0.8",
                                               "Accept-Language": "fr-CH,de-CH;q=0.9,it-CH;q=0.8,en;q=0.7"})
    try:
        with _OPENER.open(req, timeout=15) as resp:
            if resp.status >= 400:
                return "unreachable"
            page = resp.read(3_000_000).decode(resp.headers.get_content_charset() or "utf-8", "replace")
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return "unreachable"
    page = re.sub(r"&nbsp;|&#160;", " ", page)
    return "found" if any(re.search(p, page) for p in price_patterns(price)) else "not_found"


# ------------------------------------------------------------------ Telegram

def telegram_send(token: str, chat_id: str, text: str) -> bool:
    if not token or not chat_id:
        return False
    data = urllib.parse.urlencode({"chat_id": chat_id, "text": text[:4000], "parse_mode": "HTML",
                                   "disable_web_page_preview": "true"}).encode()
    base = os.environ.get("OFFERSCOUT_TELEGRAM_URL", "https://api.telegram.org")
    try:
        with urllib.request.urlopen(f"{base}/bot{token}/sendMessage", data=data, timeout=20) as resp:
            return json.loads(resp.read()).get("ok", False)
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return False


# ------------------------------------------------------------------ results made elsewhere (import)

RAW = "https://raw.githubusercontent.com/ShotaArveladze24/mini-pineapple/main/offerscout/import"
TEMPLATE_URL = f"{RAW}/template.json"
SCHEMA_URL = f"{RAW}/offer-scout.schema.json"
IMPORT_FORMAT = "offer-scout/1"
MAX_IMPORT_OFFERS = 100


class ImportError_(Exception):
    pass


def external_prompt(watch: dict, today: str, lang: str, sites=ALWAYS_SITES) -> str:
    """The request to give another AI session (e.g. Claude with web search) whose answer is imported here."""
    briefs = "\n".join(f"{i}. {AGENTS[a]['brief']} Put \"source\": \"{a}\" on these offers."
                       for i, a in enumerate(watch["agents"], 1))
    return f"""Search the web for current offers and give me the result as a JSON file for my app "Offer Scout".

Today is {today}. I live in Geneva, Switzerland. Delivery postcode: {DELIVERY_ZIP} (Genève).
Product wanted: {watch['product']}
{('Requirements: ' + watch['details'].strip()) if (watch.get('details') or '').strip() else ''}
Price range: {watch.get('min_price') or 0:g} to {watch['max_price']:g} CHF including VAT (delivery costs go in "delivery").
{('Excluded brands, never list them: ' + ', '.join(watch['excluded_brands'])) if watch.get('excluded_brands') else ''}

Cover these searches:
{briefs}

Rules:
{sites_rule(sites) or "- No website is required: search where you see fit."}
- Only offers you actually saw today on the shop's own page or on a price comparison page. Never guess a price or a link: leave an offer out if you cannot confirm it.
- Prices in CHF including VAT, from {watch.get('min_price') or 0:g} to {watch['max_price']:g} CHF{(', no product of ' + ', '.join(watch['excluded_brands'])) if watch.get('excluded_brands') else ''}. New products meeting the requirements, unless the requirements allow used ones.
- "url" is the product page at the shop (not a search page); "" for an in-store offer without a page. Stores must be in the canton of Geneva, with their address in "store_address".
- "delivery": the cost and date of delivery to postcode {DELIVERY_ZIP} Genève. If the page only gives a general cost or date for Switzerland, write that and do not guess.
- One entry per shop and model, cheapest first.
- "summary": two or three sentences in {LANGS.get(lang, 'Italian')}: what you found, the price range, the best deal, anything to watch out for.

Output: exactly the structure of this template (fetch it), "format": "{IMPORT_FORMAT}":
{TEMPLATE_URL}
(JSON Schema: {SCHEMA_URL})
Save it as a file named offer-scout-{re.sub(r'[^a-z0-9]+', '-', fold_ascii(watch['product']).lower()).strip('-')[:40]}-{today}.json containing only the JSON. If you cannot create files, answer with only the JSON in one ```json block.
""".replace("\n\n\n", "\n\n")


def fold_ascii(text: str) -> str:
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFKD", text or "") if not unicodedata.combining(c))


def parse_import(payload, watch: dict) -> dict:
    """Read an imported result (the template's object, a bare list of offers, or text with a ```json block).
    Returns the checked offers, the summary and notes for the log; raises ImportError_ when nothing is usable."""
    data = payload
    if isinstance(payload, str):
        data = parse_json_answer(payload)
        if data is None:
            try:
                data = json.loads(payload)
            except ValueError:
                raise ImportError_("not_json") from None
    if isinstance(data, list):
        data = {"offers": data}
    if not isinstance(data, dict) or not isinstance(data.get("offers"), list):
        raise ImportError_("no_offers")
    notes = []
    if data.get("format") not in (None, IMPORT_FORMAT):
        notes.append(f"format {str(data.get('format'))[:30]!r} (expected {IMPORT_FORMAT})")
    product = str(data.get("product") or "")
    if product and fold_ascii(product).lower()[:12] != fold_ascii(watch["product"]).lower()[:12]:
        notes.append(f"file for {product[:60]!r}, imported into {watch['product']!r}")
    found, skipped, above, brand = {}, 0, 0, 0
    for raw in data["offers"][:MAX_IMPORT_OFFERS]:
        if isinstance(raw, dict) and "price_chf" not in raw and "price" in raw:
            raw = {**raw, "price_chf": raw["price"]}
        if isinstance(raw, dict) and re.search(r"example", f"{raw.get('shop', '')} {raw.get('url', '')}", re.I):
            skipped += 1  # the template's sample line
            continue
        source = raw.get("source") if isinstance(raw, dict) else None
        agent = source if source in AGENTS else ("stores" if isinstance(raw, dict) and raw.get("channel") == "store"
                                                 else "online")
        o = clean_offer(raw, watch, agent)
        if not o:
            why = outside(raw, watch) if isinstance(raw, dict) else None
            above += why == "price"
            brand += why == "brand"
            skipped += 1
            continue
        if o["key"] not in found or o["price"] < found[o["key"]]["price"]:
            found[o["key"]] = o
    if skipped:
        notes.append(f"{skipped} offers left out ({above} outside the price range, {brand} of excluded brands)")
    by = str(data.get("generated_by") or "")[:60]
    when = str(data.get("searched_at") or "")[:40]
    return {"offers": list(found.values()), "summary": str(data.get("summary") or "").strip()[:2000],
            "notes": notes, "generated_by": by, "searched_at": when, "count": len(data["offers"])}
