"""Fetch a page's title and short description with SSRF guards.

- http/https only, default ports only (80/443)
- every resolved address must be public (no private, loopback, link-local,
  reserved, multicast, CGNAT, unspecified); we connect to the checked IP so a
  second DNS answer cannot swap in an internal address
- redirects are followed by hand: at most 2 (a 3rd is refused)
- 8 second overall deadline, 256 KB read cap
Never raises to the caller: returns FetchResult with error set instead.
"""
import http.client
import ipaddress
import socket
import ssl
import time
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

MAX_BYTES = 256 * 1024
TIMEOUT = 8.0
MAX_REDIRECTS = 2  # "리다이렉트 3회 이상" refused
TITLE_MAX, DESC_MAX = 200, 300
UA = "tgbridge-linkmeta/1.0"


class FetchBlocked(Exception):
    pass


@dataclass
class FetchResult:
    title: str = ""
    description: str = ""
    error: str = ""


def ip_allowed(ip):
    a = ipaddress.ip_address(ip)
    if isinstance(a, ipaddress.IPv6Address) and a.ipv4_mapped:
        a = a.ipv4_mapped
    return a.is_global and not (a.is_private or a.is_loopback or a.is_link_local or a.is_multicast
                                or a.is_reserved or a.is_unspecified)


def default_resolver(host, port):
    return [ai[4][0] for ai in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)]


def check_url(url, resolver=default_resolver):
    """Returns (scheme, host, port, path, ip) or raises FetchBlocked."""
    p = urlsplit(url)
    scheme = (p.scheme or "").lower()
    if scheme not in ("http", "https"):
        raise FetchBlocked("scheme not allowed: %s" % scheme)
    host = p.hostname
    if not host:
        raise FetchBlocked("no host")
    if p.username or p.password:
        raise FetchBlocked("userinfo not allowed")
    port = p.port or (443 if scheme == "https" else 80)
    if port not in (80, 443):
        raise FetchBlocked("port not allowed: %s" % port)
    try:
        ips = resolver(host, port)
    except OSError as e:
        raise FetchBlocked("dns: %s" % e)
    if not ips:
        raise FetchBlocked("dns: no address")
    for ip in ips:
        if not ip_allowed(ip):
            raise FetchBlocked("address not allowed")
    path = p.path or "/"
    if p.query:
        path += "?" + p.query
    return scheme, host, port, path, ips[0]


class _PinnedHTTP(http.client.HTTPConnection):
    def __init__(self, host, port, ip, timeout):
        super().__init__(host, port, timeout=timeout)
        self._ip = ip

    def connect(self):
        self.sock = socket.create_connection((self._ip, self.port), self.timeout)


class _PinnedHTTPS(http.client.HTTPSConnection):
    def __init__(self, host, port, ip, timeout):
        super().__init__(host, port, timeout=timeout, context=ssl.create_default_context())
        self._ip = ip

    def connect(self):
        raw = socket.create_connection((self._ip, self.port), self.timeout)
        self.sock = self._context.wrap_socket(raw, server_hostname=self.host)


class _MetaParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.in_title, self.title, self.meta = False, "", {}

    def handle_starttag(self, tag, attrs):
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag == "title":
            self.in_title = True
        elif tag == "meta":
            key = (a.get("property") or a.get("name") or "").lower()
            if key in ("og:title", "og:description", "description", "twitter:title",
                       "twitter:description") and key not in self.meta:
                self.meta[key] = a.get("content", "")

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False

    def handle_data(self, data):
        if self.in_title and len(self.title) < 1000:
            self.title += data


def _clean(s, n):
    s = " ".join((s or "").split())
    return s[:n]


def parse_meta(html):
    p = _MetaParser()
    try:
        p.feed(html)
    except Exception:  # malformed HTML: keep what we got
        pass
    title = p.meta.get("og:title") or p.meta.get("twitter:title") or p.title
    desc = p.meta.get("og:description") or p.meta.get("description") or p.meta.get("twitter:description")
    return _clean(title, TITLE_MAX), _clean(desc, DESC_MAX)


def _decode(body, content_type):
    charset = "utf-8"
    for part in (content_type or "").split(";"):
        part = part.strip().lower()
        if part.startswith("charset="):
            charset = part[8:].strip("\"' ") or "utf-8"
    try:
        return body.decode(charset, errors="replace")
    except LookupError:
        return body.decode("utf-8", errors="replace")


def fetch_meta(url, resolver=default_resolver, connect=None, now=time.monotonic):
    """connect(scheme, host, port, ip, timeout) -> HTTPConnection-like; injectable for tests."""
    deadline = now() + TIMEOUT
    connect = connect or (lambda s, h, p, ip, t: (_PinnedHTTPS if s == "https" else _PinnedHTTP)(h, p, ip, t))
    try:
        for hop in range(MAX_REDIRECTS + 1):
            scheme, host, port, path, ip = check_url(url, resolver)
            left = deadline - now()
            if left <= 0:
                raise FetchBlocked("timeout")
            conn = connect(scheme, host, port, ip, left)
            try:
                conn.request("GET", path, headers={"Host": host, "User-Agent": UA,
                                                   "Accept": "text/html,*/*;q=0.5"})
                resp = conn.getresponse()
                if resp.status in (301, 302, 303, 307, 308):
                    loc = resp.getheader("Location")
                    if not loc:
                        raise FetchBlocked("redirect without location")
                    url = urljoin(url, loc)
                    continue
                if resp.status != 200:
                    raise FetchBlocked("http %s" % resp.status)
                ctype = resp.getheader("Content-Type") or ""
                if "html" not in ctype.lower():
                    return FetchResult(error="not html: %s" % ctype.split(";")[0][:50])
                body = b""
                while len(body) < MAX_BYTES:
                    if now() > deadline:
                        raise FetchBlocked("timeout")
                    chunk = resp.read(min(16384, MAX_BYTES - len(body)))
                    if not chunk:
                        break
                    body += chunk
                title, desc = parse_meta(_decode(body[:MAX_BYTES], ctype))
                return FetchResult(title, desc)
            finally:
                conn.close()
        raise FetchBlocked("too many redirects")
    except FetchBlocked as e:
        return FetchResult(error=str(e))
    except (OSError, http.client.HTTPException, ValueError) as e:
        return FetchResult(error="%s: %s" % (type(e).__name__, str(e)[:200]))
