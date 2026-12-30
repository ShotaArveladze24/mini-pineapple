"""Podcasts: reading the internet. Fetches pages safely, reads podcast feeds (RSS, Atom), finds the feed behind a link,
and collects the audio links of a page that has no feed. Standard library only.

People type the addresses, and pages can redirect anywhere, so every connection goes only to public addresses: never to
the Pi's own services or the home network.
"""
import http.client
import ipaddress
import json
import os
import re
import socket
import urllib.request
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html import unescape
from html.parser import HTMLParser
from urllib.parse import parse_qs, quote, urljoin, urlparse, urlsplit, urlunsplit
from xml.etree import ElementTree

UA = "Mozilla/5.0 (compatible; PineapplePodcasts/1.0)"
MAX_PAGE = 25 * 1024 * 1024
MAX_EPISODES = 3000
AUDIO_EXT = re.compile(r"\.(mp3|m4a|aac|ogg|oga|opus|wav|flac)$", re.I)
YOUTUBE = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be"}
VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")
TESTING = os.environ.get("PODCASTS_TEST") == "1"  # tests only: local servers and the system's proxy are allowed


class SourceError(Exception):
    """A short code the page explains: bad_url, unreachable, no_audio, spotify, youtube, not_found..."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(code)
        self.code, self.detail = code, detail


# ------------------------------------------------------------------ connections to public addresses only

def _connect(address, timeout=None, source_address=None):
    host, port = address
    last = OSError("no address")
    for *_, addr in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM):
        ip = ipaddress.ip_address(addr[0].split("%")[0])
        ip = getattr(ip, "ipv4_mapped", None) or ip
        if not TESTING and (not ip.is_global or ip.is_multicast):
            raise OSError("address not allowed")
        try:
            return socket.create_connection(addr[:2], timeout, source_address)
        except OSError as err:
            last = err
    raise last


class _HTTP(http.client.HTTPConnection):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self._create_connection = _connect


class _HTTPS(http.client.HTTPSConnection):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self._create_connection = _connect


class _HTTPHandler(urllib.request.HTTPHandler):
    def http_open(self, req):
        return self.do_open(_HTTP, req)


class _HTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_HTTPS, req)


def _opener() -> urllib.request.OpenerDirector:
    op = urllib.request.OpenerDirector()  # no file: or ftp:, and no proxy
    handlers = [_HTTPHandler(), _HTTPSHandler(), urllib.request.HTTPRedirectHandler(),
                urllib.request.HTTPErrorProcessor(), urllib.request.HTTPDefaultErrorHandler(),
                urllib.request.UnknownHandler()]
    for h in handlers + ([urllib.request.ProxyHandler()] if TESTING else []):
        op.add_handler(h)
    return op


OPENER = _opener()


def clean_url(url) -> str:
    """The address with spaces and accents encoded; '' when it is not http(s)."""
    url = str(url or "").strip()
    try:
        p = urlsplit(url)
        if p.scheme.lower() not in ("http", "https") or not p.hostname or len(url) > 2000 or p.username:
            return ""
        host = p.hostname.encode("idna").decode() + (f":{p.port}" if p.port else "")
    except (ValueError, UnicodeError):
        return ""
    keep = "/%:@!$&'()*+,;=~-._"
    return urlunsplit((p.scheme.lower(), host, quote(p.path, safe=keep), quote(p.query, safe=keep + "?[]"), ""))


def open_url(url: str, timeout: float = 30):
    url = clean_url(url)
    if not url:
        raise SourceError("bad_url")
    try:
        return OPENER.open(urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"}), timeout=timeout)
    except (OSError, http.client.HTTPException, ValueError) as err:  # HTTPError and URLError are OSErrors
        raise SourceError("unreachable", str(err)[:200]) from None


def fetch(url: str) -> tuple[bytes, str]:
    """(content, final address)"""
    with open_url(url) as r:
        try:
            data = r.read(MAX_PAGE + 1)
        except (OSError, http.client.HTTPException) as err:
            raise SourceError("unreachable", str(err)[:200]) from None
        if len(data) > MAX_PAGE:
            raise SourceError("unreachable", "too big")
        return data, r.geturl()


# ------------------------------------------------------------------ feeds

def text_of(value, limit: int = 4000) -> str:
    """Plain text of a piece of HTML."""
    s = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", str(value or ""))
    s = re.sub(r"(?i)<br\s*/?>|</(p|div|li|h\d)>", "\n", s)
    s = unescape(unescape(re.sub(r"<[^>]+>", "", s))).replace("\xa0", " ")
    return re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]*\n[ \t]*", "\n", re.sub(r"[ \t]+", " ", s))).strip()[:limit]


def line_of(value, limit: int = 300) -> str:
    return " ".join(text_of(value, limit * 4).split())[:limit]


def seconds(value) -> int:
    """'1:02:03', '62:03' or '3723' → seconds (0 when unknown)"""
    s = str(value or "").strip()
    if not re.fullmatch(r"\d{1,6}(:\d{1,2}){0,2}(\.\d+)?", s):
        return 0
    n = 0
    for part in s.split(".")[0].split(":"):
        n = n * 60 + int(part)
    return n if n < 200000 else 0


def iso_date(value) -> str:
    """A date in any usual form → 'YYYY-MM-DDTHH:MM:SSZ' ('' when unknown)"""
    s = str(value or "").strip()
    if not s:
        return ""
    try:
        d = parsedate_to_datetime(s)
    except (TypeError, ValueError, IndexError):
        try:
            d = datetime.fromisoformat(s.replace("Z", "+00:00"))
        except ValueError:
            return ""
    try:
        d = d.replace(tzinfo=timezone.utc) if d.tzinfo is None else d.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        return ""
    return d.strftime("%Y-%m-%dT%H:%M:%SZ") if d.year > 1990 else ""


def _name(el) -> str:
    return el.tag.rsplit("}", 1)[-1].lower() if isinstance(el.tag, str) else ""


def _first(el, *names) -> str:
    for n in names:
        for c in el:
            if _name(c) == n and (c.text or "").strip():
                return c.text.strip()
    return ""


def _image(el) -> str:
    for c in el:
        if _name(c) == "image":
            url = clean_url(c.get("href") or _first(c, "url"))
            if url:
                return url
    return ""


def parse_feed(data: bytes, base: str) -> dict | None:
    """{title, author, description, image, url, episodes} of a podcast feed; None when it is not a feed."""
    data = data.lstrip(b"\xef\xbb\xbf \t\r\n")
    if not data.startswith(b"<") or b"<!ENTITY" in data:  # entities: never in a real feed, used to fill the memory
        return None
    try:
        root = ElementTree.fromstring(data)
    except (ElementTree.ParseError, ValueError, LookupError):
        return None
    if _name(root) not in ("rss", "feed", "rdf"):
        return None
    channel = next((c for c in root if _name(c) == "channel"), root)
    items = [e for e in root.iter() if _name(e) in ("item", "entry")][:MAX_EPISODES]
    image = _image(channel)
    episodes = []
    for it in items:
        audio = size = ""
        for c in it:
            kind = (c.get("type") or "").lower()
            url = c.get("url") if _name(c) in ("enclosure", "content") else \
                c.get("href") if _name(c) == "link" and c.get("rel") == "enclosure" else ""
            if url and not audio and (kind.startswith("audio/") or AUDIO_EXT.search(urlparse(url).path)):
                audio, size = clean_url(urljoin(base, url)), c.get("length") or ""
        if not audio:
            continue
        link = _first(it, "link") or next((c.get("href") for c in it if _name(c) == "link" and c.get("href")), "")
        episodes.append({
            "guid": (_first(it, "guid", "id") or audio)[:500], "title": line_of(_first(it, "title")) or "—",
            "description": text_of(_first(it, "encoded", "summary", "description", "content")),
            "published": iso_date(_first(it, "pubdate", "published", "date", "updated")),
            "duration": seconds(_first(it, "duration")), "audio_url": audio, "page_url": clean_url(link),
            "image": _image(it), "size": int(size) if size.isdigit() and len(size) < 12 else 0})
    return {"title": line_of(_first(channel, "title"), 200), "author": line_of(_first(channel, "author"), 200),
            "description": text_of(_first(channel, "description", "summary", "subtitle"), 2000), "image": image,
            "url": clean_url(_first(channel, "link")), "episodes": episodes}


# ------------------------------------------------------------------ pages

class _Page(HTMLParser):
    """The feeds a page declares, its audio links (with the closest title before them), title and picture."""

    def __init__(self, base: str):
        super().__init__(convert_charrefs=True)
        self.base, self.title, self.image = base, "", ""
        self.feeds: list[str] = []
        self.audio: list[tuple[str, str]] = []
        self._in, self._text, self._heading, self._link = "", "", "", ""

    def handle_starttag(self, tag, attrs):
        a = {k: v or "" for k, v in attrs}
        if tag == "link" and "alternate" in a.get("rel", "").lower() and re.search(r"rss|atom", a.get("type", "")):
            self.feeds.append(urljoin(self.base, a.get("href", "")))
        if tag == "meta" and a.get("property") == "og:image":
            self.image = clean_url(urljoin(self.base, a.get("content", "")))
        if tag == "title" or re.fullmatch(r"h[1-6]", tag):
            self._in, self._text = tag, ""
        for key, value in a.items():
            if key not in ("href", "src") and not key.startswith("data-"):
                continue
            url = clean_url(urljoin(self.base, value.strip())) if value and len(value) < 2000 else ""
            if not url:
                continue
            if AUDIO_EXT.search(urlparse(url).path):
                self.audio.append((url, self._heading))
            elif tag == "a" and re.search(r"(/feed/?|/rss/?|\.rss|\.xml)$", urlparse(url).path, re.I):
                self.feeds.append(url)

    def handle_data(self, data):
        if self._in:
            self._text += data

    def handle_endtag(self, tag):
        if tag and tag == self._in:
            text = " ".join(self._text.split())[:300]
            if tag == "title":
                self.title = self.title or text
            else:
                self._heading = text or self._heading
            self._in = ""


def read_page(data: bytes, base: str) -> _Page:
    page = _Page(base)
    m = re.search(rb"charset=[\"']?([\w-]+)", data[:4000])
    try:
        html = data.decode(m.group(1).decode() if m else "utf-8", "replace")
    except LookupError:
        html = data.decode("utf-8", "replace")
    page.feed(html)
    return page


def title_from_file(url: str) -> str:
    name = AUDIO_EXT.sub("", urlparse(url).path.rsplit("/", 1)[-1])
    return re.sub(r"[_\-+]+|%20", " ", name).strip()[:200].capitalize() or "—"


def page_episodes(page: _Page) -> list[dict]:
    out, seen, used = [], set(), set()
    for url, heading in page.audio[:MAX_EPISODES]:
        guid = url.split("?")[0]
        if guid in seen:
            continue
        seen.add(guid)
        title = heading if heading and heading not in used else title_from_file(url)
        used.add(heading)
        out.append({"guid": guid, "title": title, "description": "", "published": "", "duration": 0, "audio_url": url,
                    "page_url": page.base, "image": "", "size": 0})
    return out


# ------------------------------------------------------------------ from a pasted link to a source

def video_id(url: str) -> str:
    """The id of a YouTube video link ('' for anything else, channels and playlists included)."""
    p = urlparse(url)
    if (p.hostname or "").lower() not in YOUTUBE:
        return ""
    parts = [x for x in p.path.split("/") if x]
    v = parts[0] if p.hostname == "youtu.be" and parts else parse_qs(p.query).get("v", [""])[0] \
        or (parts[1] if len(parts) > 1 and parts[0] in ("shorts", "live", "embed") else "")
    return v if VIDEO_ID.fullmatch(v) else ""


def youtube_list(url: str) -> str:
    """The address of a YouTube channel's videos or of a playlist ('' for anything else)."""
    p = urlparse(url)
    if (p.hostname or "").lower() not in YOUTUBE:
        return ""
    plist = parse_qs(p.query).get("list", [""])[0]
    if re.fullmatch(r"[A-Za-z0-9_-]{10,60}", plist):
        return f"https://www.youtube.com/playlist?list={plist}"
    parts = [x for x in p.path.split("/") if x]
    if parts and parts[0].startswith("@") and len(parts[0]) < 100:
        return f"https://www.youtube.com/{quote(parts[0], safe='@%')}/videos"
    if len(parts) > 1 and parts[0] in ("channel", "c", "user"):
        return f"https://www.youtube.com/{parts[0]}/{quote(parts[1], safe='%')}/videos"
    return ""


def itunes(path: str, limit: int = 25) -> list[dict]:
    """Apple's public podcast directory (no key needed)."""
    data, _ = fetch("https://itunes.apple.com/" + path)
    try:
        rows = json.loads(data)["results"]
    except (ValueError, KeyError, TypeError):
        raise SourceError("unreachable") from None
    return [{"title": line_of(r.get("collectionName")), "author": line_of(r.get("artistName")),
             "image": clean_url(r.get("artworkUrl600") or r.get("artworkUrl100")), "feed": clean_url(r["feedUrl"]),
             "count": r.get("trackCount") or 0} for r in rows if isinstance(r, dict) and clean_url(r.get("feedUrl"))
            ][:limit]


def search_podcasts(words: str) -> list[dict]:
    return itunes(f"search?media=podcast&country=IT&limit=25&term={quote(words[:100])}")


def _try_feed(url: str) -> dict | None:
    try:
        data, final = fetch(url)
    except SourceError:
        return None
    feed = parse_feed(data, final)
    return feed if feed and feed["episodes"] else None


def discover(url: str) -> dict:
    """What is behind a pasted address: {kind: rss | page, feed, title, author, image, description, url, episodes}.
    A page with neither a feed nor audio links comes back as a page without episodes."""
    if not re.match(r"[a-z]+://", url.strip(), re.I):
        url = "https://" + url.strip()
    url = clean_url(url)
    if not url:
        raise SourceError("bad_url")
    host = urlparse(url).hostname or ""
    if host.endswith("spotify.com"):
        raise SourceError("spotify")
    if host.endswith("podcasts.apple.com") and (m := re.search(r"/id(\d+)", url)):
        found = itunes(f"lookup?id={m.group(1)}")
        if not found:
            raise SourceError("not_found")
        url = found[0]["feed"]
    candidates = []
    if host.endswith("spreaker.com") and (m := re.search(r"(?:--|/show/)(\d+)", url)):
        candidates.append(f"https://www.spreaker.com/show/{m.group(1)}/episodes/feed")
    data, final = fetch(url)
    feed = parse_feed(data, final)
    if feed:
        if not feed["episodes"]:
            raise SourceError("no_audio")
        return {**feed, "kind": "rss", "feed": url, "url": feed["url"] or url}
    page = read_page(data, final)
    root = "{0.scheme}://{0.netloc}".format(urlparse(final))
    candidates += [clean_url(f) for f in page.feeds if "comment" not in f] + [root + "/feed", root + "/rss"]
    for c in list(dict.fromkeys(c for c in candidates if c))[:8]:
        if feed := _try_feed(c):
            return {**feed, "kind": "rss", "feed": c, "url": final}
    return {"kind": "page", "feed": "", "url": final, "title": page.title or host, "author": "", "description": "",
            "image": page.image, "episodes": page_episodes(page)}
