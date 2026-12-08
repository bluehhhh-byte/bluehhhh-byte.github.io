"""Minimal Telegram Bot API client over urllib. Transport is injectable for tests."""
import json
import logging
import urllib.error
import urllib.request

log = logging.getLogger("tgbridge.telegram")
API = "https://api.telegram.org/bot%s/%s"


class TelegramError(Exception):
    def __init__(self, status, description, retry_after=None):
        super().__init__("telegram %s: %s" % (status, description))
        self.status, self.retry_after = status, retry_after


def urllib_transport(url, payload, timeout):
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            body = json.loads(e.read().decode("utf-8"))
        except Exception:
            body = {"ok": False, "description": "http %s" % e.code}
        return e.code, body


class TelegramClient:
    def __init__(self, token_provider, transport=urllib_transport):
        self._tp, self._transport = token_provider, transport

    def call(self, method, payload, timeout=40):
        url = API % (self._tp.get_token(), method)  # token only in URL, never logged
        status, body = self._transport(url, payload, timeout)
        if status == 200 and body.get("ok"):
            return body.get("result")
        params = body.get("parameters") or {}
        raise TelegramError(status, body.get("description", ""), params.get("retry_after"))

    def get_updates(self, offset, timeout):
        return self.call("getUpdates", {"offset": offset, "timeout": timeout,
                                        "allowed_updates": ["message"]}, timeout=timeout + 10)

    def send_message(self, chat_id, text, reply_to=None):
        p = {"chat_id": chat_id, "text": text, "disable_web_page_preview": True}
        if reply_to:
            p["reply_to_message_id"] = reply_to
        return self.call("sendMessage", p)

    def react(self, chat_id, message_id, emoji="👍"):
        return self.call("setMessageReaction", {"chat_id": chat_id, "message_id": message_id,
                                                "reaction": [{"type": "emoji", "emoji": emoji}]})


def split_text(text, limit=4096):
    """Split on line boundaries where possible; never exceed limit (UTF-16 safe enough for BMP)."""
    chunks, cur = [], ""
    for line in text.splitlines(keepends=True):
        while len(line) > limit:
            if cur:
                chunks.append(cur)
                cur = ""
            chunks.append(line[:limit])
            line = line[limit:]
        if len(cur) + len(line) > limit:
            chunks.append(cur)
            cur = ""
        cur += line
    if cur or not chunks:
        chunks.append(cur)
    return chunks
