"""Central configuration, tab metadata and environment handling.

Google Gemini is the single AI provider. All provider calls go through the adapter layer in
``sifra.providers`` so a different provider can be added later without touching app logic.
"""
from __future__ import annotations

import os
import re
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
    "quiz": 4_096,
    "mindmap": 4_096,
}

# User-facing text shown whenever no Gemini key is available. Never expose internal env names.
NOT_CONNECTED_MESSAGE = (
    "Sifra is not connected to Google Gemini yet. Ask your workspace administrator to "
    "connect a Gemini API key in the app settings, then refresh this page."
)

# ------------------------------------------------------------------ document intelligence
IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff")
DOC_EXTENSIONS = (
    ".pdf", ".docx", ".pptx", ".txt", ".md", ".markdown", ".csv", ".html", ".htm",
    *IMAGE_EXTENSIONS,
)
MAX_LIBRARY_DOC_MB = 512
MAX_DOC_CHARS = 300_000

# ------------------------------------------------------------------ free open-source chat backend
# Any OpenAI-compatible endpoint works: Ollama locally (free, open source), vLLM, LM Studio,
# Hugging Face Inference Providers (free tier with a token) or another hosted open model.
LOCAL_LLM_DEFAULT_BASE_URL = "http://localhost:11434/v1"
LOCAL_LLM_DEFAULT_MODEL = "llama3.2"
HF_DEFAULT_BASE_URL = "https://router.huggingface.co/v1"
HF_DEFAULT_MODEL = "Qwen/Qwen2.5-7B-Instruct"
CHAT_BACKENDS = ("auto", "local", "gemini")

# ------------------------------------------------------------------ source ingestion
# Text documents accepted as a source file alongside pasted text.
TEXT_DOC_EXTENSIONS = (".txt", ".md", ".markdown")
PDF_EXTENSIONS = (".pdf",)
MAX_TEXT_DOC_MB = 5
PDF_MAX_MB = 512
PDF_MAX_PAGES = 600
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
# 102400 MB = 100 GiB covers very long/high-bitrate recordings. Streamlit buffers browser
# uploads, so multi-GB files should use the server-side media inbox instead.
UPLOAD_LIMIT_MB = 102400
DEFAULT_MAX_AUDIO_MB = UPLOAD_LIMIT_MB
MAX_AUDIO_MB_CAP = 102400
DEFAULT_MEDIA_INBOX_DIR = "sifra_inbox"
MEDIA_INBOX_MAX_FILES = 100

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

        raw = st.secrets.get(name, "")
        if isinstance(raw, (list, tuple)):
            return ",".join(str(item).strip() for item in raw if str(item).strip())
        return str(raw).strip()
    except Exception:
        return ""


def _split_key_list(raw: str) -> list[str]:
    """Parse keys from comma/semicolon/whitespace-separated strings."""
    if not raw:
        return []
    items = re.split(r"[\s,;]+", str(raw))
    return [item.strip().strip("'\"") for item in items if item.strip().strip("'\"")]


def get_api_keys() -> list[str]:
    """All configured Gemini keys, in priority order, de-duplicated.

    Supported forms (mix and match):
      - ``GEMINI_API_KEY`` plus ``GEMINI_API_KEY_1`` ... ``GEMINI_API_KEY_50``
        (legacy ``GEMINI_API_KEY_2`` / ``GEMINI_API_KEY_FALLBACK`` still work)
      - ``GEMINI_API_KEYS`` as a comma/newline/semicolon-separated list (or TOML list)
        for any number of keys.
    """
    raw_keys: list[str] = []
    raw_keys.extend(_split_key_list(_secret("GEMINI_API_KEYS")))
    raw_keys.extend(_split_key_list(_secret("GEMINI_API_KEY")))
    for index in range(1, 51):
        raw_keys.extend(_split_key_list(_secret(f"GEMINI_API_KEY_{index}")))
    raw_keys.extend(_split_key_list(_secret("GEMINI_API_KEY_FALLBACK")))
    cleaned = [key for key in raw_keys if key]
    return list(dict.fromkeys(cleaned))


def get_media_inbox_dir() -> str:
    """Folder for large recordings copied directly onto the server/mounted volume."""
    raw = _secret("MEDIA_INBOX_DIR").strip()
    return os.path.abspath(os.path.expanduser(raw or os.path.join(os.getcwd(), DEFAULT_MEDIA_INBOX_DIR)))


def resolve_media_inbox_file(name: str) -> str | None:
    """Resolve a filename inside the inbox only (no absolute paths or ``..`` escapes)."""
    raw = str(name or "").strip().strip("'\"")
    if not raw:
        return None
    root = os.path.realpath(get_media_inbox_dir())
    candidate = os.path.realpath(os.path.join(root, raw))
    try:
        if os.path.commonpath([root, candidate]) != root or candidate == root:
            return None
    except ValueError:
        return None
    if not os.path.isfile(candidate):
        return None
    if os.path.splitext(candidate)[1].lower() not in MEDIA_EXTENSIONS:
        return None
    return candidate


def list_media_inbox_files() -> list[dict]:
    """List supported audio/video files waiting in the server inbox, newest first."""
    root = get_media_inbox_dir()
    entries: list[dict] = []
    try:
        with os.scandir(root) as iterator:
            for entry in iterator:
                if not entry.is_file():
                    continue
                if os.path.splitext(entry.name)[1].lower() not in MEDIA_EXTENSIONS:
                    continue
                try:
                    stat = entry.stat()
                except OSError:
                    continue
                entries.append({
                    "name": entry.name, "size": int(stat.st_size), "mtime": float(stat.st_mtime),
                    "path": entry.path,
                })
    except OSError:
        return []
    entries.sort(key=lambda item: (item["mtime"], item["name"]), reverse=True)
    return entries[:MEDIA_INBOX_MAX_FILES]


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


def get_chat_backend() -> str:
    """Preferred chat backend: auto (reachable local first, else Gemini), local, or gemini."""
    val = _secret("SIFRA_CHAT_BACKEND").lower()
    return val if val in CHAT_BACKENDS else "auto"


def get_local_llm_config() -> dict[str, str]:
    """Configuration for the free/open-source OpenAI-compatible chat endpoint.

    Works with a local Ollama server out of the box, or a hosted open model (for example
    Hugging Face Inference Providers) when a base URL / token is supplied.
    """
    hf_token = _secret("HF_TOKEN") or _secret("HUGGINGFACE_API_KEY")
    base_url = _secret("LOCAL_LLM_BASE_URL")
    model = _secret("LOCAL_LLM_MODEL")
    api_key = _secret("LOCAL_LLM_API_KEY")
    if not base_url and hf_token:
        base_url = HF_DEFAULT_BASE_URL
        model = model or HF_DEFAULT_MODEL
        api_key = api_key or hf_token
    if not base_url and _secret("OLLAMA_MODEL"):
        base_url = LOCAL_LLM_DEFAULT_BASE_URL
        model = model or _secret("OLLAMA_MODEL")
    base_url = (base_url or LOCAL_LLM_DEFAULT_BASE_URL).rstrip("/")
    model = model or LOCAL_LLM_DEFAULT_MODEL
    return {
        "base_url": base_url,
        "model": model,
        "api_key": api_key,
        "source": "open-source endpoint",
    }
