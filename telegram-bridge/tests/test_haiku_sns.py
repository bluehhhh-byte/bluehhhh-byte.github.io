import json
import subprocess
import unittest

from tgbridge.article import ArticleResult
from tgbridge.haiku_summary import MODEL, HaikuSummarizer
from tgbridge.sns_read import (fetch_for_summary, is_instagram, parse_og_description, read_instagram,
                               read_instagram_ego)


def completed(stdout="", returncode=0, stderr=""):
    return subprocess.CompletedProcess(args=[], returncode=returncode, stdout=stdout, stderr=stderr)


class HaikuCall(unittest.TestCase):
    def test_runs_claude_print_mode_with_haiku_and_no_tools(self):
        seen = {}

        def run(args, **kw):
            seen["args"], seen["kw"] = args, kw
            return completed("요약 결과\n")

        s = HaikuSummarizer(system="SYS", cmd="claude", run=run)
        out = s.summarize('{"title": "t", "text": "x"}')
        self.assertEqual(out, "요약 결과\n")
        a = seen["args"]
        self.assertEqual(a[0], "claude")
        self.assertIn("-p", a)
        self.assertEqual(a[a.index("--model") + 1], MODEL)
        self.assertEqual(MODEL, "claude-haiku-5-5")
        self.assertEqual(a[a.index("--system-prompt") + 1], "SYS")
        self.assertEqual(a[a.index("--tools") + 1], "")
        self.assertEqual(seen["kw"]["input"], '{"title": "t", "text": "x"}')  # article text on stdin, as data

    def test_nonzero_exit_raises(self):
        s = HaikuSummarizer(system="SYS", cmd="claude", run=lambda a, **k: completed("", 1, "boom"))
        with self.assertRaises(RuntimeError):
            s.summarize("{}")

    def test_no_local_model_to_load_or_unload(self):
        s = HaikuSummarizer(system="SYS", cmd="claude", run=lambda a, **k: completed())
        self.assertFalse(s.loaded())
        self.assertIsNone(s.unload())


class InstagramRead(unittest.TestCase):
    def test_is_instagram(self):
        self.assertTrue(is_instagram("https://www.instagram.com/p/abc/"))
        self.assertTrue(is_instagram("https://instagram.com/reel/abc/"))
        self.assertFalse(is_instagram("https://example.com/instagram.com"))

    def test_reads_caption_and_author(self):
        payload = {"ok": True, "items": [{"title": None, "author": "cafe", "text": "맛집 소개 caption"}],
                   "error": None}
        r = read_instagram("https://www.instagram.com/p/x/", cmd="rsrc",
                           run=lambda a, **k: completed(json.dumps(payload)))
        self.assertEqual(r.error, "")
        self.assertEqual(r.text, "맛집 소개 caption")
        self.assertEqual(r.title, "cafe")

    def test_error_code_becomes_reason(self):
        payload = {"ok": False, "items": [], "error": {"code": "config", "message": "ego-browser not found"}}
        r = read_instagram("https://www.instagram.com/p/x/", cmd="rsrc",
                           run=lambda a, **k: completed(json.dumps(payload), 2))
        self.assertIn("Ego Lite", r.error)

    def test_empty_caption_is_not_summarized(self):
        payload = {"ok": True, "items": [{"author": "cafe", "text": ""}], "error": None}
        r = read_instagram("https://www.instagram.com/p/x/", cmd="rsrc",
                           run=lambda a, **k: completed(json.dumps(payload)))
        self.assertIn("요약할 내용이 없음", r.error)

    def test_unparseable_output_is_a_reason_not_a_crash(self):
        r = read_instagram("https://www.instagram.com/p/x/", cmd="rsrc", run=lambda a, **k: completed("not json"))
        self.assertIn("인스타그램 읽기 실패", r.error)

    def test_routing_sends_instagram_to_rsrc_and_others_to_article_fetcher(self):
        calls = []
        article = lambda u: (calls.append(u), ArticleResult("기사", "본문"))[1]
        r = fetch_for_summary("https://n.news.naver.com/article/1", article)
        self.assertEqual(calls, ["https://n.news.naver.com/article/1"])
        self.assertEqual(r.title, "기사")
        payload = {"ok": True, "items": [{"author": "a", "text": "캡션"}], "error": None}
        r = fetch_for_summary("https://www.instagram.com/p/x/", article, rsrc_cmd="rsrc",
                              ego_reader=lambda u: ArticleResult(error="Ego 실패"),
                              run=lambda a, **k: completed(json.dumps(payload)))
        self.assertEqual(r.text, "캡션")
        self.assertEqual(calls, ["https://n.news.naver.com/article/1"])  # article fetcher not used for Instagram


OGD = ("7,830 likes, 318 comments - alligator.9958261 - November 21, 2026: "
       "\"​하버드 연구진은 AI를\n​활용해 '학습' 성과를 높인다.\". ")


class InstagramEgo(unittest.TestCase):
    def ego_out(self, ogd=OGD):
        return completed("noise\nEGO_IG_RESULT:" + json.dumps({"ogd": ogd, "ogt": "x"}) + "\n")

    def test_parse_og_description(self):
        a, t = parse_og_description(OGD)
        self.assertEqual(a, "alligator.9958261")
        self.assertTrue(t.startswith("하버드 연구진은"))
        self.assertIn("'학습'", t)
        self.assertEqual(parse_og_description(None), ("", ""))
        self.assertEqual(parse_og_description("그냥 문장"), ("", ""))

    def test_ego_reads_caption(self):
        seen = {}

        def run(args, **kw):
            seen["args"] = args
            return self.ego_out()
        r = read_instagram_ego("https://www.instagram.com/p/x/", cmd="ego-browser", run=run)
        self.assertEqual(r.error, "")
        self.assertEqual(r.title, "alligator.9958261")
        self.assertEqual(seen["args"][:3], ["ego-browser", "nodejs", "-e"])

    def test_ego_result_on_stderr_is_found(self):
        r = read_instagram_ego("u", cmd="e", run=lambda a, **k: completed("", stderr=self.ego_out().stdout))
        self.assertEqual(r.title, "alligator.9958261")

    def test_ego_failures_are_reasons(self):
        def boom(a, **k):
            raise subprocess.TimeoutExpired(a, 1)
        self.assertIn("시간 초과", read_instagram_ego("u", cmd="e", run=boom).error)
        self.assertIn("Ego Lite", read_instagram_ego("u", cmd="e", run=lambda a, **k: completed("")).error)
        self.assertIn("캡션", read_instagram_ego("u", cmd="e", run=lambda a, **k: self.ego_out("")).error)

        def missing(a, **k):
            raise FileNotFoundError("ego-browser")
        self.assertIn("읽기 실패", read_instagram_ego("u", cmd="e", run=missing).error)

    def test_ego_first_then_rsrc_fallback(self):
        article = lambda u: self.fail("article fetcher must not be used")
        rsrc_calls = []
        ok = ArticleResult(title="a", text="ego text")
        r = fetch_for_summary("https://www.instagram.com/p/x/", article, ego_reader=lambda u: ok,
                              run=lambda a, **k: rsrc_calls.append(a))
        self.assertEqual(r.text, "ego text")
        self.assertEqual(rsrc_calls, [])  # rsrc not touched when Ego works
        payload = {"ok": True, "items": [{"author": "b", "text": "fastdl text"}], "error": None}
        r = fetch_for_summary("https://www.instagram.com/p/x/", article, rsrc_cmd="rsrc",
                              ego_reader=lambda u: ArticleResult(error="x"),
                              run=lambda a, **k: completed(json.dumps(payload)))
        self.assertEqual(r.text, "fastdl text")
        bad = {"ok": False, "items": [], "error": {"code": "timeout"}}
        r = fetch_for_summary("https://www.instagram.com/p/x/", article, rsrc_cmd="rsrc",
                              ego_reader=lambda u: ArticleResult(error="캡션 없음"),
                              run=lambda a, **k: completed(json.dumps(bad)))
        self.assertIn("시간 초과", r.error)
        self.assertIn("캡션 없음", r.error)


if __name__ == "__main__":
    unittest.main()
