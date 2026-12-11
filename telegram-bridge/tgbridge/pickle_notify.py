"""python -m tgbridge.pickle_notify --config config.json --file <name.md> [--file ...] [--dry-run]

Called by scripts/check-mailbox.ps1 when new letters appear in to-claude/.
Queues ONE Telegram notice (title, sender, file name only) for the owner's private chat
(command_chat_id). The running bridge daemon sends it from its outbox. No token is needed here.
"""
import argparse
import sys

from . import db
from .config import ConfigError, load_config
from .pickle_mail import DEFAULT_REPO, INBOX, GhRepoClient, RepoError, letter_meta, notice_text


def queue_notice(conn, chat_id, repo, names):
    """Returns True if newly queued. Same set of letters is never queued twice."""
    names = sorted(set(names))
    if not names:
        return False
    entries = []
    for name in names:
        try:
            text = repo.get_text("%s/%s" % (INBOX, name))
        except RepoError:
            text = ""  # still notify with the file name
        title, sender = letter_meta(text, name)
        entries.append((name, title, sender))
    return db.enqueue_notification(conn, "pickle-letters:" + "|".join(names), chat_id, "pickle_letter",
                                   notice_text(entries))


def main(argv=None, repo=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--file", action="append", default=[])
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    try:
        cfg = load_config(a.config)
    except (ConfigError, OSError, ValueError) as e:
        print("refusing to start: %s" % e, file=sys.stderr)
        return 2
    names = [n for n in a.file if n.endswith(".md") and "/" not in n and "\\" not in n]
    if a.dry_run:
        print("dry run: would queue notice for %d letter(s)" % len(names))
        return 0
    repo = repo or GhRepoClient(cfg.extra.get("pickle_repo", DEFAULT_REPO), cfg.extra.get("gh_cmd", "gh"))
    conn = db.connect(cfg.db_path)
    queued = queue_notice(conn, cfg.command_chat_id, repo, names)
    print("queued" if queued else "already queued")
    return 0


if __name__ == "__main__":
    sys.exit(main())
