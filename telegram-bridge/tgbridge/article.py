"""Fetch an article page and extract its readable text (for #보관소 instant summaries).

Reuses the SSRF guards of fetch.py (public addresses only, pinned connect, 80/443 only).
Never raises: returns ArticleResult with `error` (a short Korean reason) when no body can be had.
"""
import http.client
import time
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import urljoin

from .fetch import (FetchBlocked, _PinnedHTTP, _PinnedHTTPS, _decode, check_url, default_resolver,
                    parse_meta)

MAX_BYTES = 1024 * 1024
TIMEOUT = 15.0
MAX_REDIRECTS = 4
MIN_TEXT = 200          # shorter than this is a login wall / empty shell, not an article
TEXT_MAX = 6000         # what the model gets
UA = "Mozilla/5.0 (compatible; tgbridge-summary/1.0)"
SKIP_TAGS = {"script", "style", "noscript", "nav", "header", "footer", "aside", "form", "svg",
             "iframe", "button", "template"}
BLOCK_TAGS = {"p", "h1", "h2", "h3", "h4", "li", "blockquote", "div", "br", "tr", "section"}


@dataclass
class ArticleResult:
    title: str = ""
    text: str = ""
    error: str = ""


class _TextParser(HTMLParser):
    """Collects text; inside <article> if the page has one, else the whole body."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip = 0
        self.in_article = 0
        self.all, self.art = [], []

    def handle_starttag(self, tag, attrs):
        if tag in SKIP_TAGS:
            self.skip += 1
        elif tag == "article":
            self.in_article += 1
        if tag in BLOCK_TAGS:
            self._sep()

    def handle_endtag(self, tag):
        if tag in SKIP_TAGS and self.skip:
            self.skip -= 1
        elif tag == "article" and self.in_article:
            self.in_article -= 1
        if tag in BLOCK_TAGS:
            self._sep()

    def _sep(self):
        self.all.append("\n")
        if self.in_article:
            self.art.append("\n")

    def handle_data(self, data):
        if self.skip:
            return
        self.all.append(data)
        if self.in_article:
            self.art.append(data)


def _lines(parts):
    text = "".join(parts)
    out = [" ".join(ln.split()) for ln in text.split("\n")]
    # short fragments (menu items, buttons) carry no article text
    return "\n".join(ln for ln in out if len(ln) >= 25)


def extract_text(html):
    p = _TextParser()
    try:
        p.feed(html)
    except Exception:
        pass
    art, whole = _lines(p.art), _lines(p.all)
    text = art if len(art) >= MIN_TEXT else whole
    return text[:TEXT_MAX]


def fetch_article(url, resolver=default_resolver, connect=None, now=time.monotonic):
    deadline = now() + TIMEOUT
    connect = connect or (lambda s, h, p, ip, t: (_PinnedHTTPS if s == "https" else _PinnedHTTP)(h, p, ip, t))
    try:
        for _ in range(MAX_REDIRECTS + 1):
            scheme, host, port, path, ip = check_url(url, resolver)
            left = deadline - now()
            if left <= 0:
                raise FetchBlocked("시간 초과")
            conn = connect(scheme, host, port, ip, left)
            try:
                conn.request("GET", path, headers={"Host": host, "User-Agent": UA,
                                                   "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.5",
                                                   "Accept-Language": "ko,en;q=0.8"})
                resp = conn.getresponse()
                if resp.status in (301, 302, 303, 307, 308):
                    loc = resp.getheader("Location")
                    if not loc:
                        raise FetchBlocked("리다이렉트 주소 없음")
                    url = urljoin(url, loc)
                    continue
                if resp.status in (401, 403, 429, 451):
                    raise FetchBlocked("접근 차단(HTTP %s)" % resp.status)
                if resp.status != 200:
                    raise FetchBlocked("페이지를 가져오지 못함(HTTP %s)" % resp.status)
                ctype = resp.getheader("Content-Type") or ""
                if "html" not in ctype.lower():
                    raise FetchBlocked("HTML 기사가 아님(%s)" % (ctype.split(";")[0][:40] or "알 수 없음"))
                body = b""
                while len(body) < MAX_BYTES:
                    if now() > deadline:
                        raise FetchBlocked("시간 초과")
                    chunk = resp.read(min(32768, MAX_BYTES - len(body)))
                    if not chunk:
                        break
                    body += chunk
                html = _decode(body, ctype)
                title, desc = parse_meta(html)
                text = extract_text(html)
                if len(text) < MIN_TEXT:
                    # a page that only has a meta description is a login wall / JS shell
                    raise FetchBlocked("본문을 읽을 수 없음(로그인 필요하거나 스크립트로만 표시되는 페이지)")
                return ArticleResult(title, text)
            finally:
                conn.close()
        raise FetchBlocked("리다이렉트가 너무 많음")
    except FetchBlocked as e:
        return ArticleResult(error=str(e))
    except (OSError, http.client.HTTPException, ValueError) as e:
        return ArticleResult(error="연결 실패(%s)" % type(e).__name__)
