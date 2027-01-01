"""Document intelligence: multi-format extraction, library storage, search, summaries and
multi-document context for chat.

Supported formats: PDF, DOCX, PPTX, TXT, Markdown, CSV and HTML. Uploads are compressed
before extraction (see ``sifra.compress``). Everything here is Streamlit-free and testable.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import os
import re
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from . import cache
from .compress import compress_upload, decode_text_bytes
from .config import DOC_EXTENSIONS, IMAGE_EXTENSIONS, MAX_DOC_CHARS, MAX_LIBRARY_DOC_MB
from .ingest import SourceError, _find_tesseract, extract_article_from_html, extract_pdf
from .textutils import clean_extracted_text, count_words, strip_markdown, title_from_filename

DOC_LIBRARY_EXTENSIONS = DOC_EXTENSIONS


class DocumentError(Exception):
    """User-facing document extraction/storage error."""


@dataclass
class ExtractedDocument:
    filename: str
    kind: str
    text: str
    title: str
    pages: int = 1
    words: int = 0
    original_bytes: int = 0
    compressed_bytes: int = 0
    compression_note: str = ""
    warnings: list[str] = field(default_factory=list)


def _kind_from_name(filename: str) -> str:
    ext = Path(filename or "").suffix.lower()
    if ext == ".pdf":
        return "pdf"
    if ext == ".docx":
        return "docx"
    if ext == ".pptx":
        return "pptx"
    if ext in (".md", ".markdown"):
        return "markdown"
    if ext == ".csv":
        return "csv"
    if ext in (".html", ".htm"):
        return "html"
    if ext in IMAGE_EXTENSIONS:
        return "image"
    return "text"


def _extract_docx(data: bytes) -> tuple[str, int]:
    try:
        from docx import Document
    except Exception as exc:  # pragma: no cover
        raise DocumentError("DOCX support needs the python-docx package installed.") from exc
    try:
        doc = Document(io.BytesIO(data))
    except Exception as exc:
        raise DocumentError("That DOCX file could not be opened. It may be damaged or password-protected.") from exc
    lines: list[str] = []
    for para in doc.paragraphs:
        text = (para.text or "").strip()
        if not text:
            continue
        style = (getattr(para.style, "name", "") or "").lower()
        if style.startswith("heading"):
            level = 1
            m = re.search(r"(\d+)", style)
            if m:
                level = max(1, min(3, int(m.group(1))))
            lines.append(f"{'#' * level} {text}")
        elif style.startswith("list"):
            lines.append(f"- {text}")
        else:
            lines.append(text)
    for table in getattr(doc, "tables", []):
        rows = []
        for row in table.rows:
            cells = [" ".join((c.text or "").split()) for c in row.cells]
            if any(cells):
                rows.append(" | ".join(cells))
        if rows:
            lines.append("\n".join(rows))
    text = "\n\n".join(lines).strip()
    # Rough page estimate: Word's default page holds about 500 words.
    pages = max(1, math.ceil(len(text.split()) / 500)) if text else 1
    return text, pages


def _extract_pptx(data: bytes) -> tuple[str, int]:
    try:
        from pptx import Presentation
    except Exception as exc:  # pragma: no cover
        raise DocumentError("PPTX support needs the python-pptx package installed.") from exc
    try:
        prs = Presentation(io.BytesIO(data))
    except Exception as exc:
        raise DocumentError("That PPTX file could not be opened. It may be damaged or password-protected.") from exc
    parts: list[str] = []
    slides = list(prs.slides)
    for idx, slide in enumerate(slides, 1):
        slide_lines: list[str] = []
        for shape in slide.shapes:
            if getattr(shape, "has_text_frame", False):
                text = "\n".join(p.text for p in shape.text_frame.paragraphs if p.text).strip()
                if text:
                    slide_lines.append(text)
            if getattr(shape, "has_table", False):
                try:
                    rows = []
                    for row in shape.table.rows:
                        cells = [" ".join(c.text.split()) for c in row.cells]
                        rows.append(" | ".join(cells))
                    if rows:
                        slide_lines.append("\n".join(rows))
                except Exception:
                    pass
        notes = ""
        try:
            if slide.has_notes_slide and slide.notes_slide.notes_text_frame:
                notes = slide.notes_slide.notes_text_frame.text.strip()
        except Exception:
            notes = ""
        block = f"## Slide {idx}"
        if slide_lines:
            block += "\n\n" + "\n\n".join(slide_lines)
        if notes:
            block += f"\n\nSpeaker notes: {notes}"
        parts.append(block)
    text = "\n\n".join(parts).strip()
    return text, max(1, len(slides))


def _extract_image(data: bytes) -> str:
    """OCR a compressed image upload when Tesseract is available."""
    try:
        from PIL import Image
        import pytesseract  # type: ignore
    except Exception as exc:  # pragma: no cover
        raise DocumentError(
            "Image text extraction needs the Pillow and pytesseract packages installed."
        ) from exc
    tesseract_exe = _find_tesseract()
    if tesseract_exe:
        pytesseract.pytesseract.tesseract_cmd = tesseract_exe
    try:
        with Image.open(io.BytesIO(data)) as img:
            img.load()
            if img.mode not in ("RGB", "L"):
                img = img.convert("RGB")
            text = pytesseract.image_to_string(img) or ""
    except Exception as exc:
        message = str(exc)
        if "tesseract" in message.lower() or "not found" in message.lower():
            raise DocumentError(
                "Image upload needs the Tesseract OCR engine installed on the server. "
                "Upload a PDF or text document instead."
            ) from exc
        raise DocumentError("That image could not be read. Try a PNG or JPG photo with clear text.") from exc
    if not text.strip():
        raise DocumentError("No readable text was found in that image. Try a clearer photo or a text-based file.")
    return text


def _extract_csv(data: bytes) -> str:
    raw = decode_text_bytes(data)
    try:
        rows = list(csv.reader(io.StringIO(raw)))
    except Exception:
        return raw
    out = []
    for row in rows[:1000]:
        clean = [" ".join(cell.split()) for cell in row]
        if any(clean):
            out.append(" | ".join(clean))
    return "\n".join(out)


def compress_for_library(data: bytes, filename: str):
    """Compress an upload before library extraction, with a friendly size guard."""
    size = len(data or b"")
    if size > MAX_LIBRARY_DOC_MB * 1024 * 1024:
        raise DocumentError(f"That file is larger than {MAX_LIBRARY_DOC_MB} MB. Please upload a smaller file.")
    return compress_upload(data, filename)


def extract_document(data: bytes, filename: str, *,
                     compress: bool = True) -> ExtractedDocument:
    """Compress + extract readable text from any supported library file."""
    ext = Path(filename or "").suffix.lower()
    if ext not in DOC_EXTENSIONS:
        raise DocumentError("Unsupported file type. Upload PDF, DOCX, PPTX, TXT, MD, CSV, HTML or an image.")
    original = len(data or b"")
    comp = compress_for_library(data, filename) if compress else None
    payload = comp.data if comp is not None else bytes(data or b"")
    kind = _kind_from_name(filename)
    title = title_from_filename(filename)
    warnings: list[str] = []
    pages = 1
    try:
        if kind == "pdf":
            extraction = extract_pdf(payload, filename)
            text = extraction.raw_text
            pages = extraction.pages
            warnings.extend(extraction.warnings or [])
        elif kind == "docx":
            text, pages = _extract_docx(payload)
        elif kind == "pptx":
            text, pages = _extract_pptx(payload)
        elif kind == "csv":
            text = _extract_csv(payload)
        elif kind == "image":
            text = _extract_image(payload)
        elif kind == "html":
            extracted_title, text = extract_article_from_html(decode_text_bytes(payload))
            if extracted_title:
                title = extracted_title.strip()[:160] or title
        elif kind == "markdown":
            text = decode_text_bytes(payload)
        else:
            text = decode_text_bytes(payload)
    except SourceError as exc:
        raise DocumentError(str(exc)) from exc
    text = clean_extracted_text(text or "")
    if len(text) > MAX_DOC_CHARS:
        text = text[:MAX_DOC_CHARS].rstrip()
        warnings.append(f"Text was limited to the first {MAX_DOC_CHARS:,} characters.")
    if not text.strip():
        raise DocumentError("No readable text was found in that file. Scanned PDFs and images need OCR available on the server.")
    return ExtractedDocument(
        filename=filename, kind=kind, text=text, title=title, pages=pages, words=count_words(text),
        original_bytes=original, compressed_bytes=len(payload),
        compression_note=(comp.summary() if comp is not None else ""), warnings=warnings,
    )


# ------------------------------------------------------------------ library persistence
def _library_dir() -> Path:
    return cache.CACHE_DIR / "library"


def _safe_id(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]", "", str(value or ""))


def _doc_path(doc_id: str) -> Path:
    return _library_dir() / f"{_safe_id(doc_id)}.json"


def _atomic_write(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False)
    os.replace(tmp, path)


def save_document(record: dict) -> dict:
    """Create or update a library document record."""
    rec = dict(record or {})
    rec["id"] = _safe_id(rec.get("id") or "") or f"doc_{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}"
    now = time.time()
    rec.setdefault("uploaded_at", now)
    rec["uploaded_at"] = float(rec.get("uploaded_at") or now)
    rec["uploaded_at_iso"] = datetime.fromtimestamp(rec["uploaded_at"]).isoformat(timespec="seconds")
    rec["title"] = re.sub(r"\s+", " ", str(rec.get("title") or "")).strip()[:160] or "Untitled document"
    rec["subject"] = re.sub(r"\s+", " ", str(rec.get("subject") or "")).strip()[:80]
    rec["grade"] = re.sub(r"\s+", " ", str(rec.get("grade") or "")).strip()[:60]
    rec["filename"] = str(rec.get("filename") or rec["title"])[:200]
    rec["kind"] = str(rec.get("kind") or "text")[:20]
    rec["text"] = str(rec.get("text") or "")
    rec["words"] = count_words(rec["text"])
    rec["pages"] = int(rec.get("pages") or 1)
    rec["original_bytes"] = int(rec.get("original_bytes") or 0)
    rec["compressed_bytes"] = int(rec.get("compressed_bytes") or rec["original_bytes"])
    rec["key_points"] = [str(k).strip() for k in (rec.get("key_points") or []) if str(k).strip()][:12]
    rec["summary"] = str(rec.get("summary") or "").strip()
    rec["tags"] = [str(t).strip() for t in (rec.get("tags") or []) if str(t).strip()][:12]
    rec.setdefault("warnings", [])
    _atomic_write(_doc_path(rec["id"]), rec)
    return rec


def add_document(extracted: ExtractedDocument, *, subject: str = "", grade: str = "",
                 title: str | None = None, summary: str = "", key_points: list[str] | None = None,
                 doc_id: str | None = None) -> dict:
    return save_document({
        "id": doc_id, "title": title or extracted.title, "filename": extracted.filename,
        "kind": extracted.kind, "pages": extracted.pages, "words": extracted.words,
        "text": extracted.text, "subject": subject, "grade": grade,
        "original_bytes": extracted.original_bytes, "compressed_bytes": extracted.compressed_bytes,
        "compression_note": extracted.compression_note, "warnings": extracted.warnings,
        "summary": summary, "key_points": key_points or [],
        "source_hash": hashlib.sha256((extracted.text or "").encode("utf-8", errors="ignore")).hexdigest()[:16],
    })


def load_document(doc_id: str) -> dict | None:
    safe = _safe_id(doc_id)
    if not safe:
        return None
    path = _doc_path(safe)
    try:
        if not path.exists():
            return None
        rec = json.loads(path.read_text(encoding="utf-8"))
        return rec if isinstance(rec, dict) and rec.get("id") else None
    except Exception:
        return None


def delete_document(doc_id: str) -> bool:
    safe = _safe_id(doc_id)
    if not safe:
        return False
    path = _doc_path(safe)
    try:
        if path.exists():
            path.unlink()
            return True
    except OSError:
        pass
    return False


def list_documents(query: str = "", subject: str = "", grade: str = "", limit: int = 200) -> list[dict]:
    """List library documents, newest first. ``query`` searches title, subject, tags and text."""
    directory = _library_dir()
    if not directory.exists():
        return []
    needle = (query or "").strip().lower()
    subject = (subject or "").strip().lower()
    grade = (grade or "").strip().lower()
    records: list[dict] = []
    for path in directory.glob("*.json"):
        try:
            rec = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(rec, dict) or not rec.get("id"):
                continue
            if subject and str(rec.get("subject", "")).lower() != subject:
                continue
            if grade and str(rec.get("grade", "")).lower() != grade:
                continue
            if needle:
                hay = " ".join(str(rec.get(k, "")) for k in ("title", "subject", "grade", "filename", "text", "tags")).lower()
                if needle not in hay:
                    continue
            records.append(rec)
        except Exception:
            continue
    records.sort(key=lambda r: float(r.get("uploaded_at") or 0), reverse=True)
    return records[: max(1, int(limit))]


def update_document(doc_id: str, *, title: str | None = None, subject: str | None = None,
                    grade: str | None = None, tags: list[str] | None = None) -> dict | None:
    rec = load_document(doc_id)
    if not rec:
        return None
    if title is not None and str(title).strip():
        rec["title"] = str(title).strip()
    if subject is not None:
        rec["subject"] = str(subject).strip()
    if grade is not None:
        rec["grade"] = str(grade).strip()
    if tags is not None:
        rec["tags"] = [str(t).strip() for t in tags if str(t).strip()]
    return save_document(rec)


def library_subjects() -> list[str]:
    return sorted({str(r.get("subject", "")).strip() for r in list_documents(limit=500) if str(r.get("subject", "")).strip()})


def library_grades() -> list[str]:
    return sorted({str(r.get("grade", "")).strip() for r in list_documents(limit=500) if str(r.get("grade", "")).strip()})


def combined_context(doc_ids: list[str], max_chars: int = 28_000) -> str:
    """Build chat context from one or more library documents, respecting a total character budget."""
    records = [load_document(i) for i in (doc_ids or [])]
    records = [r for r in records if r and str(r.get("text", "")).strip()]
    if not records:
        return ""
    per_doc = max(1200, max_chars // len(records))
    parts = []
    for rec in records:
        label = rec.get("title") or rec.get("filename") or "Document"
        meta = " | ".join(x for x in [rec.get("subject") or "", rec.get("grade") or ""] if x)
        heading = f"=== LIBRARY DOCUMENT: {label}" + (f" ({meta})" if meta else "") + " ==="
        text = str(rec.get("text", "")).strip()
        if len(text) > per_doc:
            text = text[:per_doc].rstrip() + "\n[Document truncated]"
        parts.append(f"{heading}\n{text}")
    return "\n\n".join(parts)[:max_chars]


# ------------------------------------------------------------------ search
def _snippet(text: str, index: int, length: int, radius: int = 90) -> dict:
    start = max(0, index - radius)
    end = min(len(text), index + length + radius)
    before = ("..." if start > 0 else "") + re.sub(r"\s+", " ", text[start:index])
    match = text[index:index + length]
    after = re.sub(r"\s+", " ", text[index + length:end]) + ("..." if end < len(text) else "")
    return {"before": before, "match": match, "after": after}


def search_documents(query: str, *, subject: str = "", grade: str = "", doc_ids: list[str] | None = None,
                     max_hits: int = 40) -> list[dict]:
    """Full-text search across the library with highlighted snippets per document."""
    terms = [t for t in re.split(r"\s+", (query or "").strip().lower()) if t]
    if not terms:
        return []
    pool = list_documents(subject=subject, grade=grade, limit=500)
    if doc_ids:
        wanted = set(doc_ids)
        pool = [r for r in pool if r.get("id") in wanted]
    results: list[dict] = []
    for rec in pool:
        text = str(rec.get("text", ""))
        title = str(rec.get("title", ""))
        hay_meta = f"{title} {rec.get('subject', '')} {rec.get('grade', '')} {rec.get('tags', '')}".lower()
        low = text.lower()
        count = 0
        snippets: list[dict] = []
        for term in terms:
            start = 0
            while True:
                idx = low.find(term, start)
                if idx < 0:
                    break
                count += 1
                if len(snippets) < 4:
                    snippets.append(_snippet(text, idx, len(term)))
                start = idx + max(1, len(term))
            count += hay_meta.count(term) * 2
        if count <= 0:
            continue
        results.append({"doc_id": rec.get("id"), "title": title, "subject": rec.get("subject", ""),
                        "grade": rec.get("grade", ""), "kind": rec.get("kind", ""), "matches": count,
                        "snippets": snippets})
    results.sort(key=lambda r: (-int(r["matches"]), str(r["title"]).lower()))
    return results[:max_hits]


# ------------------------------------------------------------------ extractive summaries
_STOPWORDS = set("""a an the and or but if then than so of to in on for with as by at from is are was were be been being
this that these those it its their his her our your my we you they he she i not no do does did have has had will would
can could should may might about into over under between during before after while which who whom whose what when where
why how also such very more most much many some any each other there here just only own same too s t re ve ll d m""".split())


def _sentences(text: str) -> list[str]:
    clean = re.sub(r"\s+", " ", strip_markdown(text or "")).strip()
    if not clean:
        return []
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])", clean)
    return [p.strip() for p in parts if len(p.strip()) > 30]


def extractive_summary(text: str, max_sentences: int = 5) -> str:
    """Free, deterministic extractive summary (used offline or as fallback)."""
    sents = _sentences(text)
    if not sents:
        plain = re.sub(r"\s+", " ", strip_markdown(text or "")).strip()
        if not plain:
            return ""
        return plain[:600] + ("..." if len(plain) > 600 else "")
    if len(sents) <= max_sentences:
        return " ".join(sents)
    freq: dict[str, int] = {}
    for sent in sents:
        for word in re.findall(r"[A-Za-z][A-Za-z'-]+", sent.lower()):
            if word not in _STOPWORDS and len(word) > 2:
                freq[word] = freq.get(word, 0) + 1
    scored = []
    for i, sent in enumerate(sents):
        words = [w for w in re.findall(r"[A-Za-z][A-Za-z'-]+", sent.lower()) if w not in _STOPWORDS]
        if not words:
            continue
        score = sum(freq.get(w, 0) for w in words) / (len(words) ** 0.65)
        if i == 0:
            score *= 1.25
        scored.append((score, i, sent))
    top = sorted(sorted(scored, key=lambda x: -x[0])[:max_sentences], key=lambda x: x[1])
    return " ".join(s for _, _, s in top)


def extractive_key_points(text: str, max_points: int = 6) -> list[str]:
    """Pick salient bullets/sentences as key points without any AI call."""
    points: list[str] = []
    for line in (text or "").splitlines():
        clean = re.sub(r"^\s*(?:[-*+]|\d+[.)])\s+", "", line).strip()
        clean = strip_markdown(clean).strip()
        if 24 <= len(clean) <= 220 and clean not in points:
            if line.lstrip().startswith(("-", "*", "+")) or re.match(r"^\s*\d+[.)]", line):
                points.append(clean)
        if len(points) >= max_points:
            return points[:max_points]
    for sent in _sentences(text):
        if 24 <= len(sent) <= 260 and sent not in points:
            points.append(sent)
        if len(points) >= max_points:
            break
    if not points and text.strip():
        points.append(re.sub(r"\s+", " ", strip_markdown(text)).strip()[:200])
    return points[:max_points]


SUMMARY_PROMPT = (
    "You are Sifra, a precise study assistant. Read the document below and return Markdown with exactly two parts:\n\n"
    "## Summary\nA clear, faithful summary in 4-7 sentences or 4-6 bullets covering the central ideas, key facts and conclusions.\n\n"
    "## Key points\n5-8 short bullet points, each one self-contained and useful for revision. Keep numbers and named terms exact.\n\n"
    "Do not add anything that is not supported by the document.\n\nDOCUMENT:\n"
)


def parse_summary_markdown(markdown: str) -> tuple[str, list[str]]:
    text = str(markdown or "").strip()
    if not text:
        return "", []
    key_points: list[str] = []
    summary = text
    m = re.search(r"^#{1,4}\s*Key\s*points\s*$", text, re.I | re.M)
    if m:
        summary = text[:m.start()].strip()
        tail = text[m.end():]
        for line in tail.splitlines():
            clean = re.sub(r"^\s*(?:[-*+]|\d+[.)])\s+", "", line).strip()
            if clean and not clean.startswith("#"):
                key_points.append(clean[:300])
    summary = re.sub(r"^#{1,4}\s*Summary\s*$", "", summary, flags=re.I | re.M).strip()
    return summary, key_points[:10]


def summarize_document(engine, text: str) -> tuple[str, list[str]]:
    """Summarize + extract key points, using Gemini when connected and extractive NLP otherwise."""
    text = (text or "").strip()
    if not text:
        return "", []
    if engine is not None and getattr(engine, "generation_configured", False):
        try:
            from .prompts import SIFRA_PERSONA
            raw = engine.chat(
                [{"role": "user", "content": SUMMARY_PROMPT + text[:60_000]}],
                context=SIFRA_PERSONA,
            )
            summary, points = parse_summary_markdown(raw)
            if summary and not points:
                points = extractive_key_points(text)
            if summary:
                return summary, points
        except Exception:
            pass
    return extractive_summary(text), extractive_key_points(text)
