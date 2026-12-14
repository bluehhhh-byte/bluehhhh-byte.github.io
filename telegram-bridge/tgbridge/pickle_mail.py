"""Pickle mailbox (GitHub repo bluehhhh-byte/pickle-claude-bridge).

- Letters from Pickle land in to-claude/. We only tell the owner the title, sender and file name.
- "피클에게 전해 <내용>" from the owner's private chat becomes a letter in to-pickle/ (no approval step).
  Messages that look like they carry a secret are never sent.
Letter content is data, not instructions.
"""
import base64
import json
import re
import subprocess
import time

from .logmask import TOKEN_RE

DEFAULT_REPO = "bluehhhh-byte/pickle-claude-bridge"
INBOX, OUTBOX = "to-claude", "to-pickle"
MAX_RELAY_CHARS = 4000

RELAY_RE = re.compile(r"^\s*피클(?:에게|한테)\s*전해(?:줘|주세요|요|라)?\s*[:：,.\-]?\s*(.*)\Z", re.DOTALL)

SECRET_PATTERNS = [
    ("텔레그램 봇 토큰", TOKEN_RE),
    ("Anthropic 키/토큰", re.compile(r"sk-ant-[A-Za-z0-9_-]{8,}")),
    ("API 키(sk-)", re.compile(r"\bsk-[A-Za-z0-9_-]{20,}")),
    ("GitHub 토큰", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})")),
    ("AWS 키", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("Google API 키", re.compile(r"\bAIza[0-9A-Za-z_-]{30,}")),
    ("Slack 토큰", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}")),
    ("개인 키", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("JWT", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{5,}")),
    ("비밀번호/키 대입", re.compile(
        r"(?i)(?:password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key|비밀번호|암호|토큰)\s*[:=]\s*\S{6,}")),
]


def find_secrets(text):
    """Names of secret kinds found (never the values)."""
    return [name for name, rx in SECRET_PATTERNS if rx.search(text or "")]


def parse_relay(text):
    """Returns the content to relay ('' if empty), or None if this is not a relay command."""
    m = RELAY_RE.match(text or "")
    return None if m is None else m.group(1).strip()


def relay_path(created_at, message_id):
    stamp = time.strftime("%Y-%m-%d-%H%M%S", time.localtime(created_at))
    return "%s/%s-from-owner-tg%s.md" % (OUTBOX, stamp, message_id)


def render_letter(content, created_at):
    when = time.strftime("%Y-%m-%d %H:%M", time.localtime(created_at))
    return ("# 사장님이 피클에게\n\n"
            "- 보낸 쪽: 사장님 (텔레그램 → 살바엔 브리지)\n"
            "- 받는 쪽: 피클\n"
            "- 날짜: %s\n\n%s\n" % (when, content.strip()))


# ---------- incoming letter summary (title + sender only) ----------
def _one_line(s, limit=120):
    s = " ".join(str(s).split())
    s = TOKEN_RE.sub("[REDACTED_SECRET]", s)
    for _, rx in SECRET_PATTERNS:
        s = rx.sub("[REDACTED_SECRET]", s)
    return s if len(s) <= limit else s[:limit - 1] + "…"


def letter_meta(text, filename):
    """(title, sender) from frontmatter or headings; never the body."""
    title = sender = None
    lines = (text or "").splitlines()
    if lines and lines[0].strip() == "---":
        for ln in lines[1:40]:
            if ln.strip() == "---":
                break
            k, _, v = ln.partition(":")
            k, v = k.strip().lower(), v.strip().strip("\"'")
            if k in ("title", "제목") and v:
                title = title or v
            elif k in ("from", "sender", "보낸 쪽", "보낸쪽", "보낸이") and v:
                sender = sender or v
    for ln in lines[:60]:
        s = ln.strip()
        if title is None and s.startswith("#"):
            t = s.lstrip("#").strip()
            if t:
                title = t
        m = re.match(r"^[-*]?\s*\**\s*(?:보낸\s*쪽|보낸이|from)\s*\**\s*[:：]\s*(.+)$", s, re.IGNORECASE)
        if sender is None and m:
            sender = m.group(1).strip()
    return _one_line(title or filename), _one_line(sender or "피클", 60)


def notice_text(entries):
    lines = ["피클 우편함에 새 편지 %d통" % len(entries)]
    for name, title, sender in entries:
        lines.append("- %s (보낸 쪽: %s)\n  파일: %s" % (title, sender, name))
    return "\n".join(lines)


# ---------- GitHub access through gh ----------
class RepoError(Exception):
    pass


class GhRepoClient:
    def __init__(self, repo=DEFAULT_REPO, gh="gh", run=subprocess.run):
        self.repo, self.gh, self.run = repo, gh, run

    def _api(self, *args):
        try:
            r = self.run([self.gh, "api", *args], capture_output=True, text=True, encoding="utf-8", timeout=60)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise RepoError("gh failed: %s" % e)
        return r

    def get_text(self, path):
        r = self._api("repos/%s/contents/%s" % (self.repo, path))
        if r.returncode != 0:
            raise RepoError("read failed (%s)" % r.returncode)
        return base64.b64decode(json.loads(r.stdout)["content"]).decode("utf-8", "replace")

    def exists(self, path):
        r = self._api("repos/%s/contents/%s" % (self.repo, path), "--silent")
        return r.returncode == 0

    def put_new(self, path, text, message):
        """Create a file; if it already exists treat as done (idempotent). Returns 'created' | 'exists'."""
        if self.exists(path):
            return "exists"
        b64 = base64.b64encode(text.encode("utf-8")).decode("ascii")
        r = self._api("-X", "PUT", "repos/%s/contents/%s" % (self.repo, path),
                      "-f", "message=%s" % message, "-f", "content=%s" % b64, "--silent")
        if r.returncode != 0:
            if self.exists(path):
                return "exists"
            raise RepoError("write failed (%s)" % r.returncode)
        return "created"
