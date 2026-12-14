"""SQLite store (WAL)."""
import sqlite3
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS bridge_state (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS links (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  chat_id INTEGER NOT NULL, message_id INTEGER NOT NULL, url_index INTEGER NOT NULL,
  update_id INTEGER, sender_id INTEGER,
  url TEXT NOT NULL, removed_params TEXT NOT NULL DEFAULT '',
  raw_message TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT '보기 전',
  classification_status TEXT NOT NULL DEFAULT 'pending',
  received_at REAL NOT NULL,
  UNIQUE (chat_id, message_id, url_index));
CREATE TABLE IF NOT EXISTS command_queue (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  chat_id INTEGER NOT NULL, message_id INTEGER NOT NULL, sender_id INTEGER,
  text TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'pending',
  attempts INTEGER NOT NULL DEFAULT 0, last_error TEXT, created_at REAL NOT NULL, sent_at REAL,
  UNIQUE (chat_id, message_id));
CREATE TABLE IF NOT EXISTS outbox_notifications (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  dedupe_key TEXT NOT NULL UNIQUE, chat_id INTEGER NOT NULL, kind TEXT NOT NULL,
  text TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'pending',
  attempts INTEGER NOT NULL DEFAULT 0, last_error TEXT, created_at REAL NOT NULL, sent_at REAL);
CREATE TABLE IF NOT EXISTS item_versions (number INTEGER PRIMARY KEY, version INTEGER NOT NULL, status TEXT);
CREATE TABLE IF NOT EXISTS audit_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL,
  update_id INTEGER, chat_id INTEGER, user_id INTEGER, result TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS pickle_relays (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  chat_id INTEGER NOT NULL, message_id INTEGER NOT NULL,
  path TEXT NOT NULL, letter TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'pending',
  attempts INTEGER NOT NULL DEFAULT 0, last_error TEXT, created_at REAL NOT NULL, sent_at REAL,
  UNIQUE (chat_id, message_id));
CREATE TABLE IF NOT EXISTS hanai_messages (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  channel_id TEXT NOT NULL,
  channel_name TEXT NOT NULL DEFAULT '',
  message_ts TEXT NOT NULL,
  author TEXT NOT NULL DEFAULT '',
  text TEXT NOT NULL,
  date_kst TEXT NOT NULL,
  urls_json TEXT NOT NULL DEFAULT '[]',
  summarized_at REAL,
  UNIQUE (channel_id, message_ts));
CREATE TABLE IF NOT EXISTS news_messages (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  channel_id TEXT NOT NULL,
  channel_name TEXT NOT NULL DEFAULT '',
  message_ts TEXT NOT NULL,
  ref TEXT NOT NULL DEFAULT '',
  author TEXT NOT NULL DEFAULT '',
  text TEXT NOT NULL,
  urls_json TEXT NOT NULL DEFAULT '[]',
  posted_at REAL NOT NULL,
  status TEXT NOT NULL DEFAULT '보기 전',
  classification_status TEXT NOT NULL DEFAULT 'pending',
  attempts INTEGER NOT NULL DEFAULT 0,
  last_error TEXT,
  kind TEXT, tags TEXT, summary TEXT,
  classified_at REAL, classified_model TEXT,
  exported_at REAL, note_path TEXT,
  received_at REAL NOT NULL,
  UNIQUE (channel_id, message_ts));
"""


def connect(path):
    conn = sqlite3.connect(path, isolation_level=None)  # autocommit; explicit tx where needed
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.executescript(SCHEMA)
    migrate(conn)
    return conn


# Phase 3/4 columns on links (added in place; old rows get defaults).
LINK_COLUMNS = [
    ("attempts", "INTEGER NOT NULL DEFAULT 0"),
    ("last_error", "TEXT"),
    ("kind", "TEXT"),
    ("tags", "TEXT"),            # JSON list
    ("title", "TEXT"),
    ("description", "TEXT"),
    ("classified_at", "REAL"),
    ("classified_model", "TEXT"),
    ("exported_at", "REAL"),
    ("note_path", "TEXT"),
    ("source", "TEXT NOT NULL DEFAULT 'telegram'"),  # telegram | slack
    ("summary", "TEXT"),          # study summary written by the nightly classify step
]


def migrate(conn):
    have = {r["name"] for r in conn.execute("PRAGMA table_info(links)")}
    for name, decl in LINK_COLUMNS:
        if name not in have:
            conn.execute("ALTER TABLE links ADD COLUMN %s %s" % (name, decl))


def get_state(conn, key, default=None):
    r = conn.execute("SELECT value FROM bridge_state WHERE key=?", (key,)).fetchone()
    return r["value"] if r else default


def set_state(conn, key, value):
    conn.execute("INSERT INTO bridge_state(key,value) VALUES(?,?) "
                 "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, str(value)))


def audit(conn, update_id, chat_id, user_id, result):
    """IDs and result only - never message text."""
    conn.execute("INSERT INTO audit_log(at,update_id,chat_id,user_id,result) VALUES(?,?,?,?,?)",
                 (time.time(), update_id, chat_id, user_id, result))


def enqueue_notification(conn, dedupe_key, chat_id, kind, text):
    """Returns True if newly queued; False if this event was already queued/sent."""
    cur = conn.execute("INSERT OR IGNORE INTO outbox_notifications(dedupe_key,chat_id,kind,text,created_at) "
                       "VALUES(?,?,?,?,?)", (dedupe_key, chat_id, kind, text, time.time()))
    return cur.rowcount == 1


def save_links(conn, chat_id, message_id, sender_id, raw_message, cleaned, now,
               update_id=None, source="telegram", dedupe_url=False):
    """Shared link store for every source (Telegram, Slack).
    cleaned: list of (url, removed_param_names). Returns (new, duplicate) counts.
    dedupe_url=True skips a URL already in the DB from any source/message."""
    new = dup = 0
    for i, (c, removed) in enumerate(cleaned):
        if dedupe_url and conn.execute("SELECT 1 FROM links WHERE url=? LIMIT 1", (c,)).fetchone():
            dup += 1
            continue
        cur = conn.execute(
            "INSERT OR IGNORE INTO links(chat_id,message_id,url_index,update_id,sender_id,url,"
            "removed_params,raw_message,received_at,source) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (chat_id, message_id, i, update_id, sender_id, c, ",".join(removed), raw_message, now, source))
        if cur.rowcount:
            new += 1
        else:
            dup += 1
    return new, dup


def save_hanai_message(conn, channel_id, channel_name, message_ts, author, text, date_kst, urls_json="[]"):
    """Store one HanAI Slack channel message idempotently by (channel_id, message_ts)."""
    cur = conn.execute(
        "INSERT OR IGNORE INTO hanai_messages"
        "(channel_id,channel_name,message_ts,author,text,date_kst,urls_json) VALUES(?,?,?,?,?,?,?)",
        (str(channel_id), str(channel_name or ""), str(message_ts), str(author or ""),
         text or "", str(date_kst), str(urls_json or "[]")),
    )
    if cur.rowcount == 1:
        return True
    upd = conn.execute(
        "UPDATE hanai_messages SET text=?, urls_json=?, channel_name=? "
        "WHERE channel_id=? AND message_ts=? AND summarized_at IS NULL AND length(?) > length(text)",
        (text or "", str(urls_json or "[]"), str(channel_name or ""),
         str(channel_id), str(message_ts), text or ""),
    )
    return upd.rowcount == 1


def save_news_message(conn, channel_id, channel_name, message_ts, ref, author, text, urls_json,
                      posted_at, now):
    """Idempotent by (channel_id, message_ts): the same Slack message is never stored twice.
    Returns True if newly stored."""
    cur = conn.execute(
        "INSERT OR IGNORE INTO news_messages(channel_id,channel_name,message_ts,ref,author,text,"
        "urls_json,posted_at,received_at) VALUES(?,?,?,?,?,?,?,?,?)",
        (str(channel_id), str(channel_name or ""), str(message_ts), str(ref or ""), str(author or ""),
         text, urls_json, float(posted_at), float(now)))
    return cur.rowcount == 1
