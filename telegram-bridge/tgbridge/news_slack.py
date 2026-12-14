"""Slack #뉴스 (민들레정원) -> news_messages table -> local-model summary -> vault\\News notes.

Slack is read through `orca slack read` (acts as the Orca bot's own Slack app, so run this from the
bot's automation run). No Slack token is handled here. Messages are stored by Slack ts, so the same
message is never stored twice, whatever the number of runs or the overlap between reads.

  python -m tgbridge.news_slack --config config.json [--ignore-window] [--from-file msgs.json]
Steps: read+store (skipped if Slack is unreachable), summarize+classify (03:00-05:00 only unless
--ignore-window), export. --skip-read runs only the classify/export steps."""
import argparse
import json
import logging
import os
import re
import sys
import time

from . import db
from .classify import OllamaClient, run_news_batch
from .config import ConfigError, load_config
from .export import NEWS_DIR_NAME, ExportError, check_news_dir, run_news_export
from .logmask import TOKEN_RE, setup_logging
from urllib.parse import urlsplit, urlunsplit

from .links import normalize_sns, redact_message
from .orca_client import OrcaUnavailable, subprocess_runner
from .pickle_mail import SECRET_PATTERNS
from .slack_links import _field, _messages, slack_text_urls

log = logging.getLogger("tgbridge.news")
# 민들레정원 #뉴스 (a different workspace from HanAI's #보관소).
DEFAULT_CHANNEL = "slack:T0CQUQKAYCS:C0CRPBLJZCG"
SKIP_SUBTYPES = {"channel_join", "channel_leave", "channel_topic", "channel_purpose", "channel_name",
                 "pinned_item", "message_deleted"}
TS_RE = re.compile(r"^\d{9,11}(\.\d+)?$")


def message_ts(m):
    """Slack ts of a message: its `ts` field, else the last part of its ref (slack:T:C:ts)."""
    for k in ("ts", "messageTs", "message_ts"):
        v = m.get(k)
        if v not in (None, "") and TS_RE.match(str(v)):
            return str(v)
    ref = _field(m, "ref", "messageRef", "id")
    last = str(ref or "").split(":")[-1]
    return last if TS_RE.match(last) else None


def _redact(text):
    out = redact_message(text or "")
    for _, rx in SECRET_PATTERNS:
        out = rx.sub("[REDACTED_SECRET]", out)
    return out.strip()


JOIN_RE = re.compile(r"님이 채널에 (참여|들어|합류)|님이 채널을 (나갔|떠났)|님이 채널에서 나감|has (joined|left) the channel")


def clean_url(u):
    """Keep news article URLs whole (their ?key=/?id= is the article, not a secret): only strip
    credentials in the authority part and anything shaped like a bot token."""
    parts = urlsplit(u)
    if "@" in parts.netloc:
        parts = parts._replace(netloc=parts.netloc.split("@", 1)[1])
    return TOKEN_RE.sub("[REDACTED_SECRET]", urlunsplit(parts))


def urls_of(text):
    return list(dict.fromkeys(normalize_sns(clean_url(u))[0] for u in slack_text_urls(text or "")))


def ingest_messages(conn, messages, channel, now=None, channel_name="뉴스"):
    """Returns {'new': n, 'dup': n, 'skipped': n}. Dedupe key: (channel id, Slack ts)."""
    now = float(now if now is not None else time.time())
    new = dup = skipped = 0
    channel_id = channel.split(":")[-1]
    for m in messages:
        if not isinstance(m, dict) or m.get("subtype") in SKIP_SUBTYPES:
            skipped += 1
            continue
        ts, text = message_ts(m), _redact(m.get("text"))
        if not ts or not text or JOIN_RE.search(text):
            skipped += 1
            continue
        urls = urls_of(m.get("text"))
        ref = _field(m, "ref", "messageRef") or "%s:%s" % (channel, ts)
        author = _field(m, "user", "userId", "author") or ""
        stored = db.save_news_message(conn, channel_id, channel_name, ts, ref, author, text,
                                      json.dumps(urls, ensure_ascii=False),
                                      float(ts), now)
        if stored:
            new += 1
        else:
            dup += 1
    return {"new": new, "dup": dup, "skipped": skipped}


def read_channel(channel=DEFAULT_CHANNEL, cmd="orca", runner=subprocess_runner, limit=100):
    out = runner([cmd, "slack", "read", channel, "--limit", str(limit), "--json"])
    try:
        return _messages(json.loads(out))
    except ValueError:
        raise OrcaUnavailable("orca slack read gave non-JSON output")


def main(argv=None, model_factory=OllamaClient):
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--channel", default=DEFAULT_CHANNEL)
    ap.add_argument("--limit", type=int, default=100)
    ap.add_argument("--from-file", help="read messages from this JSON file instead of orca slack")
    ap.add_argument("--skip-read", action="store_true")
    ap.add_argument("--ignore-window", action="store_true", help="manual run outside 03:00-05:00")
    a = ap.parse_args(argv)
    try:
        cfg = load_config(a.config)
        links_dir = cfg.extra.get("vault_links_dir")
        if not links_dir:
            raise ConfigError("vault_links_dir missing")
        news_dir = check_news_dir(os.path.join(os.path.dirname(os.path.abspath(links_dir)), NEWS_DIR_NAME))
    except (ConfigError, ExportError, OSError, ValueError) as e:
        print("refusing to start: %s" % e, file=sys.stderr)
        return 2
    log = setup_logging(cfg.extra.get("nightly_log_path") or None)
    conn = db.connect(cfg.db_path)
    rc = 0
    if not a.skip_read:
        try:
            if a.from_file:
                with open(a.from_file, encoding="utf-8") as f:
                    msgs = _messages(json.load(f))
            else:
                msgs = read_channel(a.channel, cfg.orca_cmd, limit=a.limit)
            log.info("news ingest: %s", ingest_messages(conn, msgs, a.channel))
        except (OrcaUnavailable, OSError, ValueError) as e:
            log.error("news read failed: %s", str(e)[:300])
            rc = 2
    r = run_news_batch(conn, model_factory(cfg.extra.get("classify_model", "gemma4:12b")),
                       enforce_window=not a.ignore_window)
    log.info("news classify: %s", r)
    log.info("news export: %s", run_news_export(conn, news_dir))
    if r.get("ran") and (r.get("error") or not r.get("unloaded")):
        rc = 1
    return rc


if __name__ == "__main__":
    sys.exit(main())
