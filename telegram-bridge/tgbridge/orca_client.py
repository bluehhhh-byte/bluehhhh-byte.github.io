"""Orca CLI wrapper. Runner is injectable for tests."""
import json
import os
import subprocess
import tempfile


class OrcaUnavailable(Exception):
    pass


def subprocess_runner(args, timeout=60):
    try:
        p = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise OrcaUnavailable(str(e))
    if p.returncode != 0:
        raise OrcaUnavailable("exit %s: %s" % (p.returncode, (p.stderr or p.stdout)[:500]))
    return p.stdout


def make_sender_finder(cmd="orca", runner=subprocess_runner):
    """Return a callable giving the handle of a live, writable Orca terminal (looked up fresh each
    time: handles change when Orca restarts). Env ORCA_TERMINAL_HANDLE wins if set."""
    def find():
        h = os.environ.get("ORCA_TERMINAL_HANDLE")
        if h:
            return h
        try:
            terms = json.loads(runner([cmd, "terminal", "list", "--json"]))["result"]["terminals"]
        except (ValueError, KeyError, TypeError, OrcaUnavailable):
            return None
        for t in terms:
            if t.get("connected") and t.get("writable") and t.get("handle"):
                return t["handle"]
        return None
    return find

BOUNDARY_START = "----- BEGIN TELEGRAM INPUT (untrusted user text, from owner's Telegram) -----"
BOUNDARY_END = "----- END TELEGRAM INPUT -----"


def wrap_body(text, chat_id, message_id, sender_id):
    return ("Telegram 작업 지시 (chat %s, message %s, sender %s).\n"
            "아래 경계 안은 텔레그램에서 들어온 원문입니다. 결과는 Orca 항목에 남기면 "
            "텔레그램 브리지가 사장님께 알립니다.\n\n%s\n%s\n%s\n"
            % (chat_id, message_id, sender_id, BOUNDARY_START, text, BOUNDARY_END))


class OrcaClient:
    def __init__(self, bot_name, cmd="orca", runner=subprocess_runner, sender_handle=None):
        # sender_handle: optional callable returning an Orca terminal handle for --from.
        # The bridge runs outside any Orca terminal (scheduled task), so orchestration send
        # needs an explicit sender or it fails with no_active_sender_terminal.
        self.bot_name, self.cmd, self.run, self.sender_handle = bot_name, cmd, runner, sender_handle

    def send_handoff(self, text, chat_id, message_id, sender_id):
        subject = "텔레그램 지시: " + " ".join(text.split())[:60]
        fd, path = tempfile.mkstemp(prefix="tg-handoff-", suffix=".txt")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(wrap_body(text, chat_id, message_id, sender_id))
            args = [self.cmd, "orchestration", "send", "--to", "bot:" + self.bot_name,
                    "--chat", "new", "--type", "handoff", "--subject", subject,
                    "--body-file", path, "--json"]
            handle = self.sender_handle() if self.sender_handle else None
            if handle:
                args[3:3] = ["--from", handle]
            return self.run(args)
        finally:
            try:
                os.remove(path)
            except OSError:
                pass

    def list_items(self, include_closed=False):
        args = [self.cmd, "bot", "item", "list", "--bot", self.bot_name, "--json", "--limit", "50"]
        if include_closed:
            args.insert(-2, "--all")
        out = self.run(args)
        try:
            return json.loads(out)["result"]["items"]
        except (ValueError, KeyError, TypeError) as e:
            raise OrcaUnavailable("bad item list output: %s" % e)
