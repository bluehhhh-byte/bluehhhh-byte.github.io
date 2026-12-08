import os
import tempfile
import unittest

from tests.fakes import CMD_CHAT, FAKE_TOKEN, LINK_CHAT, OWNER, STRANGER, make, msg
from tgbridge import db
from tgbridge.links import extract_urls, sanitize_url


def links(b):
    return b.conn.execute("SELECT * FROM links ORDER BY chat_id,message_id,url_index").fetchall()


class Phase1(unittest.TestCase):
    def test_multiple_urls(self):
        b = make()
        b.tg.updates = [msg(1, LINK_CHAT, OWNER, "a https://a.com/x, and http://b.org/y). end")]
        b.poll_once()
        rows = links(b)
        self.assertEqual([r["url"] for r in rows], ["https://a.com/x", "http://b.org/y"])
        self.assertEqual([r["url_index"] for r in rows], [0, 1])
        self.assertTrue(all(r["status"] == "보기 전" and r["classification_status"] == "pending" for r in rows))
        self.assertEqual(rows[0]["raw_message"], "a https://a.com/x, and http://b.org/y). end")
        self.assertEqual(b.tg.reactions, [(LINK_CHAT, 1, "👍")])

    def test_entities_used(self):
        text = "한글 https://ko.example/경로 끝"
        off = len("한글 ".encode("utf-16-le")) // 2
        ln = len("https://ko.example/경로".encode("utf-16-le")) // 2
        self.assertEqual(extract_urls(text, [{"type": "url", "offset": off, "length": ln},
                                             {"type": "text_link", "url": "https://hidden.example"}]),
                         ["https://ko.example/경로", "https://hidden.example"])

    def test_no_url(self):
        b = make()
        b.tg.updates = [msg(1, LINK_CHAT, OWNER, "그냥 메모")]
        b.poll_once()
        self.assertEqual(links(b), [])
        self.assertEqual(b.tg.reactions, [])
        self.assertEqual(b.tg.sent, [])

    def test_same_update_twice(self):
        b = make()
        u = msg(5, LINK_CHAT, OWNER, "https://a.com https://b.com")
        b.handle_update(u)
        b.handle_update(u)
        self.assertEqual(len(links(b)), 2)
        self.assertEqual(len(b.tg.reactions), 1)

    def test_offset_survives_restart(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "b.db")
            b = make(p)
            b.tg.updates = [msg(10, LINK_CHAT, OWNER, "https://a.com"), msg(11, LINK_CHAT, OWNER, "x")]
            b.poll_once()
            self.assertEqual(db.get_state(b.conn, "last_update_id"), "11")
            self.assertEqual(b.conn.execute("PRAGMA journal_mode").fetchone()[0], "wal")
            b.conn.close()
            b2 = make(p)
            b2.poll_once()
            self.assertEqual(b2.tg.offsets, [12])
            b2.conn.close()

    def test_sensitive_query_removed(self):
        clean, removed = sanitize_url("https://x.com/p?id=3&token=abc&SIG=zz&api_key=k&utm=1")
        self.assertEqual(clean, "https://x.com/p?id=3&utm=1")
        self.assertEqual(removed, ["token", "SIG", "api_key"])
        clean, removed = sanitize_url("https://user:pw@x.com/a")
        self.assertEqual((clean, removed), ("https://x.com/a", ["userinfo"]))

    def test_stored_row_has_no_secrets(self):
        b = make()
        b.tg.updates = [msg(1, LINK_CHAT, OWNER, "see https://x.com/p?token=SECRETVAL&id=1 bot " + FAKE_TOKEN)]
        b.poll_once()
        r = links(b)[0]
        self.assertEqual(r["url"], "https://x.com/p?id=1")
        self.assertEqual(r["removed_params"], "token")
        self.assertNotIn("SECRETVAL", r["raw_message"])
        self.assertNotIn(FAKE_TOKEN, r["raw_message"])
        self.assertIn("[REDACTED_SECRET]", r["raw_message"])

    def test_unauthorized_silent_and_unstored(self):
        b = make()
        b.tg.updates = [msg(1, LINK_CHAT, STRANGER, "https://evil.com"),
                        msg(2, 555, OWNER, "https://other-chat.com"),
                        msg(3, CMD_CHAT, STRANGER, "do something")]
        b.poll_once()
        self.assertEqual(links(b), [])
        self.assertEqual((b.tg.sent, b.tg.reactions, b.orca.handoffs), ([], [], []))
        audit = b.conn.execute("SELECT * FROM audit_log").fetchall()
        self.assertEqual([a["result"] for a in audit], ["rejected_unauthorized"] * 3)
        self.assertEqual(set(audit[0].keys()), {"id", "at", "update_id", "chat_id", "user_id", "result"})
        self.assertEqual(db.get_state(b.conn, "last_update_id"), "3")


if __name__ == "__main__":
    unittest.main()
