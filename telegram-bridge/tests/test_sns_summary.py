import json
import os
import tempfile
import unittest

from tests.test_slack_links import REF, FakeOrcaSlack, rows, smsg
from tgbridge import db
from tgbridge.classify import build_input, classify_row, sns_content, validate_output
from tgbridge.export import run_export
from tgbridge.fetch import FetchResult
from tgbridge.links import normalize_sns, sns_platform
from tgbridge.slack_links import SlackArchive


class Normalize(unittest.TestCase):
    def test_hosts(self):
        cases = {
            "https://twitter.com/jack/status/20?s=20&t=abc": ("https://x.com/jack/status/20", "x"),
            "https://mobile.twitter.com/jack/status/20": ("https://x.com/jack/status/20", "x"),
            "http://www.x.com/jack/status/20/": ("https://x.com/jack/status/20", "x"),
            "https://threads.net/@zuck/post/CuP48CiS5sx?xmt=AQ": (
                "https://www.threads.com/@zuck/post/CuP48CiS5sx", "threads"),
            "https://www.instagram.com/p/AbC123/?igsh=xyz": ("https://www.instagram.com/p/AbC123", "instagram"),
            "https://m.instagram.com/reel/AbC123/": ("https://www.instagram.com/reel/AbC123", "instagram"),
            "https://www.chosun.com/a/b/?x=1": ("https://www.chosun.com/a/b/?x=1", None),
        }
        for u, want in cases.items():
            self.assertEqual(normalize_sns(u), want, u)
        self.assertEqual(sns_platform("https://www.tiktok.com/@a/video/1"), "tiktok")

    def test_slack_saves_normalized_and_dedupes_across_hosts(self):
        conn = db.connect(":memory:")
        fake = FakeOrcaSlack([smsg("1.1", "<https://twitter.com/jack/status/20?s=20>"),
                              smsg("1.2", "같은 글 <https://x.com/jack/status/20>")])
        SlackArchive(conn, runner=fake, now=lambda: 5.0).sync_once()
        self.assertEqual([r["url"] for r in rows(conn)], ["https://x.com/jack/status/20"])
        self.assertEqual([p[1] for p in fake.posts], ["링크 1개 저장", "이미 저장된 링크 1개"])


class SaveIsAtomic(unittest.TestCase):
    def test_failed_save_is_not_marked_seen(self):
        conn = db.connect(":memory:")
        arc = SlackArchive(conn, runner=FakeOrcaSlack([smsg("1.1", "<https://a.com/x>")]), now=lambda: 5.0)
        orig = db.save_links

        def boom(*a, **k):
            raise RuntimeError("stopped")
        db.save_links = boom
        try:
            with self.assertRaises(RuntimeError):
                arc.sync_once()
        finally:
            db.save_links = orig
        self.assertIsNone(db.get_state(conn, "slack_seen:%s" % (REF % "1.1")))
        arc.sync_once()  # the next run picks it up
        self.assertEqual(len(rows(conn)), 1)


class Model:
    model = "fake"

    def __init__(self):
        self.inputs = []

    def classify(self, user_json):
        self.inputs.append(json.loads(user_json))
        return json.dumps({"kind": "기사", "tags": ["테스트"], "summary": "요약 문장입니다."},
                          ensure_ascii=False)


class Summary(unittest.TestCase):
    def test_validate_summary(self):
        self.assertEqual(validate_output('{"kind":"기사","tags":["a"],"summary":" 두 문장. "}'),
                         ("기사", ["a"], "두 문장."))

    def test_login_wall_is_not_content(self):
        self.assertEqual(sns_content("https://www.instagram.com/p/A", "Instagram", ""), ("", "", False))
        self.assertEqual(sns_content("https://x.com/a/status/1", "a on X", "글"), ("a on X", "글", True))
        self.assertEqual(sns_content("https://www.chosun.com/a", "Instagram", ""),
                         ("Instagram", "", True))  # not an SNS host: left alone
        self.assertFalse(json.loads(build_input("u", "m", "", "", "instagram", False))["content_available"])

    def test_instagram_note_has_summary_link_and_raw_text_in_seo(self):
        conn = db.connect(":memory:")
        text = "공부할 것 <https://www.instagram.com/p/AbC123/?igsh=xyz|instagram.com/p/AbC123>"
        SlackArchive(conn, runner=FakeOrcaSlack([smsg("1.1", text)]), now=lambda: 5.0).sync_once()
        model = Model()
        row = rows(conn)[0]
        self.assertTrue(classify_row(conn, model, row, lambda u: FetchResult("Instagram", "", ""),
                                     lambda: 6.0))
        sent = model.inputs[0]
        self.assertEqual((sent["platform"], sent["content_available"], sent["title"]), ("instagram", False, ""))
        self.assertEqual(sent["memo"], "공부할 것")
        self.assertEqual(rows(conn)[0]["summary"], "요약 문장입니다.")
        with tempfile.TemporaryDirectory() as d:
            run_export(conn, os.path.join(d, "vault", "Links"))
            seo = os.path.join(d, "vault", "Seo")
            [name] = os.listdir(seo)
            with open(os.path.join(seo, name), encoding="utf-8") as f:
                note = f.read()
        self.assertIn("## 요약\n\n요약 문장입니다\.", note)
        self.assertIn("- 링크: <https://www.instagram.com/p/AbC123>", note)
        self.assertIn("## 원문 텍스트", note)
        self.assertIn(text, note)


if __name__ == "__main__":
    unittest.main()
