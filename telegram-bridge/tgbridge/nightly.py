"""python -m tgbridge.nightly --config config.json [--dry-run]

Classify (03:00-05:00 only) then export classified links & HanAI daily summaries to Obsidian.
--dry-run: load config, open DB, count work; no model, no fetch, no writes to the vault.
"""
import argparse
import os
import sys

from . import db
from .classify import (MAX_ATTEMPTS, OllamaClient, run_batch, run_news_batch, select_hanai_dates,
                       select_news_rows, select_rows, summarize_hanai_daily)
from .config import ConfigError, load_config
from .export import (DEFAULT_LINKS_DIR, HANAI_DIR_NAME, NEWS_DIR_NAME, check_news_dir, check_hanai_dir,
                     check_links_dir, export_hanai_daily_note, run_export,
                     run_news_export)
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
        hanai_dir = check_hanai_dir(os.path.join(os.path.dirname(links_dir), HANAI_DIR_NAME))
        news_dir = check_news_dir(os.path.join(os.path.dirname(links_dir), NEWS_DIR_NAME))
    except (ConfigError, OSError, ValueError) as e:
        print("refusing to start: %s" % e, file=sys.stderr)
        return 2
    log = setup_logging(cfg.extra.get("nightly_log_path") or None)
    conn = db.connect(cfg.db_path)
    if a.dry_run:
        n = len(select_rows(conn))
        d = conn.execute("SELECT COUNT(*) FROM links WHERE classification_status='done' AND "
                         "(exported_at IS NULL OR exported_at < classified_at)").fetchone()[0]
        h = len(select_hanai_dates(conn))
        nn = len(select_news_rows(conn))
        log.info("dry run: %d links to classify (attempts<%d), %d to export into %s, %d HanAI day(s) to summarize into %s, "
                 "%d news message(s) to summarize into %s", n, MAX_ATTEMPTS, d, links_dir, h, hanai_dir, nn, news_dir)
        return 0
    model = OllamaClient(cfg.extra.get("classify_model", "gemma4:12b"))
    r = run_batch(conn, model, cfg.command_chat_id)
    log.info("classify: %s", r)
    if not a.skip_export:
        log.info("export: %s", run_export(conn, links_dir))
    h_res = summarize_hanai_daily(conn, model, hanai_dir, export_hanai_daily_note)
    log.info("hanai_daily: %s", h_res)
    # #뉴스: ingest runs in the bot's own automation (needs `orca slack`); here only leftovers
    # that were stored but not yet summarized, then export of all finished ones.
    n_res = run_news_batch(conn, model)
    log.info("news: %s", n_res)
    if not a.skip_export:
        log.info("news export: %s", run_news_export(conn, news_dir))
    news_err = n_res.get("ran") and (n_res.get("error") or not n_res.get("unloaded"))
    link_err = r.get("ran") and (r.get("error") or not r.get("unloaded"))
    hanai_err = h_res.get("ran") and (h_res.get("error") or not h_res.get("unloaded"))
    return 1 if (link_err or hanai_err or news_err) else 0


if __name__ == "__main__":
    sys.exit(main())
