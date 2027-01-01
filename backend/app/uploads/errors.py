"""Why an uploaded file, or a change to the uploaded ones, was refused."""

from __future__ import annotations


class UploadRefused(Exception):
    """`message` is read on other machines: it names files, never a path on the
    server. `status` is the HTTP status the API answers with."""

    def __init__(self, message: str, status: int = 422) -> None:
        super().__init__(message)
        self.status = status
