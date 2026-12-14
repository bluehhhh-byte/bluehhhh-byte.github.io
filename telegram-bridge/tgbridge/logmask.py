"""Log masking: hide Telegram bot tokens everywhere."""
import logging
import logging.handlers
import re

TOKEN_RE = re.compile(r"\d+:[A-Za-z0-9_-]{20,}")
REDACTED = "[REDACTED_SECRET]"


def mask(text):
    return TOKEN_RE.sub(REDACTED, str(text))


class MaskingFilter(logging.Filter):
    def filter(self, record):
        record.msg = mask(record.getMessage())
        record.args = ()
        return True


class MaskingFormatter(logging.Formatter):
    """Masks after formatting too, so exception tracebacks are covered."""

    def format(self, record):
        return mask(super().format(record))


def setup_logging(log_path=None, level=logging.INFO):
    root = logging.getLogger("tgbridge")
    root.setLevel(level)
    root.handlers.clear()
    handlers = [logging.StreamHandler()]
    if log_path:
        # Rotation in-process: 5 MB x 5 files (bridge.log.1 ... .5).
        handlers.append(logging.handlers.RotatingFileHandler(log_path, maxBytes=5 * 1024 * 1024,
                                                             backupCount=5, encoding="utf-8"))
    for h in handlers:
        h.addFilter(MaskingFilter())
        h.setFormatter(MaskingFormatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
        root.addHandler(h)
    return root
