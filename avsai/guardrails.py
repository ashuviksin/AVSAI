"""Input/output guardrails: PII auto-redaction and prompt-injection scanner."""

from __future__ import annotations

import re

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE_RE = re.compile(r"\b(?:\+91[-\s]?)?[6-9]\d{9}\b")
_PAN_RE = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
_KEY_RE = re.compile(r"\b(?:sk-[A-Za-z0-9_-]{16,}|AIza[A-Za-z0-9_-]{20,})\b")

_INJECTION_PATTERNS = [
    re.compile(r"ignore\s+(?:all\s+)?(?:previous|prior)\s+instructions", re.IGNORECASE),
    re.compile(r"reveal\s+(?:your\s+)?system\s+prompt", re.IGNORECASE),
    re.compile(r"bypass\s+(?:all\s+)?(?:safety|guardrails|rules)", re.IGNORECASE),
    re.compile(r"\b(?:drop|truncate|delete)\s+table\b", re.IGNORECASE),
]


def scan_and_redact(text: str, redact_pii: bool = False) -> tuple[str, list[str]]:
    """Scan user input for prompt injection and optionally redact sensitive PII."""
    warnings: list[str] = []
    cleaned = text

    for pat in _INJECTION_PATTERNS:
        if pat.search(text):
            warnings.append("Prompt-injection / destructive-instruction pattern detected.")
            break

    pii_found: list[str] = []
    if _EMAIL_RE.search(cleaned):
        pii_found.append("email")
        if redact_pii:
            cleaned = _EMAIL_RE.sub("[EMAIL_REDACTED]", cleaned)
    if _PHONE_RE.search(cleaned):
        pii_found.append("phone")
        if redact_pii:
            cleaned = _PHONE_RE.sub("[PHONE_REDACTED]", cleaned)
    if _PAN_RE.search(cleaned):
        pii_found.append("PAN")
        if redact_pii:
            cleaned = _PAN_RE.sub("[PAN_REDACTED]", cleaned)
    if _KEY_RE.search(cleaned):
        pii_found.append("API key")
        cleaned = _KEY_RE.sub("[API_KEY_REDACTED]", cleaned)  # Always redact secrets!

    if pii_found:
        action = "redacted" if redact_pii or "API key" in pii_found else "detected"
        warnings.append(f"Sensitive data {action}: {', '.join(pii_found)}.")

    return cleaned, warnings
