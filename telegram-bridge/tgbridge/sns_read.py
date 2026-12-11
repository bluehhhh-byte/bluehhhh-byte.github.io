"""Read the text of SNS links that the plain article fetcher cannot read (Instagram posts and reels).

Instagram posts are read with Ego Lite (`ego-browser nodejs`) first: the public post page carries the
caption in its og:description meta tag. When Ego Lite fails, the research-sources CLI
(`rsrc instagram read URL`, FastDL backend) is tried as a fallback. Both are read-only. When both fail,
the reply says why and nothing is summarized.
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
from urllib.parse import urlsplit

from .article import ArticleResult

RSRC_TIMEOUT = 120
EGO_TIMEOUT = 90
EGO_MARK = "EGO_IG_RESULT:"
EGO_SCRIPT = """const task = await taskSpace("instagram caption read");
const page = task.page("p1");
try {
  await page.goto(%(url)s, { timeout: 30000 });
  await page.waitForLoadState("load").catch(() => {});
  const r = await page.evaluate(() => {
    const m = (p) => document.querySelector('meta[property="' + p + '"]')?.content || null;
    return { ogd: m("og:description"), ogt: m("og:title"), url: location.href, title: document.title };
  });
  console.log(%(mark)s + JSON.stringify(r));
} finally {
  await task.finish({ keep: [] });
}
"""
ERRORS = {
    "config": "Ego Lite(ego-browser)가 없거나 꺼져 있어 읽지 못함",
    "blocked": "인스타그램이 접근을 막음",
    "rate_limited": "요청 한도 초과",
    "auth_failed": "로그인 필요",
    "not_found": "게시물이 없거나 비공개",
    "url_mismatch": "링크 형식 확인 필요",
    "upstream_error": "원본 서비스 오류",
    "network_error": "네트워크 오류",
    "timeout": "시간 초과",
}


def is_instagram(url):
    host = (urlsplit(url).hostname or "").lower()
    return host == "instagram.com" or host.endswith(".instagram.com")


def read_instagram(url, cmd=None, run=subprocess.run):
    cmd = cmd or shutil.which("rsrc") or "rsrc"
    try:
        p = run([cmd, "instagram", "read", url], capture_output=True, text=True, encoding="utf-8",
                timeout=RSRC_TIMEOUT)
        data = json.loads(p.stdout or "{}")
    except (OSError, subprocess.TimeoutExpired, ValueError) as e:
        return ArticleResult(error="인스타그램 읽기 실패(%s)" % type(e).__name__)
    if not data.get("ok") or not data.get("items"):
        code = ((data.get("error") or {}).get("code")) or ""
        return ArticleResult(error=ERRORS.get(code, "인스타그램 글을 읽지 못함"))
    item = data["items"][0]
    text = (item.get("text") or "").strip()
    if not text:
        return ArticleResult(error="본문(캡션)이 비어 있어 요약할 내용이 없음")
    title = " ".join(x for x in [item.get("author"), item.get("title")] if x)
    return ArticleResult(title=title, text=text)


def parse_og_description(ogd):
    """og:description looks like: 7,830 likes, 318 comments - author - November 21, 2026: "caption".
    Returns (author, caption); caption is "" when it cannot be told apart from the counts."""
    ogd = (ogd or "").strip()
    if not ogd:
        return "", ""
    m = re.match(r'^(?:[\d.,]+[KkMm]?\s+likes?,\s*)?(?:[\d.,]+[KkMm]?\s+comments?\s*-\s*)?'
                 r'(?P<author>[^\s"]+)\s+-\s+[^"]*?:\s*"(?P<text>.*)"\.?\s*$', ogd, re.S)
    if m:
        return m.group("author"), m.group("text").replace("\u200b", "").strip()
    return "", ""


def read_instagram_ego(url, cmd=None, run=subprocess.run, workdir=None):
    """Open the public post in Ego Lite and take the caption from the page's og:description."""
    cmd = cmd or shutil.which("ego-browser") or "ego-browser"
    d = workdir or tempfile.mkdtemp(prefix="ig-ego-")
    path = os.path.join(d, "read.mjs")
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write(EGO_SCRIPT % {"url": json.dumps(url), "mark": json.dumps(EGO_MARK)})
        entry = "await import('file:///%s')" % path.replace("\\", "/")
        p = run([cmd, "nodejs", "-e", entry], capture_output=True, text=True, encoding="utf-8",
                timeout=EGO_TIMEOUT)
        # ego-browser prints script console.log to stderr when piped, so look at both streams.
        out = "\n".join([p.stdout or "", p.stderr or ""])
        line = next((ln for ln in out.splitlines() if ln.startswith(EGO_MARK)), None)
        if line is None:
            return ArticleResult(error=ERRORS["config"])
        data = json.loads(line[len(EGO_MARK):])
    except subprocess.TimeoutExpired:
        return ArticleResult(error=ERRORS["timeout"])
    except (OSError, ValueError) as e:
        return ArticleResult(error="인스타그램 읽기 실패(%s)" % type(e).__name__)
    finally:
        if not workdir:
            shutil.rmtree(d, ignore_errors=True)
    author, text = parse_og_description(data.get("ogd"))
    if not text:
        return ArticleResult(error="본문(캡션)을 찾지 못함")
    return ArticleResult(title=author, text=text)


def read_instagram_with_fallback(url, ego_reader=read_instagram_ego, rsrc_cmd=None, run=subprocess.run):
    r = ego_reader(url)
    if not r.error:
        return r
    r2 = read_instagram(url, cmd=rsrc_cmd, run=run)
    if not r2.error:
        return r2
    return ArticleResult(error="%s (Ego Lite: %s)" % (r2.error, r.error))


def fetch_for_summary(url, article_fetcher, rsrc_cmd=None, run=subprocess.run, ego_reader=read_instagram_ego):
    """Instagram posts: Ego Lite first, rsrc (FastDL) as fallback; every other link: the article fetcher."""
    if is_instagram(url):
        return read_instagram_with_fallback(url, ego_reader=ego_reader, rsrc_cmd=rsrc_cmd, run=run)
    return article_fetcher(url)
