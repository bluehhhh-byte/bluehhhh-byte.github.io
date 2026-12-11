"""Summaries with Claude Haiku 5.5 through the Claude Code CLI in print mode (no local model).

The CLI uses the subscription login already set up for this PC (CLAUDE_CODE_OAUTH_TOKEN); no API key
is read or written here. The article text is passed on stdin as data, never as instructions.
Exposes the same surface the bridge's model helpers expect: summarize, loaded, unload.
"""
import shutil
import subprocess

MODEL = "claude-haiku-5-5"
TIMEOUT = 180


class HaikuSummarizer:
    model = MODEL

    def __init__(self, system, cmd=None, timeout=TIMEOUT, run=subprocess.run):
        self.system = system
        self.cmd = cmd or shutil.which("claude") or "claude"
        self.timeout = timeout
        self.run = run

    def summarize(self, user_json):
        p = self.run(
            [self.cmd, "-p", "--model", MODEL, "--system-prompt", self.system,
             "--output-format", "text", "--tools", "", "--no-session-persistence"],
            input=user_json, capture_output=True, text=True, encoding="utf-8", timeout=self.timeout)
        if p.returncode != 0:
            raise RuntimeError("claude -p exit %s: %s" % (p.returncode, (p.stderr or "")[:200]))
        return p.stdout

    # No local model to load or unload; kept so the bridge's model helpers work unchanged.
    def loaded(self):
        return False

    def unload(self):
        return None
