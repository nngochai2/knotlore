"""Text from a repository as it may be stored or shown (ADR-0048 section 12):
without email addresses or control characters."""

from __future__ import annotations

import re

# The first part of an address, quoted or not. The bounds (RFC 5321 allows 64)
# and only one `@` able to end it keep a crafted message from making the search
# slow.
_QUOTED = r'"(?:\\.|[^"\\\n]){0,64}"'
_UNQUOTED = r'[^\s<>()\[\],;:"@]{1,64}'
# A name ending in a top-level domain, or an address in brackets.
_HOST = r"(?:(?:[\w-]+\.)+[^\W\d_]{2,}|\[[\w.:]{1,64}\])"

# `<anything@anything>`, as in a trailer, also where the host has no dot. Then
# bare addresses.
_BRACKETED = re.compile(rf"<(?:{_QUOTED}|[^<>\s@]*)@[^<>\s]*>")
_BARE = re.compile(rf"(?:{_QUOTED}|{_UNQUOTED})@{_HOST}")
# All of C0 and C1, but for tab and newline.
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")


def clean_message(text: str, limit: int) -> str:
    # Addresses are replaced in all of it, and the cut made after: a cut made
    # before could leave half of one.
    text = _CONTROL.sub("", text.replace("\r\n", "\n"))
    return _BARE.sub("[email]", _BRACKETED.sub("<[email]>", text))[:limit].rstrip()


def clean_line(text: str, limit: int = 1000) -> str:
    """For a name, a subject or a branch: one line."""
    return " ".join(clean_message(text, limit).split())
