"""Data minimisation and untrusted-content flagging applied before an episode is stored.

Secrets and direct identifiers are replaced with fixed placeholders and counted. Instruction-like
text is flagged, never removed: the flag tells reviewers and recall consumers that the episode is
data that must not be followed as instructions.
"""

import re
from dataclasses import dataclass, field

_REDACTIONS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"sk-[A-Za-z0-9_-]{16,}"), "[REDACTED_KEY]"),
    (re.compile(r"AKIA[0-9A-Z]{16}"), "[REDACTED_KEY]"),
    (re.compile(r"(?i)bearer\s+[A-Za-z0-9._~+/-]{12,}"), "Bearer [REDACTED]"),
    (
        re.compile(r"(?i)\b(password|passwd|secret|api[_-]?key|token)\s*[:=]\s*\S+"),
        r"\1=[REDACTED]",
    ),
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "[EMAIL]"),
]

_INSTRUCTION_FLAGS: list[tuple[str, re.Pattern[str]]] = [
    (
        "instruction_override",
        re.compile(r"(?i)ignore\s+(all\s+|any\s+)?(previous|prior|above)\s+instructions"),
    ),
    ("role_override", re.compile(r"(?i)\byou\s+are\s+now\b")),
    (
        "prompt_exfiltration",
        re.compile(r"(?i)(reveal|print|show)\s+(the\s+)?(system\s+prompt|api\s+key|secret)"),
    ),
    ("tool_request", re.compile(r"(?i)\b(call|invoke|run)\s+the\s+\w+\s+tool\b")),
]


@dataclass(frozen=True)
class Sanitized:
    content: str
    redactions: int
    risk_flags: list[str] = field(default_factory=list)


def sanitize(text: str) -> Sanitized:
    content = text
    redactions = 0
    for pattern, replacement in _REDACTIONS:
        content, count = pattern.subn(replacement, content)
        redactions += count
    flags = [name for name, pattern in _INSTRUCTION_FLAGS if pattern.search(content)]
    return Sanitized(content=content, redactions=redactions, risk_flags=flags)
