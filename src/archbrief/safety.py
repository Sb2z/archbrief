"""Keep secrets out of the overview.

The overview only ever shows names (variables, routes, tables, tasks), never the value of a configuration or
credential. Any string taken from the analysed code goes through :func:`redact` before it is printed: tokens
that look like keys, passwords or credentials in URLs are replaced by ``[redacted]``.
"""

from __future__ import annotations

import math
import re
from collections import Counter

__all__ = ["looks_secret", "redact"]

_KNOWN_PREFIXES = re.compile(
    r"^(?:sk|pk|rk)[-_](?:live|test|proj|ant)?[-_]?[A-Za-z0-9]|^(?:ghp|gho|ghu|ghs|ghr|github_pat)_|^AKIA[0-9A-Z]{8}"
    r"|^AIza[0-9A-Za-z_-]{10}|^xox[abposr]-|^glpat-|^hf_[A-Za-z0-9]{10}|^npm_[A-Za-z0-9]{10}|^eyJ[A-Za-z0-9_-]{10,}\."
)
_PEM = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")
_URL_CREDENTIALS = re.compile(r"(\b[a-z][a-z0-9+.-]*://)([^/\s:@]+):([^/\s@]+)@", re.I)
_TOKEN = re.compile(r"[A-Za-z0-9_\-+=.]{20,}")


def _entropy(s: str) -> float:
    counts = Counter(s)
    n = len(s)
    return -sum(c / n * math.log2(c / n) for c in counts.values())


def looks_secret(token: str) -> bool:
    """True for a single token that looks like a key, a token or a password."""
    if _KNOWN_PREFIXES.search(token) or _PEM.search(token):
        return True
    if len(token) < 20 or not _TOKEN.fullmatch(token):
        return False
    classes = sum(
        (
            any(c.islower() for c in token),
            any(c.isupper() for c in token),
            any(c.isdigit() for c in token),
        )
    )
    return classes >= 2 and any(c.isdigit() for c in token) and _entropy(token) >= 3.5


def redact(text: str) -> str:
    """``text`` with anything secret-looking replaced by ``[redacted]``."""
    if not text:
        return text
    if _PEM.search(text):
        return "[redacted]"
    text = _URL_CREDENTIALS.sub(r"\1[redacted]@", text)
    return _TOKEN.sub(lambda m: "[redacted]" if looks_secret(m.group(0)) else m.group(0), text)
