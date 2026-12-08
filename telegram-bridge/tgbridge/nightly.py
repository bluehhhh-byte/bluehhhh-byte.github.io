"""python -m tgbridge.nightly --config config.json [--dry-run]

Classify (03:00-05:00 only) then export classified links to Obsidian.
--dry-run: load config, open DB, count work; no model, no fetch, no writes to the vault.
"""
import argparse
import sys

from . import db
from .classify import MAX_ATTEMPTS, OllamaClient, run_batch, select_rows
from .config import ConfigError, load_config
from .export import DEFAULT_LINKS_DIR, check_links_dir, run_export
from .logmask import setup_logging


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--skip-export", action="store_true")
    a = ap.parse_args(argv)
    try:
        cfg = load_config(a.config)
        links_dir = check_links_dir(cfg.extra.get("vault_links_dir", DEFAULT_LINKS_DIR))
    except (ConfigError, OSError, ValueError) as e:
        print("refusing to start: %s" % e, file=sys.stderr)
        return 2
    log = setup_logging(cfg.extra.get("nightly_log_path") or None)
    conn = db.connect(cfg.db_path)
    if a.dry_run:
        n = len(select_rows(conn))
        d = conn.execute("SELECT COUNT(*) FROM links WHERE classification_status='done' AND "
                         "(exported_at IS NULL OR exported_at < classified_at)").fetchone()[0]
        log.info("dry run: %d to classify (attempts<%d), %d to export into %s", n, MAX_ATTEMPTS, d, links_dir)
        return 0
    r = run_batch(conn, OllamaClient(cfg.extra.get("classify_model", "gemma4:12b")), cfg.command_chat_id)
    log.info("classify: %s", r)
    if not a.skip_export:
        log.info("export: %s", run_export(conn, links_dir))
    return 1 if r.get("ran") and (r.get("error") or not r.get("unloaded")) else 0


if __name__ == "__main__":
    sys.exit(main())
