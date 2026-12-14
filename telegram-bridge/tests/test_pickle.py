import base64
import json
import os
import tempfile
import unittest

from tests.fakes import CMD_CHAT, FAKE_TOKEN, LINK_CHAT, OWNER, STRANGER, make, msg
from tgbridge import db, pickle_mail, pickle_notify


class FakeRepo:
    def __init__(self, files=None):
        self.files = dict(files or {})
        self.puts, self.fail = [], False

    def get_text(self, path):
        if path not in self.files:
            raise pickle_mail.RepoError("missing")
        return self.files[path]

    def put_new(self, path, text, message):
        if self.fail:
            raise pickle_mail.RepoError("network down")
        if path in self.files:
            return "exists"
        self.files[path] = text
        self.puts.append((path, text, message))
        return "created"


def make_p():
    b = make()
    b.pickle_repo = FakeRepo()
    b.now = lambda: 1765000000.0
    return b


def outbox(b):
    return [r["text"] for r in b.conn.execute("SELECT text FROM outbox_notifications ORDER BY id")]


class Parse(unittest.TestCase):
    def test_variants(self):
        self.assertEqual(pickle_mail.parse_relay("피클에게 전해 안녕"), "안녕")
        self.assertEqual(pickle_mail.parse_relay("피클한테 전해줘: 내일 봐\n둘째 줄"), "내일 봐\n둘째 줄")
        self.assertEqual(pickle_mail.parse_relay("  피클에게 전해주세요 고마워"), "고마워")
        self.assertEqual(pickle_mail.parse_relay("피클에게 전해"), "")
        self.assertIsNone(pickle_mail.parse_relay("보고서 정리해줘"))
        self.assertIsNone(pickle_mail.parse_relay("오늘 피클에게 전해 달라던 말"))

    def test_secret_detection(self):
        cases = [FAKE_TOKEN, "sk-ant-" + "x" * 20, "gh" + "p_" + "A" * 36, "AKIA" + "B" * 16,
                 "-----BEGIN RSA PRIVATE KEY-----", "password=hunter22", "토큰: abcdefgh12"]
        for c in cases:
            self.assertTrue(pickle_mail.find_secrets("이거 " + c), c)
        self.assertEqual(pickle_mail.find_secrets("내일 세 시에 만나요. 키 큰 사람 말고."), [])


class Relay(unittest.TestCase):
    def test_relay_creates_letter_once(self):
        b = make_p()
        u = msg(5, CMD_CHAT, OWNER, "피클에게 전해 다음 주에 같이 정리하자")
        self.assertEqual(b.handle_update(u), "pickle_queued")
        self.assertEqual(b.handle_update(u), "pickle_duplicate")
        self.assertEqual(len(b.pickle_repo.puts), 1)
        path, text, _ = b.pickle_repo.puts[0]
        self.assertTrue(path.startswith("to-pickle/") and path.endswith("-tg5.md"))
        self.assertIn("다음 주에 같이 정리하자", text)
        self.assertIn("보낸 쪽: 사장님", text)
        self.assertEqual(b.orca.handoffs, [])  # not forwarded to Salvaen as a command
        self.assertEqual(b.conn.execute("SELECT COUNT(*) FROM command_queue").fetchone()[0], 0)
        b.send_outbox()
        self.assertEqual(b.tg.sent, [(CMD_CHAT, "피클에게 보냈습니다: " + path)])

    def test_secret_blocked_and_not_stored(self):
        b = make_p()
        b.handle_update(msg(6, CMD_CHAT, OWNER, "피클에게 전해 토큰은 " + FAKE_TOKEN))
        self.assertEqual(b.pickle_repo.puts, [])
        self.assertEqual(b.conn.execute("SELECT COUNT(*) FROM pickle_relays").fetchone()[0], 0)
        b.send_outbox()
        self.assertEqual(len(b.tg.sent), 1)
        self.assertIn("보내지 않았습니다", b.tg.sent[0][1])
        self.assertNotIn(FAKE_TOKEN, b.tg.sent[0][1])
        dump = "\n".join(str(tuple(r)) for t in ("audit_log", "outbox_notifications", "command_queue")
                         for r in b.conn.execute("SELECT * FROM " + t))
        self.assertNotIn(FAKE_TOKEN, dump)

    def test_empty_relay_asks_again(self):
        b = make_p()
        self.assertEqual(b.handle_update(msg(7, CMD_CHAT, OWNER, "피클에게 전해")), "pickle_empty")
        self.assertEqual(b.pickle_repo.puts, [])
        self.assertIn("비어 있습니다", outbox(b)[0])

    def test_repo_down_keeps_queue_then_sends_once(self):
        b = make_p()
        b.pickle_repo.fail = True
        b.handle_update(msg(8, CMD_CHAT, OWNER, "피클에게 전해 하나"))
        b.handle_update(msg(9, CMD_CHAT, OWNER, "피클에게 전해 둘"))
        rows = b.conn.execute("SELECT state,attempts FROM pickle_relays ORDER BY id").fetchall()
        self.assertEqual([r["state"] for r in rows], ["pending", "pending"])
        b.pickle_repo.fail = False
        self.assertEqual(b.flush_pickle(), 2)
        self.assertEqual(b.flush_pickle(), 0)
        self.assertEqual(len(b.pickle_repo.puts), 2)
        self.assertIn("하나", b.pickle_repo.puts[0][1])

    def test_already_in_repo_counts_as_sent(self):
        b = make_p()
        b.pickle_repo.fail = True
        b.handle_update(msg(10, CMD_CHAT, OWNER, "피클에게 전해 셋"))
        path = b.conn.execute("SELECT path FROM pickle_relays").fetchone()[0]
        b.pickle_repo.fail = False
        b.pickle_repo.files[path] = "pushed earlier, DB update lost"
        self.assertEqual(b.flush_pickle(), 1)
        self.assertEqual(b.pickle_repo.puts, [])

    def test_only_owner_private_chat(self):
        b = make_p()
        b.handle_update(msg(11, CMD_CHAT, STRANGER, "피클에게 전해 해킹"))
        b.handle_update(msg(12, LINK_CHAT, OWNER, "피클에게 전해 https://a.com"))
        self.assertEqual(b.pickle_repo.puts, [])
        self.assertEqual(b.conn.execute("SELECT COUNT(*) FROM pickle_relays").fetchone()[0], 0)

    def test_no_repo_client_keeps_pending(self):
        b = make()
        b.handle_update(msg(13, CMD_CHAT, OWNER, "피클에게 전해 나중에"))
        self.assertEqual(b.conn.execute("SELECT state FROM pickle_relays").fetchone()[0], "pending")
        self.assertEqual(b.orca.handoffs, [])


class Notice(unittest.TestCase):
    def test_meta_from_frontmatter_and_heading(self):
        fm = "---\ntitle: 이번 주 정리\nfrom: 피클\n---\n\n본문 비밀 이야기"
        self.assertEqual(pickle_mail.letter_meta(fm, "a.md"), ("이번 주 정리", "피클"))
        h = "# 살바엔에게\n\n- 보낸 쪽: 피클 (Pickle)\n\n본문"
        self.assertEqual(pickle_mail.letter_meta(h, "b.md"), ("살바엔에게", "피클 (Pickle)"))
        self.assertEqual(pickle_mail.letter_meta("", "c.md"), ("c.md", "피클"))

    def test_notice_has_title_and_filename_not_body(self):
        conn = db.connect(":memory:")
        repo = FakeRepo({"to-claude/a.md": "# 인사\n\n본문은 보내지 않는다 " + FAKE_TOKEN})
        self.assertTrue(pickle_notify.queue_notice(conn, CMD_CHAT, repo, ["a.md", "gone.md"]))
        self.assertFalse(pickle_notify.queue_notice(conn, CMD_CHAT, repo, ["gone.md", "a.md"]))
        rows = conn.execute("SELECT chat_id,text FROM outbox_notifications").fetchall()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["chat_id"], CMD_CHAT)
        t = rows[0]["text"]
        for want in ("2통", "인사", "a.md", "gone.md", "보낸 쪽: 피클"):
            self.assertIn(want, t)
        self.assertNotIn("본문", t)
        self.assertNotIn(FAKE_TOKEN, t)

    def test_secret_in_title_is_masked(self):
        title, _ = pickle_mail.letter_meta("# 키는 " + FAKE_TOKEN, "x.md")
        self.assertNotIn(FAKE_TOKEN, title)

    def test_cli_with_fake_repo(self):
        d = tempfile.mkdtemp()
        dbp = os.path.join(d, "b.db")
        cfgp = os.path.join(d, "config.json")
        with open(cfgp, "w", encoding="utf-8") as f:
            json.dump({"allowed_user_ids": [OWNER], "allowed_chat_ids": [CMD_CHAT, LINK_CHAT],
                       "command_chat_id": CMD_CHAT, "link_chat_id": LINK_CHAT, "db_path": dbp}, f)
        repo = FakeRepo({"to-claude/n.md": "# 새 소식\n본문"})
        self.assertEqual(pickle_notify.main(["--config", cfgp, "--file", "n.md", "--file", "../x.md"], repo=repo), 0)
        conn = db.connect(dbp)
        t = conn.execute("SELECT text FROM outbox_notifications").fetchone()[0]
        self.assertIn("새 소식", t)
        self.assertNotIn("x.md", t)
        conn.close()


class GhClient(unittest.TestCase):
    def test_put_new_uses_gh_api_and_is_idempotent(self):
        calls = []

        class R:
            def __init__(self, rc, out=""):
                self.returncode, self.stdout = rc, out

        state = {"exists": False}

        def run(argv, **kw):
            calls.append(argv)
            if "PUT" in argv:
                state["exists"] = True
                return R(0)
            return R(0 if state["exists"] else 1)

        c = pickle_mail.GhRepoClient("o/r", "gh", run=run)
        self.assertEqual(c.put_new("to-pickle/a.md", "안녕", "m"), "created")
        put = [a for a in calls if "PUT" in a][0]
        self.assertIn("repos/o/r/contents/to-pickle/a.md", put)
        b64 = [a for a in put if a.startswith("content=")][0][len("content="):]
        self.assertEqual(base64.b64decode(b64).decode("utf-8"), "안녕")
        self.assertEqual(c.put_new("to-pickle/a.md", "안녕", "m"), "exists")
        self.assertEqual(len([a for a in calls if "PUT" in a]), 1)


if __name__ == "__main__":
    unittest.main()
