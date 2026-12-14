import json
import unittest
from datetime import datetime

from tgbridge import db
from tgbridge.article import ArticleResult, extract_text, fetch_article
from tgbridge.slack_summary import claim, process_message, url_key

DAY = lambda: datetime(2026, 12, 10, 14, 0)
NIGHT = lambda: datetime(2026, 12, 10, 3, 10)
REF = "slack:T1:C1:1796000000.000100"
BODY = "이것은 기사 본문 문장입니다. " * 20


def msg(text, **kw):
    d = {"ref": REF, "text": text, "user": "U1"}
    d.update(kw)
    return d


class FakeModel:
    model = "gemma4:12b"

    def __init__(self, busy=False, reply="핵심 요약입니다."):
        self.busy, self.reply, self.unloads, self.calls = busy, reply, 0, 0

    def loaded(self):
        return self.busy and self.unloads == 0

    def summarize(self, system, payload):
        self.calls += 1
        if self.reply is None:
            raise RuntimeError("boom")
        return self.reply

    def unload(self):
        self.unloads += 1


def ok_fetch(url):
    return ArticleResult("제목", BODY)


class Summary(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect(":memory:")
        self.run = lambda m, model=None, fetcher=ok_fetch, clock=DAY, **kw: process_message(
            self.conn, m, model or FakeModel(), fetcher=fetcher, clock=clock, sleep=lambda s: None, **kw)

    def test_summarizes_and_unloads(self):
        model = FakeModel()
        r = self.run(msg("<https://news.example/a>"), model)
        self.assertIn("핵심 요약입니다.", r)
        self.assertIn("https://news.example/a", r)
        self.assertEqual((model.calls, model.unloads), (1, 1))

    def test_same_message_and_same_link_only_once(self):
        self.assertIsNotNone(self.run(msg("https://news.example/a")))
        self.assertIsNone(self.run(msg("https://news.example/a")))  # same message again
        model = FakeModel()
        r = self.run(msg("https://news.example/a", ref="slack:T1:C1:1796000099.000200"), model)  # same link, new message
        self.assertIn("이미 요약한 링크", r)
        self.assertEqual(model.calls, 0)

    def test_fetch_failure_replies_reason_and_never_loads_model(self):
        model = FakeModel()
        r = self.run(msg("https://x.example/a"), model, fetcher=lambda u: ArticleResult(error="접근 차단(HTTP 403)"))
        self.assertIn("접근 차단(HTTP 403)", r)
        self.assertIn("요약하지 못했습니다", r)
        self.assertEqual((model.calls, model.unloads), (0, 0))
        self.assertIsNone(db.get_state(self.conn, url_key("https://x.example/a")))  # may be retried later

    def test_model_error_reported_and_unloaded(self):
        model = FakeModel(reply=None)
        r = self.run(msg("https://x.example/a"), model)
        self.assertIn("요약 모델 오류", r)
        self.assertEqual(model.unloads, 1)

    def test_failed_summary_does_not_block_retry(self):
        # A failed model call must not mark the message done; a later retry of the same message summarizes it.
        r = self.run(msg("https://x.example/a"), FakeModel(reply=None))
        self.assertIn("요약 모델 오류", r)
        self.assertIsNone(db.get_state(self.conn, url_key("https://x.example/a")))
        r = self.run(msg("https://x.example/a"), FakeModel())
        self.assertIsNotNone(r)
        self.assertIn("핵심 요약입니다.", r)

    def test_failed_and_busy_summaries_are_queued_until_done(self):
        from tgbridge.slack_summary import PENDING
        ref = "slack:T0CQUQKAYCS:C0CRPBLJZCG:1796000000.000100:1796000000.000100"  # real ref shape
        self.run(msg("https://x.example/a", ref=ref), FakeModel(reply=None))
        self.assertIsNotNone(db.get_state(self.conn, PENDING + ref))
        self.run(msg("https://x.example/a", ref=ref), FakeModel())
        self.assertIsNone(db.get_state(self.conn, PENDING + ref))

    def test_busy_model_queues_message(self):
        from tgbridge.slack_summary import PENDING
        model = FakeModel(busy=True)
        model.unload = lambda: None
        ref = "slack:T0CQUQKAYCS:C0CRPBLJZCG:1796000000.000200:1796000000.000200"
        self.run(msg("https://x.example/a", ref=ref), model)
        self.assertIsNotNone(db.get_state(self.conn, PENDING + ref))

    def test_runs_at_night_too_since_no_local_model(self):
        # Summaries run on the local model at any hour; the model is waited for and unloaded as usual.
        model = FakeModel()
        r = self.run(msg("https://x.example/a"), model, clock=NIGHT)
        self.assertIn("핵심 요약입니다.", r)
        self.assertEqual(model.calls, 1)

    def test_busy_model_postpones(self):
        model = FakeModel(busy=True)
        model.unload = lambda: None  # stays loaded
        r = self.run(msg("https://x.example/a"), model)
        self.assertIn("다른 작업 중", r)
        self.assertEqual(model.calls, 0)

    def test_bot_posts_and_linkless_messages_ignored(self):
        self.assertIsNone(self.run(msg("https://x.example/a", app=True)))
        self.assertIsNone(self.run(msg("그냥 글")))

    def test_claim_blocks_concurrent_run_until_ttl(self):
        self.assertTrue(claim(self.conn, "k", 1000))
        self.assertFalse(claim(self.conn, "k", 1100))
        self.assertTrue(claim(self.conn, "k", 1000 + 601))


class Article(unittest.TestCase):
    def test_extract_prefers_article_and_drops_scripts(self):
        html = ("<html><nav>메뉴 메뉴 메뉴 메뉴 메뉴 메뉴 메뉴 메뉴 메뉴 메뉴</nav><script>var x=1;</script>"
                "<article><p>%s</p></article></html>" % BODY)
        t = extract_text(html)
        self.assertIn("기사 본문", t)
        self.assertNotIn("var x", t)
        self.assertNotIn("메뉴", t)

    def test_blocked_and_short_pages(self):
        class Resp:
            def __init__(s, status, body=b"", ctype="text/html; charset=utf-8"):
                s.status, s.body, s.ctype = status, body, ctype

            def getheader(s, n):
                return s.ctype if n == "Content-Type" else None

            def read(s, n):
                b, s.body = s.body[:n], s.body[n:]
                return b

        class Conn:
            def __init__(s, resp):
                s.resp = resp

            def request(s, *a, **k):
                pass

            def getresponse(s):
                return s.resp

            def close(s):
                pass

        pub = lambda h, p: ["93.184.216.34"]
        r = fetch_article("https://a.example/x", pub, lambda *a: Conn(Resp(403)))
        self.assertIn("접근 차단", r.error)
        r = fetch_article("https://a.example/x", pub, lambda *a: Conn(Resp(200, b"<html><title>x</title></html>")))
        self.assertIn("본문을 읽을 수 없음", r.error)
        r = fetch_article("https://a.example/x", pub, lambda *a: Conn(Resp(200, ("<article><p>%s</p></article>" % BODY).encode())))
        self.assertEqual(r.error, "")
        r = fetch_article("https://a.example/x", lambda h, p: ["10.0.0.5"])
        self.assertIn("address not allowed", r.error)


if __name__ == "__main__":
    unittest.main()


class Filters(unittest.TestCase):
    def test_system_notices_skipped(self):
        conn = db.connect(":memory:")
        f = lambda m: process_message(conn, m, FakeModel(), fetcher=ok_fetch, clock=DAY, sleep=lambda s: None)
        self.assertIsNone(f(msg("https://a.example/x", subtype="channel_join")))
        self.assertIsNone(f(msg("@U1 박준성 님이 채널에 참여함. https://a.example/x")))
        self.assertIsNone(f(msg("https://a.example/x", ref="slack:T1:C1:1796000001.000100", app=True)))
        self.assertIsNotNone(f(msg("https://a.example/x", ref="slack:T1:C1:1796000002.000100")))
