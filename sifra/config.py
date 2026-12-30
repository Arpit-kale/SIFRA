"""Central configuration, tab metadata and environment handling.

Google Gemini is the single AI provider. All provider calls go through the adapter layer in
``sifra.providers`` so a different provider can be added later without touching app logic.
"""
from __future__ import annotations

import os
from dataclasses import dataclass

try:  # optional: load .env if python-dotenv is installed
    from dotenv import load_dotenv

    load_dotenv()
except Exception:  # pragma: no cover
    pass

TABS = ("notes", "summary", "flashcards", "quizzes")

AUDIO_EXTENSIONS = (".mp3", ".wav", ".m4a", ".aac")
VIDEO_EXTENSIONS = (".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v")
MEDIA_EXTENSIONS = AUDIO_EXTENSIONS + VIDEO_EXTENSIONS
MIME_BY_EXTENSION = {
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".m4a": "audio/mp4",
    ".aac": "audio/aac",
}
VIDEO_MIME_BY_EXTENSION = {
    ".mp4": "video/mp4",
    ".mov": "video/quicktime",
    ".mkv": "video/x-matroska",
    ".webm": "video/webm",
    ".avi": "video/x-msvideo",
    ".m4v": "video/mp4",
}
MEDIA_MIME_BY_EXTENSION = {**MIME_BY_EXTENSION, **VIDEO_MIME_BY_EXTENSION}


@dataclass(frozen=True)
class TabMeta:
    label: str
    short: str
    description: str
    icon: str  # material symbol name, rendered in the segmented control label
    export_label: str
    export_eyebrow: str


TAB_META: dict[str, TabMeta] = {
    "notes": TabMeta(
        "Notes", "Notes", "Structured, topic-wise study notes", "file-text",
        "Structured Lecture Notes", "Organised for study",
    ),
    "summary": TabMeta(
        "Summary", "Summary", "The central ideas at a glance", "align-left",
        "Lecture Summary", "The central ideas",
    ),
    "flashcards": TabMeta(
        "Flashcards", "Flashcards", "Concept / answer cards for active recall", "layers",
        "Lecture Flashcards", "Key concepts for recall",
    ),
    "quizzes": TabMeta(
        "Quizzes", "Quizzes", "Comprehension MCQs with answer explanations", "list-checks",
        "Lecture Quizzes", "Multiple-choice review",
    ),
}

GENERIC_HEADINGS = {
    "lecture summary", "structured lecture notes", "lecture notes",
    "summary", "lecture flashcards", "lecture quiz", "revision questions",
}

# ------------------------------------------------------------------ provider & models
# Google Gemini is the single generation/transcription provider.
# Override the generation chain with GEMINI_MODELS (comma separated).
DEFAULT_MODELS = ("gemini-3.6-flash", "gemini-3.5-flash")
# Transcription uses the fastest Flash tier first, then falls back to the generation chain.
DEFAULT_TRANSCRIPTION_MODELS = (
    "gemini-2.5-flash-lite",
    "gemini-2.5-flash",
    "gemini-2.0-flash-lite",
)
PROVIDERS = ("gemini",)
TRANSCRIPTION_PROVIDERS = PROVIDERS

# Token budgets per generated section (mirrors the original service).
MAX_TOKENS = {
    "transcript": 32_768,
    "notes": 8_192,
    "summary": 4_096,
    "flashcards": 4_096,
    "quizzes": 4_096,
    "cleanup": 8_192,
    "chat": 4_096,
}

# User-facing text shown whenever no Gemini key is available. Never expose internal env names.
NOT_CONNECTED_MESSAGE = (
    "Sifra One is not connected to Google Gemini yet. Ask your workspace administrator to "
    "connect a Gemini API key in the app settings, then refresh this page."
)

# ------------------------------------------------------------------ source ingestion
# Text documents accepted as a source file alongside pasted text.
TEXT_DOC_EXTENSIONS = (".txt", ".md", ".markdown")
PDF_EXTENSIONS = (".pdf",)
MAX_TEXT_DOC_MB = 5
PDF_MAX_MB = 50
PDF_MAX_PAGES = 300
# Average chars/page below this triggers the OCR fallback for scanned PDFs.
PDF_OCR_MIN_CHARS_PER_PAGE = 30

# URL ingestion: fetch limits + long-article handling.
URL_TIMEOUT_S = 20
URL_MAX_BYTES = 5 * 1024 * 1024
MAX_SOURCE_CHARS = 400_000
# Long articles/documents are cleaned in ordered chunks (low token usage on 10+ page reads).
CLEANUP_CHUNK_CHARS = 12_000
CLEANUP_MAX_CHUNKS = 24

# ------------------------------------------------------------------ uploads
# Mirrors server.maxUploadSize in .streamlit/config.toml (Streamlit enforces it in MB).
UPLOAD_LIMIT_MB = 200
DEFAULT_MAX_AUDIO_MB = UPLOAD_LIMIT_MB
MAX_AUDIO_MB_CAP = 102400

# ------------------------------------------------------------------ voice-to-text
# FFmpeg converts every recording to speech-grade mono 16 kHz 32 kbps MP3 before upload.
TRANSCRIBE_SAMPLE_RATE = 16000
TRANSCRIBE_BITRATE = "32k"
# Recordings longer than 4 minutes are split into ordered 4-minute chunks with a 2-second
# overlap, transcribed in parallel (max 4 workers) and stitched back in order.
TRANSCRIBE_CHUNK_SECONDS = 240
TRANSCRIBE_CHUNK_OVERLAP_S = 2
TRANSCRIBE_MAX_WORKERS = 4
# Each chunk gets its own timeout + up to 3 attempts with exponential backoff.
DEFAULT_TRANSCRIBE_TIMEOUT_S = 90
TRANSCRIBE_CHUNK_RETRIES = 3


def _secret(name: str) -> str:
    """Read from environment first, then Streamlit secrets (if available)."""
    value = os.environ.get(name, "").strip()
    if value:
        return value
    try:
        import streamlit as st

        return str(st.secrets.get(name, "")).strip()
    except Exception:
        return ""


def get_api_keys() -> list[str]:
    names = ("GEMINI_API_KEY", "GEMINI_API_KEY_2", "GEMINI_API_KEY_FALLBACK")
    keys = [k for k in (_secret(n) for n in names) if k]
    return list(dict.fromkeys(keys))  # de-duplicate, keep order


def get_models() -> tuple[str, ...]:
    raw = _secret("GEMINI_MODELS")
    if raw:
        models = tuple(m.strip() for m in raw.split(",") if m.strip())
        if models:
            return models
    return DEFAULT_MODELS


def get_available_models() -> tuple[str, ...]:
    """Gemini-only model list for the settings dropdown (configured models, de-duplicated)."""
    return tuple(dict.fromkeys(m for m in get_models() if m.strip()))


def get_transcription_models() -> tuple[str, ...]:
    """Fast Flash-tier chain for Voice-to-Text, falling back to the generation chain."""
    raw = _secret("GEMINI_TRANSCRIPTION_MODELS")
    if raw:
        models = [m.strip() for m in raw.split(",") if m.strip()]
    else:
        models = [*DEFAULT_TRANSCRIPTION_MODELS, *get_models()]
    if not models:
        models = list(DEFAULT_MODELS)
    return tuple(dict.fromkeys(models))


def get_provider_name() -> str:
    val = _secret("SIFRA_PROVIDER").lower()
    return val if val in PROVIDERS else "gemini"


def get_transcription_provider() -> str:
    val = _secret("TRANSCRIPTION_PROVIDER").lower()
    return val if val in TRANSCRIPTION_PROVIDERS else "gemini"


def get_transcription_timeout_s() -> int:
    """Per-chunk timeout (seconds) for Voice-to-Text, configurable via TRANSCRIBE_TIMEOUT_S."""
    try:
        value = int(float(_secret("TRANSCRIBE_TIMEOUT_S") or DEFAULT_TRANSCRIBE_TIMEOUT_S))
        return max(10, min(value, 600))
    except ValueError:
        return DEFAULT_TRANSCRIBE_TIMEOUT_S


def get_max_audio_mb() -> int:
    try:
        value = int(float(_secret("MAX_AUDIO_MB") or DEFAULT_MAX_AUDIO_MB))
        return max(1, min(value, MAX_AUDIO_MB_CAP))
    except ValueError:
        return DEFAULT_MAX_AUDIO_MB


def cache_enabled() -> bool:
    return _secret("SIFRA_CACHE").lower() not in {"0", "false", "off", "no"}
