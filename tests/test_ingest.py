"""Unit tests for source ingestion helpers (URL, text documents, PDF + OCR error guidance)."""
import importlib.util
import io
import os
import sys

import pytest

from sifra import ingest
from sifra.ingest import (
    SourceError,
    extract_article_from_html,
    extract_pdf,
    normalize_url,
    read_text_document,
)


def _has_module(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def _scanned_pdf_bytes(lines: list[str]) -> bytes:
    """An image-only PDF (no text layer) that only OCR can read."""
    from PIL import Image, ImageDraw, ImageFont

    font_candidates = (
        r"C:\Windows\Fonts\arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
    )
    font_path = next((p for p in font_candidates if os.path.isfile(p)), None)
    if not font_path:
        pytest.skip("No TrueType font available to render an OCR test page.")
    font = ImageFont.truetype(font_path, 44)
    pages = []
    for line in lines:
        img = Image.new("RGB", (1800, 500), "white")
        ImageDraw.Draw(img).text((60, 180), line, fill="black", font=font)
        pages.append(img)
    buf = io.BytesIO()
    pages[0].save(buf, format="PDF", save_all=True, append_images=pages[1:], resolution=150)
    return buf.getvalue()


def _pdf_bytes(pages_text):
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    for text in pages_text:
        if text:
            c.drawString(72, 760, text)
        c.showPage()
    c.save()
    return buf.getvalue()


def test_normalize_url_adds_scheme_and_rejects_invalid():
    assert normalize_url("example.com/a") == "https://example.com/a"
    assert normalize_url(" http://example.com ") == "http://example.com"
    with pytest.raises(SourceError, match="Enter a web page URL"):
        normalize_url("   ")
    with pytest.raises(SourceError, match="Only http"):
        normalize_url("ftp://example.com/file.txt")
    with pytest.raises(SourceError, match="valid web address"):
        normalize_url("not a url")


def test_extract_article_strips_navigation_ads_scripts_and_footer():
    body_a = ("Plants convert light energy into chemical energy during photosynthesis, and chlorophyll "
              "inside the chloroplast absorbs that light for the light reactions.")
    body_b = ("The light reactions produce ATP and NADPH, which the Calvin cycle then uses to fix carbon "
              "dioxide into sugar. Oxygen is released as a by-product of splitting water.")
    html = f"""<html><head><title>Photosynthesis 101 | Example</title>
    <script>var tracker = 'TRACKER_SCRIPT';</script><style>.ad {{ display:none }}</style></head>
    <body><nav>HOME | NAV MENU</nav><div class="ad-banner">ADVERTISEMENT buy now</div>
    <article><h1>Photosynthesis 101</h1><p>{body_a}</p><p>{body_b}</p>
    <div class="share-buttons">Share on Facebook</div></article>
    <footer>Copyright Example</footer></body></html>"""
    title, body = extract_article_from_html(html, "https://example.com/p")
    assert "Photosynthesis 101" in title
    low = body.lower()
    assert "plants convert light energy" in low and "calvin cycle" in low
    assert "tracker_script" not in low and "nav menu" not in low
    assert "advertisement" not in low and "share on facebook" not in low
    assert "copyright" not in low


def test_extract_article_handles_empty_and_falls_back_without_article_tags():
    assert extract_article_from_html("") == ("", "")
    paragraphs = "".join(
        f"<p>Paragraph {i}: chlorophyll inside the chloroplast absorbs light energy and drives the "
        f"light reactions that make ATP and NADPH for the Calvin cycle.</p>" for i in range(4))
    title, body = extract_article_from_html(f"<html><head><title>Fallback Title</title></head>"
                                            f"<body><div class='content'>{paragraphs}</div></body></html>")
    assert title == "Fallback Title"
    assert body.lower().count("calvin cycle") >= 4


def test_read_text_document_decodes_and_rejects_bad_files():
    assert read_text_document(b"hello world", "a.txt") == "hello world"
    assert "café" in read_text_document("café notes".encode("cp1252"), "a.md")
    assert "hello" in read_text_document("hello".encode("utf-16"), "a.txt")
    with pytest.raises(SourceError, match="empty"):
        read_text_document(b"", "a.txt")
    with pytest.raises(SourceError, match="empty"):
        read_text_document(b"   \n", "a.txt")
    with pytest.raises(SourceError, match=r"\.txt or \.md"):
        read_text_document(b"hello", "a.pdf")
    with pytest.raises(SourceError, match="MB"):
        read_text_document(b"x" * (6 * 1024 * 1024), "big.txt")


def test_extract_pdf_digital_text_in_page_order():
    data = _pdf_bytes(["Photosynthesis chapter one: chlorophyll absorbs light energy in the chloroplast.",
                       "Calvin cycle chapter two: carbon dioxide is fixed into sugar using ATP and NADPH."])
    ext = extract_pdf(data, "bio.pdf")
    assert ext.pages == 2 and ext.total_pages == 2 and ext.method == "text" and ext.ocr_pages == 0
    assert ext.raw_text.index("chapter one") < ext.raw_text.index("chapter two")
    assert not ext.warnings


def test_extract_pdf_corrupt_empty_and_page_limit():
    with pytest.raises(SourceError, match="empty"):
        extract_pdf(b"")
    with pytest.raises(SourceError, match="corrupted|not a valid PDF"):
        extract_pdf(b"%PDF-1.4 not really a pdf")
    data = _pdf_bytes(["Photosynthesis chapter one: chlorophyll absorbs light energy in the chloroplast.",
                       "Calvin cycle chapter two: carbon dioxide is fixed into sugar using ATP and NADPH."])
    ext = extract_pdf(data, "bio.pdf", max_pages=1)
    assert ext.pages == 1 and ext.total_pages == 2 and ext.truncated
    assert any("first 1 of 2 pages" in w for w in ext.warnings)
    assert "chapter two" not in ext.raw_text
    with pytest.raises(SourceError, match="larger than"):
        extract_pdf(data, "bio.pdf", max_mb=0)


def test_extract_pdf_falls_back_to_pypdf_when_pymupdf_fails(monkeypatch):
    """PyMuPDF is tried first; if it is unavailable or errors, pypdf still extracts the pages."""
    import types

    data = _pdf_bytes(["Photosynthesis chapter one: chlorophyll absorbs light energy in the chloroplast.",
                       "Calvin cycle chapter two: carbon dioxide is fixed into sugar using ATP and NADPH."])

    def broken_open(*_a, **_k):
        raise RuntimeError("simulated PyMuPDF failure")

    broken = types.SimpleNamespace(open=broken_open)
    monkeypatch.setitem(sys.modules, "pymupdf", broken)
    monkeypatch.setitem(sys.modules, "fitz", broken)
    ext = extract_pdf(data, "bio.pdf")
    assert ext.pages == 2 and ext.method == "text"
    assert ext.raw_text.index("chapter one") < ext.raw_text.index("chapter two")


def test_scanned_pdf_without_ocr_dependencies_gives_install_guidance(monkeypatch):
    blank = _pdf_bytes(["", ""])                      # no selectable text → triggers OCR fallback
    monkeypatch.setitem(sys.modules, "pytesseract", None)
    monkeypatch.setitem(sys.modules, "pdf2image", None)
    with pytest.raises(SourceError) as info:
        extract_pdf(blank, "scan.pdf")
    msg = str(info.value)
    assert "OCR" in msg and "pytesseract" in msg and "pdf2image" in msg


# ------------------------------------------------------------------ live dependency tests
# These run against the real libraries listed in requirements.txt (no monkeypatched PDF/URL/OCR
# stubs) so regressions in the actual PyMuPDF / pypdf / trafilatura / Tesseract paths are caught.

def test_real_pymupdf_pdf_works_even_when_pypdf_is_unavailable(monkeypatch):
    """Reproduces the deployed 'pypdf missing' failure: with PyMuPDF installed, PDFs still work."""
    if not (_has_module("pymupdf") or _has_module("fitz")):
        pytest.skip("PyMuPDF is not installed.")
    data = _pdf_bytes(["Photosynthesis chapter one: chlorophyll absorbs light energy in the chloroplast.",
                       "Calvin cycle chapter two: carbon dioxide is fixed into sugar using ATP and NADPH."])
    monkeypatch.setitem(sys.modules, "pypdf", None)      # simulate pypdf not being importable

    def must_not_fall_back(*_a, **_k):
        raise AssertionError("pypdf fallback ran even though PyMuPDF should have handled the PDF")

    monkeypatch.setattr(ingest, "_extract_pdf_with_pypdf", must_not_fall_back)
    ext = extract_pdf(data, "bio.pdf")
    assert ext.pages == 2 and ext.total_pages == 2 and ext.method == "text" and ext.ocr_pages == 0
    assert ext.raw_text.index("chapter one") < ext.raw_text.index("chapter two")
    assert "chlorophyll" in ext.raw_text.lower() and "calvin cycle" in ext.raw_text.lower()


def test_real_pypdf_fallback_extracts_when_pymupdf_is_unavailable(monkeypatch):
    if not _has_module("pypdf"):
        pytest.skip("pypdf is not installed.")
    data = _pdf_bytes(["Photosynthesis chapter one: chlorophyll absorbs light energy in the chloroplast.",
                       "Calvin cycle chapter two: carbon dioxide is fixed into sugar using ATP and NADPH."])
    monkeypatch.setattr(ingest, "_import_pymupdf", lambda: None)
    ext = extract_pdf(data, "bio.pdf")
    assert ext.pages == 2 and ext.method == "text" and ext.ocr_pages == 0
    assert ext.raw_text.index("chapter one") < ext.raw_text.index("chapter two")


def test_no_pdf_reader_at_all_gives_actionable_install_guidance(monkeypatch):
    data = _pdf_bytes(["Some text that cannot be read without a PDF library."])
    monkeypatch.setattr(ingest, "_import_pymupdf", lambda: None)
    monkeypatch.setitem(sys.modules, "pypdf", None)
    with pytest.raises(SourceError) as info:
        extract_pdf(data, "bio.pdf")
    msg = str(info.value)
    assert "requirements.txt" in msg and "PyMuPDF" in msg and "pypdf" in msg


def test_real_trafilatura_extracts_main_article_and_strips_boilerplate(monkeypatch):
    if not _has_module("trafilatura"):
        pytest.skip("trafilatura is not installed.")
    body_a = ("Plants convert light energy into chemical energy during photosynthesis, and chlorophyll "
              "inside the chloroplast absorbs that light for the light reactions.")
    body_b = ("The light reactions produce ATP and NADPH, which the Calvin cycle then uses to fix carbon "
              "dioxide into sugar. Oxygen is released as a by-product of splitting water.")
    body_c = ("Light intensity, carbon dioxide concentration and temperature are the three main limiting "
              "factors that control the overall rate of photosynthesis in green plants.")
    html = f"""<html><head><title>Photosynthesis 101 | Example</title>
    <script>var tracker = 'TRACKER_SCRIPT';</script><style>.ad {{ display:none }}</style></head>
    <body><nav>HOME | NAV MENU</nav><div class="ad-banner">ADVERTISEMENT buy now</div>
    <article><h1>Photosynthesis 101</h1><p>{body_a}</p><p>{body_b}</p><p>{body_c}</p>
    <div class="share-buttons">Share on Facebook</div></article>
    <footer>Copyright Example</footer></body></html>"""

    # Disable the fallback extractors so only the real trafilatura path can produce the body.
    monkeypatch.setattr(ingest, "_html_title_lxml",
                        lambda doc: (_ for _ in ()).throw(RuntimeError("lxml path disabled for test")))

    class _NoBlocksParser(ingest._SimpleArticleParser):
        def handle_starttag(self, tag, attrs):
            return

        def handle_data(self, data):
            return

    monkeypatch.setattr(ingest, "_SimpleArticleParser", _NoBlocksParser)
    title, body = extract_article_from_html(html, "https://example.com/p")
    assert "Photosynthesis 101" in title
    low = body.lower()
    assert "plants convert light energy" in low
    assert "calvin cycle" in low and "limiting factors" in low
    assert "tracker_script" not in low and "nav menu" not in low
    assert "advertisement" not in low and "share on facebook" not in low
    assert "copyright" not in low


def test_real_scanned_pdf_is_ocred_with_tesseract_via_pymupdf_rendering(monkeypatch):
    for mod in ("pytesseract", "PIL"):
        if not _has_module(mod):
            pytest.skip(f"{mod} is not installed.")
    if not (_has_module("pymupdf") or _has_module("fitz")):
        pytest.skip("PyMuPDF is not installed.")
    if not ingest._find_tesseract():
        pytest.skip("Tesseract engine binary is not installed.")
    scan = _scanned_pdf_bytes(["Photosynthesis converts light energy into chemical energy",
                               "Chlorophyll in the chloroplast absorbs light for the reactions"])
    # Make sure the pypdf fallback cannot be the source of any text: this PDF is image-only anyway.
    ext = extract_pdf(scan, "scan.pdf")
    assert ext.method == "ocr" and ext.ocr_pages == 2 and ext.pages == 2
    low = ext.raw_text.lower()
    assert "photosynthesis" in low and "chlorophyll" in low


def test_real_scanned_pdf_is_ocred_via_pdf2image_and_poppler(monkeypatch):
    for mod in ("pytesseract", "pdf2image", "PIL"):
        if not _has_module(mod):
            pytest.skip(f"{mod} is not installed.")
    if not ingest._find_tesseract():
        pytest.skip("Tesseract engine binary is not installed.")
    if not ingest._find_poppler_path():
        pytest.skip("Poppler (pdftoppm) is not installed.")
    scan = _scanned_pdf_bytes(["Photosynthesis converts light energy into chemical energy",
                               "Chlorophyll in the chloroplast absorbs light for the reactions"])
    monkeypatch.setattr(ingest, "_import_pymupdf", lambda: None)   # force pdf2image + Poppler
    ext = extract_pdf(scan, "scan.pdf")
    assert ext.method == "ocr" and ext.ocr_pages == 2
    assert "photosynthesis" in ext.raw_text.lower()
