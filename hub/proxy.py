"""Forwards a request to the app the user is in, telling the app who the user is."""

import re
from urllib.parse import quote

import httpx
from fastapi import Request
from starlette.background import BackgroundTask
from starlette.responses import Response, StreamingResponse

HOP_BY_HOP = {
    b"connection", b"keep-alive", b"proxy-authenticate", b"proxy-authorization", b"te", b"trailer", b"trailers",
    b"transfer-encoding", b"upgrade",
}
HUB_COOKIES = ("hub_session",)
# Cookies the hub itself sets: an app answer may not set or replace them (e.g. to swap someone's hub session)
HUB_OWN_COOKIES = {"hub_session", "hub_tid", "hub_lang"}
# Answer headers an app may not send through the hub: they would act on the whole address, hub included
BLOCKED_FROM_APPS = {b"clear-site-data", b"service-worker-allowed"}


def _sets_hub_cookie(value: bytes) -> bool:
    name = value.decode("latin-1").split("=", 1)[0].strip().lower()
    return name in HUB_OWN_COOKIES or name.lstrip("_").startswith(("host-hub_", "secure-hub_"))


# All the apps share the hub's address, so a service worker installed by one app (scope "/") would sit in front of
# every app's pages and keep copies of them. When a browser fetches a service worker script (it says so with the
# "Service-Worker: script" header), the hub answers with this one instead: it clears the caches service workers
# made and removes itself, which also evicts workers installed before this guard existed.
SW_REMOVER = b"""// Pineapple Hub: service workers are not allowed here (every app shares this address).
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (event) => event.waitUntil((async () => {
  for (const key of await caches.keys()) await caches.delete(key);
  await self.registration.unregister();
})()));
"""


def service_worker_request(request: Request) -> bool:
    return request.headers.get("service-worker", "").strip().lower() == "script"


def make_client() -> httpx.AsyncClient:
    # Generous read timeout: zips of photos and backups can take a while on the Pi.
    return httpx.AsyncClient(timeout=httpx.Timeout(120, connect=5), follow_redirects=False,
                             limits=httpx.Limits(max_connections=100, max_keepalive_connections=20))


def _strip_hub_cookies(header: str) -> str:
    parts = [p.strip() for p in header.split(";") if p.strip()]
    return "; ".join(p for p in parts if p.split("=", 1)[0].strip() not in HUB_COOKIES)


def _switch_button(app) -> bytes:
    """A floating "🍍 Hub" button back to the apps page (/hub), for apps without their own Hub button."""
    script = ""
    if app["floating_button"]:
        script += ('<a href="/hub" title="Back to the apps page" aria-label="Back to the apps page" '
                   'style="position:fixed;left:12px;bottom:12px;z-index:2147483000;height:40px;padding:0 14px;'
                   "border-radius:20px;display:flex;align-items:center;gap:6px;background:#16262b;color:#fff;"
                   "font:600 15px/1 system-ui,sans-serif;text-decoration:none;box-shadow:0 2px 8px rgba(0,0,0,.35);"
                   'opacity:.92">🍍 Hub</a>')
    return script.encode()


# The person's language, for the apps. Each app gets it three ways, so that ours and other people's apps follow it:
# the X-Hub-Lang header, the Accept-Language header, and in the pages <html data-hub-lang> plus navigator.language.
# Someone who never chose one (identity["lang"] == "") leaves the apps to the browser's language and own settings.
LOCALES = {"en": "en-GB", "it": "it-IT", "es": "es-ES"}
_HTML_TAG = re.compile(rb"<html\b", re.I)
_HEAD_TAG = re.compile(rb"<head\b[^>]*>", re.I)


def _speak(html: bytes, lang: str) -> bytes:
    if lang not in LOCALES:
        return html
    script = ("<script>(function(l){if(navigator.language.slice(0,2)===l.slice(0,2))return;try{"
              "Object.defineProperty(navigator,'language',{get:function(){return l},configurable:true});"
              "Object.defineProperty(navigator,'languages',{get:function(){return [l,l.slice(0,2)]},configurable:true})"
              f"}}catch(e){{}}}})('{LOCALES[lang]}')</script>").encode()
    html = _HEAD_TAG.sub(lambda m: m.group(0) + script, html, count=1)
    return _HTML_TAG.sub(lambda m: m.group(0) + f' data-hub-lang="{lang}"'.encode(), html, count=1)


def _accept_language(lang: str, sent: str) -> str:
    """The chosen language first (with the browser's own region when it is the same language), then English."""
    if sent[:2].lower() == lang:
        return sent
    return f"{LOCALES[lang]},{lang};q=0.9" + ("" if lang == "en" else ",en;q=0.5")


def _is_page_load(request: Request) -> bool:
    """True when the browser is opening a page (not a script fetching something). Browsers that do not send
    Sec-Fetch-Dest count as page loads."""
    dest = request.headers.get("sec-fetch-dest", "document")
    return dest in ("document", "iframe", "frame")


async def forward(request: Request, client: httpx.AsyncClient, app, identity: dict) -> Response:
    if service_worker_request(request):
        return Response(SW_REMOVER, media_type="text/javascript", headers={"Cache-Control": "no-store"})
    upstream = app["upstream"].rstrip("/")
    url = upstream + request.url.path + (f"?{request.url.query}" if request.url.query else "")

    lang = identity.get("lang") if identity.get("lang") in LOCALES else ""
    page_load = _is_page_load(request)
    headers = []
    for key, value in request.headers.raw:
        k = key.lower()
        if k in HOP_BY_HOP or k in (b"host", b"content-length", b"accept-encoding") or k.startswith(b"x-hub-") \
                or k.startswith(b"x-forwarded-"):
            continue
        if page_load and k in (b"if-none-match", b"if-modified-since"):
            continue  # pages are changed below (language, button): the browser's old copy may say something else
        if lang and k == b"accept-language":
            continue
        if k == b"cookie":
            value = _strip_hub_cookies(value.decode("latin-1")).encode("latin-1")
            if not value:
                continue
        headers.append((key, value))
    client_ip = request.client.host if request.client else ""
    headers += [
        (b"host", request.headers.get("host", "").encode("latin-1")),
        (b"accept-encoding", b"identity"),  # plain bodies, so the hub can add its small script to pages
        (b"x-forwarded-for", client_ip.encode()),
        (b"x-forwarded-proto", request.url.scheme.encode()),
        (b"x-forwarded-host", request.headers.get("host", "").encode("latin-1")),
        (b"x-hub-secret", app["secret"].encode()),
        (b"x-hub-app", app["slug"].encode()),
        (b"x-hub-user", str(identity["telegram_id"]).encode()),
        (b"x-hub-name", quote(identity["name"] or "").encode()),
        (b"x-hub-admin", b"1" if identity["admin"] else b"0"),
    ]
    if lang:
        headers += [(b"x-hub-lang", lang.encode()),
                    (b"accept-language", _accept_language(lang, request.headers.get("accept-language", "")).encode("latin-1"))]

    body = await request.body()
    req = client.build_request(request.method, url, headers=headers, content=body or None)
    try:
        r = await client.send(req, stream=True)
    except httpx.HTTPError:
        return None  # the caller shows "app not responding"

    out_headers = []
    for key, value in r.headers.raw:
        k = key.lower()
        if k in HOP_BY_HOP or k in BLOCKED_FROM_APPS:
            continue
        if k == b"set-cookie" and _sets_hub_cookie(value):
            continue
        if k == b"location":
            loc = value.decode("latin-1")
            if loc.startswith(upstream):
                loc = loc[len(upstream):] or "/"
            value = loc.encode("latin-1")
        out_headers.append((k, value))

    ctype = r.headers.get("content-type", "")
    if ctype.startswith("text/html") and not r.headers.get("content-encoding") and request.method != "HEAD" \
            and page_load:
        html = await r.aread()
        await r.aclose()
        snippet = _switch_button(app)
        idx = html.lower().rfind(b"</body>")
        # Only full pages get the snippet: an HTML piece a page fetches for itself (e.g. a game's dialog
        # templates) must reach it unchanged.
        if idx >= 0:
            html = _speak(html[:idx] + snippet + html[idx:], lang)
        resp = Response(html, status_code=r.status_code)
        resp.raw_headers = [(k, v) for k, v in out_headers if k not in (b"content-length", b"etag", b"last-modified")] + [
            (b"content-length", str(len(html)).encode())]
        return resp

    resp = StreamingResponse(r.aiter_raw(), status_code=r.status_code, background=BackgroundTask(r.aclose))
    resp.raw_headers = out_headers
    return resp
