import json
import os
import tempfile
import unittest
from datetime import datetime

from tgbridge import db, export
from tgbridge.classify import in_window, run_news_batch, validate_news_output, InvalidOutput
from tgbridge.news_slack import ingest_messages, message_ts

CH = "slack:T1:C1"
GOOD = json.dumps({"kind": "AI", "tags": ["오픈AI", "모델"], "summary": "새 모델이 공개되었다."}, ensure_ascii=False)


def msg(ts, text, **kw):
    d = {"ref": "%s:%s" % (CH, ts), "text": text, "user": "U1"}
    d.update(kw)
    return d


class FakeModel:
    model = "gemma4:12b"

    def __init__(self, reply=GOOD, busy=False):
        self.reply, self.busy, self.loads, self.unloads = reply, busy, 0, 0

    def loaded(self):
        return self.busy and self.unloads == 0

    def load(self):
        self.loads += 1

    def unload(self):
        self.unloads += 1

    def classify_news(self, payload):
        return self.reply


class News(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect(":memory:")
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)

    def test_ts_from_ref_and_dedupe_by_ts(self):
        self.assertEqual(message_ts(msg("1796000000.000100", "x")), "1796000000.000100")
        m = [msg("1796000000.000100", "AI 브리핑 <https://a.com/x|a>")]
        self.assertEqual(ingest_messages(self.conn, m, CH)["new"], 1)
        r = ingest_messages(self.conn, m + [msg("1796000001.000200", "지역 소식")], CH)
        self.assertEqual((r["new"], r["dup"]), (1, 1))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM news_messages").fetchone()[0], 2)

    def test_same_text_different_ts_is_kept_and_system_messages_skipped(self):
        r = ingest_messages(self.conn, [msg("1796000000.1", "같은 글"), msg("1796000009.1", "같은 글"),
                                        msg("1796000010.1", "", ), msg("1796000011.1", "x", subtype="channel_join")], CH)
        self.assertEqual((r["new"], r["skipped"]), (2, 2))

    def test_join_messages_skipped_and_article_query_kept(self):
        r = ingest_messages(self.conn, [msg("1796000000.1", "@U1 박준성 님이 채널에 참여함."),
                                        msg("1796000001.1", "원문: <https://a.com/view.php?key=2026>")], CH)
        self.assertEqual((r["new"], r["skipped"]), (1, 1))
        self.assertEqual(json.loads(self.conn.execute("SELECT urls_json FROM news_messages").fetchone()[0]),
                         ["https://a.com/view.php?key=2026"])

    def test_secret_is_redacted(self):
        ingest_messages(self.conn, [msg("1796000000.1", "키 123456789:ABCDEFGHIJKLMNOPQRSTUVWXYZ012345 끝")], CH)
        self.assertNotIn("ABCDEFGHIJKLMNOPQRSTUVWXYZ", self.conn.execute("SELECT text FROM news_messages").fetchone()[0])

    def test_validate(self):
        self.assertEqual(validate_news_output(GOOD)[0], "AI")
        for bad in ("not json", json.dumps({"kind": "연예", "tags": ["a"], "summary": "s"}, ensure_ascii=False),
                    json.dumps({"kind": "AI", "tags": [], "summary": "s"}),
                    json.dumps({"kind": "AI", "tags": ["a"], "summary": ""})):
            with self.assertRaises(InvalidOutput):
                validate_news_output(bad)

    def test_batch_classifies_unloads_and_skips_done(self):
        ingest_messages(self.conn, [msg("1796000000.1", "AI 소식")], CH)
        m = FakeModel()
        r = run_news_batch(self.conn, m, enforce_window=False, sleep=lambda s: None)
        self.assertEqual((r["ok"], r["failed"], r["unloaded"], m.loads, m.unloads), (1, 0, True, 1, 1))
        m2 = FakeModel()
        self.assertFalse(run_news_batch(self.conn, m2, enforce_window=False)["ran"])
        self.assertEqual(m2.loads, 0)  # nothing pending: model never loaded

    def test_batch_outside_window_and_busy_model(self):
        ingest_messages(self.conn, [msg("1796000000.1", "AI 소식")], CH)
        m = FakeModel()
        r = run_news_batch(self.conn, m, clock=lambda: datetime(2026, 12, 9, 12, 0))
        self.assertEqual((r["ran"], m.loads), (False, 0))
        busy = FakeModel(busy=True)
        r = run_news_batch(self.conn, busy, enforce_window=False)
        self.assertEqual((r["reason"], busy.loads), ("model busy", 0))

    def test_invalid_output_counts_attempt(self):
        ingest_messages(self.conn, [msg("1796000000.1", "AI 소식")], CH)
        r = run_news_batch(self.conn, FakeModel("garbage"), enforce_window=False, sleep=lambda s: None)
        self.assertEqual(r["failed"], 1)
        self.assertEqual(self.conn.execute("SELECT attempts, classification_status FROM news_messages").fetchone()[:], (1, "failed"))

    def test_export_note_frontmatter_and_owner_edits_kept(self):
        news = os.path.join(self.t.name, "vault", "News")
        ingest_messages(self.conn, [msg("1796000000.1", "*AI 브리핑*\n<https://a.com/x|기사> 설명")], CH)
        run_news_batch(self.conn, FakeModel(), enforce_window=False, sleep=lambda s: None)
        self.assertEqual(export.run_news_export(self.conn, news), {"exported": 1, "failed": 0})
        (name,) = os.listdir(news)
        path = os.path.join(news, name)
        text = open(path, encoding="utf-8").read()
        for key in ("source_url: \"https://a.com/x\"", "channel:", "posted_at:", "summary:", "kind: \"AI\"",
                    "status: \"봤음\"".replace("봤음", "보기 전"), "classified_model: \"gemma4:12b\""):
            self.assertIn(key, text)
        # owner changes status and adds a memo; re-export must keep both and not duplicate the note
        open(path, "w", encoding="utf-8").write(text.replace('status: "보기 전"', 'status: "봤음"') + "내 메모\n")
        self.conn.execute("UPDATE news_messages SET classified_at=classified_at+10")
        export.run_news_export(self.conn, news)
        again = open(path, encoding="utf-8").read()
        self.assertEqual(os.listdir(news), [name])
        self.assertIn('status: "봤음"', again)
        self.assertIn("내 메모", again)

    def test_news_dir_guard(self):
        with self.assertRaises(export.ExportError):
            export.check_news_dir(os.path.join(self.t.name, "elsewhere", "News"))


if __name__ == "__main__":
    unittest.main()
