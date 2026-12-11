"""Retry the Slack link summaries that were queued because the local model was busy or a summary failed.

Run every 5 minutes by an Orca automation (its precheck runs `--check` first, so nothing runs when the queue is empty):
  python -m tgbridge.slack_summary_retry --config config.json            # retry the queue, print finished replies
  python -m tgbridge.slack_summary_retry --config config.json --check    # exit 0 only when something is queued

Prints only what finished (the summary text, the same as slack_summary prints). A message still failing prints nothing
until it runs out of tries (MAX_TRIES), then one line says it was given up. Nothing is printed when the queue is empty.
"""
import argparse
import json
import sys

from . import db
from .config import ConfigError, load_config
from .logmask import mask, setup_logging
from .orca_client import OrcaUnavailable
from .slack_summary import MAX_TRIES, PENDING, clear_pending, process_message, read_message
from .llama_server import LlamaServerModel


def _queued(conn):
    rows = conn.execute("SELECT key, value FROM bridge_state WHERE key LIKE ?", (PENDING + "%",)).fetchall()
    out = []
    for r in rows:
        try:
            out.append((r["key"], json.loads(r["value"])))
        except ValueError:
            continue
    return out


def _set_tries(conn, key, info, tries):
    info = dict(info, tries=tries)
    db.set_state(conn, key, json.dumps(info))


def retry_all(conn, orca_cmd, model_factory=lambda: LlamaServerModel(), read=read_message):
    """Returns the texts of the replies that finished."""
    done = []
    for key, info in _queued(conn):
        ref = info.get("ref")
        if not ref:
            continue
        tries = int(info.get("tries", 0)) + 1
        _set_tries(conn, key, info, tries)
        try:
            m = read(info["channel"], info["ts"], orca_cmd)
            reply = process_message(conn, m, model_factory())
        except (OrcaUnavailable, OSError, ValueError) as e:
            reply = None
            err = mask(str(e))[:200]
        else:
            err = None
        if db.get_state(conn, key) is None:       # cleared: the message was summarized
            if reply:
                done.append(reply)
            continue
        if tries >= MAX_TRIES:
            clear_pending(conn, ref)
            done.append("요약을 포기했습니다: %s (%d번 재시도 실패%s)"
                        % (info.get("ts"), tries, (", " + err) if err else ""))
    return done


def main(argv=None):
    try:
        sys.stdout.reconfigure(encoding="utf-8")   # Windows console code page would garble Korean text
    except (AttributeError, ValueError):
        pass
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--check", action="store_true", help="exit 0 if something is queued, else 1")
    a = ap.parse_args(argv)
    try:
        cfg = load_config(a.config)
    except (ConfigError, OSError, ValueError) as e:
        print("refusing to start: %s" % e, file=sys.stderr)
        return 2
    setup_logging(cfg.extra.get("nightly_log_path") or None)
    conn = db.connect(cfg.db_path)
    try:
        if a.check:
            return 0 if _queued(conn) else 1
        out = retry_all(conn, cfg.orca_cmd)
    finally:
        conn.close()
    if out:
        print("\n\n---\n\n".join(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
