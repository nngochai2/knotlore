"""What an uploaded file may be called (#212). A name becomes a path on the
server and part of the document's id (ADR-0044)."""

from __future__ import annotations

import unicodedata

import pytest

from app.uploads.errors import UploadRefused
from app.uploads.names import name_key, safe_name


def test_vietnamese_names_are_kept():
    assert safe_name("Đặc tả thanh toán.docx") == "Đặc tả thanh toán.docx"


def test_accents_sent_apart_from_their_letters_are_joined():
    sent = unicodedata.normalize("NFD", "Đặc tả.docx")

    assert safe_name(sent) == unicodedata.normalize("NFC", "Đặc tả.docx")


# A run on Linux finds "*.docx" only.
def test_the_extension_is_stored_in_lower_case():
    assert safe_name("Spec.DOCX") == "Spec.docx"


@pytest.mark.parametrize(
    "sent",
    [
        "",
        ".docx",
        "..docx",
        "../x.docx",
        "a/b.docx",
        "a\\b.docx",
        "C:x.docx",
        "a\x00.docx",
        "a\nb.docx",
        "a‮xcod.docx",  # reverses how the rest is shown
        "a?.docx",
        "a*.docx",
        'a".docx',
        "a<b.docx",
        "a|b.docx",
        ".hidden.docx",
        "~$Spec.docx",
        "Spec.docx ",
        "Spec.docx.",
        "CON.docx",
        "nul.docx",
        "Com1.notes.docx",
        "LPT9 .docx",
        "Spec.doc",
        "Spec.docm",
        "Spec",
        "a" * 236 + ".docx",
        "ả" * 79 + ".docx",  # 3 bytes each
    ],
)
def test_unsafe_names_are_refused(sent):
    with pytest.raises(UploadRefused):
        safe_name(sent)


def test_a_name_of_240_bytes_is_taken():
    name = "a" * 235 + ".docx"

    assert safe_name(name) == name


def test_the_same_name_ignores_case_and_how_accents_are_stored():
    assert name_key("ĐẶC TẢ.docx") == name_key(unicodedata.normalize("NFD", "đặc tả.DOCX"))
    assert name_key("a.docx") != name_key("b.docx")
