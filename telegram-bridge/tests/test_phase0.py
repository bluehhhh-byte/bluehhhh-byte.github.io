import io
import json
import logging
import os
import tempfile
import unittest

from tests.fakes import FAKE_TOKEN, cfg
from tgbridge.__main__ import main
from tgbridge.config import ConfigError, parse_config
from tgbridge.logmask import MaskingFilter, MaskingFormatter, mask
from tgbridge.secrets_store import StaticTokenProvider
from tgbridge.telegram_api import TelegramClient

BASE = {"allowed_user_ids": [1], "allowed_chat_ids": [1, -2], "command_chat_id": 1,
        "link_chat_id": -2, "db_path": "x.db"}


class Phase0(unittest.TestCase):
    def test_empty_allowlists_refuse(self):
        for key in ("allowed_user_ids", "allowed_chat_ids"):
            for bad in ([], None):
                d = dict(BASE, **{key: bad})
                with self.assertRaises(ConfigError):
                    parse_config(d)

    def test_missing_chat_ids_refuse(self):
        for key in ("command_chat_id", "link_chat_id", "db_path"):
            d = dict(BASE)
            d.pop(key)
            with self.assertRaises(ConfigError):
                parse_config(d)

    def test_same_command_and_link_chat_refused(self):
        with self.assertRaises(ConfigError):
            parse_config(dict(BASE, link_chat_id=1))

    def test_main_refuses_to_start_with_empty_config(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "c.json")
            with open(p, "w") as f:
                json.dump(dict(BASE, allowed_user_ids=[]), f)
            self.assertEqual(main(["--config", p]), 2)

    def test_token_in_config_rejected(self):
        with self.assertRaises(ConfigError):
            parse_config(dict(BASE, note=FAKE_TOKEN))

    def test_example_config_valid_and_tokenless(self):
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(here, "config.example.json"), encoding="utf-8") as f:
            parse_config(json.load(f))

    def test_mask(self):
        self.assertNotIn(FAKE_TOKEN, mask("url https://api.telegram.org/bot%s/getUpdates" % FAKE_TOKEN))

    def test_logs_never_contain_token(self):
        buf = io.StringIO()
        lg = logging.getLogger("tgbridge.test")
        h = logging.StreamHandler(buf)
        h.addFilter(MaskingFilter())
        h.setFormatter(MaskingFormatter("%(message)s"))
        lg.addHandler(h)
        lg.propagate = False
        lg.warning("arg form %s", FAKE_TOKEN)
        lg.warning("direct " + FAKE_TOKEN)
        try:
            raise RuntimeError("boom " + FAKE_TOKEN)
        except RuntimeError:
            lg.exception("trace")
        self.assertNotIn(FAKE_TOKEN, buf.getvalue())
        self.assertIn("[REDACTED_SECRET]", buf.getvalue())

    def test_token_only_comes_from_provider(self):
        seen = []

        def transport(url, payload, timeout):
            seen.append((url, payload))
            return 200, {"ok": True, "result": []}

        TelegramClient(StaticTokenProvider(FAKE_TOKEN), transport).get_updates(None, 1)
        self.assertIn(FAKE_TOKEN, seen[0][0])
        self.assertNotIn(FAKE_TOKEN, json.dumps(seen[0][1]))


if __name__ == "__main__":
    unittest.main()
