"""Obsidian export (Phase 4).

Writes only into the configured vault\\Links folder. A note has:
  frontmatter  -> our keys are replaced, any other keys the owner added stay
  auto section -> between <!-- auto:start --> and <!-- auto:end -->, replaced
  everything else (owner's notes) -> kept byte for byte
Writes go to a temp file in the same folder, then os.replace.
"""
import json
import logging
import os
import re
from datetime import datetime, timezone
from urllib.parse import urlsplit

from .classify import owner_memo
from .logmask import mask

log = logging.getLogger("tgbridge.export")

DEFAULT_LINKS_DIR = r"C:\Users\psych\orca\workspaces\2nd Brain\vault\Links"
SLACK_DIR_NAME = "Seo"  # owner choice: Slack notes go to vault/Seo, Telegram stays in vault/Links
HANAI_DIR_NAME = "HanAI"  # HanAI Slack workspace notes & daily summaries go to vault/HanAI
AUTO_START, AUTO_END = "<!-- auto:start -->", "<!-- auto:end -->"
FM_KEYS = ("link_id", "url", "kind", "status", "tags", "sender", "sent_at", "classified_at",
           "classified_model")
USER_SECTION = "\n## 메모\n\n"
ALLOWED_STATUS = ("보기 전", "봤음", "써봄")
FILENAME_BAD = re.compile(r'[\\/:*?"<>|#^\[\]\x00-\x1f]')
MD_SPECIAL = re.compile(r"([\\`*_{}\[\]()#+\-.!|<>~])")


class ExportError(Exception):
    pass


def check_links_dir(path):
    """Refuse anything that is not a folder named Links directly under a folder named vault."""
    full = os.path.abspath(path)
    if os.path.basename(full) != "Links" or os.path.basename(os.path.dirname(full)) != "vault":
        raise ExportError("links dir must be ...\\vault\\Links")
    return full


def check_hanai_dir(path):
    """Refuse anything that is not a folder named HanAI directly under a folder named vault."""
    full = os.path.abspath(path)
    if os.path.basename(full) != HANAI_DIR_NAME or os.path.basename(os.path.dirname(full)) != "vault":
        raise ExportError("hanai dir must be ...\\vault\\HanAI")
    return full


def _iso(ts):
    if ts is None:
        return ""
    return datetime.fromtimestamp(float(ts), timezone.utc).astimezone().isoformat(timespec="seconds")


def _y(v):
    """YAML scalar: JSON strings are valid YAML double-quoted scalars."""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return str(v)
    return json.dumps("" if v is None else str(v), ensure_ascii=False)


def short_title(row):
    t = (row["title"] or "").strip() or (urlsplit(row["url"]).hostname or "link")
    t = FILENAME_BAD.sub(" ", t)
    t = " ".join(t.split()).strip(" .")[:40].strip(" .")
    return t or "link"


def md_escape(s):
    return MD_SPECIAL.sub(r"\\\1", " ".join((s or "").split()))


def frontmatter_lines(row):
    tags = json.loads(row["tags"] or "[]")
    vals = {"link_id": row["id"], "url": row["url"], "kind": row["kind"], "status": row["status"],
            "sender": row["sender_id"] if row["sender_id"] is not None else "",
            "sent_at": _iso(row["received_at"]), "classified_at": _iso(row["classified_at"]),
            "classified_model": row["classified_model"]}
    out = []
    for k in FM_KEYS:
        if k == "tags":
            out.append("tags: [%s]" % ", ".join(_y(t) for t in tags))
        else:
            out.append("%s: %s" % (k, _y(vals[k])))
    return out


def _fenced(text):
    fence = "`" * max(3, max((len(m) for m in re.findall(r"`+", text)), default=0) + 1)
    return [fence + "text", text.replace("<!--", "< !--"), fence]


def auto_section(row):
    memo = owner_memo(row["raw_message"])
    lines = [AUTO_START, "# %s" % md_escape(row["title"] or short_title(row)), "",
             "- 링크: <%s>" % row["url"].replace(">", "%3E").replace(" ", "%20"),
             "- 종류: %s" % md_escape(row["kind"]),
             "- 태그: %s" % " ".join("#" + t for t in json.loads(row["tags"] or "[]"))]
    if row["description"]:
        lines.append("- 설명: %s" % md_escape(row["description"][:300]))
    keys = row.keys()
    summary = row["summary"] if "summary" in keys else None
    if summary:
        lines += ["", "## 요약", "", md_escape(summary)]
    if "source" in keys and row["source"] in ("slack", "hanai_slack"):
        # Slack notes: the whole message as posted (links included), for study later.
        lines += ["", "## 원문 텍스트", ""] + _fenced(row["raw_message"] or "")
    elif memo:
        lines += ["", "보낸 메모:", ""] + _fenced(memo)
    lines.append(AUTO_END)
    return "\n".join(lines)


def _split_existing(text, fm_keys=FM_KEYS):
    """Returns (other_frontmatter_lines, before_auto, after_auto). Raises ExportError if markers are broken."""
    other, body = [], text
    if text.startswith("---\n"):
        end = text.find("\n---\n", 4)
        if end < 0:
            raise ExportError("frontmatter not closed")
        fm, body = text[4:end].split("\n"), text[end + 5:]
        keep = False
        for ln in fm:
            m = re.match(r"^([A-Za-z0-9_\-]+):", ln)
            if m:
                keep = m.group(1) not in fm_keys
            if keep:
                other.append(ln)
    s = body.find(AUTO_START)
    e = body.find(AUTO_END, s + len(AUTO_START)) if s >= 0 else -1
    if s < 0 or e < 0 or body.count(AUTO_START) != 1 or body.count(AUTO_END) != 1:
        raise ExportError("auto markers missing or duplicated; not touching the note")
    return other, body[:s], body[e + len(AUTO_END):]


def render(row, existing=None):
    other, before, after = [], "", "\n" + USER_SECTION
    if existing is not None:
        other, before, after = _split_existing(existing)
    fm = ["---"] + frontmatter_lines(row) + other + ["---"]
    return "\n".join(fm) + "\n" + before + auto_section(row) + after


def atomic_write(path, text, replace=os.replace):
    tmp = os.path.join(os.path.dirname(path), ".%s.tmp" % os.path.basename(path))
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def find_note(links_dir, row):
    if row["note_path"] and os.path.isfile(os.path.join(links_dir, row["note_path"])):
        return row["note_path"]
    prefix = "%d-" % row["id"]
    for name in sorted(os.listdir(links_dir)):
        if name.startswith(prefix) and name.endswith(".md"):
            with open(os.path.join(links_dir, name), encoding="utf-8") as f:
                head = f.read(2000)
            if re.search(r"^link_id: %d\s*$" % row["id"], head, re.M):
                return name
    return None


def note_status(text):
    """status from the note's frontmatter, or None if missing or not allowed."""
    if not text or not text.startswith("---\n"):
        return None
    end = text.find("\n---\n", 4)
    if end < 0:
        return None
    for ln in text[4:end].split("\n"):
        m = re.match(r"^status:\s*(.*?)\s*$", ln)
        if m:
            v = m.group(1)
            if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
                v = v[1:-1]
            return v if v in ALLOWED_STATUS else None
    return None


def export_row(conn, links_dir, row, replace=os.replace, now=None):
    name = find_note(links_dir, row)
    existing = None
    if name:
        with open(os.path.join(links_dir, name), encoding="utf-8", newline="") as f:
            existing = f.read().replace("\r\n", "\n")
    else:
        name = "%d-%s.md" % (row["id"], short_title(row))
    st = note_status(existing)
    if st is not None and st != row["status"]:
        conn.execute("UPDATE links SET status=? WHERE id=?", (st, row["id"]))
        row = dict(row)
        row["status"] = st
    text = render(row, existing)
    if existing != text:
        atomic_write(os.path.join(links_dir, name), text, replace=replace)
    conn.execute("UPDATE links SET exported_at=?, note_path=? WHERE id=?",
                 (now if now is not None else datetime.now().timestamp(), name, row["id"]))
    return name


def run_export(conn, links_dir=DEFAULT_LINKS_DIR, all_rows=False, replace=os.replace):
    links_dir = check_links_dir(links_dir)
    os.makedirs(links_dir, exist_ok=True)
    vault_root = os.path.dirname(links_dir)
    slack_dir = os.path.join(vault_root, SLACK_DIR_NAME)
    hanai_dir = os.path.join(vault_root, HANAI_DIR_NAME)
    where = "classification_status='done'"
    if not all_rows:
        where += " AND (exported_at IS NULL OR exported_at < classified_at)"
    ok, failed = 0, 0
    for row in conn.execute("SELECT * FROM links WHERE %s ORDER BY id" % where).fetchall():
        try:
            source = row["source"] if "source" in row.keys() else "telegram"
            if source == "hanai_slack":
                target_dir = hanai_dir
            elif source == "slack":
                target_dir = slack_dir
            else:
                target_dir = links_dir
            os.makedirs(target_dir, exist_ok=True)
            export_row(conn, target_dir, row, replace=replace)
            ok += 1
        except (OSError, ExportError, ValueError) as e:
            failed += 1
            log.error("export link %s failed: %s", row["id"], mask(e))
    return {"exported": ok, "failed": failed}


def export_hanai_daily_note(hanai_dir, date_kst, summary_md, message_count, link_count,
                            model_name, replace=os.replace, now=None):
    """Write or update vault\\HanAI\\YYYY-MM-DD-일일요약.md preserving owner notes."""
    hanai_dir = check_hanai_dir(hanai_dir)
    os.makedirs(hanai_dir, exist_ok=True)
    filename = "%s-일일요약.md" % date_kst
    path = os.path.join(hanai_dir, filename)
    existing = None
    if os.path.isfile(path):
        with open(path, encoding="utf-8", newline="") as f:
            existing = f.read().replace("\r\n", "\n")

    other, before, after = [], "", "\n" + USER_SECTION
    if existing is not None:
        other, before, after = _split_existing(existing)

    ts = _iso(now if now is not None else datetime.now().timestamp())
    fm = [
        "---",
        "date: %s" % _y(date_kst),
        "kind: %s" % _y("hanai-daily-summary"),
        "message_count: %d" % int(message_count),
        "link_count: %d" % int(link_count),
        "classified_at: %s" % _y(ts),
        "classified_model: %s" % _y(model_name),
        *other,
        "---",
    ]
    auto_lines = [
        AUTO_START,
        "# HanAI Slack 일일 요약 (%s)" % date_kst,
        "",
        "- 기록된 메시지: %d건 | 포함된 링크: %d건 | 요약 모델: `%s`" % (message_count, link_count, model_name),
        "",
        (summary_md or "").replace("<!--", "< !--").strip(),
        AUTO_END,
    ]
    text = "\n".join(fm) + "\n" + before + "\n".join(auto_lines) + after
    if existing != text:
        atomic_write(path, text, replace=replace)
    return filename


# ---- Slack #뉴스 notes (vault\News) ------------------------------------------------------------
NEWS_DIR_NAME = "News"
NEWS_FM_KEYS = ("news_id", "source_url", "slack_ref", "channel", "posted_at", "summary", "kind", "tags",
                "status", "classified_at", "classified_model")


def check_news_dir(path):
    """Refuse anything that is not a folder named News directly under a folder named vault."""
    full = os.path.abspath(path)
    if os.path.basename(full) != NEWS_DIR_NAME or os.path.basename(os.path.dirname(full)) != "vault":
        raise ExportError("news dir must be .../vault/News")
    return full


def _news_title(row):
    """First non-empty line of the message, markup stripped, as a short file title."""
    for ln in (row["text"] or "").splitlines():
        t = re.sub(r"<(https?://[^>|]*)(?:\|([^>]*))?>",
                   lambda m: m.group(2) or (urlsplit(m.group(1)).hostname or ""), ln)
        t = re.sub(r"[*_`~>#]", "", t)
        t = FILENAME_BAD.sub(" ", t)
        t = " ".join(t.split()).strip(" .")[:40].strip(" .")
        if t:
            return t
    return "뉴스"


def news_frontmatter_lines(row):
    urls = json.loads(row["urls_json"] or "[]")
    tags = json.loads(row["tags"] or "[]")
    vals = {"news_id": row["id"], "source_url": urls[0] if urls else row["ref"], "slack_ref": row["ref"],
            "channel": row["channel_name"] or row["channel_id"], "posted_at": _iso(row["posted_at"]),
            "summary": " ".join((row["summary"] or "").split()), "kind": row["kind"],
            "status": row["status"], "classified_at": _iso(row["classified_at"]),
            "classified_model": row["classified_model"]}
    out = []
    for k in NEWS_FM_KEYS:
        if k == "tags":
            out.append("tags: [%s]" % ", ".join(_y(t) for t in tags))
        else:
            out.append("%s: %s" % (k, _y(vals[k])))
    return out


def news_auto_section(row):
    urls = json.loads(row["urls_json"] or "[]")
    tags = json.loads(row["tags"] or "[]")
    lines = [AUTO_START, "# %s" % md_escape(_news_title(row)), "",
             "- 채널: %s" % md_escape(row["channel_name"] or row["channel_id"]),
             "- 게시: %s" % _iso(row["posted_at"]),
             "- 분류: %s" % md_escape(row["kind"]),
             "- 태그: %s" % " ".join("#" + t for t in tags)]
    if row["summary"]:
        lines += ["", "## 요약", "", md_escape(row["summary"])]
    if urls:
        lines += ["", "## 링크", ""] + ["- <%s>" % u.replace(">", "%3E").replace(" ", "%20") for u in urls]
    lines += ["", "## 원문 텍스트", ""] + _fenced(row["text"] or "") + [AUTO_END]
    return "\n".join(lines)


def export_news_row(conn, news_dir, row, replace=os.replace, now=None):
    name = row["note_path"] if row["note_path"] and os.path.isfile(os.path.join(news_dir, row["note_path"])) else None
    existing = None
    if name:
        with open(os.path.join(news_dir, name), encoding="utf-8", newline="") as f:
            existing = f.read().replace("\r\n", "\n")
    else:
        day = datetime.fromtimestamp(row["posted_at"]).strftime("%Y-%m-%d")
        name = "%s-%d-%s.md" % (day, row["id"], _news_title(row))
    st = note_status(existing)
    if st is not None and st != row["status"]:  # owner changed status in Obsidian
        conn.execute("UPDATE news_messages SET status=? WHERE id=?", (st, row["id"]))
        row = dict(row)
        row["status"] = st
    other, before, after = [], "", "\n" + USER_SECTION
    if existing is not None:
        other, before, after = _split_existing(existing, NEWS_FM_KEYS)
    text = "\n".join(["---"] + news_frontmatter_lines(row) + other + ["---"]) + "\n" + before \
        + news_auto_section(row) + after
    if existing != text:
        atomic_write(os.path.join(news_dir, name), text, replace=replace)
    conn.execute("UPDATE news_messages SET exported_at=?, note_path=? WHERE id=?",
                 (now if now is not None else datetime.now().timestamp(), name, row["id"]))
    return name


def run_news_export(conn, news_dir, replace=os.replace):
    news_dir = check_news_dir(news_dir)
    os.makedirs(news_dir, exist_ok=True)
    ok = failed = 0
    for row in conn.execute("SELECT * FROM news_messages WHERE classification_status='done' AND "
                            "(exported_at IS NULL OR exported_at < classified_at) ORDER BY id").fetchall():
        try:
            export_news_row(conn, news_dir, row, replace=replace)
            ok += 1
        except (OSError, ExportError, ValueError) as e:
            failed += 1
            log.error("export news %s failed: %s", row["id"], mask(e))
    return {"exported": ok, "failed": failed}
