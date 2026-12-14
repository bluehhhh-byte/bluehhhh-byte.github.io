import json
import unittest

from tests.fakes import LINK_CHAT, OWNER, make, msg
from tgbridge import db
from tgbridge.orca_client import OrcaUnavailable
from tgbridge.slack_links import SlackArchive, SlackChannelUnavailable, slack_text_urls

REF = "slack:T1:C9:%s"


class FakeOrcaSlack:
    def __init__(self, messages=None, fail=None, threads=None):
        self.messages, self.fail, self.calls, self.posts = messages or [], fail, [], []
        self.threads = threads

    def __call__(self, args, timeout=60):
        self.calls.append(args)
        if self.fail:
            raise OrcaUnavailable(self.fail)
        if args[1:3] == ["slack", "read"]:
            msgs = self.messages
            if self.threads is not None and args[3].startswith("slack:"):
                msgs = self.threads.get(args[3], [])
            return json.dumps({"result": {"messages": msgs}})
        if args[1:3] == ["slack", "post"]:
            with open(args[args.index("--text-file") + 1], encoding="utf-8") as f:
                self.posts.append((args[3], f.read()))
            return "{}"
        raise AssertionError(args)


def smsg(ts, text, **kw):
    d = {"ref": REF % ts, "text": text, "user": "U1", "channel": "C9"}
    d.update(kw)
    return d


def rows(conn):
    return conn.execute("SELECT * FROM links ORDER BY id").fetchall()


class SlackLinks(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect(":memory:")

    def arc(self, fake):
        return SlackArchive(self.conn, runner=fake, now=lambda: 5.0)

    def test_extract_slack_mrkdwn(self):
        self.assertEqual(slack_text_urls("봐 <https://a.com/x|a.com> 와 https://b.org/y."),
                         ["https://a.com/x", "https://b.org/y"])

    def test_saves_url_and_raw_and_replies_in_thread(self):
        fake = FakeOrcaSlack([smsg("1.1", "좋은 글 <https://a.com/x>")])
        self.arc(fake).sync_once()
        r = rows(self.conn)
        self.assertEqual(len(r), 1)
        self.assertEqual((r[0]["url"], r[0]["raw_message"], r[0]["source"]),
                         ("https://a.com/x", "좋은 글 <https://a.com/x>", "slack"))
        self.assertEqual(r[0]["classification_status"], "pending")  # not classified here
        self.assertEqual(fake.calls[0][:4], ["orca", "slack", "read", "slack:T0CR9DE9VAL:C0CQJ9E51GS"])
        self.assertEqual(fake.posts, [(REF % "1.1", "링크 1개 저장")])

    def test_same_url_saved_once(self):
        fake = FakeOrcaSlack([smsg("1.1", "https://a.com/x"), smsg("2.2", "다시 https://a.com/x 와 https://c.io")])
        self.arc(fake).sync_once()
        self.assertEqual([x["url"] for x in rows(self.conn)], ["https://a.com/x", "https://c.io"])
        self.assertEqual(fake.posts[1], (REF % "2.2", "링크 1개 저장, 이미 저장된 링크 1개"))

    def test_rerun_does_not_reprocess(self):
        fake = FakeOrcaSlack([smsg("1.1", "https://a.com/x")])
        a = self.arc(fake)
        a.sync_once()
        a.sync_once()
        self.assertEqual(len(rows(self.conn)), 1)
        self.assertEqual(len(fake.posts), 1)

    def test_no_url_and_bot_messages_ignored(self):
        fake = FakeOrcaSlack([smsg("1.1", "그냥 메모"), smsg("2.2", "https://z.com", bot=True)])
        self.assertEqual(self.arc(fake).sync_once(), [])
        self.assertEqual(rows(self.conn), [])
        self.assertEqual(fake.posts, [])

    def test_shares_db_with_telegram(self):
        b = make()
        b.tg.updates = [msg(1, LINK_CHAT, OWNER, "https://a.com/x")]
        b.poll_once()
        fake = FakeOrcaSlack([smsg("1.1", "https://a.com/x")])
        SlackArchive(b.conn, runner=fake).sync_once()
        self.assertEqual([x["source"] for x in rows(b.conn)], ["telegram"])
        self.assertEqual(fake.posts, [(REF % "1.1", "이미 저장된 링크 1개")])

    def test_sensitive_params_removed(self):
        fake = FakeOrcaSlack([smsg("1.1", "https://a.com/x?id=3&token=abc")])
        self.arc(fake).sync_once()
        r = rows(self.conn)[0]
        self.assertEqual((r["url"], r["removed_params"]), ("https://a.com/x?id=3", "token"))
        self.assertNotIn("abc", r["raw_message"])

    def test_missing_channel_or_not_invited_reported(self):
        for err in ("exit 1: channel_not_found", "exit 1: This bot is not in #보관소. Invite it first."):
            with self.assertRaises(SlackChannelUnavailable):
                self.arc(FakeOrcaSlack(fail=err)).sync_once()

    def test_other_orca_errors_propagate(self):
        with self.assertRaises(OrcaUnavailable):
            self.arc(FakeOrcaSlack(fail="exit 1: timeout")).sync_once()


if __name__ == "__main__":
    unittest.main()


class SlackRealShape(unittest.TestCase):
    def test_app_post_skipped_and_backtick_trimmed(self):
        conn = db.connect(":memory:")
        fake = FakeOrcaSlack([
            {"ref": REF % "1.1", "author": "살바엔", "app": True, "text": "<https://a.com/x>"},
            {"ref": REF % "1.2", "author": "사람", "text": "<https://a.com/y%60%EB%A1%9C>"},
            {"ref": REF % "1.3", "author": "사람", "text": "다시 <https://a.com/y>"}])
        SlackArchive(conn, runner=fake, now=lambda: 5.0).sync_once()
        self.assertEqual([r["url"] for r in rows(conn)], ["https://a.com/y"])
        self.assertEqual([p[1] for p in fake.posts], ["링크 1개 저장", "이미 저장된 링크 1개"])


class SlackThreads(unittest.TestCase):
    def test_thread_replies_read_saved_once(self):
        """The owner's real test: two replies in a thread, Slack-mangled endings."""
        conn = db.connect(":memory:")
        parent = "slack:T:C::100.1"
        fake = FakeOrcaSlack(
            [{"ref": parent, "author": "사람", "text": "보관소 기능을 구현해줘"}],
            threads={parent: [
                {"ref": parent, "author": "사람", "text": "보관소 기능을 구현해줘"},
                {"ref": "slack:T:C:100.1:101.1", "author": "사람",
                 "text": "`<https://example.com/t`를>"},
                {"ref": "slack:T:C:100.1:102.1", "author": "사람",
                 "text": "<https://example.com/t%60%EB%A1%9C|example.com/t`로> 올렸어"}]})
        arc = SlackArchive(conn, channel="#c", runner=fake, now=lambda: 5.0)
        arc.sync_once()
        self.assertEqual([r["url"] for r in rows(conn)], ["https://example.com/t"])
        self.assertEqual(fake.posts, [("slack:T:C:100.1:101.1", "링크 1개 저장"),
                                      ("slack:T:C:100.1:102.1", "이미 저장된 링크 1개")])
        self.assertEqual(arc.sync_once(), [])  # second sync: nothing new


class SlackReplyRefused(unittest.TestCase):
    def test_use_reply_error_is_kept_for_caller(self):
        conn = db.connect(":memory:")

        class Fake(FakeOrcaSlack):
            def __call__(self, args, timeout=60):
                if args[1:3] == ["slack", "post"]:
                    raise OrcaUnavailable("exit 1: use_reply: answer there with orca bot reply")
                return FakeOrcaSlack.__call__(self, args, timeout)

        arc = SlackArchive(conn, runner=Fake([smsg("1.1", "<https://a.com/x>")]), now=lambda: 5.0)
        arc.sync_once()
        self.assertEqual(len(rows(conn)), 1)
        self.assertEqual(arc.unsent, [(REF % "1.1", "링크 1개 저장")])


class SlackToObsidian(unittest.TestCase):
    """A Slack link goes through the same classify -> export path as a Telegram one."""

    def test_slack_row_exports_to_links_note(self):
        import os
        import tempfile
        from tgbridge.classify import classify_row
        from tgbridge.export import run_export
        from tgbridge.fetch import FetchResult

        class Model:
            model = "fake"

            def classify(self, _):
                return json.dumps({"kind": "도구", "tags": ["테스트"]}, ensure_ascii=False)

        conn = db.connect(":memory:")
        SlackArchive(conn, runner=FakeOrcaSlack([smsg("1.1", "메모 <https://a.com/x>"),
                                                 smsg("1.2", "또 <https://a.com/x>")]),
                     now=lambda: 5.0).sync_once()
        self.assertEqual(len(rows(conn)), 1)
        ok = classify_row(conn, Model(), rows(conn)[0],
                                     lambda u: FetchResult("A 제목", "설명", None), lambda: 6.0)
        self.assertTrue(ok, rows(conn)[0]["last_error"])
        with tempfile.TemporaryDirectory() as d:
            links = os.path.join(d, "vault", "Links")
            self.assertEqual(run_export(conn, links)["exported"], 1)
            self.assertEqual(os.listdir(links), [])  # Telegram folder untouched
            seo = os.path.join(d, "vault", "Seo")
            names = os.listdir(seo)
            self.assertEqual(names, ["1-A 제목.md"])
            with open(os.path.join(seo, names[0]), encoding="utf-8") as f:
                text = f.read()
        self.assertIn('url: "https://a.com/x"', text)
        self.assertIn('sender: "U1"', text)
        self.assertIn("메모", text)
