"""Forwards a request to the app the user is in, telling the app who the user is."""

import json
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


def make_client() -> httpx.AsyncClient:
    # Generous read timeout: zips of photos and backups can take a while on the Pi.
    return httpx.AsyncClient(timeout=httpx.Timeout(120, connect=5), follow_redirects=False,
                             limits=httpx.Limits(max_connections=100, max_keepalive_connections=20))


def _strip_hub_cookies(header: str) -> str:
    parts = [p.strip() for p in header.split(";") if p.strip()]
    return "; ".join(p for p in parts if p.split("=", 1)[0].strip() not in HUB_COOKIES)


def _focus_snippet(app) -> bytes:
    """Keeps the hub's 'current app' on the app of the tab the user is looking at (several tabs)."""
    slug = json.dumps(app["slug"])
    script = (
        "<script>(function(){var a=" + slug + ";function f(){if(document.hidden)return;var u='/hub/focus/'+a;"
        "if(navigator.sendBeacon){navigator.sendBeacon(u)}else{fetch(u,{method:'POST',credentials:'same-origin'})}}"
        "document.addEventListener('visibilitychange',f);window.addEventListener('pageshow',function(e){if(e.persisted)f()})})();</script>"
    )
    if app["floating_button"]:
        script += ('<a href="/hub" title="Switch app" aria-label="Switch app" style="position:fixed;left:12px;bottom:12px;'
                   "z-index:2147483000;width:44px;height:44px;border-radius:50%;display:flex;align-items:center;"
                   "justify-content:center;background:#16262b;color:#fff;font:20px/1 system-ui;text-decoration:none;"
                   'box-shadow:0 2px 8px rgba(0,0,0,.3)">⇄</a>')
    return script.encode()


async def forward(request: Request, client: httpx.AsyncClient, app, identity: dict) -> Response:
    upstream = app["upstream"].rstrip("/")
    url = upstream + request.url.path + (f"?{request.url.query}" if request.url.query else "")

    headers = []
    for key, value in request.headers.raw:
        k = key.lower()
        if k in HOP_BY_HOP or k in (b"host", b"content-length", b"accept-encoding") or k.startswith(b"x-hub-") \
                or k.startswith(b"x-forwarded-"):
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

    body = await request.body()
    req = client.build_request(request.method, url, headers=headers, content=body or None)
    try:
        r = await client.send(req, stream=True)
    except httpx.HTTPError:
        return None  # the caller shows "app not responding"

    out_headers = []
    for key, value in r.headers.raw:
        k = key.lower()
        if k in HOP_BY_HOP:
            continue
        if k == b"location":
            loc = value.decode("latin-1")
            if loc.startswith(upstream):
                loc = loc[len(upstream):] or "/"
            value = loc.encode("latin-1")
        out_headers.append((k, value))

    ctype = r.headers.get("content-type", "")
    if ctype.startswith("text/html") and not r.headers.get("content-encoding") and request.method != "HEAD":
        html = await r.aread()
        await r.aclose()
        snippet = _focus_snippet(app)
        idx = html.rfind(b"</body>")
        html = html[:idx] + snippet + html[idx:] if idx >= 0 else html + snippet
        resp = Response(html, status_code=r.status_code)
        resp.raw_headers = [(k, v) for k, v in out_headers if k != b"content-length"] + [
            (b"content-length", str(len(html)).encode())]
        return resp

    resp = StreamingResponse(r.aiter_raw(), status_code=r.status_code, background=BackgroundTask(r.aclose))
    resp.raw_headers = out_headers
    return resp
