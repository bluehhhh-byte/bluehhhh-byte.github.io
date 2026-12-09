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
    if "source" in keys and row["source"] == "slack":
        # Slack notes: the whole message as posted (links included), for study later.
        lines += ["", "## 원문 텍스트", ""] + _fenced(row["raw_message"] or "")
    elif memo:
        lines += ["", "보낸 메모:", ""] + _fenced(memo)
    lines.append(AUTO_END)
    return "\n".join(lines)


def _split_existing(text):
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
                keep = m.group(1) not in FM_KEYS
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
    slack_dir = os.path.join(os.path.dirname(links_dir), SLACK_DIR_NAME)
    where = "classification_status='done'"
    if not all_rows:
        where += " AND (exported_at IS NULL OR exported_at < classified_at)"
    ok, failed = 0, 0
    for row in conn.execute("SELECT * FROM links WHERE %s ORDER BY id" % where).fetchall():
        try:
            is_slack = "source" in row.keys() and row["source"] == "slack"
            if is_slack:
                os.makedirs(slack_dir, exist_ok=True)
            export_row(conn, slack_dir if is_slack else links_dir, row, replace=replace)
            ok += 1
        except (OSError, ExportError, ValueError) as e:
            failed += 1
            log.error("export link %s failed: %s", row["id"], mask(e))
    return {"exported": ok, "failed": failed}
