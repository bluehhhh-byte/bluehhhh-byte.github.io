"""URL extraction and sanitizing. No LLM, no fetching."""
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from .logmask import REDACTED, TOKEN_RE

URL_RE = re.compile(r"https?://[^\s<>\"'`]+", re.IGNORECASE)
TRAILING = ".,;:!?)]}>'\"、。"
SENSITIVE = {"token", "access_token", "refresh_token", "id_token", "auth", "authorization",
             "key", "api_key", "apikey", "sig", "signature", "secret", "client_secret",
             "password", "passwd", "pwd", "session", "sessionid", "code",
             "x-amz-signature", "x-amz-credential", "x-amz-security-token"}


def extract_urls(text, entities=None):
    urls = []
    if entities:
        # Telegram offsets are UTF-16 code units.
        u16 = (text or "").encode("utf-16-le")
        for e in entities:
            if e.get("type") == "text_link" and e.get("url"):
                urls.append(e["url"])
            elif e.get("type") == "url":
                s, n = e["offset"] * 2, e["length"] * 2
                urls.append(u16[s:s + n].decode("utf-16-le"))
    if not urls:
        for m in URL_RE.finditer(text or ""):
            urls.append(m.group(0).rstrip(TRAILING))
    seen, out = set(), []
    for u in urls:
        if u and u not in seen:
            seen.add(u)
            out.append(u)
    return out


def sanitize_url(url):
    """Drop sensitive query params. Returns (clean_url, removed_param_names)."""
    parts = urlsplit(url)
    pairs = parse_qsl(parts.query, keep_blank_values=True)
    kept, removed = [], []
    for k, v in pairs:
        if k.lower() in SENSITIVE or TOKEN_RE.search(v):
            removed.append(k)
        else:
            kept.append((k, v))
    netloc = parts.netloc
    if "@" in netloc:  # userinfo credentials
        netloc = netloc.split("@", 1)[1]
        removed.append("userinfo")
    query = urlencode(kept, doseq=True) if removed else parts.query
    clean = urlunsplit((parts.scheme, netloc, parts.path, query, parts.fragment))
    return TOKEN_RE.sub(REDACTED, clean), removed


def redact_message(text):
    return TOKEN_RE.sub(REDACTED, text or "")


# SNS hosts -> (canonical host, platform). Query strings on these are share/tracking noise
# (s, t, igsh, igshid, xmt, utm_*), so they are dropped; a trailing slash is dropped too.
SNS_HOSTS = {
    "x.com": ("x.com", "x"), "www.x.com": ("x.com", "x"), "mobile.x.com": ("x.com", "x"),
    "twitter.com": ("x.com", "x"), "www.twitter.com": ("x.com", "x"),
    "mobile.twitter.com": ("x.com", "x"),
    "threads.net": ("www.threads.com", "threads"), "www.threads.net": ("www.threads.com", "threads"),
    "threads.com": ("www.threads.com", "threads"), "www.threads.com": ("www.threads.com", "threads"),
    "instagram.com": ("www.instagram.com", "instagram"),
    "www.instagram.com": ("www.instagram.com", "instagram"),
    "m.instagram.com": ("www.instagram.com", "instagram"),
    "tiktok.com": ("www.tiktok.com", "tiktok"), "www.tiktok.com": ("www.tiktok.com", "tiktok"),
    "m.tiktok.com": ("www.tiktok.com", "tiktok"),
    "facebook.com": ("www.facebook.com", "facebook"), "www.facebook.com": ("www.facebook.com", "facebook"),
    "m.facebook.com": ("www.facebook.com", "facebook"),
}
# What a login wall returns as a page title: no post content.
SNS_GENERIC_TITLES = {"", "x", "instagram", "threads", "tiktok", "facebook", "log in", "login",
                      "instagram login", "facebook - log in or sign up"}


def sns_platform(url):
    try:
        host = (urlsplit(url).hostname or "").lower()
    except ValueError:
        return None
    hit = SNS_HOSTS.get(host)
    return hit[1] if hit else None


def normalize_sns(url):
    """Returns (url, platform). Non-SNS URLs come back unchanged with platform None."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return url, None
    hit = SNS_HOSTS.get((parts.hostname or "").lower())
    if not hit:
        return url, None
    path = parts.path.rstrip("/") or "/"
    return urlunsplit(("https", hit[0], path, "", "")), hit[1]
