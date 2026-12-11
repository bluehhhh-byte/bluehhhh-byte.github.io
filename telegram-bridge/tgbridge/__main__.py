"""python -m tgbridge --config config.json"""
import argparse
import sys

from . import db
from .bridge import Bridge
from .config import ConfigError, load_config
from .logmask import setup_logging
from .pickle_mail import DEFAULT_REPO, GhRepoClient
from .orca_client import OrcaClient, make_sender_finder
from .secrets_store import TokenUnavailable, WindowsCredentialProvider
from .telegram_api import TelegramClient


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    a = ap.parse_args(argv)
    try:
        cfg = load_config(a.config)
    except (ConfigError, OSError, ValueError) as e:
        print("refusing to start: %s" % e, file=sys.stderr)
        return 2
    log = setup_logging(cfg.log_path or None)
    tp = WindowsCredentialProvider(cfg.credential_target)
    try:
        tp.get_token()
    except TokenUnavailable as e:
        log.error("refusing to start: %s", e)
        return 2
    conn = db.connect(cfg.db_path)
    orca = OrcaClient(cfg.orca_bot_name, cfg.orca_cmd, sender_handle=make_sender_finder(cfg.orca_cmd))
    pickle = GhRepoClient(cfg.extra.get("pickle_repo", DEFAULT_REPO), cfg.extra.get("gh_cmd", "gh"))
    Bridge(cfg, conn, TelegramClient(tp), orca, pickle_repo=pickle).run_forever()


if __name__ == "__main__":
    sys.exit(main())
