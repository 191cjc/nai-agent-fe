"""Tag filter patterns for accepting training-word change requests.

A pattern names one whole tag. Matching is case-insensitive, treats ``_`` as a space and
collapses whitespace on both sides; ``*`` matches any run of characters (including none).
No other syntax exists: ``?``, ``[`` and every other character are literal. The browser
module ``apps/web/src/tag-filter.ts`` implements the same rules; both are tested against
``apps/web/src/test-fixtures/tag-filter-cases.json``.
"""

import unicodedata
from collections.abc import Callable, Iterable

MAX_PATTERN_LENGTH = 100
MAX_PATTERNS = 500


def normalize_tag(text: str) -> str:
    """Comparison form: lower case, ``_`` as space, whitespace collapsed and trimmed."""
    return " ".join(text.replace("_", " ").lower().split())


def clean_pattern(value: str) -> str:
    """Validate one pattern and return its stored spelling (trimmed, whitespace-collapsed)."""
    text = " ".join(value.split())
    if any(unicodedata.category(char) in ("Cc", "Cf", "Cs", "Co", "Cn") for char in text):
        raise ValueError("Pattern contains control characters")
    if len(text) > MAX_PATTERN_LENGTH:
        raise ValueError(f"Pattern is longer than {MAX_PATTERN_LENGTH} characters")
    if "," in text or "，" in text:
        raise ValueError("A pattern cannot contain commas")
    if not normalize_tag(text).replace("*", "").strip():
        raise ValueError("A pattern needs text besides * (it would filter every tag)")
    return text


def clean_patterns(values: Iterable[str]) -> list[str]:
    """Validate a list; duplicates (same comparison form) keep the first spelling."""
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        text = clean_pattern(value)
        key = normalize_tag(text)
        if key not in seen:
            seen.add(key)
            result.append(text)
    if len(result) > MAX_PATTERNS:
        raise ValueError(f"At most {MAX_PATTERNS} patterns are allowed")
    return result


def _matches(parts: list[str], tag: str) -> bool:
    if len(parts) == 1:
        return tag == parts[0]
    first, last = parts[0], parts[-1]
    if len(tag) < len(first) + len(last) or not tag.startswith(first) or not tag.endswith(last):
        return False
    position, end = len(first), len(tag) - len(last)
    for part in parts[1:-1]:
        found = tag.find(part, position, end)
        if found < 0:
            return False
        position = found + len(part)
    return True


def compile_filter(patterns: Iterable[str]) -> Callable[[str], bool]:
    """Return ``matches(tag)`` for the union of ``patterns``."""
    exact: set[str] = set()
    wildcard: list[list[str]] = []
    for pattern in patterns:
        text = normalize_tag(pattern)
        if "*" in text:
            wildcard.append(text.split("*"))
        elif text:
            exact.add(text)

    def matches(tag: str) -> bool:
        text = normalize_tag(tag)
        return text in exact or any(_matches(parts, text) for parts in wildcard)

    return matches
