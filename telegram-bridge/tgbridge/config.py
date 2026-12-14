"""Config file (JSON). Never holds the bot token. Fails closed."""
import json
from dataclasses import dataclass, field
from typing import FrozenSet

from .logmask import TOKEN_RE


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Config:
    allowed_user_ids: FrozenSet[int]
    allowed_chat_ids: FrozenSet[int]
    command_chat_id: int
    link_chat_id: int
    db_path: str
    orca_bot_name: str = "살바엔"
    orca_cmd: str = "orca"
    poll_timeout: int = 30
    watch_interval: int = 30
    credential_target: str = "orca-telegram-bridge"
    log_path: str = ""
    extra: dict = field(default_factory=dict)


def _ids(raw, name):
    if not isinstance(raw, list) or not raw:
        raise ConfigError("%s must be a non-empty list (fail closed)" % name)
    try:
        return frozenset(int(x) for x in raw)
    except (TypeError, ValueError):
        raise ConfigError("%s must contain integer IDs" % name)


def parse_config(data):
    if not isinstance(data, dict):
        raise ConfigError("config must be a JSON object")
    if TOKEN_RE.search(json.dumps(data)):
        raise ConfigError("config must not contain a bot token; use the credential store")
    users = _ids(data.get("allowed_user_ids"), "allowed_user_ids")
    chats = _ids(data.get("allowed_chat_ids"), "allowed_chat_ids")
    for key in ("command_chat_id", "link_chat_id", "db_path"):
        if data.get(key) in (None, ""):
            raise ConfigError("%s is required (fail closed)" % key)
    cmd, link = int(data["command_chat_id"]), int(data["link_chat_id"])
    if cmd == link:
        raise ConfigError("command_chat_id and link_chat_id must differ")
    if cmd not in chats or link not in chats:
        raise ConfigError("command_chat_id and link_chat_id must be in allowed_chat_ids")
    known = {"allowed_user_ids", "allowed_chat_ids", "command_chat_id", "link_chat_id", "db_path",
             "orca_bot_name", "orca_cmd", "poll_timeout", "watch_interval", "credential_target", "log_path"}
    opt = {k: data[k] for k in known - {"allowed_user_ids", "allowed_chat_ids", "command_chat_id",
                                        "link_chat_id", "db_path"} if k in data}
    return Config(users, chats, cmd, link, str(data["db_path"]),
                  extra={k: v for k, v in data.items() if k not in known}, **opt)


def load_config(path):
    with open(path, encoding="utf-8") as f:
        return parse_config(json.load(f))
