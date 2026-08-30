"""PII masking at ingestion (I7) — the 50-point hard gate (DECISIONS.md D6).

Patterns are data; each match becomes a stable salted pseudonym, so raw
personal values never enter pipeline state while outputs stay byte-identical
across runs (salt persists — D6 consequence).
"""
import hashlib
import re
import secrets
from pathlib import Path

# Order matters: specific shapes first, bare 10-digit phones and email last.
# Broadened in I7b after a blind-spot audit (leading-0/landline phones, compact
# Aadhaar, no-space DL, PAN, email). Over-masking is the safe side; under-
# masking is the 50-point gate.
PII_PATTERNS = (
    ("PHONE", re.compile(r"\+91[\s-]?\d{5}[\s-]?\d{5}")),
    ("DL", re.compile(r"\b[A-Z]{2}\d{2}\s?\d{9,11}\b")),
    ("AADHAAR", re.compile(r"\b\d{4}\s\d{4}\s\d{4}\b")),
    ("PAN", re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")),
    ("AADHAAR", re.compile(r"\b\d{12}\b")),
    ("PHONE", re.compile(r"\b0[6-9]\d{8}\b")),
    ("PHONE", re.compile(r"\b0\d{2}[\s-]?\d{6,8}\b")),
    ("PHONE", re.compile(r"\b[6-9]\d{9}\b")),
    ("EMAIL", re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b")),
)

# CSV columns that are PII carriers by name — masked whole, wherever they appear.
PII_COLUMNS = ("name", "phone", "mobile", "contact", "dl_number", "aadhaar",
               "mechanic", "employee")


def _pseudonym(salt, kind, raw):
    digest = hashlib.sha256(f"{salt}:{kind}:{raw}".encode("utf-8")).hexdigest()[:8]
    return f"PII:{kind}:{digest}"


def get_salt(path="state/pii_salt"):
    """Stable salt: create once, reuse forever — pseudonyms must be run-stable (D6)."""
    p = Path(path)
    if p.exists():
        return p.read_text(encoding="utf-8").strip()
    p.parent.mkdir(parents=True, exist_ok=True)
    salt = secrets.token_hex(16)
    p.write_text(salt, encoding="utf-8")
    return salt


def mask_text(text, salt):
    """Replace every PII match in a free-text string with its stable pseudonym."""
    if not text:
        return text
    memo = {}

    def sub(match, kind):
        raw = match.group(0)
        if raw not in memo:
            memo[raw] = _pseudonym(salt, kind, raw)
        return memo[raw]

    for kind, pattern in PII_PATTERNS:
        text = pattern.sub(lambda m, k=kind: sub(m, k), text)
    return text


def find_pii(text):
    """Return (kind, raw) for any raw PII still visible — powers the permanent scan test."""
    hits = []
    if not text:
        return hits
    for kind, pattern in PII_PATTERNS:
        for match in pattern.finditer(text):
            hits.append((kind, match.group(0)))
    return hits


def mask_pii_columns(rows, salt, columns=PII_COLUMNS):
    """Mask whole columns that are known PII carriers (e.g. the driver roster)."""
    return [
        {k: (_pseudonym(salt, f"COL:{k}", v) if k in columns and v else v)
         for k, v in row.items()}
        for row in rows
    ]
