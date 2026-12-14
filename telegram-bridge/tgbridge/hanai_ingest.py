"""Ingest HanAI Slack channel messages and links into the Second Brain SQLite DB.

Reads a JSON payload from stdin:
  {"channelId": "C...", "channelName": "마케팅", "ts": "1796...", "author": "U...", "text": "..."}
Records every message in `hanai_messages` and any sanitized URLs in `links` (source='hanai_slack').
"""
import argparse
import json
import sys
import time
from datetime import datetime, timedelta, timezone

from . import db
from .config import ConfigError, load_config
from .links import normalize_sns, redact_message, sanitize_url
from .pickle_mail import SECRET_PATTERNS
from .slack_links import slack_text_urls

KST = timezone(timedelta(hours=9))


def _redact_all(text):
    out = redact_message(text or "")
    for _, rx in SECRET_PATTERNS:
        out = rx.sub("[REDACTED_SECRET]", out)
    return out


def _kst_date_from_ts(ts_str, fallback_now=None):
    try:
        epoch = float(str(ts_str).split(".")[0])
        if epoch > 0:
            return datetime.fromtimestamp(epoch, timezone.utc).astimezone(KST).strftime("%Y-%m-%d")
    except (ValueError, TypeError):
        pass
    now_dt = fallback_now or datetime.now(KST)
    return now_dt.strftime("%Y-%m-%d")


def ingest_payload(conn, payload, now=None):
    channel_id = str(payload.get("channelId") or "").strip()
    message_ts = str(payload.get("ts") or "").strip()
    raw_text = str(payload.get("text") or "").strip()
    if not channel_id or not message_ts or not raw_text:
        return {"stored_message": False, "new_links": 0, "dup_links": 0}

    channel_name = str(payload.get("channelName") or channel_id).strip()
    author = str(payload.get("author") or "").strip()
    date_kst = str(payload.get("dateKst") or _kst_date_from_ts(message_ts)).strip()

    urls = slack_text_urls(raw_text)
    safe_text = _redact_all(raw_text)
    cleaned = []
    for u in urls:
        clean_u, removed = sanitize_url(u)
        if removed:
            safe_text = safe_text.replace(u, clean_u)
        cleaned.append((normalize_sns(clean_u)[0], removed))

    ts_now = float(now if now is not None else time.time())
    urls_json = json.dumps([c for c, _ in cleaned], ensure_ascii=False)

    conn.execute("BEGIN IMMEDIATE")
    try:
        stored_msg = db.save_hanai_message(
            conn, channel_id, channel_name, message_ts, author, safe_text, date_kst, urls_json
        )
        new_links = dup_links = 0
        if cleaned:
            new_links, dup_links = db.save_links(
                conn, channel_id, message_ts, author, safe_text, cleaned, ts_now,
                source="hanai_slack", dedupe_url=True,
            )
        db.audit(conn, None, None, None, "hanai_ingest:msg=%d new=%d dup=%d" % (int(stored_msg), new_links, dup_links))
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise

    return {"stored_message": stored_msg, "new_links": new_links, "dup_links": dup_links, "date_kst": date_kst}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    a = ap.parse_args(argv)
    try:
        cfg = load_config(a.config)
    except (ConfigError, OSError, ValueError) as e:
        print("refusing to start: %s" % e, file=sys.stderr)
        return 2
    payload = json.load(sys.stdin)
    conn = db.connect(cfg.db_path)
    result = ingest_payload(conn, payload)
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
