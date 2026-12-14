"""Value-based PII detection shared by the connector and profiling masking layers.

Column-name hints alone miss PII stored in free-text or unexpected columns (audit F-L7), so
every text value is also scanned for emails, IBANs and phone numbers, including text inside
bytes, dicts and lists.
"""

from __future__ import annotations

import re
from typing import Any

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
# Any case, compact or spaced in groups of four. A match is only masked when it passes the
# ISO 13616 mod-97 check, so words and codes that merely look like an IBAN stay readable.
_IBAN_IN_TEXT_RE = re.compile(
    r"\b[A-Za-z]{2}\d{2}(?: ?[A-Za-z0-9]{4}){2,7}(?: ?[A-Za-z0-9]{1,3})?\b"
)
# Phone shapes, international first. None of them matches ISO dates, timestamps, amounts
# or ids like INV-000123.
_PHONE_IN_TEXT_RES = (
    # International: +44 20 7946 0958, +1 (555) 010-4477.
    re.compile(r"(?<![\w+])\+\d{1,3}(?:[ -]?\(?\d{1,4}\)?){2,5}(?!\w)"),
    # International with a 00 prefix, separated groups: 0044 20 7946 0958,
    # 0049 176 12345678, 0049 17612345678.
    re.compile(r"(?<![\w+-])00\d{1,3}(?:[ -]\(?\d{1,12}\)?){1,5}(?![\w-])"),
    # North American: (555) 010-4477, 555-010-4477, 555.010.4477.
    re.compile(r"(?<![\w-])(?:\(\d{3}\) ?|\d{3}[ .-])\d{3}[ .-]\d{4}(?![\w-])"),
    # National with a trunk 0: 020 7946 0958, 030-1234-5678, and German numbers that keep
    # the subscriber number in one group, 0176 12345678 (at least 9 digits, so a
    # dd-mm-yyyy date never matches, and a time after it, 05-06-2026 10:00, is not glued on).
    re.compile(r"(?<![\w-])\(?0\d{1,4}\)?(?:[ -]\d{2,8}){1,4}(?![\w-]|:\d)"),
)
_MIN_NATIONAL_PHONE_DIGITS = 9


def name_is_sensitive(name: str) -> bool:
    upper = name.upper()
    return any(hint in upper for hint in SENSITIVE_NAME_HINTS)


def iban_checksum_ok(candidate: str) -> bool:
    compact = candidate.replace(" ", "").upper()
    if not 15 <= len(compact) <= 34 or not compact.isalnum():
        return False
    rearranged = compact[4:] + compact[:4]
    return int("".join(str(int(char, 36)) for char in rearranged)) % 97 == 1


def _mask_iban(match: re.Match[str]) -> str:
    return "***" if iban_checksum_ok(match.group(0)) else match.group(0)


def _mask_phone(match: re.Match[str]) -> str:
    digits = sum(char.isdigit() for char in match.group(0))
    return "***" if digits >= _MIN_NATIONAL_PHONE_DIGITS else match.group(0)


def redact_pii_text(text: str) -> str:
    """Mask emails, IBANs and phone numbers inside ``text``. Other text is unchanged."""
    text = _EMAIL_IN_TEXT_RE.sub(lambda match: f"***@{match.group(1)}", text)
    text = _IBAN_IN_TEXT_RE.sub(_mask_iban, text)
    international, *national = _PHONE_IN_TEXT_RES
    text = international.sub("***", text)
    for pattern in national:
        text = pattern.sub(_mask_phone, text)
    return text


def redact_pii_value(value: Any) -> Any:
    """Value-based masking for one cell of a column whose name does not look sensitive.

    Text is redacted with :func:`redact_pii_text`; bytes are decoded first. Dicts and
    lists are walked, and a nested key whose name looks sensitive is masked whole.
    Other values are returned unchanged.
    """
    if isinstance(value, str):
        return redact_pii_text(value)
    if isinstance(value, bytes | bytearray):
        return redact_pii_text(bytes(value).decode("utf-8", errors="replace"))
    if isinstance(value, dict):
        return {
            key: "***"
            if value_item is not None and name_is_sensitive(str(key))
            else redact_pii_value(value_item)
            for key, value_item in value.items()
        }
    if isinstance(value, list | tuple):
        return type(value)(redact_pii_value(item) for item in value)
    return value


__all__ = [
    "SENSITIVE_NAME_HINTS",
    "iban_checksum_ok",
    "name_is_sensitive",
    "redact_pii_text",
    "redact_pii_value",
]
