import json
import time
import unittest
from datetime import datetime

from tgbridge import db
from tgbridge import fetch as F
from tgbridge.classify import (MAX_ATTEMPTS, InvalidOutput, run_batch, unload_and_verify,
                               validate_output)
from tgbridge.fetch import FetchResult

NIGHT = lambda: datetime(2026, 12, 5, 3, 30)  # noqa: E731
DAY = lambda: datetime(2026, 12, 5, 14, 0)  # noqa: E731
CHAT = 111


class FakeModel:
    model = "fake:1b"

    def __init__(self, outputs=None, fail_load=False):
        self.outputs = list(outputs or [])
        self.loads = self.unloads = self.calls = 0
        self.is_loaded = False
        self.fail_load = fail_load
        self.inputs = []

    def load(self):
        self.loads += 1
        self.is_loaded = True
        if self.fail_load:
            raise OSError("ollama down")

    def classify(self, user_json):
        self.calls += 1
        self.inputs.append(json.loads(user_json))
        out = self.outputs.pop(0) if self.outputs else '{"kind":"기사","tags":["ai"]}'
        if isinstance(out, Exception):
            raise out
        return out

    def unload(self):
        self.unloads += 1
        self.is_loaded = False

    def loaded(self):
        return self.is_loaded


def conn_with(n):
    c = db.connect(":memory:")
    for i in range(n):
        c.execute("INSERT INTO links(chat_id,message_id,url_index,sender_id,url,raw_message,received_at) "
                  "VALUES(-200,?,0,111,?,?,?)", (i + 1, "https://ex%d.com/a" % i,
                                                 "https://ex%d.com/a 나중에 볼 것" % i, time.time()))
    return c


no_fetch = lambda url: FetchResult(error="blocked")  # noqa: E731


def batch(c, m, clock=NIGHT, **kw):
    return run_batch(c, m, CHAT, fetcher=kw.pop("fetcher", no_fetch), clock=clock, sleep=lambda s: None, **kw)


class Validation(unittest.TestCase):
    def test_good(self):
        self.assertEqual(validate_output('{"kind":"영상","tags":["#머신 러닝","AI","ai"]}'),
                         ("영상", ["머신-러닝", "AI"], ""))

    def test_rejects(self):
        bad = ["not json", "[]", '{"kind":"블로그","tags":["a"]}', '{"kind":"기사","tags":[]}',
               '{"kind":"기사","tags":["%s"]}' % ("x" * 31), '{"kind":"기사","tags":["a"],"extra":1}',
               '{"kind":"기사","tags":["a","b","c","d","e","f","g","h","i"]}',
               '{"kind":"기사","tags":["a]]"]}', '{"kind":"기사","tags":[3]}',
               '{"kind":"기사","tags":["a"],"status":"삭제"}', '{"tags":["a"]}']
        for b in bad:
            with self.assertRaises(InvalidOutput, msg=b):
                validate_output(b)


class Batch(unittest.TestCase):
    def test_nothing_to_do_does_not_load(self):
        m = FakeModel()
        r = batch(conn_with(0), m)
        self.assertFalse(r["ran"])
        self.assertEqual((m.loads, m.unloads), (0, 0))

    def test_outside_window_does_not_run(self):
        c, m = conn_with(2), FakeModel()
        self.assertEqual(batch(c, m, clock=DAY)["reason"], "outside window")
        self.assertEqual(m.loads, 0)
        self.assertEqual(batch(c, m, clock=lambda: datetime(2026, 12, 5, 5, 0))["reason"], "outside window")

    def test_success_stores_and_unloads_and_notifies(self):
        c, m = conn_with(2), FakeModel(['{"kind":"도구","tags":["cli"],"status":"봤음"}'])
        r = batch(c, m)
        self.assertEqual((r["ok"], r["failed"], r["unloaded"]), (2, 0, True))
        row = c.execute("SELECT * FROM links WHERE id=1").fetchone()
        self.assertEqual((row["kind"], json.loads(row["tags"]), row["status"]), ("도구", ["cli"], "보기 전"))
        self.assertEqual(row["classified_model"], "fake:1b")
        self.assertFalse(m.is_loaded)
        self.assertEqual(m.inputs[0]["memo"], "나중에 볼 것")  # URL stripped from memo
        n = c.execute("SELECT * FROM outbox_notifications").fetchall()
        self.assertEqual(len(n), 1)
        self.assertEqual(n[0]["chat_id"], CHAT)
        self.assertIn("완료 2건, 실패 0건", n[0]["text"])

    def test_malformed_and_disallowed_rejected(self):
        c, m = conn_with(2), FakeModel(["{oops", '{"kind":"블로그","tags":["a"]}'])
        r = batch(c, m)
        self.assertEqual((r["ok"], r["failed"]), (0, 2))
        rows = c.execute("SELECT * FROM links ORDER BY id").fetchall()
        self.assertEqual([x["classification_status"] for x in rows], ["failed", "failed"])
        self.assertEqual([x["attempts"] for x in rows], [1, 1])
        self.assertIn("malformed", rows[0]["last_error"])
        self.assertIn("kind not allowed", rows[1]["last_error"])
        self.assertIsNone(rows[0]["kind"])

    def test_retry_limit(self):
        c = conn_with(1)
        for i in range(MAX_ATTEMPTS):
            r = batch(c, FakeModel(["bad"]))
            self.assertTrue(r["ran"])
        self.assertEqual(c.execute("SELECT attempts FROM links").fetchone()[0], MAX_ATTEMPTS)
        m = FakeModel()
        self.assertEqual(batch(c, m)["reason"], "nothing to do")
        self.assertEqual(m.loads, 0)

    def test_failed_then_success_on_retry(self):
        c = conn_with(1)
        batch(c, FakeModel(["bad"]))
        batch(c, FakeModel(['{"kind":"논문","tags":["nlp"]}']))
        row = c.execute("SELECT * FROM links").fetchone()
        self.assertEqual((row["classification_status"], row["attempts"], row["last_error"]), ("done", 1, None))

    def test_unload_on_error(self):
        c, m = conn_with(2), FakeModel(fail_load=True)
        r = batch(c, m)
        self.assertIn("ollama down", r["error"])
        self.assertEqual(m.unloads, 1)
        self.assertFalse(m.is_loaded)
        self.assertIn("배치 오류", c.execute("SELECT text FROM outbox_notifications").fetchone()[0])

    def test_unload_on_unexpected_exception(self):
        c, m = conn_with(2), FakeModel()

        def boom(url):
            raise RuntimeError("unexpected")
        r = batch(c, m, fetcher=boom)
        self.assertEqual(m.unloads, 1)
        self.assertIn("unexpected", r["error"])

    def test_max_30_rows(self):
        c, m = conn_with(35), FakeModel()
        self.assertEqual(batch(c, m)["ok"], 30)

    def test_time_budget(self):
        c, m = conn_with(5), FakeModel()
        t = iter([0, 0, 100, 901, 902, 903, 904])
        r = batch(c, m, mono=lambda: next(t))
        self.assertEqual(r["ok"], 2)

    def test_budget_stops_at_window_end(self):
        c, m = conn_with(5), FakeModel()
        t = iter([0, 0, 50, 61, 62])
        r = batch(c, m, clock=lambda: datetime(2026, 12, 5, 4, 59), mono=lambda: next(t))
        self.assertEqual(r["ok"], 2)

    def test_fetch_failure_still_classifies(self):
        c, m = conn_with(1), FakeModel()
        r = batch(c, m)
        self.assertEqual(r["ok"], 1)
        self.assertEqual(m.inputs[0]["title"], "")

    def test_unload_verify_reports_stuck(self):
        class Stuck(FakeModel):
            def loaded(self):
                return True
        self.assertFalse(unload_and_verify(Stuck(), sleep=lambda s: None, tries=2))


class FakeResp:
    def __init__(self, status, headers=None, body=b""):
        self.status, self.headers, self.body = status, headers or {}, body

    def getheader(self, k):
        return self.headers.get(k)

    def read(self, n):
        b, self.body = self.body[:n], self.body[n:]
        return b


class FakeConn:
    def __init__(self, resp):
        self.resp, self.requests = resp, []

    def request(self, method, path, headers):
        self.requests.append(path)

    def getresponse(self):
        return self.resp

    def close(self):
        pass


PUBLIC = lambda h, p: ["93.184.216.34"]  # noqa: E731


class Fetch(unittest.TestCase):
    def test_blocks_scheme_private_loopback_port(self):
        for url, res in [("file:///etc/passwd", PUBLIC), ("ftp://a.com/", PUBLIC),
                         ("http://a.com/", lambda h, p: ["127.0.0.1"]),
                         ("http://a.com/", lambda h, p: ["10.0.0.5"]),
                         ("http://a.com/", lambda h, p: ["192.168.0.1"]),
                         ("http://a.com/", lambda h, p: ["169.254.169.254"]),
                         ("http://a.com/", lambda h, p: ["::1"]),
                         ("http://a.com/", lambda h, p: ["::ffff:127.0.0.1"]),
                         ("http://a.com/", lambda h, p: ["93.184.216.34", "10.0.0.1"]),
                         ("http://a.com:8080/", PUBLIC), ("http://u:p@a.com/", PUBLIC)]:
            r = F.fetch_meta(url, resolver=res, connect=lambda *a: self.fail("connected"))
            self.assertTrue(r.error, url)

    def test_reads_title_and_description(self):
        html = (b'<html><head><title> T &amp; x </title><meta name="description" content="d1">'
                b'<meta property="og:title" content="OG"></head></html>')
        conn = FakeConn(FakeResp(200, {"Content-Type": "text/html; charset=utf-8"}, html))
        r = F.fetch_meta("https://a.com/x?q=1", resolver=PUBLIC, connect=lambda *a: conn)
        self.assertEqual((r.title, r.description, r.error), ("OG", "d1", ""))
        self.assertEqual(conn.requests, ["/x?q=1"])

    def test_redirect_limit_and_redirect_to_private(self):
        calls = []

        def connect(*a):
            calls.append(a)
            return FakeConn(FakeResp(302, {"Location": "/next%d" % len(calls)}))
        r = F.fetch_meta("https://a.com/", resolver=PUBLIC, connect=connect)
        self.assertIn("too many redirects", r.error)
        self.assertEqual(len(calls), 3)  # original + 2 redirects; the 3rd redirect refused

        res = lambda h, p: ["10.1.1.1"] if h == "internal" else ["93.184.216.34"]  # noqa: E731
        r = F.fetch_meta("https://a.com/", resolver=res,
                         connect=lambda *a: FakeConn(FakeResp(301, {"Location": "http://internal/"})))
        self.assertIn("not allowed", r.error)

    def test_size_cap(self):
        body = b"<title>" + b"a" * (400 * 1024)
        resp = FakeResp(200, {"Content-Type": "text/html"}, body)
        F.fetch_meta("https://a.com/", resolver=PUBLIC, connect=lambda *a: FakeConn(resp))
        self.assertEqual(len(resp.body), len(body) - F.MAX_BYTES)

    def test_timeout_and_errors_do_not_raise(self):
        t = iter([0, 9, 9, 9])
        r = F.fetch_meta("https://a.com/", resolver=PUBLIC, now=lambda: next(t),
                         connect=lambda *a: FakeConn(FakeResp(200, {"Content-Type": "text/html"}, b"x")))
        self.assertIn("timeout", r.error)

        def broken(*a):
            raise OSError("refused")
        self.assertIn("refused", F.fetch_meta("https://a.com/", resolver=PUBLIC, connect=broken).error)
        self.assertIn("not html", F.fetch_meta("https://a.com/", resolver=PUBLIC, connect=lambda *a: FakeConn(
            FakeResp(200, {"Content-Type": "application/pdf"}))).error)


if __name__ == "__main__":
    unittest.main()
