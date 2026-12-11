import os
import tempfile
import unittest
from datetime import datetime

from tgbridge import db, export
from tgbridge.classify import summarize_hanai_daily
from tgbridge.hanai_ingest import ingest_payload


class FakeDailyModel:
    def __init__(self, reply="## #마케팅\n- 테스트 요약"):
        self.model = "gemma4:12b"
        self.reply = reply
        self.loaded_calls = 0
        self.unloaded_calls = 0

    def load(self):
        self.loaded_calls += 1

    def chat_markdown(self, system_prompt, user_text):
        return self.reply

    def unload(self):
        self.unloaded_calls += 1

    def loaded(self):
        return False


class HanaiSecondBrainTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp.name, "bridge.db")
        self.conn = db.connect(self.db_path)
        self.vault = os.path.join(self.tmp.name, "vault")
        self.links_dir = os.path.join(self.vault, "Links")
        self.hanai_dir = os.path.join(self.vault, "HanAI")
        os.makedirs(self.vault, exist_ok=True)

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def test_ingest_records_plain_message_and_links_with_dedupe(self):
        r1 = ingest_payload(self.conn, {
            "channelId": "C1",
            "channelName": "마케팅",
            "ts": "1796799000.1",
            "author": "U1",
            "text": "캠페인 메모만 올립니다",
            "dateKst": "2026-12-09",
        })
        self.assertTrue(r1["stored_message"])
        self.assertEqual(r1["new_links"], 0)

        r2 = ingest_payload(self.conn, {
            "channelId": "C2",
            "channelName": "ai-morning-brief",
            "ts": "1796799010.2",
            "author": "U1",
            "text": "참고 링크 <https://example.com/ai?utm_source=slack|AI 기사>",
            "dateKst": "2026-12-09",
        })
        self.assertTrue(r2["stored_message"])
        self.assertEqual(r2["new_links"], 1)

        link_row = self.conn.execute("SELECT url, source FROM links").fetchone()
        self.assertEqual(link_row["url"], "https://example.com/ai?utm_source=slack")
        self.assertEqual(link_row["source"], "hanai_slack")

    def test_export_routes_hanai_slack_to_vault_hanai(self):
        ingest_payload(self.conn, {
            "channelId": "C2",
            "channelName": "ai-morning-brief",
            "ts": "1796799010.2",
            "author": "U1",
            "text": "링크 https://example.com/doc",
            "dateKst": "2026-12-09",
        })
        self.conn.execute(
            "UPDATE links SET classification_status='done', kind='기사', tags='[\"AI\"]', "
            "title='테스트 문서', summary='로컬 모델 요약', classified_at=100, classified_model='gemma4:12b'"
        )
        res = export.run_export(self.conn, self.links_dir)
        self.assertEqual(res, {"exported": 1, "failed": 0})
        files = os.listdir(self.hanai_dir)
        self.assertEqual(len(files), 1)
        with open(os.path.join(self.hanai_dir, files[0]), encoding="utf-8") as f:
            content = f.read()
        self.assertIn("로컬 모델 요약", content)

    def test_summarize_hanai_daily_preserves_owner_memo(self):
        ingest_payload(self.conn, {
            "channelId": "C1",
            "channelName": "마케팅",
            "ts": "1796799000.1",
            "author": "U1",
            "text": "마케팅 회의 정리 내용",
            "dateKst": "2026-12-09",
        })
        os.makedirs(self.hanai_dir, exist_ok=True)
        note_path = os.path.join(self.hanai_dir, "2026-12-09-일일요약.md")
        with open(note_path, "w", encoding="utf-8", newline="\n") as f:
            f.write("---\ndate: \"2026-12-09\"\n---\n<!-- auto:start -->\nold\n<!-- auto:end -->\n\n## 메모\n\n내 메모 유지\n")

        model = FakeDailyModel()
        res = summarize_hanai_daily(
            self.conn,
            model,
            self.hanai_dir,
            export.export_hanai_daily_note,
            clock=lambda: datetime(2026, 12, 10, 3, 10),
            sleep=lambda _: None,
        )
        self.assertTrue(res["ran"])
        self.assertEqual(res["ok"], 1)
        self.assertTrue(res["unloaded"])
        self.assertEqual(model.loaded_calls, 1)
        self.assertEqual(model.unloaded_calls, 1)
        with open(note_path, encoding="utf-8") as f:
            saved = f.read()
        self.assertIn("## #마케팅", saved)
        self.assertIn("내 메모 유지", saved)


if __name__ == "__main__":
    unittest.main()
