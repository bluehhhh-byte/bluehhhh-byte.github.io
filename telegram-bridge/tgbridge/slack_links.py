"""Slack #보관소 -> the same SQLite links DB as Telegram (no classification).

Reads the channel through `orca slack read` (acts as the Orca bot's own Slack app, so it
must run from that bot's chat or automation run), saves each message's URLs with the raw
text via db.save_links (URL-level dedupe), and answers in the message's thread via
`orca slack post <message ref>`. No Slack token is handled here."""
import json
import logging
import os
import re
import tempfile
import time

from . import db
from .links import extract_urls, normalize_sns, redact_message, sanitize_url
from .orca_client import OrcaUnavailable, subprocess_runner

log = logging.getLogger("tgbridge.slack")
# #보관소 by ref: the bot cannot resolve the Korean #name (not_found), the channel ID works.
DEFAULT_CHANNEL = "slack:T0CR9DE9VAL:C0CQJ9E51GS"
# Slack mrkdwn wraps links as <url> or <url|label>.
SLACK_LINK_RE = re.compile(r"<(https?://[^>|\s]+)(?:\|[^>]*)?>", re.IGNORECASE)
MISSING_RE = re.compile(r"not[ _]in[ _]channel|not a member|not_in_channel|channel_not_found|"
                        r"no such channel|not found|isn't in|is not in|invite|초대|없", re.IGNORECASE)


class SlackChannelUnavailable(Exception):
    """#보관소 does not exist or the bot is not in it."""


def slack_text_urls(text):
    """URLs from Slack mrkdwn first, then plain URLs; order kept, duplicates dropped."""
    # Slack auto-links swallow a trailing backtick and the Korean after it ("...`로" -> %60%EB%A1%9C).
    urls = [re.split(r"%60|`", m.group(1), 1)[0] for m in SLACK_LINK_RE.finditer(text or "")]
    plain = SLACK_LINK_RE.sub(" ", text or "")
    seen, out = set(), []
    for u in urls + extract_urls(plain):
        if u not in seen:
            seen.add(u)
            out.append(u)
    return out


def _messages(payload):
    if isinstance(payload, list):
        return payload
    if not isinstance(payload, dict):
        return []
    for key in ("result", "data"):
        if key in payload:
            return _messages(payload[key])
    for key in ("messages", "rows", "items"):
        if isinstance(payload.get(key), list):
            return payload[key]
    return []


def _field(m, *keys):
    for k in keys:
        v = m.get(k)
        if isinstance(v, dict):
            v = v.get("id") or v.get("name")
        if v not in (None, ""):
            return v
    return None


class SlackArchive:
    def __init__(self, conn, channel=DEFAULT_CHANNEL, cmd="orca", runner=subprocess_runner,
                 now=time.time, limit=50):
        self.conn, self.channel, self.cmd, self.run = conn, channel, cmd, runner
        self.now, self.limit = now, limit
        self.unsent = []  # (ref, text) replies Slack refused, e.g. use_reply in the thread that woke the bot

    def _call(self, args):
        try:
            return self.run(args)
        except OrcaUnavailable as e:
            if MISSING_RE.search(str(e)):
                raise SlackChannelUnavailable("%s: %s" % (self.channel, str(e)[:300]))
            raise

    def _read_place(self, place):
        out = self._call([self.cmd, "slack", "read", place, "--limit", str(self.limit), "--json"])
        try:
            return _messages(json.loads(out))
        except ValueError:
            raise OrcaUnavailable("orca slack read gave non-JSON output")

    def read(self):
        """Channel messages plus the replies in each of their threads (a channel read does not
        include thread replies). Duplicated refs (a thread repeats its parent) are dropped."""
        top = self._read_place(self.channel)
        out, seen = [], set()
        for m in top:
            if not isinstance(m, dict):
                continue
            ref = _field(m, "ref", "messageRef", "id")
            batch = [m]
            if ref:
                try:
                    batch += self._read_place(str(ref))
                except OrcaUnavailable as e:
                    log.warning("slack thread read failed for %s: %s", ref, str(e)[:200])
            for x in batch:
                r = isinstance(x, dict) and _field(x, "ref", "messageRef", "id")
                if r and r not in seen:
                    seen.add(r)
                    out.append(x)
        return out

    def reply(self, ref, text):
        fd, path = tempfile.mkstemp(prefix="slack-reply-", suffix=".txt")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(text)
            return self._call([self.cmd, "slack", "post", ref, "--text-file", path, "--json"])
        finally:
            try:
                os.remove(path)
            except OSError:
                pass

    def handle_message(self, m):
        """Store one Slack message. Returns reply text or None (nothing to do)."""
        ref = _field(m, "ref", "messageRef", "id")
        # orca slack read marks bot/app posts with "app": true (author is only a display name).
        if not ref or m.get("app") is True or _field(m, "bot", "botId", "bot_id", "isBot")                 or m.get("subtype") == "bot_message":
            return None
        seen_key = "slack_seen:%s" % ref
        if db.get_state(self.conn, seen_key):
            return None
        text = m.get("text") or ""
        urls = slack_text_urls(text)
        if not urls:
            db.set_state(self.conn, seen_key, "1")
            return None
        raw = redact_message(text)
        cleaned = []
        for u in urls:
            c, removed = sanitize_url(u)
            if removed:
                raw = raw.replace(u, c)  # keep sensitive query values out of the raw copy too
            cleaned.append((normalize_sns(c)[0], removed))
        channel_id = str(_field(m, "channel", "channelId") or self.channel)
        # Save and mark seen together, so a run stopped in between neither loses nor repeats it.
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            new, dup = db.save_links(self.conn, channel_id, str(ref),
                                     _field(m, "user", "userId", "author"), raw, cleaned, self.now(),
                                     source="slack", dedupe_url=True)
            db.set_state(self.conn, seen_key, "1")
            db.audit(self.conn, None, None, None, "slack_links_stored:%d dup:%d" % (new, dup))
            self.conn.execute("COMMIT")
        except BaseException:
            self.conn.execute("ROLLBACK")
            raise
        parts = []
        if new:
            parts.append("링크 %d개 저장" % new)
        if dup:
            parts.append("이미 저장된 링크 %d개" % dup)
        return ", ".join(parts)

    def sync_once(self):
        """Returns list of (ref, reply_text). Raises SlackChannelUnavailable when the channel
        is missing or the bot was not invited."""
        done = []
        for m in self.read():
            if not isinstance(m, dict):
                continue
            reply = self.handle_message(m)
            if not reply:
                continue
            ref = str(_field(m, "ref", "messageRef", "id"))
            try:
                self.reply(ref, reply)
            except OrcaUnavailable as e:
                log.warning("slack reply failed for %s: %s", ref, str(e)[:200])
                self.unsent.append((ref, reply))
            done.append((ref, reply))
        return done


def main(argv=None):
    """python -m tgbridge.slack_links --db links.db [--channel slack:T…:C…]"""
    import argparse
    import sys
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--channel", default=DEFAULT_CHANNEL)
    ap.add_argument("--orca-cmd", default="orca")
    a = ap.parse_args(argv)
    conn = db.connect(a.db)
    arc = SlackArchive(conn, a.channel, a.orca_cmd)
    try:
        done = arc.sync_once()
    except SlackChannelUnavailable as e:
        print("Slack 채널을 쓸 수 없습니다(없거나 봇이 초대되지 않음): %s" % e, file=sys.stderr)
        return 3
    except OrcaUnavailable as e:
        print("orca slack 호출 실패: %s" % str(e)[:300], file=sys.stderr)
        return 2
    print("처리한 메시지 %d개" % len(done))
    for ref, text in arc.unsent:
        # The thread that woke the bot only takes `orca bot reply`; the caller sends these.
        print("회신 못 함(직접 보내야 함): %s %s" % (ref, text))
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
