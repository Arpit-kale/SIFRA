"""Upload compression: shrink files before Sifra extracts, stores or processes them.

Every helper is Streamlit-free and safe: if compression fails or makes a file larger,
the original bytes are returned untouched. The result always carries before/after sizes
so the UI can tell the teacher how much space was saved.
"""
from __future__ import annotations

import io
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path

from .textutils import format_bytes


@dataclass
class CompressionResult:
    data: bytes
    original_bytes: int
    compressed_bytes: int
    method: str = "none"
    note: str = ""

    @property
    def saved_bytes(self) -> int:
        return max(0, self.original_bytes - self.compressed_bytes)

    @property
    def saved_pct(self) -> int:
        if self.original_bytes <= 0:
            return 0
        return round(100 * self.saved_bytes / self.original_bytes)

    @property
    def applied(self) -> bool:
        return self.compressed_bytes < self.original_bytes and self.method != "none"

    def summary(self) -> str:
        if not self.applied:
            return f"{format_bytes(self.original_bytes)} - already compact"
        return (f"{format_bytes(self.original_bytes)} to {format_bytes(self.compressed_bytes)} "
                f"({self.saved_pct}% smaller)")


def _keep_original(data: bytes, method: str = "none", note: str = "") -> CompressionResult:
    return CompressionResult(data=bytes(data), original_bytes=len(data), compressed_bytes=len(data),
                             method=method, note=note)


def _smaller(original: bytes, candidate: bytes, method: str, note: str = "") -> CompressionResult:
    if candidate and len(candidate) < len(original):
        return CompressionResult(candidate, len(original), len(candidate), method, note)
    return _keep_original(original, method + "-skipped", note or "already compact")


# ------------------------------------------------------------------ PDF
def compress_pdf(data: bytes) -> CompressionResult:
    """Re-save a PDF with object streams, deflate compression and unused-object cleanup."""
    if not data:
        return _keep_original(data)
    try:
        import fitz  # PyMuPDF
    except Exception:
        return _keep_original(data, "pdf", "PDF optimizer unavailable")
    try:
        doc = fitz.open(stream=data, filetype="pdf")
    except Exception:
        return _keep_original(data)
    try:
        out = io.BytesIO()
        try:
            doc.save(out, garbage=4, deflate=True, deflate_images=True, deflate_fonts=True, clean=True)
        except Exception:
            out = io.BytesIO()
            doc.save(out, garbage=3, deflate=True, clean=True)
        return _smaller(data, out.getvalue(), "pdf", "Re-saved with Flate compression and cleanup")
    except Exception:
        return _keep_original(data)
    finally:
        try:
            doc.close()
        except Exception:
            pass


# ------------------------------------------------------------------ Office (DOCX / PPTX)
def _shrink_media(name: str, payload: bytes, max_side: int = 1800) -> bytes:
    low = name.lower()
    if not low.endswith((".jpg", ".jpeg", ".png")) or len(payload) < 120 * 1024:
        return payload
    try:
        from PIL import Image
        with Image.open(io.BytesIO(payload)) as img:
            img.load()
            if max(img.size) > max_side:
                img.thumbnail((max_side, max_side), Image.LANCZOS)
            buf = io.BytesIO()
            if low.endswith((".jpg", ".jpeg")):
                if img.mode not in ("RGB", "L"):
                    img = img.convert("RGB")
                img.save(buf, format="JPEG", quality=80, optimize=True, progressive=True)
            else:
                if img.mode == "P" or img.mode == "RGBA":
                    img.save(buf, format="PNG", optimize=True)
                else:
                    img = img.convert("RGB")
                    img.save(buf, format="PNG", optimize=True)
            out = buf.getvalue()
            return out if 0 < len(out) < len(payload) else payload
    except Exception:
        return payload


def compress_office_zip(data: bytes, *, shrink_images: bool = True) -> CompressionResult:
    """Recompress a DOCX/PPTX package at maximum deflate level and downscale oversized media."""
    if not data:
        return _keep_original(data)
    try:
        src = zipfile.ZipFile(io.BytesIO(data), "r")
    except Exception:
        return _keep_original(data)
    try:
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as dst:
            for info in src.infolist():
                if info.is_dir():
                    continue
                payload = src.read(info.filename)
                low = info.filename.lower()
                if shrink_images and ("/media/" in low) and low.endswith((".jpg", ".jpeg", ".png")):
                    payload = _shrink_media(info.filename, payload)
                zi = zipfile.ZipInfo(info.filename, date_time=info.date_time)
                zi.compress_type = zipfile.ZIP_DEFLATED
                zi.external_attr = info.external_attr
                dst.writestr(zi, payload, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
        return _smaller(data, out.getvalue(), "office", "Re-packaged with maximum deflate compression")
    except Exception:
        return _keep_original(data)
    finally:
        try:
            src.close()
        except Exception:
            pass


# ------------------------------------------------------------------ text documents
_ZERO_WIDTH = re.compile(r"[\ufeff\u200b-\u200f\u2060]")
_MANY_NEWLINES = re.compile(r"\n{4,}")


def decode_text_bytes(data: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "utf-16", "cp1252", "latin-1"):
        try:
            return data.decode(encoding)
        except (UnicodeDecodeError, LookupError):
            continue
    return data.decode("utf-8", errors="replace")


def compress_text_bytes(data: bytes) -> CompressionResult:
    """Normalize encoding/line endings and strip invisible noise before text extraction."""
    if not data:
        return _keep_original(data)
    text = decode_text_bytes(data)
    text = _ZERO_WIDTH.sub("", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _MANY_NEWLINES.sub("\n\n\n", text)
    candidate = text.encode("utf-8")
    return _smaller(data, candidate, "text", "Normalized to clean UTF-8")


# ------------------------------------------------------------------ images
def compress_image(data: bytes, filename: str = "image.png", max_side: int = 2000) -> CompressionResult:
    if not data:
        return _keep_original(data)
    try:
        from PIL import Image
        with Image.open(io.BytesIO(data)) as img:
            img.load()
            fmt = (img.format or "").upper()
            if max(img.size) > max_side:
                img.thumbnail((max_side, max_side), Image.LANCZOS)
            buf = io.BytesIO()
            if fmt in ("JPEG", "JPG") or filename.lower().endswith((".jpg", ".jpeg")):
                if img.mode not in ("RGB", "L"):
                    img = img.convert("RGB")
                img.save(buf, format="JPEG", quality=82, optimize=True, progressive=True)
                return _smaller(data, buf.getvalue(), "image", "Resized to max 2000px and re-encoded as JPEG")
            if img.mode not in ("RGB", "RGBA", "P", "L"):
                img = img.convert("RGBA")
            img.save(buf, format="PNG", optimize=True)
            return _smaller(data, buf.getvalue(), "image", "Optimized PNG")
    except Exception:
        return _keep_original(data)


# ------------------------------------------------------------------ dispatcher
def compress_upload(data: bytes, filename: str) -> CompressionResult:
    """Compress any supported upload and return the bytes to process next."""
    ext = Path(filename or "").suffix.lower()
    if ext == ".pdf":
        return compress_pdf(data)
    if ext in (".docx", ".pptx"):
        return compress_office_zip(data)
    if ext in (".txt", ".md", ".markdown", ".csv", ".html", ".htm"):
        return compress_text_bytes(data)
    if ext in (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"):
        return compress_image(data, filename)
    return _keep_original(data)
