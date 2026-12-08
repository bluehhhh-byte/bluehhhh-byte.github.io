import json

from tgbridge import db
from tgbridge.config import parse_config
from tgbridge.orca_client import OrcaUnavailable
from tgbridge.telegram_api import TelegramError

# Built at runtime so the source never contains a token-shaped literal.
FAKE_TOKEN = "987654" + ":" + "Ab_" * 10
OWNER, STRANGER = 111, 999
CMD_CHAT, LINK_CHAT = 111, -200


def cfg(db_path=":memory:", **over):
    d = {"allowed_user_ids": [OWNER], "allowed_chat_ids": [CMD_CHAT, LINK_CHAT],
         "command_chat_id": CMD_CHAT, "link_chat_id": LINK_CHAT, "db_path": db_path}
    d.update(over)
    return parse_config(d)


class FakeTelegram:
    def __init__(self):
        self.updates, self.sent, self.reactions, self.fail_429 = [], [], [], 0
        self.offsets = []

    def get_updates(self, offset, timeout):
        self.offsets.append(offset)
        return [u for u in self.updates if offset is None or u["update_id"] >= offset]

    def send_message(self, chat_id, text, reply_to=None):
        if self.fail_429:
            self.fail_429 -= 1
            raise TelegramError(429, "Too Many Requests", retry_after=7)
        self.sent.append((chat_id, text))

    def react(self, chat_id, message_id, emoji="👍"):
        self.reactions.append((chat_id, message_id, emoji))


class FakeOrca:
    def __init__(self):
        self.up, self.handoffs, self.items = True, [], []

    def send_handoff(self, text, chat_id, message_id, sender_id):
        if not self.up:
            raise OrcaUnavailable("orca down")
        self.handoffs.append((text, chat_id, message_id, sender_id))

    def list_items(self, include_closed=False):
        if not self.up:
            raise OrcaUnavailable("orca down")
        return json.loads(json.dumps(self.items))


def msg(update_id, chat, user, text, message_id=None, entities=None):
    m = {"message_id": message_id or update_id, "chat": {"id": chat}, "from": {"id": user}, "text": text}
    if entities:
        m["entities"] = entities
    return {"update_id": update_id, "message": m}


def make(db_path=":memory:"):
    from tgbridge.bridge import Bridge
    sleeps = []
    b = Bridge(cfg(db_path), db.connect(db_path), FakeTelegram(), FakeOrca(), sleep=sleeps.append)
    b.sleeps = sleeps
    return b
