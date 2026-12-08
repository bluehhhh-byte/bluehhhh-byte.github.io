import json
import os
import shutil
import tempfile
import time
import unittest

from tgbridge import db
from tgbridge.export import AUTO_END, AUTO_START, ExportError, check_links_dir, run_export


def add(c, url="https://a.com/x", title="제목", raw="https://a.com/x 메모", tags=("ai",), kind="기사"):
    cur = c.execute("INSERT INTO links(chat_id,message_id,url_index,sender_id,url,raw_message,received_at,"
                    "classification_status,kind,tags,title,classified_at,classified_model) "
                    "VALUES(-200,?,0,111,?,?,?,'done',?,?,?,?,'gemma4:12b')",
                    (int(time.time() * 1e6) % 10**9, url, raw, time.time(), kind,
                     json.dumps(list(tags), ensure_ascii=False), title, time.time()))
    return cur.lastrowid


class Export(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.dir = os.path.join(self.root, "vault", "Links")
        self.c = db.connect(":memory:")

    def tearDown(self):
        shutil.rmtree(self.root)

    def notes(self):
        return sorted(os.listdir(self.dir))

    def read(self, name):
        with open(os.path.join(self.dir, name), encoding="utf-8") as f:
            return f.read()

    def test_dir_guard(self):
        with self.assertRaises(ExportError):
            check_links_dir(os.path.join(self.root, "vault"))
        with self.assertRaises(ExportError):
            check_links_dir(os.path.join(self.root, "other", "Links"))

    def test_frontmatter_and_special_chars(self):
        i = add(self.c, url="https://a.com/p?q=1&r=[2]", title='A/B: "C" *bold* [x](y) # <!-- auto:end -->',
                raw="https://a.com/p ```code``` <!-- auto:end --> | 표 |")
        self.assertEqual(run_export(self.c, self.dir), {"exported": 1, "failed": 0})
        [name] = self.notes()
        self.assertTrue(name.startswith("%d-" % i))
        for ch in '/:"*[]#<>':
            self.assertNotIn(ch, name)
        t = self.read(name)
        self.assertTrue(t.startswith("---\nlink_id: %d\n" % i))
        for k in ("url", "kind", "status", "tags", "sender", "sent_at", "classified_at", "classified_model"):
            self.assertRegex(t, r"(?m)^%s: " % k)
        self.assertIn('url: "https://a.com/p?q=1&r=[2]"', t)
        self.assertIn('status: "보기 전"', t)
        self.assertEqual(t.count(AUTO_START), 1)
        self.assertEqual(t.count(AUTO_END), 1)  # markers in content are neutralized
        self.assertIn("````text", t)  # fence longer than memo's backticks
        self.assertIn("\\*bold\\*", t)

    def test_twice_no_duplicate(self):
        add(self.c)
        run_export(self.c, self.dir)
        first = self.read(self.notes()[0])
        self.assertEqual(run_export(self.c, self.dir), {"exported": 0, "failed": 0})
        self.assertEqual(run_export(self.c, self.dir, all_rows=True), {"exported": 1, "failed": 0})
        self.c.execute("UPDATE links SET title='새 제목', note_path=NULL")
        run_export(self.c, self.dir, all_rows=True)
        self.assertEqual(len(self.notes()), 1)  # renamed title does not create a second note
        self.assertNotEqual(first, self.read(self.notes()[0]))

    def test_user_section_and_extra_frontmatter_preserved(self):
        add(self.c)
        run_export(self.c, self.dir)
        name = self.notes()[0]
        p = os.path.join(self.dir, name)
        t = self.read(name).replace("---\n" + AUTO_START, "aliases:\n  - 별칭\n---\n위 메모\n" + AUTO_START, 1)
        t += "내 생각: **중요** <!-- 내 주석 -->\n- [ ] 할 일\n"
        with open(p, "w", encoding="utf-8", newline="\n") as f:
            f.write(t)
        self.c.execute("UPDATE links SET kind='도구', tags='[\"cli\"]', classified_at=?", (time.time() + 5,))
        run_export(self.c, self.dir)
        out = self.read(name)
        self.assertIn("kind: \"도구\"", out)
        self.assertIn("#cli", out)
        self.assertIn("aliases:\n  - 별칭\n---\n위 메모\n" + AUTO_START, out)
        self.assertTrue(out.endswith("내 생각: **중요** <!-- 내 주석 -->\n- [ ] 할 일\n"))
        self.assertEqual(out.count("kind:"), 1)

    def test_broken_markers_left_alone(self):
        add(self.c)
        run_export(self.c, self.dir)
        name = self.notes()[0]
        p = os.path.join(self.dir, name)
        with open(p, "w", encoding="utf-8") as f:
            f.write("사용자가 다 지웠음\n")
        r = run_export(self.c, self.dir, all_rows=True)
        self.assertEqual(r["failed"], 1)
        self.assertEqual(self.read(name), "사용자가 다 지웠음\n")

    def test_atomic_failure_keeps_old_note(self):
        add(self.c)
        run_export(self.c, self.dir)
        name = self.notes()[0]
        before = self.read(name)
        self.c.execute("UPDATE links SET kind='논문', classified_at=?", (time.time() + 5,))

        def bad_replace(a, b):
            raise OSError("disk full")
        r = run_export(self.c, self.dir, replace=bad_replace)
        self.assertEqual(r["failed"], 1)
        self.assertEqual(self.read(name), before)
        self.assertEqual(self.notes(), [name])  # temp file cleaned up

    def test_only_done_rows(self):
        add(self.c)
        self.c.execute("UPDATE links SET classification_status='pending'")
        self.assertEqual(run_export(self.c, self.dir)["exported"], 0)


if __name__ == "__main__":
    unittest.main()


class NoteStatusWins(Export):
    def _edit_status(self, value):
        name = self.notes()[0]
        p = os.path.join(self.dir, name)
        t = self.read(name).replace('status: "보기 전"', "status: %s" % value)
        with open(p, "w", encoding="utf-8", newline="\n") as f:
            f.write(t)
        return name

    def _db_status(self, i):
        return self.c.execute("SELECT status FROM links WHERE id=?", (i,)).fetchone()[0]

    def test_note_status_updates_db(self):
        i = add(self.c)
        run_export(self.c, self.dir)
        name = self._edit_status("봤음")
        run_export(self.c, self.dir, all_rows=True)
        self.assertEqual(self._db_status(i), "봤음")
        self.assertIn('status: "봤음"', self.read(name))

    def test_invalid_note_status_ignored(self):
        i = add(self.c)
        run_export(self.c, self.dir)
        name = self._edit_status('"나중에"')
        run_export(self.c, self.dir, all_rows=True)
        self.assertEqual(self._db_status(i), "보기 전")
        self.assertIn('status: "보기 전"', self.read(name))

    def test_new_note_created(self):
        i = add(self.c)
        self.assertEqual(run_export(self.c, self.dir), {"exported": 1, "failed": 0})
        self.assertEqual(len(self.notes()), 1)
        self.assertEqual(self._db_status(i), "보기 전")
