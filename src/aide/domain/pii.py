"""Value-based PII detection shared by the connector and profiling masking layers.

Column-name hints alone miss PII stored in free-text or unexpected columns (audit F-L7), so
every text value is also scanned for emails, IBANs and international phone numbers.
"""

from __future__ import annotations

import re

SENSITIVE_NAME_HINTS: tuple[str, ...] = (
    "NAME",
    "EMAIL",
    "PHONE",
    "FIRST_NAME",
    "LAST_NAME",
    "FULL_NAME",
    "CONTACT",
    "ADDRESS",
    "IBAN",
    "TAX_ID",
    "SSN",
    "PASSPORT",
    "BIRTH",
)

_EMAIL_IN_TEXT_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+)\b")
_IBAN_IN_TEXT_RE = re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,3})?\b")
# A leading "+" is required so dates, timestamps and plain numeric ids never match.
_PHONE_IN_TEXT_RE = re.compile(r"(?<![\w+])\+\d{1,3}(?:[ -]?\(?\d{1,4}\)?){2,5}(?!\w)")


def name_is_sensitive(name: str) -> bool:
    upper = name.upper()
    return any(hint in upper for hint in SENSITIVE_NAME_HINTS)


def redact_pii_text(text: str) -> str:
    """Mask emails, IBANs and phone numbers inside ``text``. Other text is unchanged."""
    text = _EMAIL_IN_TEXT_RE.sub(lambda match: f"***@{match.group(1)}", text)
    text = _IBAN_IN_TEXT_RE.sub("***", text)
    return _PHONE_IN_TEXT_RE.sub("***", text)


__all__ = ["SENSITIVE_NAME_HINTS", "name_is_sensitive", "redact_pii_text"]
