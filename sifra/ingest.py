"""Source ingestion: URL article extraction, text documents, and PDF extraction with OCR fallback.

Everything here is Streamlit-free so it can be unit-tested directly.
User-facing failures raise SourceError with a clear, teacher-friendly message.
"""
from __future__ import annotations

import glob
import io
import math
import os
import re
import shutil
import urllib.parse
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Callable

from .config import (
    MAX_SOURCE_CHARS,
    MAX_TEXT_DOC_MB,
    PDF_MAX_MB,
    PDF_MAX_PAGES,
    PDF_OCR_MIN_CHARS_PER_PAGE,
    TEXT_DOC_EXTENSIONS,
    URL_MAX_BYTES,
    URL_TIMEOUT_S,
)
from .textutils import clean_extracted_text


class SourceError(Exception):
    """Teacher-facing ingestion error (invalid URL, blocked page, corrupt PDF, missing OCR...)."""


@dataclass
class UrlArticle:
    url: str
    final_url: str
    title: str
    raw_text: str
    truncated: bool = False
    approx_pages: int = 1
    note: str = ""


@dataclass
class PdfExtraction:
    filename: str
    raw_text: str
    pages: int
    total_pages: int
    ocr_pages: int = 0
    method: str = "text"  # text | ocr
    truncated: bool = False
    warnings: list[str] = field(default_factory=list)


def approx_pages(text: str) -> int:
    words = len((text or "").split())
    return max(1, math.ceil(words / 500)) if words else 1


# ====================================================================== URL ingestion
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36 SifraTeacherCompanion/1.0"
)
_REMOVE_TAGS = {
    "script", "style", "noscript", "template", "svg", "canvas", "iframe", "object", "embed",
    "nav", "header", "footer", "aside", "form", "button", "input", "select", "textarea",
    "dialog", "menu", "figure", "video", "audio",
}
_REMOVE_ATTR_RE = re.compile(
    r"(?:^|[\s_-])(?:cookie|consent|newsletter|subscribe|signup|sign-up|login|advert|ads?|ad-|"
    r"promo|banner|popup|modal|share|social|related|sidebar|menu|nav|breadcrumb|pagination|"
    r"comment|comments|widget|sponsor|paywall|skip-link)(?:$|[\s_-])",
    re.I,
)
_BOILERPLATE_LINES = {
    "share", "share this", "share this article", "share on facebook", "share on twitter",
    "subscribe", "subscribe now", "sign in", "sign up", "log in", "login", "advertisement",
    "sponsored", "read more", "related articles", "related stories", "cookie settings",
    "accept cookies", "manage cookies", "privacy policy", "terms of service", "back to top",
    "skip to content", "menu", "search", "follow us", "newsletter",
}


def normalize_url(url: str) -> str:
    raw = (url or "").strip()
    if not raw:
        raise SourceError("Enter a web page URL first.")
    if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", raw):
        raw = "https://" + raw
    parsed = urllib.parse.urlparse(raw)
    if parsed.scheme.lower() not in ("http", "https"):
        raise SourceError("Only http:// and https:// web links are supported.")
    host = (parsed.hostname or "").strip()
    if not host or ("." not in host and host != "localhost"):
        raise SourceError("That does not look like a valid web address. Check the URL and try again.")
    return raw


def _response_header(resp, name: str) -> str:
    headers = getattr(resp, "headers", None) or {}
    try:
        value = headers.get(name) or headers.get(name.lower()) or ""
    except Exception:
        value = ""
    return str(value)


def fetch_url_article(
    url: str,
    timeout: float = URL_TIMEOUT_S,
    max_bytes: int = URL_MAX_BYTES,
    max_chars: int = MAX_SOURCE_CHARS,
) -> UrlArticle:
    """Fetch a web page and extract its main article text (boilerplate removed)."""
    target = normalize_url(url)
    try:
        import requests
    except Exception as exc:  # pragma: no cover - requirements include requests
        raise SourceError("URL fetching needs the 'requests' package. Install requirements.txt and try again.") from exc

    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,text/plain;q=0.8,*/*;q=0.5",
        "Accept-Language": "en-US,en;q=0.8",
    }
    try:
        resp = requests.get(
            target,
            headers=headers,
            timeout=(min(10, timeout), timeout),
            stream=True,
            allow_redirects=True,
        )
    except requests.Timeout as exc:
        raise SourceError(
            f"The page took too long to respond (timeout after {int(timeout)}s). "
            "Check the link or your connection and try again."
        ) from exc
    except requests.ConnectionError as exc:
        raise SourceError(
            "Could not connect to that web page. Check your internet connection and the URL, then try again."
        ) from exc
    except requests.RequestException as exc:
        raise SourceError(f"The web page could not be fetched: {exc}") from exc

    try:
        status = int(getattr(resp, "status_code", 0) or 0)
        if status in (401, 403):
            raise SourceError(
                f"The page refused access (HTTP {status}). It may be paywalled, login-protected, "
                "or blocking automated readers."
            )
        if status == 404:
            raise SourceError("The page was not found (HTTP 404). Check the URL and try again.")
        if status == 429:
            raise SourceError("The site is rate-limiting requests (HTTP 429). Wait a moment and try again.")
        if status >= 500:
            raise SourceError(f"The website had a server error (HTTP {status}). Try again shortly.")
        if status >= 400:
            raise SourceError(f"The page could not be loaded (HTTP {status}). Check the URL and try again.")

        content_type = _response_header(resp, "Content-Type").lower()
        if content_type and not any(
            t in content_type for t in ("text/html", "application/xhtml", "text/plain", "application/xml", "text/xml")
        ):
            kind = content_type.split(";")[0].strip()
            raise SourceError(
                f"That link returned {kind} instead of a web page. Use the PDF upload for PDF files "
                "or paste the text directly."
            )

        chunks: list[bytes] = []
        total = 0
        truncated_bytes = False
        for chunk in resp.iter_content(chunk_size=64 * 1024):
            if not chunk:
                continue
            if total + len(chunk) > max_bytes:
                chunks.append(chunk[: max_bytes - total])
                total = max_bytes
                truncated_bytes = True
                break
            chunks.append(chunk)
            total += len(chunk)
        raw_bytes = b"".join(chunks)
        final_url = str(getattr(resp, "url", "") or target)
        encoding = getattr(resp, "encoding", None) or getattr(resp, "apparent_encoding", None) or "utf-8"
    finally:
        close = getattr(resp, "close", None)
        if callable(close):
            try:
                close()
            except Exception:
                pass

    if not raw_bytes.strip():
        raise SourceError("The page returned no content (it may be empty or require JavaScript).")
    try:
        html_text = raw_bytes.decode(encoding, errors="replace")
    except Exception:
        html_text = raw_bytes.decode("utf-8", errors="replace")

    title, body = extract_article_from_html(html_text, base_url=final_url)
    if not body.strip() or len(body.split()) < 15:
        raise SourceError(
            "Could not find readable article text on that page. It may be paywalled, JavaScript-only, "
            "or mostly images/video. Try another link or paste the text directly."
        )
    truncated_chars = False
    if len(body) > max_chars:
        body = body[:max_chars].rsplit(" ", 1)[0]
        truncated_chars = True
    notes = []
    if truncated_bytes:
        notes.append(f"Page download was capped at {max_bytes // (1024 * 1024)} MB.")
    if truncated_chars:
        notes.append(f"Article text was capped at {max_chars:,} characters.")
    return UrlArticle(
        url=target,
        final_url=final_url,
        title=title,
        raw_text=body,
        truncated=truncated_bytes or truncated_chars,
        approx_pages=approx_pages(body),
        note=" ".join(notes),
    )


def _clean_block(text: str) -> str:
    text = re.sub(r"[ \t\u00a0]+", " ", text or "")
    text = re.sub(r"\s*\n\s*", " ", text)
    return text.strip()


def _html_title_lxml(doc) -> str:
    for xpath in ("//meta[@property='og:title']/@content", "//title/text()", "//h1//text()"):
        try:
            values = doc.xpath(xpath)
        except Exception:
            values = []
        for value in values:
            value = _clean_block(str(value))
            if value:
                return value[:200]
    return ""


def _blocks_from_element(element) -> list[str]:
    blocks: list[str] = []
    for el in element.iter():
        tag = el.tag.lower() if isinstance(el.tag, str) else ""
        if tag in {"h1", "h2", "h3", "h4"}:
            text = _clean_block(" ".join(el.itertext()))
            if text:
                blocks.append(f"{'#' * min(int(tag[1]), 3)} {text}")
        elif tag in {"p", "blockquote", "pre"}:
            text = _clean_block(" ".join(el.itertext()))
            if text:
                blocks.append(text)
        elif tag == "li":
            text = _clean_block(" ".join(el.itertext()))
            if text:
                blocks.append(f"- {text}")
    return blocks


def extract_article_from_html(html_text: str, base_url: str = "") -> tuple[str, str]:
    """Return (title, main article text). Prefers trafilatura if installed, else lxml, else stdlib."""
    if not (html_text or "").strip():
        return "", ""

    # 1) Optional trafilatura for high-quality readability extraction.
    try:  # pragma: no cover - optional dependency
        import trafilatura  # type: ignore

        extracted = trafilatura.extract(
            html_text, include_comments=False, include_tables=True, output_format="markdown",
            url=base_url or None,
        )
        if extracted and len(extracted.split()) >= 15:
            title = ""
            try:
                meta = trafilatura.extract_metadata(html_text)
                title = _clean_block(getattr(meta, "title", "") or "")
            except Exception:
                title = ""
            body = clean_extracted_text(extracted)
            if not title:
                title = _extract_title_fallback(html_text)
            return title, _strip_boilerplate(body)
    except Exception:
        pass

    # 2) lxml-based readability heuristics (installed via requirements.txt).
    try:
        import lxml.html as lh

        doc = lh.fromstring(html_text)
        title = _html_title_lxml(doc)
        for el in list(doc.iter()):
            if not isinstance(el.tag, str):
                continue
            tag = el.tag.lower()
            remove = tag in _REMOVE_TAGS
            if not remove:
                attrs = " ".join(
                    str(v) for k, v in el.attrib.items()
                    if k in ("class", "id", "role", "aria-label")
                )
                if attrs and _REMOVE_ATTR_RE.search(attrs):
                    remove = True
            if remove:
                try:
                    el.drop_tree()
                except Exception:
                    parent = el.getparent()
                    if parent is not None:
                        parent.remove(el)
        candidates = []
        for xpath in ("//article", "//main", "//*[@role='main']"):
            try:
                candidates.extend(doc.xpath(xpath))
            except Exception:
                pass
        if not candidates:
            # Score likely content containers by paragraph/list density.
            try:
                candidates = doc.xpath("//div|//section")
            except Exception:
                candidates = []
        best = None
        best_score = 0
        for cand in candidates:
            blocks = _blocks_from_element(cand)
            text_len = sum(len(b) for b in blocks)
            score = text_len + 80 * len([b for b in blocks if len(b) > 80])
            if score > best_score:
                best, best_score = (cand, blocks), score
        blocks = best[1] if best else []
        if not blocks:
            try:
                body = doc.xpath("//body")
                root = body[0] if body else doc
            except Exception:
                root = doc
            blocks = _blocks_from_element(root)
        if not blocks:
            try:
                raw = _clean_block(doc.text_content())
            except Exception:
                raw = ""
            if raw:
                blocks = [raw]
        body_text = _strip_boilerplate("\n\n".join(blocks))
        if len(body_text.split()) >= 15:
            return title or _extract_title_fallback(html_text), body_text
    except Exception:
        pass

    # 3) Stdlib fallback.
    parser = _SimpleArticleParser()
    try:
        parser.feed(html_text)
        parser.close()
    except Exception:
        pass
    body = _strip_boilerplate("\n\n".join(parser.blocks))
    return _clean_block(parser.title) or _extract_title_fallback(html_text), body


def _strip_boilerplate(text: str) -> str:
    out: list[str] = []
    seen: set[str] = set()
    for block in re.split(r"\n{2,}", text or ""):
        block = block.strip()
        if not block:
            continue
        key = re.sub(r"\s+", " ", block).strip().lower()
        if key in _BOILERPLATE_LINES or len(key) < 2:
            continue
        if key in seen and len(key) < 160:
            continue
        seen.add(key)
        out.append(clean_extracted_text(block))
    return "\n\n".join(out).strip()


def _extract_title_fallback(html_text: str) -> str:
    m = re.search(r"<title[^>]*>(.*?)</title>", html_text or "", re.I | re.S)
    if m:
        return _clean_block(re.sub(r"<[^>]+>", " ", m.group(1)))[:200]
    m = re.search(r"<h1[^>]*>(.*?)</h1>", html_text or "", re.I | re.S)
    if m:
        return _clean_block(re.sub(r"<[^>]+>", " ", m.group(1)))[:200]
    return ""


class _SimpleArticleParser(HTMLParser):
    """Minimal fallback extractor when lxml/trafilatura are unavailable."""

    _SKIP = _REMOVE_TAGS | {"head"}
    _BLOCK = {"p": "", "h1": "# ", "h2": "## ", "h3": "### ", "h4": "### ", "li": "- ", "blockquote": ""}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: list[str] = []
        self.title = ""
        self._skip_depth = 0
        self._in_title = False
        self._buf: list[str] = []
        self._prefix = ""
        self._fallback: list[str] = []

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag == "title":
            self._in_title = True
            return
        if tag in self._SKIP:
            self._skip_depth += 1
            return
        if self._skip_depth:
            return
        if tag in self._BLOCK:
            self._flush()
            self._prefix = self._BLOCK[tag]

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag == "title":
            self._in_title = False
            return
        if tag in self._SKIP:
            self._skip_depth = max(0, self._skip_depth - 1)
            return
        if self._skip_depth:
            return
        if tag in self._BLOCK:
            self._flush()

    def handle_data(self, data):
        if self._in_title:
            self.title += data
            return
        if self._skip_depth:
            return
        text = data.strip()
        if not text:
            return
        if self._prefix:
            self._buf.append(text)
        elif len(text) > 2:
            self._fallback.append(text)

    def _flush(self):
        text = _clean_block(" ".join(self._buf))
        if text:
            self.blocks.append(f"{self._prefix}{text}")
        self._buf = []
        self._prefix = ""

    def close(self):
        super().close()
        self._flush()
        if not self.blocks and self._fallback:
            # Join short text fragments into paragraphs.
            joined = _clean_block(" ".join(self._fallback))
            if joined:
                self.blocks = [joined]


# ====================================================================== text documents
def read_text_document(data: bytes, filename: str) -> str:
    """Decode an uploaded .txt/.md file with sensible encoding fallbacks."""
    ext = os.path.splitext(filename or "")[1].lower()
    if ext not in TEXT_DOC_EXTENSIONS:
        raise SourceError("Upload a .txt or .md text document.")
    if not data:
        raise SourceError("That text document is empty.")
    if len(data) > MAX_TEXT_DOC_MB * 1024 * 1024:
        raise SourceError(f"That text document is larger than {MAX_TEXT_DOC_MB} MB. Split it and upload one part.")
    decoded = ""
    encodings = ["utf-16"] if data[:2] in (b"\xff\xfe", b"\xfe\xff") else ["utf-8-sig", "utf-8", "cp1252"]
    for encoding in encodings:
        try:
            decoded = data.decode(encoding)
            break
        except (UnicodeDecodeError, UnicodeError):
            continue
    if not decoded:
        decoded = data.decode("utf-8", errors="replace")
    if "\x00" in decoded[:2000] and not decoded.startswith("\ufeff"):
        raise SourceError("That file does not look like readable text. Upload a .txt or .md file.")
    if not decoded.strip():
        raise SourceError("That text document is empty.")
    return decoded


# ====================================================================== PDF extraction
def _import_pymupdf():
    """Return the PyMuPDF module, preferring its modern ``pymupdf`` name over deprecated ``fitz``."""
    try:
        import pymupdf  # type: ignore
        return pymupdf
    except Exception:
        try:
            import fitz  # type: ignore
            return fitz
        except Exception:
            return None


def _extract_pdf_with_pymupdf(data: bytes, max_pages: int,
                              on_progress: Callable[[int, int], None] | None):
    """Fast digital extraction with PyMuPDF (page order preserved, fails over to pypdf)."""
    fitz = _import_pymupdf()
    if fitz is None:
        raise ImportError("PyMuPDF is not installed")
    doc = fitz.open(stream=data, filetype="pdf")
    try:
        if getattr(doc, "needs_pass", False) or getattr(doc, "is_encrypted", False):
            try:
                unlocked = doc.authenticate("")
            except Exception:
                unlocked = 0
            if not unlocked:
                raise SourceError(
                    "This PDF is password-protected. Remove the password/open restriction and upload it again."
                )
        total_pages = int(getattr(doc, "page_count", 0) or 0)
        if total_pages <= 0:
            raise SourceError("This PDF has no pages to extract.")
        page_limit = max(1, int(max_pages or PDF_MAX_PAGES))
        pages_to_read = min(total_pages, page_limit)
        page_texts: list[str] = []
        failed_pages = 0
        for idx in range(pages_to_read):
            if on_progress is not None:
                on_progress(idx + 1, pages_to_read)
            try:
                page = doc.load_page(idx)
                text = page.get_text("text") or ""
            except Exception:
                failed_pages += 1
                text = ""
            page_texts.append(clean_extracted_text(text))
        return page_texts, total_pages, pages_to_read, failed_pages
    finally:
        try:
            doc.close()
        except Exception:
            pass


def _extract_pdf_with_pypdf(data: bytes, max_pages: int,
                            on_progress: Callable[[int, int], None] | None):
    """Fallback digital extraction with pypdf."""
    import pypdf

    try:
        reader = pypdf.PdfReader(io.BytesIO(data))
    except Exception as exc:
        raise SourceError("This PDF could not be read. It may be corrupted or not a valid PDF file.") from exc

    if getattr(reader, "is_encrypted", False):
        try:
            decrypted = reader.decrypt("")
        except Exception:
            decrypted = 0
        if not decrypted:
            raise SourceError(
                "This PDF is password-protected. Remove the password/open restriction and upload it again."
            )

    try:
        total_pages = len(reader.pages)
    except Exception as exc:
        raise SourceError("This PDF could not be read. It may be corrupted or not a valid PDF file.") from exc
    if total_pages <= 0:
        raise SourceError("This PDF has no pages to extract.")
    page_limit = max(1, int(max_pages or PDF_MAX_PAGES))
    pages_to_read = min(total_pages, page_limit)
    page_texts: list[str] = []
    failed_pages = 0
    for idx in range(pages_to_read):
        if on_progress is not None:
            on_progress(idx + 1, pages_to_read)
        try:
            text = reader.pages[idx].extract_text() or ""
        except Exception:
            failed_pages += 1
            text = ""
        page_texts.append(clean_extracted_text(text))
    return page_texts, total_pages, pages_to_read, failed_pages


def extract_pdf(
    data: bytes,
    filename: str = "document.pdf",
    max_pages: int = PDF_MAX_PAGES,
    max_mb: int = PDF_MAX_MB,
    ocr: bool = True,
    on_progress: Callable[[int, int], None] | None = None,
) -> PdfExtraction:
    """Extract ordered text from a PDF; falls back to OCR for scanned/image-based PDFs.

    Uses PyMuPDF when installed (fast, layout-aware) and falls back to pypdf. Large PDFs are
    read in page order up to ``max_pages``; page/paragraph structure is preserved so the
    AI cleanup step can split long documents into ordered sections without losing headings.
    Scanned pages are rendered and OCR'd when Tesseract is available.
    """
    if not data:
        raise SourceError("The PDF file is empty. Choose another file.")
    if len(data) > max_mb * 1024 * 1024:
        raise SourceError(f"This PDF is larger than {max_mb} MB. Compress or split it, then upload again.")

    fitz_mod = _import_pymupdf()
    try:
        import pypdf as pypdf_mod  # type: ignore
    except Exception:
        pypdf_mod = None
    if fitz_mod is None and pypdf_mod is None:
        raise SourceError(
            "PDF reading is unavailable because no PDF reader library is installed. Install "
            "requirements.txt (PyMuPDF or pypdf), restart the app, and try again — or paste the "
            "text instead."
        )

    last_error: BaseException | None = None
    result = None
    if fitz_mod is not None:
        try:
            result = _extract_pdf_with_pymupdf(data, max_pages, on_progress)
        except SourceError as exc:
            # Password-protected and empty PDFs are definitive; other errors may fall back.
            if "password-protected" in str(exc).lower() or "no pages" in str(exc).lower():
                raise
            last_error = exc
        except Exception as exc:  # noqa: BLE001 - fall back to pypdf
            last_error = exc
    if result is None and pypdf_mod is not None:
        try:
            result = _extract_pdf_with_pypdf(data, max_pages, on_progress)
        except SourceError:
            raise
        except Exception as exc:  # noqa: BLE001
            last_error = exc
    if result is None:
        raise SourceError("This PDF could not be read. It may be corrupted or not a valid PDF file.") from last_error

    page_texts, total_pages, pages_to_read, failed_pages = result
    warnings: list[str] = []
    truncated = total_pages > pages_to_read
    if truncated:
        warnings.append(
            f"Large PDF: extracted the first {pages_to_read} of {total_pages} pages. "
            "Split the PDF to process the remaining pages."
        )
    if failed_pages:
        warnings.append(f"{failed_pages} page(s) could not be read and were skipped.")

    chars = sum(len(t) for t in page_texts)
    sparse_threshold = max(40, PDF_OCR_MIN_CHARS_PER_PAGE * pages_to_read)
    method = "text"
    ocr_pages = 0
    if chars < sparse_threshold and ocr:
        try:
            ocr_texts = _ocr_pdf_pages(data, pages_to_read)
            ocr_chars = sum(len(t) for t in ocr_texts)
            if ocr_chars > chars:
                page_texts = ocr_texts
                ocr_pages = pages_to_read
                method = "ocr"
                chars = ocr_chars
        except SourceError as exc:
            if chars >= 40:
                warnings.append(f"{exc} Using the small amount of selectable text that was found.")
            else:
                raise

    raw_text = "\n\n".join(t for t in page_texts if t.strip()).strip()
    if not raw_text or chars < 20:
        detail = " ".join(warnings).strip()
        raise SourceError(
            "No readable text could be extracted from this PDF"
            + (" (it may be blank, image-only with an unreadable scan, or corrupted)." if not detail else ".")
            + (f" {detail}" if detail else "")
        )
    return PdfExtraction(
        filename=filename or "document.pdf",
        raw_text=raw_text,
        pages=pages_to_read,
        total_pages=total_pages,
        ocr_pages=ocr_pages,
        method=method,
        truncated=truncated,
        warnings=warnings,
    )


def _find_tesseract() -> str | None:
    """Locate the Tesseract binary: PATH first, then standard Windows install folders."""
    found = shutil.which("tesseract")
    if found:
        return found
    if os.name != "nt":
        return None
    candidates = [
        r"C:\Program Files\Tesseract-OCR\tesseract.exe",
        r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
    ]
    local = os.environ.get("LOCALAPPDATA") or ""
    if local:
        candidates.append(os.path.join(local, "Programs", "Tesseract-OCR", "tesseract.exe"))
    for path in candidates:
        if os.path.isfile(path):
            return path
    return None


def _find_poppler_path() -> str | None:
    """Locate the folder holding pdftoppm/pdftotext: PATH first, then common Windows folders."""
    found = shutil.which("pdftoppm")
    if found:
        return os.path.dirname(found)
    if os.name != "nt":
        return None
    patterns: list[str] = []
    local = os.environ.get("LOCALAPPDATA") or ""
    if local:
        patterns += [
            os.path.join(local, "Microsoft", "WinGet", "Packages",
                         "oschwartz10612.Poppler*", "*", "Library", "bin"),
            os.path.join(local, "Programs", "poppler*", "*", "Library", "bin"),
        ]
    patterns += [
        r"C:\Program Files\poppler*\Library\bin",
        r"C:\Program Files\poppler\bin",
        r"C:\poppler*\Library\bin",
        r"C:\poppler\bin",
    ]
    for pattern in patterns:
        for folder in glob.glob(pattern):
            exe = "pdftoppm.exe" if os.name == "nt" else "pdftoppm"
            if os.path.isfile(os.path.join(folder, exe)):
                return folder
    return None


def _ocr_pdf_pages(data: bytes, pages: int) -> list[str]:
    """OCR the first `pages` pages using Tesseract; PyMuPDF renders pages when available."""
    try:
        import pytesseract  # type: ignore
    except Exception as exc:
        raise SourceError(
            "This looks like a scanned/image-only PDF with little or no selectable text. "
            "OCR fallback needs the 'pytesseract' and 'pdf2image' packages plus the Tesseract "
            "engine (see requirements.txt and packages.txt). Upload a digital PDF or paste the "
            "text instead."
        ) from exc

    tesseract_exe = _find_tesseract()
    if tesseract_exe:
        try:
            pytesseract.pytesseract.tesseract_cmd = tesseract_exe
        except Exception:
            pass

    images: list = []
    renderer = ""
    # Preferred renderer: PyMuPDF (no Poppler dependency).
    fitz = _import_pymupdf()
    if fitz is not None:
        try:
            from PIL import Image  # type: ignore

            doc = fitz.open(stream=data, filetype="pdf")
            try:
                if getattr(doc, "needs_pass", False) and not doc.authenticate(""):
                    raise SourceError(
                        "This PDF is password-protected. Remove the password/open restriction and upload it again."
                    )
                page_count = int(getattr(doc, "page_count", 0) or 0)
                for idx in range(min(int(pages), page_count)):
                    pix = doc.load_page(idx).get_pixmap(dpi=200)
                    images.append(Image.frombytes("RGB", [pix.width, pix.height], pix.samples))
                renderer = "pymupdf"
            finally:
                try:
                    doc.close()
                except Exception:
                    pass
        except SourceError:
            for image in images:
                try:
                    image.close()
                except Exception:
                    pass
            raise
        except Exception:
            for image in images:
                try:
                    image.close()
                except Exception:
                    pass
            images = []

    # Fallback renderer: pdf2image + Poppler.
    if not images:
        try:
            from pdf2image import convert_from_bytes  # type: ignore

            poppler_path = _find_poppler_path()
            kwargs = {"poppler_path": poppler_path} if poppler_path else {}
            images = convert_from_bytes(
                data, dpi=200, first_page=1, last_page=pages, fmt="jpeg", **kwargs
            )
            renderer = "pdf2image"
        except Exception as exc:
            msg = str(exc).lower()
            if any(token in msg for token in ("poppler", "pdfinfo", "pdftoppm", "pdfimages")):
                raise SourceError(
                    "OCR needs the 'pdf2image' package and the Poppler page renderer (pdftoppm), "
                    "which is not installed on the server. Upload a digital PDF or paste the text instead."
                ) from exc
            raise SourceError(
                "This looks like a scanned/image-only PDF with little or no selectable text, and OCR "
                "with 'pdf2image' could not render its pages. Upload a digital PDF or paste the text instead."
            ) from exc
    if not images:
        raise SourceError(
            "This looks like a scanned/image-only PDF with little or no selectable text. "
            "OCR fallback needs the 'pytesseract' and 'pdf2image' packages (with Tesseract and "
            "Poppler installed). Upload a digital PDF or paste the text instead."
        )

    texts: list[str] = []
    try:
        for idx, image in enumerate(images):
            try:
                text = pytesseract.image_to_string(image) or ""
            except Exception as exc:
                msg = str(exc).lower()
                if "tesseract" in msg and any(t in msg for t in ("not installed", "not found", "no such file")):
                    raise SourceError(
                        "OCR needs the Tesseract engine installed on the server. "
                        "Upload a digital PDF or paste the text instead."
                    ) from exc
                raise SourceError(f"OCR failed while reading page {idx + 1}: {exc}") from exc
            texts.append(clean_extracted_text(text))
    finally:
        for image in images:
            try:
                image.close()
            except Exception:
                pass
    return texts
