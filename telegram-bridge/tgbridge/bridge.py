"""Core: update handling, command queue, outbox sender, item watcher."""
import logging
import time

from . import db, pickle_mail
from .links import extract_urls, redact_message, sanitize_url
from .orca_client import OrcaUnavailable
from .telegram_api import TelegramError, split_text

log = logging.getLogger("tgbridge.bridge")
STATUS_KO = {"needs_you": "Needs you", "in_progress": "진행 중", "waiting": "대기",
             "done": "완료", "cancelled": "취소"}


class Bridge:
    def __init__(self, cfg, conn, tg, orca, sleep=time.sleep, now=time.time, pickle_repo=None):
        self.cfg, self.conn, self.tg, self.orca = cfg, conn, tg, orca
        self.pickle_repo = pickle_repo
        self.sleep, self.now = sleep, now

    # ---------- Phase 1: receive ----------
    def poll_once(self):
        offset = int(db.get_state(self.conn, "last_update_id", "0") or 0)
        updates = self.tg.get_updates(offset + 1 if offset else None, self.cfg.poll_timeout) or []
        for u in updates:
            self.handle_update(u)
            db.set_state(self.conn, "last_update_id", u["update_id"])  # after handling: at-least-once
        return len(updates)

    def handle_update(self, u):
        uid = u.get("update_id")
        m = u.get("message") or {}
        chat_id = (m.get("chat") or {}).get("id")
        user_id = (m.get("from") or {}).get("id")
        if user_id not in self.cfg.allowed_user_ids or chat_id not in self.cfg.allowed_chat_ids:
            db.audit(self.conn, uid, chat_id, user_id, "rejected_unauthorized")
            return "rejected"
        text = m.get("text") or m.get("caption") or ""
        if chat_id == self.cfg.link_chat_id:
            n = self.store_links(uid, m, text)
            db.audit(self.conn, uid, chat_id, user_id, "links_stored:%d" % n)
            if n:
                self._ack_link(chat_id, m["message_id"], n)
            return "links:%d" % n
        if chat_id == self.cfg.command_chat_id:
            return self.handle_command(uid, m, text, user_id)
        db.audit(self.conn, uid, chat_id, user_id, "ignored_chat")
        return "ignored"

    def store_links(self, update_id, m, text):
        entities = m.get("entities") or m.get("caption_entities")
        urls = extract_urls(text, entities)
        raw = redact_message(text)
        cleaned = [sanitize_url(u) for u in urls]
        for u, (c, removed) in zip(urls, cleaned):
            if removed:
                raw = raw.replace(u, c)  # keep sensitive query values out of the raw copy too
        new = 0
        for i, (c, removed) in enumerate(cleaned):
            cur = self.conn.execute(
                "INSERT OR IGNORE INTO links(chat_id,message_id,url_index,update_id,sender_id,url,"
                "removed_params,raw_message,received_at) VALUES(?,?,?,?,?,?,?,?,?)",
                (m["chat"]["id"], m["message_id"], i, update_id, m["from"]["id"], c,
                 ",".join(removed), raw, self.now()))
            new += cur.rowcount
        return new

    def _ack_link(self, chat_id, message_id, n):
        try:
            self.tg.react(chat_id, message_id, "👍")
        except TelegramError:
            try:
                self.tg.send_message(chat_id, "링크 %d개 저장" % n, reply_to=message_id)
            except TelegramError as e:
                log.warning("link ack failed: %s", e)

    # ---------- Phase 2: commands ----------
    def handle_command(self, uid, m, text, user_id):
        chat_id = m["chat"]["id"]
        cmd = text.strip().split()[0].split("@")[0].lower() if text.strip() else ""
        if cmd in ("/status", "/items"):
            db.audit(self.conn, uid, chat_id, user_id, "query:" + cmd)
            self._reply_query(chat_id, cmd)
            return "query"
        if not text.strip():
            db.audit(self.conn, uid, chat_id, user_id, "empty_command")
            return "empty"
        relay = pickle_mail.parse_relay(text)
        if relay is not None:
            return self.queue_pickle_relay(uid, m, relay, user_id)
        cur = self.conn.execute(
            "INSERT OR IGNORE INTO command_queue(chat_id,message_id,sender_id,text,created_at) "
            "VALUES(?,?,?,?,?)", (chat_id, m["message_id"], user_id, redact_message(text), self.now()))
        db.audit(self.conn, uid, chat_id, user_id, "command_queued" if cur.rowcount else "command_duplicate")
        self.flush_commands()
        return "queued"

    def flush_commands(self):
        rows = self.conn.execute("SELECT * FROM command_queue WHERE state='pending' ORDER BY id").fetchall()
        sent = 0
        for r in rows:
            try:
                self.orca.send_handoff(r["text"], r["chat_id"], r["message_id"], r["sender_id"])
            except OrcaUnavailable as e:
                self.conn.execute("UPDATE command_queue SET attempts=attempts+1, last_error=? WHERE id=?",
                                  (str(e)[:300], r["id"]))
                log.warning("orca unavailable, command %s stays queued", r["id"])
                break  # keep order; retry next loop
            self.conn.execute("UPDATE command_queue SET state='sent', sent_at=? WHERE id=?", (self.now(), r["id"]))
            db.enqueue_notification(self.conn, "cmd-ack:%s:%s" % (r["chat_id"], r["message_id"]),
                                    r["chat_id"], "ack", "살바엔에게 전달했습니다.")
            sent += 1
        return sent

    # ---------- Pickle relay: "피클에게 전해 <내용>" -> to-pickle/ ----------
    def queue_pickle_relay(self, uid, m, content, user_id):
        chat_id, mid = m["chat"]["id"], m["message_id"]
        key = "pickle:%s:%s" % (chat_id, mid)
        if not content:
            db.audit(self.conn, uid, chat_id, user_id, "pickle_empty")
            db.enqueue_notification(self.conn, key + ":empty", chat_id, "ack",
                                    "피클에게 전할 내용이 비어 있습니다. '피클에게 전해 <내용>' 으로 보내 주세요.")
            return "pickle_empty"
        found = pickle_mail.find_secrets(content)
        if found:
            # Never stored, never sent. Only the kind is reported back.
            db.audit(self.conn, uid, chat_id, user_id, "pickle_blocked_secret")
            db.enqueue_notification(self.conn, key + ":blocked", chat_id, "ack",
                                    "비밀 값으로 보이는 내용(%s)이 있어 피클에게 보내지 않았습니다. "
                                    "그 부분을 빼고 다시 보내 주세요." % ", ".join(found))
            return "pickle_blocked"
        if len(content) > pickle_mail.MAX_RELAY_CHARS:
            db.audit(self.conn, uid, chat_id, user_id, "pickle_too_long")
            db.enqueue_notification(self.conn, key + ":long", chat_id, "ack",
                                    "내용이 너무 깁니다(%d자 이하로)." % pickle_mail.MAX_RELAY_CHARS)
            return "pickle_too_long"
        at = self.now()
        cur = self.conn.execute(
            "INSERT OR IGNORE INTO pickle_relays(chat_id,message_id,path,letter,created_at) VALUES(?,?,?,?,?)",
            (chat_id, mid, pickle_mail.relay_path(at, mid), pickle_mail.render_letter(content, at), at))
        db.audit(self.conn, uid, chat_id, user_id, "pickle_queued" if cur.rowcount else "pickle_duplicate")
        self.flush_pickle()
        return "pickle_queued" if cur.rowcount else "pickle_duplicate"

    def flush_pickle(self):
        if self.pickle_repo is None:
            return 0
        rows = self.conn.execute("SELECT * FROM pickle_relays WHERE state='pending' ORDER BY id").fetchall()
        sent = 0
        for r in rows:
            try:
                self.pickle_repo.put_new(r["path"], r["letter"], "owner -> pickle via telegram (tg %s)" % r["message_id"])
            except pickle_mail.RepoError as e:
                self.conn.execute("UPDATE pickle_relays SET attempts=attempts+1,last_error=? WHERE id=?",
                                  (str(e)[:300], r["id"]))
                log.warning("pickle relay %s stays queued: %s", r["id"], e)
                break
            self.conn.execute("UPDATE pickle_relays SET state='sent', sent_at=? WHERE id=?", (self.now(), r["id"]))
            db.enqueue_notification(self.conn, "pickle:%s:%s:sent" % (r["chat_id"], r["message_id"]),
                                    r["chat_id"], "ack", "피클에게 보냈습니다: " + r["path"])
            sent += 1
        return sent

    def _reply_query(self, chat_id, cmd):
        try:
            items = self.orca.list_items()
        except OrcaUnavailable:
            text = "Orca에 연결할 수 없습니다. 잠시 후 다시 시도하세요."
        else:
            if cmd == "/status":
                counts = {}
                for it in items:
                    counts[it.get("status")] = counts.get(it.get("status"), 0) + 1
                pending = self.conn.execute("SELECT COUNT(*) FROM command_queue WHERE state='pending'").fetchone()[0]
                text = "열린 항목 %d개: %s\n전달 대기 지시: %d" % (
                    len(items), ", ".join("%s %d" % (STATUS_KO.get(k, k), v) for k, v in counts.items()) or "-",
                    pending)
            else:
                text = "\n".join("#%s [%s] %s" % (it.get("number"), STATUS_KO.get(it.get("status"), it.get("status")),
                                                  it.get("title")) for it in items) or "열린 항목 없음"
        try:
            for part in split_text(text):
                self.tg.send_message(chat_id, part)
        except TelegramError as e:
            log.warning("query reply failed: %s", e)

    # ---------- Phase 2: outbox ----------
    def send_outbox(self, max_retry_wait=300):
        rows = self.conn.execute("SELECT * FROM outbox_notifications WHERE state='pending' ORDER BY id").fetchall()
        sent = 0
        for r in rows:
            parts = split_text(r["text"])
            done = int(db.get_state(self.conn, "outbox_part:%d" % r["id"], "0"))
            try:
                while done < len(parts):
                    try:
                        self.tg.send_message(r["chat_id"], parts[done])
                    except TelegramError as e:
                        if e.status == 429:
                            self.sleep(min(int(e.retry_after or 1), max_retry_wait))
                            continue
                        raise
                    done += 1
                    db.set_state(self.conn, "outbox_part:%d" % r["id"], done)
            except TelegramError as e:
                self.conn.execute("UPDATE outbox_notifications SET attempts=attempts+1,last_error=? WHERE id=?",
                                  (str(e)[:300], r["id"]))
                continue
            self.conn.execute("UPDATE outbox_notifications SET state='sent', sent_at=? WHERE id=?",
                              (self.now(), r["id"]))
            self.conn.execute("DELETE FROM bridge_state WHERE key=?", ("outbox_part:%d" % r["id"],))
            sent += 1
        return sent

    # ---------- Phase 2: item watcher (read only) ----------
    def watch_items_once(self):
        try:
            items = self.orca.list_items(include_closed=True)
        except OrcaUnavailable:
            return 0
        first_run = db.get_state(self.conn, "watcher_seeded") is None
        queued = 0
        for it in items:
            num, ver, st = it.get("number"), it.get("version"), it.get("status")
            if num is None or ver is None:
                continue
            prev = self.conn.execute("SELECT version FROM item_versions WHERE number=?", (num,)).fetchone()
            self.conn.execute("INSERT INTO item_versions(number,version,status) VALUES(?,?,?) "
                              "ON CONFLICT(number) DO UPDATE SET version=excluded.version,status=excluded.status",
                              (num, ver, st))
            if first_run or (prev and prev["version"] == ver):
                continue  # seed silently; unchanged
            kind = {"needs_you": "needs_you", "done": "done"}.get(st, "update")
            text = "[%s] #%s %s" % (STATUS_KO.get(st, st), num, it.get("title") or "")
            q = it.get("question") or {}
            if st == "needs_you" and q.get("text"):
                text += "\n\n" + q["text"]
            elif st == "done" and it.get("closeNote"):
                text += "\n\n" + str(it["closeNote"])
            if db.enqueue_notification(self.conn, "item:%s:v%s" % (num, ver), self.cfg.command_chat_id,
                                       kind, redact_message(text)):
                queued += 1
        db.set_state(self.conn, "watcher_seeded", "1")
        return queued

    # ---------- main loop ----------
    def run_forever(self):
        last_watch = 0.0
        while True:
            try:
                self.poll_once()
            except TelegramError as e:
                self.sleep(min(int(e.retry_after or 5), 300))
            except OSError as e:
                log.warning("poll error: %s", e)
                self.sleep(5)
            self.flush_commands()
            self.flush_pickle()
            if self.now() - last_watch >= self.cfg.watch_interval:
                self.watch_items_once()
                last_watch = self.now()
            self.send_outbox()
