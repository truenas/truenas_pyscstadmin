"""
Redaction of iSCSI CHAP credentials from log output.
"""

import re

CHAP_ATTRIBUTE = re.compile(r"(?:Incoming|Outgoing)User")
CHAP_TEXT = re.compile(r"((?:Incoming|Outgoing)User\d*)(?=\D).*", re.DOTALL)
REDACTED = "**REDACTED**"


def redact_text(text: str) -> str:
    """Hide whatever follows a CHAP attribute name in a command, path or attribute name."""
    return CHAP_TEXT.sub(rf"\1 {REDACTED}", text)


def redact_value(attr_name: str, value: str | None) -> str | None:
    """Hide the value of a CHAP attribute, given its name or sysfs path."""
    return REDACTED if value and CHAP_ATTRIBUTE.search(attr_name) else value
