"""Text from a repository as it may be stored or shown (ADR-0048 section 12):
without email addresses or control characters."""

from __future__ import annotations

import re

# `<anything@anything>`, as in a trailer, also where the host has no dot. Then
# bare addresses. Only one `@` may end the first part of either, and the local
# part is bounded (RFC 5321), so a crafted message can't make the search slow.
_BRACKETED = re.compile(r"<[^<>\s@]*@[^<>\s]*>")
_BARE = re.compile(r"[^\s<>()\[\]{},;:\"'@]{1,64}@(?:[\w-]+\.)+[^\W\d_]{2,}")
# All of C0 and C1, but for tab and newline.
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")


def clean_message(text: str, limit: int) -> str:
    # Cut generously first, so a huge message isn't searched, and exactly after,
    # so no half of an address is left.
    text = _CONTROL.sub("", text[: limit * 2].replace("\r\n", "\n"))
    return _BARE.sub("[email]", _BRACKETED.sub("<[email]>", text))[:limit].rstrip()


def clean_line(text: str, limit: int = 1000) -> str:
    """For a name, a subject or a branch: one line."""
    return " ".join(clean_message(text, limit).split())
