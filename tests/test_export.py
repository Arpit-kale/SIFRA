"""Approved learning material exports: Markdown, TXT, JSON (+ PDF/DOCX smoke checks)."""
import json
from datetime import datetime

import pytest

from sifra.export import (
    ExportPayload, NotApprovedError, export_docx, export_json, export_markdown, export_pdf,
    export_txt, file_stem,
)

DOCS = {
    "notes": "# Photosynthesis\n\n## Light reactions\n\n- **ATP** and **NADPH** are produced.",
    "summary": "## Lecture Summary\n\nPlants convert light into sugar.",
    "flashcards": "## Lecture Flashcards\n\n- **Front:** Where does it happen?\n  **Back:** Thylakoid membranes",
    "quizzes": ("## Lecture Quiz\n\n### 1. What is made?\nA) ATP and NADPH\nB) Water\nC) Salt\nD) Sand\n\n"
                "**Correct answer:** A\n**Explanation:** The light reactions make both."),
}


def _payload(approved: bool = True) -> ExportPayload:
    return ExportPayload(dict(DOCS), "Photosynthesis Basics", "photosynthesis.pdf", approved,
                         datetime(2026, 3, 14, 9, 30))


def test_markdown_export_requires_approval_and_includes_every_section():
    with pytest.raises(NotApprovedError):
        export_markdown(_payload(False))
    text = export_markdown(_payload()).decode("utf-8")
    assert text.startswith("# Photosynthesis Basics")
    assert "Reviewed and approved by the teacher" in text
    for heading in ("Structured Lecture Notes", "Lecture Summary", "Lecture Flashcards", "Lecture Quizzes"):
        assert heading in text
    assert "**ATP**" in text          # Markdown keeps formatting


def test_txt_export_is_plain_text_with_titled_sections():
    raw = export_txt(_payload())
    assert isinstance(raw, bytes) and raw.endswith(b"\n")
    text = raw.decode("utf-8")
    assert text.splitlines()[0] == "Photosynthesis Basics"
    assert "Source: photosynthesis.pdf" in text
    assert "STATUS: REVIEWED AND APPROVED BY THE TEACHER" in text.upper()
    assert "STRUCTURED LECTURE NOTES" in text and "LECTURE QUIZZES" in text
    # Plain text strips Markdown markers while keeping the wording.
    assert "**ATP**" not in text and "ATP" in text
    assert "## " not in text and "# Photosynthesis" not in text


def test_json_export_is_structured_with_markdown_and_plain_text():
    payload = json.loads(export_json(_payload()).decode("utf-8"))
    assert payload["schema"] == "sifra-one.learning-material.v1"
    assert payload["topic"] == "Photosynthesis Basics"
    assert payload["source"] == "photosynthesis.pdf"
    assert payload["prepared"] == "2026-03-14"
    assert payload["status"] == "approved" and payload["approved_by_teacher"] is True
    ids = [s["id"] for s in payload["sections"]]
    assert ids == ["notes", "summary", "flashcards", "quizzes"]
    notes = payload["sections"][0]
    assert set(notes) == {"id", "title", "description", "markdown", "text"}
    assert "**ATP**" in notes["markdown"] and "**ATP**" not in notes["text"]
    assert "Photosynthesis" in notes["text"]


def test_all_exports_refuse_unapproved_material():
    bad = _payload(False)
    for exporter in (export_txt, export_json, export_pdf, export_docx):
        with pytest.raises(NotApprovedError):
            exporter(bad)


def test_pdf_and_docx_exports_still_work():
    pdf = export_pdf(_payload())
    assert pdf.startswith(b"%PDF") and len(pdf) > 800
    docx = export_docx(_payload())
    assert docx[:2] == b"PK" and len(docx) > 800


def test_file_stem_is_slugged_and_dated():
    assert file_stem("Photosynthesis: Light & Dark!", datetime(2026, 3, 14)) == \
        "sifra-one-photosynthesis-light-dark-2026-03-14"
