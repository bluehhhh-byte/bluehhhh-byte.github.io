import unittest

from tests.fakes import CMD_CHAT, LINK_CHAT, OWNER, STRANGER, make, msg
from tgbridge.orca_client import BOUNDARY_END, BOUNDARY_START, OrcaClient


class Phase2(unittest.TestCase):
    def test_unauthorized_command_not_forwarded(self):
        b = make()
        b.handle_update(msg(1, CMD_CHAT, STRANGER, "delete everything"))
        b.handle_update(msg(2, CMD_CHAT, STRANGER, "/items"))
        self.assertEqual(b.orca.handoffs, [])
        self.assertEqual(b.conn.execute("SELECT COUNT(*) FROM command_queue").fetchone()[0], 0)
        self.assertEqual(b.tg.sent, [])

    def test_command_forwarded_once(self):
        b = make()
        u = msg(1, CMD_CHAT, OWNER, "보고서 정리해줘")
        b.handle_update(u)
        b.handle_update(u)
        self.assertEqual(b.orca.handoffs, [("보고서 정리해줘", CMD_CHAT, 1, OWNER)])

    def test_orca_down_keeps_queue(self):
        b = make()
        b.orca.up = False
        b.handle_update(msg(1, CMD_CHAT, OWNER, "첫 지시"))
        b.handle_update(msg(2, CMD_CHAT, OWNER, "둘째 지시"))
        rows = b.conn.execute("SELECT state,attempts FROM command_queue ORDER BY id").fetchall()
        self.assertEqual([r["state"] for r in rows], ["pending", "pending"])
        self.assertEqual(b.orca.handoffs, [])
        b.orca.up = True
        self.assertEqual(b.flush_commands(), 2)
        self.assertEqual([h[0] for h in b.orca.handoffs], ["첫 지시", "둘째 지시"])

    def test_link_chat_text_not_forwarded(self):
        b = make()
        b.handle_update(msg(1, LINK_CHAT, OWNER, "https://a.com 이거 해줘"))
        self.assertEqual(b.orca.handoffs, [])

    def test_status_and_items_do_not_wake_agent(self):
        b = make()
        b.orca.items = [{"number": 2, "status": "needs_you", "title": "텔레그램 연동", "version": 1}]
        b.handle_update(msg(1, CMD_CHAT, OWNER, "/items"))
        b.handle_update(msg(2, CMD_CHAT, OWNER, "/status@my_bot"))
        self.assertEqual(b.orca.handoffs, [])
        self.assertIn("#2 [Needs you] 텔레그램 연동", b.tg.sent[0][1])
        self.assertIn("열린 항목 1개", b.tg.sent[1][1])

    def test_outbox_dedupe(self):
        b = make()
        from tgbridge import db
        self.assertTrue(db.enqueue_notification(b.conn, "k1", CMD_CHAT, "done", "완료"))
        self.assertFalse(db.enqueue_notification(b.conn, "k1", CMD_CHAT, "done", "완료"))
        b.send_outbox()
        b.send_outbox()
        self.assertEqual(b.tg.sent, [(CMD_CHAT, "완료")])

    def test_long_message_split(self):
        b = make()
        from tgbridge import db
        db.enqueue_notification(b.conn, "long", CMD_CHAT, "update", ("줄" * 100 + "\n") * 100)
        b.send_outbox()
        self.assertGreater(len(b.tg.sent), 1)
        self.assertTrue(all(len(t) <= 4096 for _, t in b.tg.sent))
        self.assertEqual("".join(t for _, t in b.tg.sent), ("줄" * 100 + "\n") * 100)

    def test_429_waits_retry_after(self):
        b = make()
        from tgbridge import db
        db.enqueue_notification(b.conn, "k", CMD_CHAT, "done", "hi")
        b.tg.fail_429 = 1
        b.send_outbox()
        self.assertEqual(b.sleeps, [7])
        self.assertEqual(b.tg.sent, [(CMD_CHAT, "hi")])

    def test_watcher_notifies_on_version_change_once(self):
        b = make()
        b.orca.items = [{"number": 2, "status": "in_progress", "title": "T", "version": 1}]
        self.assertEqual(b.watch_items_once(), 0)  # seed silently
        b.orca.items[0].update(version=2, status="needs_you", question={"text": "구현할까요?"})
        self.assertEqual(b.watch_items_once(), 1)
        self.assertEqual(b.watch_items_once(), 0)
        b.orca.items[0].update(version=3, status="done")
        self.assertEqual(b.watch_items_once(), 1)
        b.send_outbox()
        b.send_outbox()
        self.assertEqual(len(b.tg.sent), 2)
        self.assertIn("구현할까요?", b.tg.sent[0][1])
        self.assertIn("[완료]", b.tg.sent[1][1])

    def test_watcher_orca_down(self):
        b = make()
        b.orca.up = False
        self.assertEqual(b.watch_items_once(), 0)

    def test_handoff_command_shape(self):
        calls = []

        def runner(args, timeout=60):
            calls.append(args)
            with open(args[args.index("--body-file") + 1], encoding="utf-8") as f:
                calls.append(f.read())
            return "{}"

        OrcaClient("살바엔", runner=runner).send_handoff("지시 내용", CMD_CHAT, 9, OWNER)
        args, body = calls
        self.assertEqual(args[:9], ["orca", "orchestration", "send", "--to", "bot:살바엔",
                                    "--chat", "new", "--type", "handoff"])
        self.assertIn(BOUNDARY_START + "\n지시 내용\n" + BOUNDARY_END, body)


if __name__ == "__main__":
    unittest.main()
