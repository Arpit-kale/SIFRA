"""Sifra One Teacher Companion - Streamlit edition.

Run:  streamlit run app.py
"""
from __future__ import annotations

import copy
import glob
import hashlib
import math
import os
import re
import tempfile
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import streamlit as st

from sifra import __version__, audio, cache, ingest, ui
from sifra.ai import FRIENDLY, EngineConfig, SifraEngine, SifraError, friendly_error, have_ffmpeg
from sifra.config import (
    CLEANUP_CHUNK_CHARS, MEDIA_EXTENSIONS, MEDIA_MIME_BY_EXTENSION, NOT_CONNECTED_MESSAGE,
    TAB_META, TABS, TEXT_DOC_EXTENSIONS, TRANSCRIBE_CHUNK_OVERLAP_S, TRANSCRIBE_CHUNK_SECONDS,
    TRANSCRIBE_CHUNK_RETRIES, TRANSCRIBE_MAX_WORKERS, VIDEO_EXTENSIONS, TabMeta,
    cache_enabled, get_api_keys, get_available_models, get_max_audio_mb, get_models,
    get_provider_name, get_transcription_models, get_transcription_provider,
    get_transcription_timeout_s,
)
from sifra.export import (
    ExportPayload, export_docx, export_json, export_markdown, export_pdf, export_txt, file_stem,
)
from sifra.ingest import SourceError, extract_pdf, fetch_url_article, read_text_document
from sifra.prompts import CHAT_COMMANDS, CUSTOM_COMMAND_FORMAT, CUSTOM_COMMANDS
from sifra.textutils import (
    chunk_text, clean_extracted_text, clean_markdown, clean_transcript, count_words, extract_topic,
    format_bytes, format_clock, highlight_html, parse_flashcards, parse_quiz, title_from_filename,
    transcript_paragraphs,
)

APP_LOGO = os.path.join(os.path.dirname(__file__), "Logo.jpg")
st.set_page_config(
    page_title="Sifra One", page_icon=APP_LOGO, layout="wide",
    initial_sidebar_state="expanded",
)
ui.inject_css()

MAX_HISTORY = 8
MODES = ["Edit", "Split", "Preview"]
PAGES = ("workspace", "transcription", "chat", "custom")
PAGE_LABELS = {
    "workspace": ":material/folder_open: Learning workspace",
    "transcription": ":material/mic: Voice-to-Text",
    "chat": ":material/forum: AI Chat",
    "custom": ":material/auto_awesome: Custom commands",
}
NAV_ITEMS = (
    ("workspace", "Learning workspace", ":material/folder_open:"),
    ("transcription", "Voice-to-Text", ":material/mic:"),
    ("chat", "AI Chat", ":material/forum:"),
    ("custom", "Custom commands", ":material/auto_awesome:"),
)
ALL_VIEWS = ("transcript", *TABS)
VIEW_META: dict[str, TabMeta] = {
    "transcript": TabMeta(
        "Transcript", "Transcript", "Canonical lecture transcript", "mic",
        "Lecture Transcript", "Verbatim speech",
    ),
    **TAB_META,
}
AUDIO_DIR = os.path.join(tempfile.gettempdir(), "sifra_audio")
GEMINI_FILE_LIMIT = int(1.9 * 1024 ** 3)  # Files API hard limit is 2 GB (ffmpeg compression avoids it)

# Dependency graph: editing a view makes the views derived from it out of date.
DOWNSTREAM = {
    "transcript": ("notes", "summary", "flashcards", "quizzes"),
    "notes": ("summary", "flashcards", "quizzes"),
}

CHAT_QUICK_PROMPTS = (
    {
        "id": "simplify", "label": "Simplify for Grade 8", "icon": ":material/auto_awesome:",
        "prompt": "Simplify the key ideas in this source for a Grade 8 student. Use plain language, short paragraphs and one concrete example grounded in the source.",
    },
    {
        "id": "bell_ringer", "label": "Create a 5-minute bell ringer", "icon": ":material/timer:",
        "prompt": "Create a 5-minute bell-ringer activity based strictly on this source. Include clear student directions, 3 short questions and a compact answer key for the teacher.",
    },
    {
        "id": "analogy", "label": "Explain with an analogy", "icon": ":material/lightbulb:",
        "prompt": "Explain the central idea in this source using one clear, memorable analogy, then point out where the analogy fits and where it breaks down.",
    },
)


# ============================================================== state helpers
def init_state() -> None:
    ss = st.session_state
    ss.pop("chat_history", None)
    ss.pop("ins_scope", None)
    defaults = dict(
        page="workspace", page_nav="workspace",
        # --- main tab: Text / URL / PDF workflow
        main_src_mode="text",
        source_kind="", source_title="", source_label="", source_hash="",
        source_raw="", source_cleaned="", source_meta={},
        source_approved=False, source_saved_at=None, source_warning="", source_dirty=False,
        source_uploader_nonce=0, source_view_mode="cleaned", pdf_skip_edit=False,
        text_source_input="", text_source_title="", source_url_input="",
        # --- voice-to-text tab upload state
        is_video=False, video_name="", video_path="",
        file_name="", file_path="", file_size=0, file_hash="", file_ext="", mime="", audio_info=None,
        voice_transcript="", voice_transcript_id="", voice_transcript_name="",
        voice_error=None, voice_busy=False, voice_saved_at=None, voice_selected_id="",
        voice_nonce=0, voice_saved_select="", voice_library_query="", voice_rename_input="",
        _last_text_upload="", _last_pdf_upload="",
        preview_path="",
        # --- shared workspace
        stage="empty", docs={"transcript": "", **{t: "" for t in TABS}}, originals={}, saved={},
        history={v: [] for v in ALL_VIEWS}, nonce={v: 0 for v in ALL_VIEWS}, touched=set(), stale=set(),
        topic="", active_tab="notes", approved=False, approved_at=None, saved_at=None,
        error=None, inline_error=None, failed_phase=None, rejected_hash="", toasts=[],
        from_cache=False, use_cache=cache_enabled(), auto_sync=True, uploader_nonce=0, seek=0,
        tab_sel="notes", mode="Split", tr_mode="Split", progress={},
        # --- AI chat (persistent multi-thread history)
        chat_messages=[], chat_thread_id="", chat_thread_title="", chat_use_source=True,
        # --- provider model choice (Google Gemini only)
        selected_model=(get_available_models() or get_models())[0],
        artifacts=[], custom_instruction="", custom_title="",
        custom_scope="Transcript + study materials",
        transcription_provider=get_transcription_provider(),
    )
    for k, v in defaults.items():
        ss.setdefault(k, v)
    # Backfill transcript keys if upgrading an active session
    for v in ALL_VIEWS:
        ss.history.setdefault(v, [])
        ss.nonce.setdefault(v, 0)


def apply_pending() -> None:
    """Widget-bound keys can only change before their widgets exist: queue late changes here."""
    ss = st.session_state
    pending = ss.pop("pending", None)
    if pending:
        ss.update(pending)


def toast(message: str, icon: str | None = None) -> None:
    st.session_state.toasts.append((message, icon))


def flush_toasts() -> None:
    ss = st.session_state
    for msg, icon in ss.toasts:
        st.toast(msg, icon=icon)
    ss.toasts = []


def reset_for_new_source() -> None:
    """Clear the current source + generated views before loading a new source (keeps voice upload)."""
    ss = st.session_state
    nonce = {v: ss.nonce.get(v, 0) + 1 for v in ALL_VIEWS}
    ss.update(
        stage="empty",
        docs={"transcript": "", **{t: "" for t in TABS}}, originals={}, saved={},
        history={v: [] for v in ALL_VIEWS}, nonce=nonce, touched=set(), stale=set(),
        approved=False, approved_at=None, saved_at=None, error=None, inline_error=None, failed_phase=None,
        from_cache=False, active_tab="notes", progress={},
        artifacts=[], custom_instruction="", custom_title="", topic="",
        source_kind="", source_title="", source_label="", source_hash="",
        source_raw="", source_cleaned="", source_meta={},
        source_approved=False, source_saved_at=None, source_warning="", source_dirty=False,
        source_view_mode="cleaned", pdf_skip_edit=False,
        pending={"tab_sel": "notes", "mode": "Split", "tr_mode": "Split", "seek": 0,
                 "source_view_mode": "cleaned"},
    )


def reset_workspace(keep_file: bool = False) -> None:
    """Start over: clear source, materials, and (unless keep_file) the voice upload preview."""
    ss = st.session_state
    reset_for_new_source()
    if not keep_file:
        ss.update(
            file_name="", file_path="", file_size=0, file_hash="", file_ext="", mime="", audio_info=None,
            is_video=False, video_name="", video_path="", preview_path="", voice_transcript="",
            voice_transcript_id="", voice_transcript_name="", voice_error=None, voice_saved_at=None,
            uploader_nonce=ss.uploader_nonce + 1,
            source_uploader_nonce=ss.get("source_uploader_nonce", 0) + 1,
        )


def unsaved_tabs(include_transcript: bool = True) -> list[str]:
    ss = st.session_state
    views = ALL_VIEWS if include_transcript else TABS
    return [v for v in views if ss.docs.get(v, "") != ss.saved.get(v, ss.docs.get(v, ""))]


def unsaved_material_tabs() -> list[str]:
    return [t for t in TABS if ss_get("docs", {}).get(t, "") != ss_get("saved", {}).get(t, ss_get("docs", {}).get(t, ""))]


def ss_get(key: str, default=None):
    return st.session_state.get(key, default) if hasattr(st.session_state, "get") else getattr(st.session_state, key, default)


def has_workspace_content() -> bool:
    ss = st.session_state
    return bool(ss.source_kind or ss.docs.get("transcript", "").strip())


def has_unsaved_work() -> bool:
    ss = st.session_state
    if not has_workspace_content():
        return False
    return any(
        (ss.docs.get(v, "").strip() and ss.docs.get(v) != ss.saved.get(v, ss.docs.get(v)))
        for v in ALL_VIEWS
    )


def guard_replace_source(error_target: str = "inline_error") -> bool:
    """Never silently discard unsaved teacher edits when loading a new source."""
    ss = st.session_state
    if has_unsaved_work():
        msg = ("You have unsaved edits in the current workspace. Save/approve them first, or use "
               "Start over → Clear workspace, before loading a new source.")
        setattr(ss, error_target, msg)
        toast(msg, ":material/error:")
        return False
    return True


def sync_editors() -> None:
    """Pull text-area edits into `docs` at the top of every run, so a click on Save / Approve /
    Refresh / Generate right after typing never sees stale text. Also keeps title + approval in step."""
    ss = st.session_state
    changed = False
    for view in ALL_VIEWS:
        key = f"edit_{view}_{ss.nonce[view]}"
        if key in ss and ss[key] != ss.docs[view]:
            ss.docs[view] = ss[key]
            ss.touched.add(view)
            changed = True
            if view == "transcript":
                ss.stale |= {d for d in DOWNSTREAM["transcript"] if ss.docs.get(d, "").strip()}
            elif view == "notes":  # the document title follows the notes heading immediately
                ss.topic = extract_topic(ss.docs["notes"], ss.docs["summary"], ss.topic)
                ss.stale |= {d for d in DOWNSTREAM["notes"] if ss.docs.get(d, "").strip()}
    dirty = bool(
        ss.get("source_kind") and ss.docs.get("transcript", "") != ss.saved.get("transcript", ss.docs.get("transcript", ""))
    )
    ss.source_dirty = dirty
    if dirty and ss.get("source_approved"):
        # Editing the source withdraws its approval until the teacher saves again. Existing
        # learning material is kept but flagged out of date so it is never silently regenerated.
        ss.source_approved = False
        ss.stage = "review_source"
        ss.stale |= {t for t in TABS if ss.docs.get(t, "").strip()}
        if ss.approved:
            ss.approved, ss.approved_at = False, None
        toast("Source edited — Save & Approve source again before generating material.", ":material/edit:")
    if changed and ss.approved:
        ss.approved, ss.approved_at = False, None
        toast("Approval cleared — save your edits and approve again before export.", ":material/edit:")
    if ss.get("tab_sel") not in TABS:
        ss.tab_sel = "notes"
    if ss.get("mode") is None:
        ss.mode = "Split"
    if ss.get("tr_mode") is None:
        ss.tr_mode = "Split"
    if ss.get("page_nav") not in PAGES:
        ss.page_nav = ss.get("page", "workspace")
    ss.page = ss.page_nav
    ss.active_tab = ss.tab_sel


def sync_artifact_edits() -> None:
    """Keep inline artefact edits in session state even before the teacher clicks Save."""
    ss = st.session_state
    for art in ss.get("artifacts", []):
        aid = art.get("id", "")
        title_key = f"artifact_title_{aid}"
        content_key = f"artifact_edit_{aid}"
        if title_key in ss and ss[title_key] != art.get("title", ""):
            art["title"] = ss[title_key]
        if content_key in ss and ss[content_key] != art.get("content", ""):
            art["content"] = ss[content_key]


def purge_old_audio(hours: int = 12) -> None:
    for f in glob.glob(os.path.join(AUDIO_DIR, "*")):
        try:
            if time.time() - os.path.getmtime(f) > hours * 3600:
                os.unlink(f)
        except OSError:
            pass


def on_upload() -> None:
    ss = st.session_state
    uploaded = ss.get(f"uploader_{ss.uploader_nonce}")
    if uploaded is not None:
        accept_upload(uploaded)


def accept_upload(uploaded) -> None:
    """Validate, stream the file to disk once (never keep GBs in session RAM) and extract audio
    if video. Voice uploads never touch the Learning workspace source, edits or materials."""
    ss = st.session_state
    name = uploaded.name
    ext = "." + name.rsplit(".", 1)[-1].lower() if "." in name else ""
    size = uploaded.size
    limit = get_max_audio_mb() * 1024 * 1024
    is_video = ext in VIDEO_EXTENSIONS
    problem = None
    if ext not in MEDIA_EXTENSIONS:
        problem = "Choose an audio (MP3, WAV, M4A, AAC) or video (MP4, MOV, MKV, WEBM, AVI, M4V) file."
    elif size == 0:
        problem = "This recording appears to be empty. Please choose another file."
    elif size > limit:
        problem = (f"This recording is larger than the {format_bytes(limit)} upload limit. "
                   "Choose a smaller file or compress it first.")
    elif is_video and not have_ffmpeg():
        problem = "Video files require ffmpeg installed on the server so Sifra One can extract the audio track."
    elif size > GEMINI_FILE_LIMIT and not have_ffmpeg():
        problem = "Files over 1.9 GB need ffmpeg installed on the server so Sifra One can compress them first."
    if problem:
        ss.inline_error = problem
        toast(problem, ":material/error:")
        return
    os.makedirs(AUDIO_DIR, exist_ok=True)
    purge_old_audio()
    tmp = os.path.join(AUDIO_DIR, f"upload_{os.getpid()}_{int(time.time() * 1000)}{ext}")
    with open(tmp, "wb") as fh:  # chunked copy: no giant bytes object
        buf = uploaded
        buf.seek(0)
        while chunk := buf.read(16 * 1024 * 1024):
            fh.write(chunk)
    digest = audio.sha256_file(tmp)
    if digest == ss.file_hash:
        os.unlink(tmp)
        return
    path = os.path.join(AUDIO_DIR, f"{digest[:24]}{ext}")
    os.replace(tmp, path)

    audio_path, audio_ext, audio_mime, audio_size = path, ext, MEDIA_MIME_BY_EXTENSION[ext], size
    video_path, video_name = "", ""
    if is_video:
        video_path, video_name = path, name
        try:
            audio_path = audio.extract_audio_from_video(video_path, digest, AUDIO_DIR)
            audio_ext = ".mp3"
            audio_mime = "audio/mpeg"
            audio_size = os.path.getsize(audio_path)
        except Exception as exc:
            ss.inline_error = str(exc)
            toast(ss.inline_error, ":material/error:")
            return

    had = bool(ss.get("file_hash"))
    # Uploading in the Voice-to-Text tab never touches the Learning workspace source or edits.
    ss.update(
        is_video=is_video, video_name=video_name, video_path=video_path,
        file_name=name, file_path=audio_path, file_size=audio_size, file_hash=digest,
        file_ext=audio_ext, inline_error=None, mime=audio_mime,
        audio_info=load_audio_info(digest, audio_path, audio_ext), preview_path="",
        voice_transcript="", voice_transcript_id="", voice_transcript_name="",
        voice_error=None, voice_saved_at=None, voice_nonce=ss.get("voice_nonce", 0) + 1,
    )
    msg = (
        "Video audio extracted — check the preview, then press Transcribe."
        if is_video else
        ("A new recording is ready — press Transcribe." if had else
         "Recording added — check the preview, then press Transcribe.")
    )
    toast(msg, ":material/movie:" if is_video else ":material/headphones:")


SOURCE_KIND_LABELS = {
    "text": "Pasted / typed text",
    "document": "Text document",
    "url": "Web link",
    "pdf": "PDF document",
    "voice": "Voice-to-text transcript",
}
SOURCE_MIME = {"text": ("text/plain", ".txt"), "document": ("text/plain", ".txt"),
               "url": ("text/html", ".html"), "pdf": ("application/pdf", ".pdf"),
               "voice": ("text/plain", ".txt")}


def approved_source_text() -> str:
    """The ONLY text fed to generators: the latest teacher-approved (saved) source version."""
    ss = st.session_state
    if not ss.get("source_approved"):
        return ""
    return str(ss.saved.get("transcript", "") or "")


def load_source(kind: str, raw_text: str, title: str, label: str, meta: dict | None = None,
                *, auto_approve: bool = False, warning: str = "") -> bool:
    """Install a new source after deterministic cleanup. Raw text is preserved in `source_raw`.

    The teacher-approved version starts as the cleaned text. Text/URL/document/voice sources
    need an explicit Save & Approve; PDF extraction is auto-approved so editing stays optional.
    """
    ss = st.session_state
    cleaned = clean_extracted_text(raw_text or "")
    if len(cleaned) < 20:
        ss.inline_error = "That source has too little readable text (at least a couple of sentences are needed)."
        toast(ss.inline_error, ":material/error:")
        return False
    digest = hashlib.sha256(f"{kind}\n{(title or '').strip()}\n{raw_text}".encode("utf-8", "replace")).hexdigest()
    reset_for_new_source()
    mime, ext = SOURCE_MIME.get(kind, ("text/plain", ".txt"))
    ss.update(
        source_kind=kind, source_title=(title or "").strip(), source_label=label or "Untitled source",
        source_hash=digest, source_raw=raw_text or "", source_cleaned=cleaned,
        source_meta=dict(meta or {}), source_warning=warning, source_approved=auto_approve,
        source_saved_at=datetime.now().strftime("%H:%M") if auto_approve else None,
        source_dirty=False, source_uploader_nonce=ss.get("source_uploader_nonce", 0) + 1,
        file_name=label or "Untitled source", file_path="", file_hash=digest,
        file_size=len(raw_text.encode("utf-8", "replace")), file_ext=ext, mime=mime,
        audio_info=None, inline_error=None, error=None, failed_phase=None,
        text_source_input="" if kind != "text" else cleaned,
        topic=(title or "").strip() or "Lecture notes",
        stage="source_ready" if auto_approve else "review_source",
    )
    ss.docs["transcript"] = cleaned
    ss.originals["transcript"] = cleaned
    ss.saved["transcript"] = cleaned
    # Previously saved material and custom artefacts for the SAME source are restored from the
    # cache. Nothing is generated here: empty outputs stay empty until a generate button is used.
    if ss.get("use_cache", True) and digest:
        cached = cache.load(digest)
        if cached:
            if cached.get("artifacts"):
                ss.artifacts = copy.deepcopy(cached["artifacts"])
            restored = {t: str(v or "") for t, v in (cached.get("saved") or {}).items()
                        if t in TABS and str(v or "").strip()}
            if restored:
                for t, value in restored.items():
                    ss.docs[t] = value
                    ss.saved[t] = value
                    ss.originals[t] = value
                ss.from_cache = True
                if ss.get("source_approved"):
                    ss.stage = "ready"
                if restored.get("notes"):
                    ss.topic = extract_topic(restored["notes"], restored.get("summary", ""), ss.topic)
    return True


def apply_cleanup_result(result, source: str = "") -> None:
    """Install an AI/local cleanup result as the editable source (not yet approved)."""
    ss = st.session_state
    text = clean_extracted_text(result.text or "")
    if not text.strip():
        return
    if text != ss.docs.get("transcript", ""):
        _push_history("transcript")
    if source:
        ss.source_raw = source
    ss.source_cleaned = text
    ss.docs["transcript"] = text
    ss.originals["transcript"] = text
    ss.saved["transcript"] = text
    ss.nonce["transcript"] = ss.nonce.get("transcript", 0) + 1
    ss.touched.discard("transcript")
    ss.source_warning = result.warning or ""
    ss.source_approved = False
    ss.source_saved_at = None
    ss.source_dirty = False
    ss.failed_phase = None
    ss.stage = "review_source"
    pending = dict(ss.get("pending") or {})
    pending["source_view_mode"] = "cleaned"
    ss.pending = pending
    if ss.approved:
        ss.approved, ss.approved_at = False, None


def run_source_cleanup(engine: SifraEngine) -> bool:
    """Run AI cleanup (with deterministic fallback) over the raw source, with visible progress."""
    ss = st.session_state
    raw = ss.get("source_raw", "") or ""
    if not raw.strip():
        toast("There is no source loaded to clean up.", ":material/error:")
        return False
    try:
        with st.status("Cleaning the source text…", expanded=True) as status:
            bar = st.progress(0.0, text="Preparing text…")

            def on_progress(done: int, total: int) -> None:
                bar.progress(min(1.0, done / max(1, total)),
                             text=f"Cleaning section {done} of {total} with Gemini…")
                status.update(label=f"Cleaning source text · section {done} of {total}")

            result = engine.clean_source(raw, on_progress=on_progress)
            bar.progress(1.0, text="Cleanup finished")
            if result.used_ai:
                status.update(label="AI cleanup finished — review the cleaned text", state="complete")
            else:
                status.update(label="Local text cleanup applied", state="complete")
        apply_cleanup_result(result)
        if result.warning:
            toast(result.warning, ":material/info:")
        toast("Cleaned text is ready for your review. Save & Approve source before generating material.",
              ":material/auto_fix_high:")
        return True
    except Exception as exc:  # noqa: BLE001
        ss.inline_error = friendly_error(exc)
        toast(ss.inline_error, ":material/error:")
        return False


@st.cache_data(show_spinner=False, max_entries=6)
def load_audio_info(_digest: str, path: str, ext: str):
    return audio.analyse_audio(path, ext)


@st.cache_data(show_spinner=False, max_entries=12)
def build_export(fmt: str, docs: tuple, topic: str, source: str, stamp: str) -> bytes:
    payload = ExportPayload(dict(docs), topic or "Lecture learning material", source or "Lecture recording",
                            True, datetime.fromisoformat(stamp))
    return {"pdf": export_pdf, "docx": export_docx, "md": export_markdown,
            "txt": export_txt, "json": export_json}[fmt](payload)


# ============================================================== engine / processing
def engine_models() -> tuple[str, ...]:
    """Configured Gemini model chain with the teacher's dropdown choice tried first."""
    models = get_models()
    chosen = ss_get("selected_model")
    if chosen and chosen not in models:
        return (chosen, *models)
    if chosen:
        return (chosen, *[m for m in models if m != chosen])
    return models


def get_engine() -> SifraEngine:
    ss = st.session_state
    return SifraEngine(
        EngineConfig(
            api_keys=get_api_keys(),
            models=engine_models(),
            provider=get_provider_name(),
            transcription_provider=ss.get("transcription_provider", get_transcription_provider()),
            # Voice-to-Text starts with the fastest Flash model, independently of the
            # generation-model chain picked for material generation.
            transcription_models=get_transcription_models(),
        )
    )


def any_materials() -> bool:
    ss = st.session_state
    return any(ss.docs.get(t, "").strip() for t in TABS)


def current_stage() -> str:
    ss = st.session_state
    if not ss.docs.get("transcript", "").strip():
        return "empty"
    if not ss.get("source_approved"):
        return "review_source"
    return "ready" if any_materials() else "source_ready"


def save_source() -> None:
    """Explicitly save and approve the teacher's source text (the version used for generation)."""
    ss = st.session_state
    if not ss.get("source_kind"):
        toast("Add a source first.", ":material/error:")
        return
    text = clean_extracted_text(ss.docs.get("transcript", ""))
    if len(text) < 20:
        toast("The source needs at least a couple of sentences before it can be approved.", ":material/error:")
        return
    previous = ss.saved.get("transcript", "")
    changed = text != previous
    ss.docs["transcript"] = text
    ss.saved["transcript"] = text
    ss.originals["transcript"] = ss.originals.get("transcript") or text
    ss.source_approved = True
    ss.source_dirty = False
    ss.source_saved_at = datetime.now().strftime("%H:%M")
    ss.inline_error = None
    ss.stage = "ready" if any_materials() else "source_ready"
    if changed and any_materials():
        ss.stale |= {t for t in TABS if ss.docs.get(t, "").strip()}
    toast("Source saved and approved. Generate only the material you need with the buttons below.",
          ":material/verified:")


def generate_one(engine: SifraEngine, tab: str) -> None:
    """Generate exactly ONE learning view from the latest teacher-approved source text."""
    ss = st.session_state
    source = approved_source_text()
    label = TAB_META[tab].label
    if len(source.strip()) < 20:
        ss.inline_error = "Save & Approve the source text before generating learning material."
        toast(ss.inline_error, ":material/error:")
        return
    if not engine.generation_configured:
        ss.inline_error = NOT_CONNECTED_MESSAGE
        toast(ss.inline_error, ":material/key:")
        return
    if ss.stage == "generating":
        return
    ss.update(stage="generating", error=None, inline_error=None, failed_phase=None)
    try:
        with st.status(f"Generating {label} from your approved source…", expanded=False) as status:
            notes_src = None
            if tab in ("summary", "flashcards", "quizzes") and ss.saved.get("notes", "").strip():
                if "notes" in ss.touched:
                    notes_src = ss.saved["notes"]
            text = clean_markdown(engine.generate_section(tab, source, notes_src))
            if not text.strip():
                raise SifraError("EMPTY_RESPONSE", f"Gemini returned an empty {label.lower()} draft. Please try again.")
            _install(tab, text)
            ss.originals[tab] = text
            ss.approved, ss.approved_at = False, None
            ss.stage = "ready"
            pending = dict(ss.get("pending") or {})
            pending["tab_sel"] = tab
            ss.pending = pending
            status.update(label=f"{label} ready for teacher review", state="complete")
        toast(f"{label} generated from your approved source only — review it before approving for export.",
              ":material/auto_awesome:")
    except Exception as exc:  # noqa: BLE001 - surfaced as a friendly message
        ss.stage = "ready" if any_materials() else "source_ready"
        ss.failed_phase = "generate"
        ss.error = f"{label}: {friendly_error(exc)}"
        toast(ss.error, ":material/error:")


def _push_history(tab: str) -> None:
    ss = st.session_state
    hist = ss.history[tab]
    hist.append(ss.docs[tab])
    del hist[:-MAX_HISTORY]


def _install(tab: str, text: str) -> None:
    """Replace a view with freshly generated text (undoable) and mark it saved + up to date."""
    ss = st.session_state
    _push_history(tab)
    ss.docs[tab] = text
    ss.saved[tab] = text
    ss.nonce[tab] += 1
    ss.touched.discard(tab)
    ss.stale.discard(tab)
    if tab == "notes":
        ss.topic = extract_topic(text, ss.docs["summary"], ss.topic)
    if ss.get("use_cache", True) and ss.get("file_hash"):
        cache.merge(ss.file_hash, {"saved": {t: ss.saved.get(t, "") for t in TABS}})


def regenerate(engine: SifraEngine, tab: str) -> None:
    """Refresh ONE existing material view from the approved source (explicit button only)."""
    ss = st.session_state
    source = approved_source_text()
    if len(source.strip()) < 20:
        toast("Save & Approve the source text before refreshing this view.", ":material/error:")
        return
    try:
        with st.spinner(f"Refreshing {VIEW_META[tab].short.lower()}…"):
            notes = ss.saved.get("notes") if tab in ("summary", "flashcards", "quizzes") and "notes" in ss.touched else None
            text = clean_markdown(engine.generate_section(tab, source, notes))
    except Exception as exc:  # noqa: BLE001
        toast(friendly_error(exc), ":material/error:")
        return
    _install(tab, text)
    if tab == "notes":
        ss.stale |= {d for d in DOWNSTREAM["notes"] if ss.docs.get(d, "").strip() and d not in ss.touched}
    ss.update(approved=False, approved_at=None)
    toast(f"{VIEW_META[tab].short} refreshed. Other views are marked out of date; refresh them one at a time.",
          ":material/refresh:")


def refresh_stale_views(engine: SifraEngine, include_touched: bool = False) -> None:
    """Refresh stale downstream views on explicit user request."""
    ss = st.session_state
    targets = [t for t in TABS if t in ss.stale and (include_touched or t not in ss.touched)]
    if not targets:
        return
    source = approved_source_text()
    if len(source.strip()) < 20:
        toast("Save & Approve the source text before refreshing materials.", ":material/error:")
        return
    try:
        with st.spinner("Refreshing out-of-date views…"):
            notes_src = ss.saved.get("notes") if ("notes" in ss.touched and "notes" not in targets) else None
            jobs = {d: (source, notes_src if d != "notes" else None) for d in targets}
            results = engine.generate_sections(jobs)
            for d, text in results.items():
                _install(d, clean_markdown(text))
        ss.update(approved=False, approved_at=None)
        toast(f"Refreshed {', '.join(VIEW_META[d].short for d in targets)}.", ":material/refresh:")
    except Exception as exc:  # noqa: BLE001
        toast(friendly_error(exc), ":material/error:")


def save_all(engine: SifraEngine | None = None) -> None:
    """Commit the teacher's material edits. Nothing is generated here: views whose source or
    upstream material changed are flagged 'out of date' and refreshed only by explicit buttons."""
    ss = st.session_state
    changed = unsaved_material_tabs()
    if not changed:
        toast("Everything is already saved.", ":material/check:")
        return
    for t in changed:
        ss.saved[t] = ss.docs[t]
    ss.saved_at = datetime.now().strftime("%H:%M")
    if ss.use_cache and ss.file_hash:
        cache.merge(ss.file_hash, {"saved": {t: ss.saved.get(t, "") for t in TABS}})
    down = {d for t in changed for d in DOWNSTREAM.get(t, ()) if d in TABS} - set(changed)
    manual = {d for d in down if d in ss.touched}
    untouched = {d for d in down if d not in ss.touched and ss.docs.get(d, "").strip()}
    ss.stale |= manual | untouched
    names = ", ".join(VIEW_META[t].short for t in changed)
    suffix = " Related views are marked out of date — regenerate them individually when ready." if (manual | untouched) else ""
    ss.update(approved=False, approved_at=None)
    toast(f"Saved {names}.{suffix}", ":material/save:")


def restore(tab: str, source: str) -> None:
    ss = st.session_state
    if source == "undo" and ss.history[tab]:
        ss.docs[tab] = ss.history[tab].pop()
    elif source == "original" and tab in ss.originals:
        _push_history(tab)
        ss.docs[tab] = ss.originals[tab]
    else:
        return
    ss.nonce[tab] += 1
    ss.touched.add(tab)
    if tab == "transcript":
        ss.stale |= set(DOWNSTREAM["transcript"])
    elif tab == "notes":
        ss.topic = extract_topic(ss.docs["notes"], ss.docs["summary"], ss.topic)
    ss.update(approved=False, approved_at=None)
    toast(f"{VIEW_META[tab].short} restored — save to keep it.", ":material/undo:")


def approve() -> None:
    ss = st.session_state
    if ss.stage != "ready" or not any_materials():
        return
    if not ss.get("source_approved"):
        toast("Save & Approve the source text before approving learning material for export.", ":material/error:")
        return
    pending = unsaved_material_tabs()
    if pending:  # approving material implies saving those material edits (never the transcript)
        for t in pending:
            ss.saved[t] = ss.docs[t]
        ss.saved_at = datetime.now().strftime("%H:%M")
        if ss.use_cache and ss.file_hash:
            cache.merge(ss.file_hash, {"saved": {t: ss.saved.get(t, "") for t in TABS}})
    ss.update(approved=True, approved_at=datetime.now().isoformat(timespec="seconds"), mode="Preview")
    msg = "Approved for export — this workspace now carries your teacher review mark."
    if ss.stale:
        msg += " Note: some views are still marked out of date."
    toast(msg, ":material/verified_user:")


# ============================================================== views
def player_source() -> str | None:
    """Big files get a light 32 kbps preview so the browser player stays responsive."""
    ss = st.session_state
    if ss.is_video or ss.file_size < 120 * 1024 * 1024:
        return ss.file_path
    if not ss.preview_path and have_ffmpeg():
        ss.preview_path = audio.make_preview(ss.file_path, ss.file_hash, AUDIO_DIR) or ""
    return ss.preview_path or None


@st.fragment
def audio_panel() -> None:
    """Player + waveform live in a fragment: seeking only reruns this block, not the whole app."""
    ss = st.session_state
    info = ss.audio_info
    dur = info.duration if info else None
    chips = [ss.file_ext.upper().lstrip('.'), format_bytes(ss.file_size)]
    if dur:
        chips.insert(1, format_clock(dur))
    if info and info.bitrate_kbps:
        chips.append(f"{info.bitrate_kbps} kbps")
    st.markdown(
        f'<div class="eyebrow" style="margin:.6rem 0 .3rem">Preview · {ui.esc(title_from_filename(ss.file_name))}</div>'
        f'<div class="audio-chips">{"".join(f"<span class=chip>{ui.esc(c)}</span>" for c in chips)}</div>',
        unsafe_allow_html=True)
    start = 0
    if dur and dur > 2:
        start = st.slider("Jump to", 0, int(dur), key="seek", label_visibility="collapsed",
                          format="%d s", disabled=bool(ss.get("voice_busy")))
    if info and info.peaks is not None:
        st.plotly_chart(ui.waveform_figure(info.peaks, (start / dur) if dur else 0.0), width="stretch",
                        config={"displayModeBar": False, "staticPlot": True}, key="wave")
    if dur:
        st.caption(f"{format_clock(start)} / {format_clock(dur)}")
    src = player_source()
    if src:
        st.audio(src, format=ss.mime if src == ss.file_path else "audio/mpeg", start_time=int(start))
    else:
        st.caption("Playback preview is skipped for very large files (install ffmpeg to enable it).")


# ============================================================== source ingestion UI
SOURCE_MODE_LABELS = {"text": ":material/notes: Text", "url": ":material/link: Web link",
                      "pdf": ":material/picture_as_pdf: PDF"}


def _clean_with_progress(engine: SifraEngine, raw: str, label: str):
    bar = st.progress(0.0, text=f"{label}: preparing text…")

    def on_progress(done: int, total: int) -> None:
        bar.progress(min(1.0, done / max(1, total)), text=f"{label}: section {done} of {total}…")

    result = engine.clean_source(raw, on_progress=on_progress)
    bar.progress(1.0, text=f"{label}: done")
    return result


def _clear_source_uploaders() -> None:
    """Reset both source file uploaders so a rejected file does not linger in the widget."""
    ss = st.session_state
    ss.source_uploader_nonce = ss.get("source_uploader_nonce", 0) + 1
    ss._last_text_upload = ""
    ss._last_pdf_upload = ""


def handle_text_document(engine: SifraEngine, uploaded) -> None:
    ss = st.session_state
    try:
        data = uploaded.getvalue()
        raw = read_text_document(data, uploaded.name)
    except SourceError as exc:
        ss.inline_error = str(exc)
        toast(ss.inline_error, ":material/error:")
        return
    if not guard_replace_source():
        _clear_source_uploaders()   # user must save or clear first, then re-upload
        return
    title = title_from_filename(uploaded.name)
    with st.status(f"Preparing {uploaded.name}…", expanded=True) as status:
        if not load_source("document", raw, title, uploaded.name, meta={"upload": uploaded.name, "bytes": len(data)}):
            status.update(label="Could not use that document", state="error")
            return
        status.update(label="Running AI cleanup (deterministic cleanup first)…")
        result = _clean_with_progress(engine, raw, "Cleaning document")
        apply_cleanup_result(result, source=raw)
        chunks = len(chunk_text(clean_extracted_text(raw), CLEANUP_CHUNK_CHARS))
        warning = result.warning or ""
        if chunks > 1:
            warning = " ".join(filter(None, [f"Long document cleaned in {chunks} ordered sections.", warning]))
        ss.source_warning = warning
        status.update(label="Document cleaned — review and approve the source text", state="complete")
    if result.warning:
        toast(result.warning, ":material/info:")
    toast("Text document loaded and cleaned. Review it, then Save & Approve source.", ":material/check_circle:")


def handle_pdf_upload(engine: SifraEngine, uploaded) -> None:
    ss = st.session_state
    try:
        data = uploaded.getvalue()
    except Exception as exc:  # noqa: BLE001
        ss.inline_error = f"Could not read that PDF: {exc}"
        toast(ss.inline_error, ":material/error:")
        return
    if not guard_replace_source():
        _clear_source_uploaders()
        return
    bar = st.progress(0.0, text="Extracting text from PDF…")

    def on_progress(page: int, total: int) -> None:
        bar.progress(min(0.95, page / max(1, total)), text=f"Extracting page {page} of {total}…")

    try:
        with st.spinner("Extracting PDF text…"):
            extraction = extract_pdf(data, uploaded.name, on_progress=on_progress)
    except SourceError as exc:
        ss.inline_error = str(exc)
        toast(ss.inline_error, ":material/error:")
        return
    bar.progress(1.0, text=f"Extracted {extraction.pages} page(s)")
    title = title_from_filename(uploaded.name)
    meta = {"pages": extraction.pages, "total_pages": extraction.total_pages,
            "ocr_pages": extraction.ocr_pages, "method": extraction.method}
    ok = load_source("pdf", extraction.raw_text, title, uploaded.name, meta=meta,
                     auto_approve=True, warning=" ".join(extraction.warnings))
    if not ok:
        return
    if extraction.ocr_pages:
        ss.source_warning = " ".join(filter(None, [f"OCR was used for {extraction.ocr_pages} scanned page(s).",
                                                   ss.source_warning]))
    note = "PDF text extracted. Editing is optional — you can generate material now, or edit and Save & Approve."
    if ss.source_warning:
        note += " " + ss.source_warning
    toast(note, ":material/picture_as_pdf:")


def handle_url(engine: SifraEngine, url: str) -> None:
    ss = st.session_state
    try:
        with st.status("Getting the web article…", expanded=True) as status:
            status.update(label="Fetching the page…")
            article = fetch_url_article(url)
            status.update(label=f"Extracting the main article text (~{article.approx_pages} page-equivalent read)…")
            if not load_source("url", article.raw_text, article.title or "Web article", article.final_url,
                               meta={"url": article.final_url, "approx_pages": article.approx_pages,
                                     "truncated": article.truncated}, warning=article.note):
                status.update(label="Could not use that page", state="error")
                return
            cleaned = clean_extracted_text(article.raw_text)
            chunks = len(chunk_text(cleaned, CLEANUP_CHUNK_CHARS))
            notes = []
            if article.note:
                notes.append(article.note)
            if article.approx_pages > 10 or article.truncated:
                notes.append(f"Long article (~{article.approx_pages} pages) cleaned in {chunks} ordered section(s).")
            status.update(label=f"Running AI cleanup in {chunks} section(s)…")
            result = _clean_with_progress(engine, article.raw_text, "Cleaning article")
            apply_cleanup_result(result, source=article.raw_text)
            if result.warning:
                notes.append(result.warning)
            ss.source_warning = " ".join(dict.fromkeys(n for n in notes if n))
            status.update(label=f"Article ready ({count_words(ss.docs['transcript']):,} words) — review and approve",
                          state="complete")
        toast("Link extracted and cleaned. Review the cleaned text, then Save & Approve source.", ":material/link:")
    except SourceError as exc:
        ss.inline_error = str(exc)
        toast(ss.inline_error, ":material/error:")
    except Exception as exc:  # noqa: BLE001
        ss.inline_error = friendly_error(exc)
        toast(ss.inline_error, ":material/error:")


def _source_status_card() -> None:
    ss = st.session_state
    if not ss.get("source_kind"):
        return
    kind = SOURCE_KIND_LABELS.get(ss.source_kind, "Source")
    words = count_words(ss.docs.get("transcript", ""))
    pages = ss.source_meta.get("pages") or ss.source_meta.get("approx_pages")
    extra = f" · {pages} page(s)" if pages else ""
    if ss.source_approved:
        st.markdown(f'<div class="note ok">{ui.icon("check-circle", 13)}<div><b>Source approved</b> · {ui.esc(kind)} · '
                    f'{words:,} words{extra}<br>{ui.esc(ss.source_label)} — choose which material to generate.</div></div>',
                    unsafe_allow_html=True)
    else:
        st.markdown(f'<div class="note info">{ui.icon("info", 13)}<div><b>Source loaded — needs Save &amp; Approve</b> · '
                    f'{ui.esc(kind)} · {words:,} words{extra}<br>{ui.esc(ss.source_label)}</div></div>',
                    unsafe_allow_html=True)


def source_panel(engine: SifraEngine) -> None:
    """Main-tab source panel: Text / Text document, Web link, PDF. No transcription here."""
    ss = st.session_state
    busy = ss.stage == "generating"
    with st.container(key="ingest"):
        loaded_chip = (f'<span class="chip ok">{ui.icon("check", 11)} Source loaded</span>'
                       if ss.get("source_kind") else "")
        st.markdown(ui.h(f"""<div style="padding:.15rem .15rem 0">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:.75rem">
          <span class="eyebrow">01 / Source material</span>{loaded_chip}</div>
          <div class="h-card">Bring in the text.</div>
          <p class="p-muted">Paste text, upload a document, fetch a web link, or upload a PDF. Review the source,
          then generate only the learning material you need.</p></div>"""), unsafe_allow_html=True)
        mode = st.segmented_control("Source type", ["text", "url", "pdf"], key="main_src_mode",
                                    format_func=lambda m: SOURCE_MODE_LABELS[m],
                                    label_visibility="collapsed", disabled=busy)
        if ss.inline_error:
            st.markdown(f'<div class="note">{ui.icon("alert", 13)}<div>{ui.esc(ss.inline_error)}</div></div>',
                        unsafe_allow_html=True)
        if not engine.generation_configured:
            st.markdown(f'<div class="note info">{ui.icon("info", 13)}<div>Sifra One is not connected to Google '
                        'Gemini yet. Open <b>Providers</b> in the sidebar to check the connection — AI cleanup and '
                        'material generation unlock as soon as Gemini is connected.</div></div>', unsafe_allow_html=True)

        if mode == "text":
            title_val = st.text_input("Source title (optional)", key="main_text_title",
                                      placeholder="e.g. Photosynthesis — Lecture 04", disabled=busy)
            text_val = st.text_area("Source text", key="main_text_body", height=200, disabled=busy,
                                    placeholder="Paste or type the lecture transcript, article text, or notes here…")
            if st.button(":material/notes: Use this text", key="main_load_text", type="primary",
                         width="stretch", disabled=busy):
                if guard_replace_source():
                    if load_source("text", text_val, title_val, title_val.strip() or "Pasted text",
                                   meta={"chars": len(text_val or "")}):
                        ss.text_source_input = clean_extracted_text(text_val)
                        toast("Text loaded. Review or edit it, then Save & Approve source.", ":material/check_circle:")
                        st.rerun()
            st.markdown('<div class="tiny" style="margin:.35rem 0 .1rem">Or upload a text document (.txt, .md)</div>',
                        unsafe_allow_html=True)
            up = st.file_uploader("Text document", type=["txt", "md", "markdown"],
                                  key=f"main_uploader_{ss.source_uploader_nonce}",
                                  label_visibility="collapsed", disabled=busy)
            sig = f"{up.name}:{up.size}" if up is not None else ""
            if up is not None and sig != ss.get("_last_text_upload"):
                ss._last_text_upload = sig
                handle_text_document(engine, up)
                st.rerun()
        elif mode == "url":
            st.text_input("Web page URL", key="source_url_input", placeholder="https://example.com/article", disabled=busy)
            if st.button(":material/link: Get Link", key="main_get_link", type="primary", width="stretch", disabled=busy):
                if guard_replace_source():
                    handle_url(engine, ss.get("source_url_input", ""))
                    st.rerun()
            st.caption("Fetches the main article text, strips navigation, menus, ads and scripts, keeps the original "
                       "alongside the AI-cleaned version, and cleans long 10+ page reads in ordered sections.")
        else:
            up = st.file_uploader("PDF document", type=["pdf"], key=f"main_pdf_uploader_{ss.source_uploader_nonce}",
                                  label_visibility="collapsed", disabled=busy,
                                  help="Digital PDFs are extracted directly; scanned PDFs fall back to OCR when available.")
            st.caption("Extracts text in page order (OCR for scanned pages when available). Editing is optional for "
                       "PDFs — use “Skip Edit & Generate” or edit and save first.")
            sig = f"{up.name}:{up.size}" if up is not None else ""
            if up is not None and sig != ss.get("_last_pdf_upload"):
                ss._last_pdf_upload = sig
                handle_pdf_upload(engine, up)
                st.rerun()

        _source_status_card()
        if ss.get("source_kind"):
            with st.expander("Start over / clear workspace", expanded=False):
                st.caption("Clearing removes the source and any generated material in this workspace. Voice uploads on the "
                           "Voice-to-Text tab are kept.")
                if st.button(":material/delete: Clear workspace", key="clear_workspace", width="stretch", disabled=busy):
                    reset_for_new_source()
                    _clear_source_uploaders()
                    ss.inline_error = None
                    st.rerun()
        st.markdown('<div class="tiny" style="text-align:center;margin:.3rem 0 .4rem">Four independent outputs. '
                    'Nothing is generated automatically or published without approval.</div>', unsafe_allow_html=True)
    with st.container(key="pipeline"):
        st.markdown(ui.pipeline(ss.stage, ss.approved, ss.failed_phase), unsafe_allow_html=True)


def render_preview(tab: str) -> None:
    ss = st.session_state
    text = ss.docs[tab]
    with st.container(key="docview"):
        if tab == "transcript":
            q = st.text_input("Find in transcript", key="tq", placeholder="Search the transcript…",
                              label_visibility="collapsed")
            body, n = highlight_html(transcript_paragraphs(text), q.strip())
            if q.strip():
                st.caption(f"{n} match{'es' if n != 1 else ''}")
            st.markdown(f'<div class="doc">{body}</div>', unsafe_allow_html=True)
        else:
            st.markdown(text)


def render_quiz_preview() -> None:
    """Render an interactive MCQ quiz when the generated Markdown can be parsed.

    The document stays plain Markdown (so editing/export are unchanged); this is only a richer
    Preview surface with immediate feedback and explanations.
    """
    ss = st.session_state
    text = ss.docs.get("quizzes", "")
    questions = parse_quiz(text)
    if not questions:
        st.markdown(text)
        st.caption("This quiz could not be parsed into multiple-choice questions. "
                   "Use Edit to adjust it, or refresh the view.")
        return

    signature = hashlib.sha1(text.encode("utf-8")).hexdigest()[:10]
    answered = correct = 0
    for qi, q in enumerate(questions):
        key = f"quiz_{signature}_{qi}"
        selected = ss.get(key)
        if selected:
            answered += 1
            if str(selected)[:1].upper() == q["answer"]:
                correct += 1

    c_info, c_reset = st.columns([4, 1.2], vertical_alignment="center")
    with c_info:
        st.markdown(
            f'<div class="quiz-meter"><span><b>{len(questions)}</b> questions</span>'
            f'<span>{answered}/{len(questions)} answered · <b>{correct}</b> correct</span></div>',
            unsafe_allow_html=True,
        )
    with c_reset:
        if st.button("Reset", key=f"quiz_reset_{signature}", width="stretch",
                     disabled=answered == 0, help="Clear every selected answer"):
            for qi in range(len(questions)):
                ss.pop(f"quiz_{signature}_{qi}", None)
            st.rerun()

    for qi, q in enumerate(questions):
        key = f"quiz_{signature}_{qi}"
        st.markdown(
            f'<div class="quiz-q"><span class="quiz-num">{q["number"]}</span>'
            f'<span>{ui.esc(str(q["question"]))}</span></div>',
            unsafe_allow_html=True,
        )
        labels = [f'{o["letter"]}) {o["text"]}' for o in q["options"]]
        selected = st.radio(
            f"Question {q['number']}", labels, index=None, key=key,
            label_visibility="collapsed",
        )
        if selected:
            letter = str(selected)[:1].upper()
            options = {o["letter"]: o["text"] for o in q["options"]}
            answer = q["answer"]
            explanation = str(q.get("explanation") or "").strip()
            if letter == answer:
                st.markdown(
                    f'<div class="quiz-feedback ok">{ui.icon("check-circle", 14)}<div>'
                    f'<b>Correct.</b> {ui.esc(options.get(answer, ""))}'
                    f'{(" " + ui.esc(explanation)) if explanation else ""}</div></div>',
                    unsafe_allow_html=True,
                )
            else:
                st.markdown(
                    f'<div class="quiz-feedback err">{ui.icon("alert", 14)}<div>'
                    f'<b>Not quite — the correct answer is {answer}) {ui.esc(options.get(answer, ""))}.</b>'
                    f'{(" " + ui.esc(explanation)) if explanation else ""}</div></div>',
                    unsafe_allow_html=True,
                )
        st.markdown('<div style="height:.35rem"></div>', unsafe_allow_html=True)


def render_flashcard_preview() -> None:
    """Flip / review UI for generated flashcards; the underlying Markdown stays editable."""
    ss = st.session_state
    text = ss.docs.get("flashcards", "")
    cards = parse_flashcards(text)
    if not cards:
        st.markdown(text)
        st.caption("This flashcard deck could not be parsed into cards. Use Edit to adjust it, or refresh the view.")
        return

    sig = hashlib.sha1(text.encode("utf-8")).hexdigest()[:10]
    total = len(cards)
    idx_key, flip_key, state_key, seen_key = (f"flash_idx_{sig}", f"flash_flip_{sig}",
                                              f"flash_showing_{sig}", f"flash_seen_{sig}")
    # `flip_key` is the button's own key (Streamlit owns its value); the card face lives in
    # `state_key`, which we are free to change after the button reports a click.
    if not isinstance(ss.get(seen_key), set):
        ss[seen_key] = set()
    idx = int(ss.get(idx_key, 0) or 0) % total
    flipped = bool(ss.get(state_key, False))
    seen = ss[seen_key]
    if flipped:
        seen.add(idx)

    c_info, c_reset = st.columns([4, 1.2], vertical_alignment="center")
    with c_info:
        st.markdown(
            f'<div class="flash-meter"><span><b>Card {idx + 1}</b> of {total}</span>'
            f'<span><b>{len(seen)}</b> reviewed · <b>{total - len(seen)}</b> to go</span></div>',
            unsafe_allow_html=True,
        )
    with c_reset:
        if st.button("Restart", key=f"flash_reset_{sig}", width="stretch",
                     disabled=len(seen) == 0 and idx == 0 and not flipped,
                     help="Start the deck again from card 1"):
            ss[idx_key], ss[state_key], ss[seen_key] = 0, False, set()
            st.rerun()

    card = cards[idx]
    side = "back" if flipped else ""
    label = "Answer" if flipped else "Concept"
    body = card["back"] if flipped else card["front"]
    body_cls = "flash-side answer" if flipped else "flash-side"
    st.markdown(
        f'<div class="flash-card {side}"><span class="flash-label">{label} · card {idx + 1}/{total}</span>'
        f'<div class="{body_cls}">{ui.esc(body)}</div></div>',
        unsafe_allow_html=True,
    )
    c_prev, c_flip, c_next = st.columns([1, 2.2, 1], gap="small")
    with c_prev:
        if st.button(":material/arrow_back: Previous", key=f"flash_prev_{sig}", width="stretch", disabled=total <= 1):
            ss[idx_key] = (idx - 1) % total
            ss[state_key] = False
            st.rerun()
    with c_flip:
        flip_label = ":material/flip: Back to concept" if flipped else ":material/flip: Show answer"
        if st.button(flip_label, key=flip_key, width="stretch", type="primary"):
            ss[state_key] = not flipped
            if not flipped:
                ss[seen_key].add(idx)
            st.rerun()
    with c_next:
        if st.button("Next :material/arrow_forward:", key=f"flash_next_{sig}", width="stretch", disabled=total <= 1):
            ss[idx_key] = (idx + 1) % total
            ss[state_key] = False
            st.rerun()
    st.caption("Flipping a card marks it as reviewed. The deck stays plain Markdown in Edit, so you can revise any "
               "concept or answer.")


def render_material_preview(tab: str) -> None:
    if tab == "quizzes":
        render_quiz_preview()
    elif tab == "flashcards":
        render_flashcard_preview()
    else:
        render_preview(tab)


def render_editor(tab: str) -> None:
    ss = st.session_state
    st.text_area(
        f"Edit {VIEW_META[tab].short}", value=ss.docs[tab], key=f"edit_{tab}_{ss.nonce[tab]}",
        height=520, label_visibility="collapsed",
        placeholder=f"Begin editing the {VIEW_META[tab].short.lower()} here…",
        help="Click outside the box (or press Ctrl+Enter) to apply, then press Save.",
    )


def workspace_toolbar(engine: SifraEngine, ready: bool, pending: list[str]) -> None:
    """Unified material toolbar: view tabs, mode toggle, and compact actions."""
    ss = st.session_state
    tab = ss.active_tab
    editable = tab in TABS

    def tab_label(t: str) -> str:
        return TAB_META[t].label

    with st.container(key="doctoolbar"):
        c_tabs, c_mode, c_act = st.columns([4.2, 3.1, 4.7], gap="medium", vertical_alignment="center")
        with c_tabs:
            st.segmented_control("View", TABS, key="tab_sel", label_visibility="collapsed",
                                 disabled=not ready, format_func=tab_label)
        with c_mode:
            st.segmented_control("Mode", MODES, key="mode", label_visibility="collapsed",
                                 disabled=not ready or not editable)
        with c_act:
            a_save, a_ref, a_hist, a_app, a_exp = st.columns(
                [1.3, 0.8, 0.8, 1.65, 0.8], gap="small", vertical_alignment="center")
            with a_save:
                save_label = "Save" if pending or not ready else "Saved"
                if st.button(save_label, key="save", type="primary" if pending else "secondary",
                             width="stretch", disabled=not ready or not pending,
                             help="Save your edits to the learning material. Related views are flagged out of date, never auto-regenerated."):
                    save_all(engine)
                    st.rerun()
            with a_ref:
                if st.button(":material/refresh:", key="refresh", width="stretch",
                             help="Generate a fresh version of this view only from the approved source. You can undo it.",
                             disabled=not ready or not editable):
                    regenerate(engine, tab)
                    st.rerun()
            with a_hist:
                with st.popover(":material/history:", width="stretch", disabled=not ready or not editable,
                                help="Restore an earlier draft"):
                    n = len(ss.history.get(tab, []))
                    if st.button(f"Undo last change ({n})", key="undo", disabled=n == 0, width="stretch"):
                        restore(tab, "undo"); st.rerun()
                    if st.button("Reset to first draft", key="orig", disabled=tab not in ss.originals
                                 or ss.docs[tab] == ss.originals.get(tab), width="stretch"):
                        restore(tab, "original"); st.rerun()
            with a_app:
                if ss.approved:
                    st.button("Approved", key="approve_done", width="stretch", disabled=True)
                else:
                    st.button("Approve", key="approve", width="stretch",
                              disabled=not ready, on_click=approve)
            with a_exp:
                with st.popover(":material/download:", width="stretch", disabled=not (ready and ss.approved),
                                help="Export the approved document"):
                    # Streamlit still executes the body of a disabled popover, so gate the build explicitly.
                    if ready and ss.approved and ss.approved_at:
                        stem = file_stem(ss.topic or "learning material",
                                         datetime.fromisoformat(ss.approved_at))
                        docs_t = tuple(sorted(ss.docs.items()))
                        for fmt, label, mime, ext in (
                            ("pdf", ":material/picture_as_pdf: PDF document", "application/pdf", "pdf"),
                            ("docx", ":material/description: Word document",
                             "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "docx"),
                            ("md", ":material/notes: Markdown", "text/markdown", "md"),
                            ("txt", ":material/article: Plain text", "text/plain", "txt"),
                            ("json", ":material/data_object: JSON (structured)",
                             "application/json", "json"),
                        ):
                            st.download_button(label, build_export(fmt, docs_t, ss.topic, ss.file_name,
                                                                   ss.approved_at),
                                               file_name=f"{stem}.{ext}", mime=mime, width="stretch",
                                               on_click="ignore", key=f"dl_{fmt}")


def source_review_block(engine: SifraEngine) -> None:
    """Full editable source text + raw original + explicit Save & Approve (teacher edit step)."""
    ss = st.session_state
    if not ss.get("source_kind"):
        return
    busy = ss.stage == "generating"
    kind_label = SOURCE_KIND_LABELS.get(ss.source_kind, "Source")
    words = count_words(ss.docs.get("transcript", ""))
    approved = bool(ss.source_approved)
    bits = [ui.esc(kind_label), ui.esc(ss.source_label or "Source")]
    if ss.source_meta.get("pages"):
        bits.append(f"{ss.source_meta['pages']} page(s)")
    if ss.source_meta.get("method") == "ocr":
        bits.append("OCR")
    chip = (f'<span class="chip ok">{ui.icon("check", 11)} Source approved</span>' if approved
            else f'<span class="chip warn">{ui.icon("edit", 11)} Needs Save &amp; Approve</span>')
    st.markdown(ui.h(f"""<div style="padding:.15rem .15rem .3rem;display:flex;justify-content:space-between;gap:1rem">
      <div style="min-width:0;flex:1"><div class="eyebrow">02 / Source text · teacher edit</div>
      <div class="ws-title" style="font-size:21px">{ui.esc(ss.source_title) or 'Source text'}</div>
      <div class="ws-meta"><span>{' · '.join(bits)}</span><i></i><span>{words:,} words</span></div></div>
      <div style="padding-top:.15rem">{chip}</div></div>"""), unsafe_allow_html=True)
    if ss.source_kind == "pdf" and ss.get("pdf_skip_edit") and not busy:
        st.markdown(f'<div class="note ok">{ui.icon("check-circle", 13)}<div><b>PDF ready — editing skipped.</b> '
                    'Choose any output in <b>03 / Generate learning material</b> below. You can reopen the PDF '
                    'text at any time.</div></div>', unsafe_allow_html=True)
        if st.button(":material/edit: Edit PDF text", key="edit_pdf_source", width="stretch", disabled=busy):
            ss.pdf_skip_edit = False
            st.rerun()
        return

    if ss.source_kind == "pdf":
        st.caption("PDF extraction is ready to use as-is. Editing is optional: change the AI-cleaned text below only "
                   "if you want to, then click Save & Approve source — or skip editing and generate right away.")
        if approved:
            if st.button(":material/fast_forward: Skip Edit & Generate", key="skip_pdf_edit", width="stretch",
                         help="Keep the extracted PDF text as approved and go straight to the Generate buttons."):
                ss.pdf_skip_edit = True
                toast("PDF kept as-is — choose which material to generate below.", ":material/fast_forward:")
                st.rerun()
    else:
        st.caption("Review the cleaned source text below. Edit freely, then click Save & Approve source — that "
                   "approved version is what every generator uses.")

    view = ss.get("source_view_mode") if ss.get("source_view_mode") in ("cleaned", "original") else "cleaned"
    c_view, c_note = st.columns([1.5, 3.5], vertical_alignment="center")
    with c_view:
        view = st.segmented_control(
            "Source version", ["cleaned", "original"], key="source_view_mode",
            label_visibility="collapsed", disabled=busy,
            format_func=lambda v: "AI-Cleaned" if v == "cleaned" else "Original",
        ) or "cleaned"
    with c_note:
        if view == "original":
            st.caption("Original source before any cleanup or teacher edits — always preserved untouched.")
        else:
            st.caption("Working copy used for generation after Save & Approve. Switch to Original to compare or restore.")

    raw = ss.get("source_raw", "") or ""
    if view == "original":
        st.text_area("Original source (read-only)", value=raw, height=300, disabled=True,
                     key=f"raw_source_{ss.get('source_hash', 'x')[:12]}", label_visibility="collapsed")
        c_restore, c_dl_raw = st.columns([1.7, 1.5], gap="small", vertical_alignment="center")
        with c_restore:
            if st.button(":material/restore: Copy original into the editor", key="restore_original_source",
                         width="stretch", disabled=busy or clean_extracted_text(raw) == ss.docs.get("transcript", "")):
                ss.docs["transcript"] = clean_extracted_text(raw)
                ss.nonce["transcript"] = ss.nonce.get("transcript", 0) + 1
                ss.touched.add("transcript")
                ss.source_approved = False
                ss.source_saved_at = None
                ss.source_dirty = True
                ss.stale |= {t for t in TABS if ss.docs.get(t, "").strip()}
                if ss.approved:
                    ss.approved, ss.approved_at = False, None
                toast("Original copied into the editor — Save & Approve source to use it.", ":material/restore:")
                st.rerun()
        with c_dl_raw:
            st.download_button(":material/download: Download original (.txt)", data=raw.encode("utf-8"),
                               file_name=f"{file_stem(ss.source_title or 'source', datetime.now())}-original.txt",
                               mime="text/plain", key="dl_raw_source", width="stretch", on_click="ignore")
    else:
        st.text_area("Edit source text", value=ss.docs.get("transcript", ""),
                     key=f"edit_transcript_{ss.nonce.get('transcript', 0)}",
                     height=300, label_visibility="collapsed", disabled=busy,
                     placeholder="The source text will appear here…",
                     help="Click outside the box (or press Ctrl+Enter) to apply, then press Save & Approve source.")
        if ss.source_dirty:
            st.caption("Unsaved source changes — generation stays locked until you Save & Approve the source.")

    if ss.source_warning:
        st.markdown(f'<div class="note info">{ui.icon("info", 13)}<div>{ui.esc(ss.source_warning)}</div></div>',
                    unsafe_allow_html=True)
    c_save, c_ai, c_meta = st.columns([2.1, 1.4, 1.7], gap="small", vertical_alignment="center")
    with c_save:
        if st.button(":material/verified: Save & Approve source", key="save_source",
                     type="primary" if not approved else "secondary", width="stretch", disabled=busy):
            save_source()
            st.rerun()
    with c_ai:
        if st.button(":material/auto_fix_high: AI cleanup", key="ai_cleanup", width="stretch",
                     disabled=busy or not (ss.get("source_raw") or "").strip(),
                     help="Clean the original source with Gemini (strictly faithful; long text is cleaned in ordered chunks). The original is always kept."):
            run_source_cleanup(engine)
            st.rerun()
    with c_meta:
        if approved and ss.source_saved_at:
            st.caption(f"Approved at {ss.source_saved_at}")
        elif not engine.generation_configured:
            st.caption("Connect Google Gemini in the sidebar to run AI cleanup and generation.")
        else:
            st.caption("The approved source feeds every generator.")


def generate_block(engine: SifraEngine) -> None:
    """Four independent, on-demand generation buttons — one output each, never auto-generated."""
    ss = st.session_state
    source_ready = bool(ss.get("source_approved")) and len(approved_source_text().strip()) >= 20
    busy = ss.stage == "generating"
    st.markdown(ui.h("""<div style="padding:.35rem .15rem .1rem">
      <div class="eyebrow">03 / Generate learning material</div>
      <p class="p-muted" style="margin:.15rem 0 0">Choose one output at a time. Each button generates only
      its own view from your latest approved source text.</p></div>"""), unsafe_allow_html=True)
    cols = st.columns(4, gap="small")
    for col, t in zip(cols, TABS):
        with col:
            exists = bool(ss.docs.get(t, "").strip())
            meta = TAB_META[t]
            label = f"{'Regenerate' if exists else 'Generate'} {meta.label}"
            disabled = busy or not source_ready or not engine.generation_configured
            if st.button(label, key=f"gen_{t}", width="stretch", disabled=disabled,
                         type="secondary" if exists else "primary",
                         help=f"Generate only {meta.label.lower()} from the approved source text. Nothing else is generated."):
                generate_one(engine, t)
                st.rerun()
    if ss.get("error") and ss.get("failed_phase") == "generate":
        st.markdown(f'<div class="note">{ui.icon("alert", 13)}<div><b>Generation failed.</b> '
                    f'{ui.esc(ss.error)}</div></div>', unsafe_allow_html=True)
    if not source_ready:
        st.caption("Save & Approve the source text above to unlock the four generate buttons.")
    elif not engine.generation_configured:
        st.caption("Connect Google Gemini in the sidebar to enable generation.")
    else:
        st.caption("Each button generates only that output. Untouched outputs stay empty until you request them.")


def workspace_panel(engine: SifraEngine):
    ss = st.session_state
    has_mats = any_materials()
    ready = has_mats and bool(ss.source_approved) and ss.stage != "generating"
    busy = ss.stage == "generating"
    tab = ss.active_tab if ss.active_tab in TABS else "notes"
    pending = unsaved_material_tabs()
    with st.container(key="workspace"):
        src_words = count_words(ss.docs.get("transcript", ""))
        if ss.approved:
            chip = f'<span class="chip ok">{ui.icon("shield", 11)} Teacher approved</span>'
        elif busy:
            chip = f'<span class="chip warn">{ui.icon("clock", 11)} Generating</span>'
        elif ready and pending:
            chip = f'<span class="chip warn">{len(pending)} unsaved</span>'
        elif ss.stage == "review_source" and ss.get("source_kind"):
            chip = f'<span class="chip warn">{ui.icon("edit", 11)} Source needs approval</span>'
        elif ready:
            chip = (f'<span class="chip ok">{ui.icon("check", 11)} Saved</span>' if ss.saved_at
                    else '<span class="chip">Draft · awaiting review</span>')
        elif ss.get("source_approved"):
            chip = f'<span class="chip ok">{ui.icon("check", 11)} Source approved</span>'
        else:
            chip = '<span class="chip">Not started</span>'
        meta = ""
        if ss.get("source_kind"):
            meta = f'<i></i><span>{src_words:,} words in source</span>'
            if ss.source_saved_at:
                meta += f'<i></i><span>Source saved {ss.source_saved_at}</span>'
        st.markdown(ui.h(f"""<div style="padding:.15rem .15rem 0;display:flex;justify-content:space-between;gap:1rem">
          <div style="min-width:0;flex:1"><div class="eyebrow">Learning workspace</div>
          <div class="ws-title">{ui.esc(ss.topic) or 'Teacher workspace'}</div>
          <div class="ws-meta"><span>{ui.esc(ss.get('source_label') or ss.file_name) or 'Awaiting a source'}</span>{meta}</div></div>
          <div style="padding-top:.15rem">{chip}</div></div>"""), unsafe_allow_html=True)

        if not ss.get("source_kind"):
            st.markdown(ui.empty_state(False, ss.error), unsafe_allow_html=True)
            return None

        source_review_block(engine)
        generate_block(engine)

        if not has_mats:
            st.divider()
            st.markdown(ui.empty_state(True, ss.error), unsafe_allow_html=True)
            return None

        st.divider()
        if not ss.docs.get(tab, "").strip():
            tab = next((t for t in TABS if ss.docs.get(t, "").strip()), "notes")
            ss.active_tab = tab
            ss.tab_sel = tab
        slot = st.empty()
        workspace_toolbar(engine, ready, pending)
        with slot.container():
            words = count_words(ss.docs[tab])
            meta_t = TAB_META[tab]
            st.markdown(f'<div class="tabcap"><div><span class="dot"></span>{meta_t.description}</div>'
                        f'<span class="r">{words:,} words · {ss.mode}</span></div>', unsafe_allow_html=True)
            if tab in ss.stale:
                c1, c2 = st.columns([4, 1.3], vertical_alignment="center")
                c1.markdown(f'<div class="note">{ui.icon("alert", 13)}<div><b>This view is out of date.</b> '
                            'The source or an upstream view changed, or you edited this view yourself. Sifra One never '
                            'overwrites your edits automatically — regenerate this view explicitly if you want a fresh '
                            'draft from the approved source.</div></div>', unsafe_allow_html=True)
                if c2.button("Update now", key="refresh_stale", width="stretch", disabled=not ready):
                    regenerate(engine, tab); st.rerun()
            mode = ss.mode or "Split"
            if mode == "Edit":
                render_editor(tab)
            elif mode == "Preview":
                render_material_preview(tab)
            else:
                left_c, right_c = st.columns(2, gap="medium")
                with left_c:
                    render_editor(tab)
                with right_c:
                    render_material_preview(tab)
            st.markdown(f'<div class="doc-end">End of {meta_t.short.lower()}</div>', unsafe_allow_html=True)
        return slot


def provider_settings_popover(engine: SifraEngine) -> None:
    ss = st.session_state
    with st.popover(":material/tune: Providers · Gemini", width="stretch"):
        st.markdown('<div class="eyebrow">AI provider</div>', unsafe_allow_html=True)
        st.markdown("**Google Gemini** is the single provider for source cleanup, learning material, chat and "
                    "transcription.")
        models = get_available_models()
        if models:
            st.selectbox(
                "Gemini model", models, key="selected_model",
                help="Google Gemini models only. The selected model is tried first; the remaining Gemini models "
                     "act as automatic fallbacks.",
            )
        st.caption("Connection: " + ("Gemini key received" if engine.keys else "Gemini key not added yet"))
        st.divider()
        st.markdown('<div class="eyebrow">Voice-to-Text</div>', unsafe_allow_html=True)
        st.caption("Recordings are converted to speech audio with FFmpeg, split into 4-minute sections with a "
                   "2-second overlap, and transcribed in parallel with Gemini.")
        st.caption(f"Each section has a {get_transcription_timeout_s()}-second limit with up to "
                   f"{TRANSCRIBE_CHUNK_RETRIES} automatic retries.")
        st.caption("Status: " + ("Ready" if engine.transcription_configured else "Gemini key not added yet"))
        st.caption("Source cleanup and all four outputs always run on Gemini; no other AI provider is used.")


# ============================================================== voice-to-text tab
def sync_voice_editor() -> None:
    ss = st.session_state
    key = f"voice_edit_{ss.get('voice_nonce', 0)}"
    if key in ss and ss[key] is not None and ss[key] != ss.get("voice_transcript", ""):
        ss.voice_transcript = ss[key]


def _transcription_watchdog(dur: float | None, timeout_s: float) -> float:
    """Generous overall watchdog: conversion time + every parallel wave's timeout and retries."""
    chunk = max(1, int(TRANSCRIBE_CHUNK_SECONDS))
    workers = max(1, int(TRANSCRIBE_MAX_WORKERS))
    retries = max(1, int(TRANSCRIBE_CHUNK_RETRIES))
    chunks = max(1, math.ceil((dur or 0) / chunk)) if dur else 1
    waves = math.ceil(chunks / min(workers, chunks))
    return 300.0 + waves * retries * (timeout_s + 8.0) + 60.0


def run_transcription(engine: SifraEngine) -> None:
    """Transcribe with live stage updates (Converting → Splitting → Transcribing X/Y → Stitching),
    an explicit watchdog, persistent save, and clear errors."""
    ss = st.session_state
    if not ss.get("file_path"):
        ss.voice_error = "Choose an audio or video file first."
        toast(ss.voice_error, ":material/error:")
        return
    if not engine.transcription_configured:
        ss.voice_error = "Voice-to-Text is not connected to Google Gemini yet. Open Providers in the sidebar to check the connection."
        toast(ss.voice_error, ":material/key:")
        return
    if ss.get("voice_busy"):
        return
    timeout_s = get_transcription_timeout_s()
    progress: dict = {"stage": "converting", "done": 0, "total": 1, "chunk": 0}
    dur = ss.audio_info.duration if ss.audio_info else None
    t0 = time.monotonic()
    deadline = t0 + _transcription_watchdog(dur, timeout_s)
    chunk_minutes = max(1, int(TRANSCRIBE_CHUNK_SECONDS) // 60)
    ss.voice_error = None
    ss.voice_busy = True
    pool = ThreadPoolExecutor(max_workers=1)
    ok = False
    try:
        with st.status("Preparing the recording…", expanded=True) as status:
            fut = pool.submit(engine.transcribe, ss.file_path, ss.mime, ss.file_name, ss.file_ext,
                              dur, progress, timeout_s)
            bar = st.progress(0.03, text="Preparing the recording…")
            last_label = ""
            while not fut.done():
                elapsed = int(time.monotonic() - t0)
                stage = str(progress.get("stage") or "converting")
                total = max(1, int(progress.get("total", 1) or 1))
                done = int(progress.get("done", 0) or 0)
                if stage == "splitting":
                    frac = 0.16
                    bar_text = (f"Splitting into {chunk_minutes}-minute sections with "
                                f"{TRANSCRIBE_CHUNK_OVERLAP_S}-second overlap…")
                    label = f"Splitting into {chunk_minutes}-minute sections"
                elif stage == "transcribing":
                    frac = 0.2 + 0.7 * (done / total)
                    if total > 1:
                        current = min(total, done + 1)
                        bar_text = f"Transcribing chunk {current}/{total} · {done} of {total} complete"
                        label = f"Transcribing chunk {current}/{total}"
                    else:
                        bar_text = "Transcribing the recording with Gemini…"
                        label = "Transcribing the recording"
                elif stage == "stitching":
                    frac, bar_text, label = 0.94, "Stitching sections in order and removing overlaps…", "Stitching transcript"
                elif stage == "done":
                    frac, bar_text, label = 0.98, "Finishing the transcript…", "Finishing transcript"
                else:  # converting
                    frac = 0.08
                    bar_text = "Converting audio to mono 16 kHz speech format…"
                    label = "Converting audio for transcription"
                line = f"{label} · {elapsed}s elapsed"
                if line != last_label:
                    last_label = line
                    status.update(label=line)
                bar.progress(min(0.98, frac), text=f"{bar_text} · {elapsed}s elapsed")
                if time.monotonic() > deadline:
                    fut.cancel()
                    raise SifraError("AUDIO_TIMEOUT", FRIENDLY["AUDIO_TIMEOUT"])
                time.sleep(0.4)
            text = fut.result()
            status.update(label="Saving the transcript…")
            bar.progress(0.99, text="Cleaning and saving the transcript…")
            text = clean_transcript(text)
            if len(text.strip()) < 20:
                raise SifraError("EMPTY_RESPONSE",
                                 "No speech could be found in this recording. Check the audio and try again.")
            name = ss.video_name or ss.file_name or "Recording"
            title = title_from_filename(name)
            rec = cache.save_transcript({"text": text, "name": title, "source_file": name,
                                         "duration_s": dur, "elapsed_s": round(time.monotonic() - t0, 1)})
            save_err = rec.get("save_error")
            ss.update(voice_transcript=text, voice_transcript_id=rec.get("id", ""),
                      voice_transcript_name=rec.get("name", title),
                      voice_saved_at="" if save_err else rec.get("saved_at_iso", ""),
                      voice_nonce=ss.get("voice_nonce", 0) + 1)
            if save_err:
                ss.voice_error = f"The transcript is ready here, but it could not be saved to the library: {save_err}"
                toast(ss.voice_error, ":material/error:")
                bar.progress(1.0, text=f"Transcript ready · {count_words(text):,} words (not saved to library)")
                status.update(label=f"Transcript ready ({count_words(text):,} words) — download it to keep a copy",
                              state="error")
            else:
                bar.progress(1.0, text=f"Saved · {count_words(text):,} words")
                status.update(label=f"Transcript ready and saved ({count_words(text):,} words)", state="complete")
                ok = True
    except Exception as exc:  # noqa: BLE001
        ss.voice_error = friendly_error(exc)
        toast(ss.voice_error, ":material/error:")
    finally:
        pool.shutdown(wait=False)
        ss.voice_busy = False
    if ok:
        toast("Transcript saved. Download it, or send it to the Learning workspace for teacher editing.",
              ":material/check_circle:")


def voice_save_current() -> None:
    ss = st.session_state
    text = clean_transcript(ss.get("voice_transcript", ""))
    if len(text.strip()) < 20:
        toast("There is no transcript to save yet.", ":material/error:")
        return
    rec = cache.save_transcript({"id": ss.get("voice_transcript_id") or None, "text": text,
                                 "name": ss.get("voice_transcript_name") or "Recording transcript",
                                 "source_file": ss.video_name or ss.file_name})
    save_err = rec.get("save_error")
    ss.update(voice_transcript=text, voice_transcript_id=rec.get("id", ""),
              voice_transcript_name=rec.get("name") or "Recording transcript",
              voice_saved_at="" if save_err else rec.get("saved_at_iso", ""),
              voice_nonce=ss.get("voice_nonce", 0) + 1)
    if save_err:
        toast(f"The transcript is kept in this editor, but saving to the library failed: {save_err}",
              ":material/error:")
    else:
        toast("Transcript saved to the transcript library.", ":material/save:")


def voice_use_current(engine: SifraEngine | None = None) -> bool:
    """Send the current voice transcript into the main Teacher edit workflow (guarded)."""
    ss = st.session_state
    text = clean_transcript(ss.get("voice_transcript", ""))
    if len(text.strip()) < 20:
        toast("Transcribe a recording or load a saved transcript first.", ":material/error:")
        return False
    if not guard_replace_source():
        return False
    name = ss.get("voice_transcript_name") or title_from_filename(ss.video_name or ss.file_name or "Recording")
    ok = load_source("voice", text, name, ss.video_name or ss.file_name or "Voice recording",
                     meta={"transcript_id": ss.get("voice_transcript_id", ""), "origin": "voice-to-text"})
    if not ok:
        return False
    ss.page_nav = "workspace"
    ss.page = "workspace"
    toast("Transcript loaded into the Learning workspace Teacher edit — review it, then Save & Approve source.",
          ":material/arrow_forward:")
    return True


def transcription_page(engine: SifraEngine) -> None:
    """Dedicated Voice-to-Text screen: upload audio/video, transcribe, save, then send to the workspace."""
    ss = st.session_state
    sync_voice_editor()
    busy = bool(ss.get("voice_busy"))
    tr_text = ss.get("voice_transcript", "")
    tr_words = count_words(tr_text)

    left, right = st.columns([34, 66], gap="medium")
    with right:
        with st.container(key="tr_right"):
            if tr_text and ss.get("voice_saved_at"):
                chip = f'<span class="chip ok">{ui.icon("check", 11)} Transcript saved</span>'
            elif tr_text:
                chip = f'<span class="chip warn">{ui.icon("edit", 11)} Transcript ready · not saved</span>'
            elif busy:
                chip = f'<span class="chip warn">{ui.icon("clock", 11)} Transcribing</span>'
            else:
                chip = '<span class="chip">Awaiting transcription</span>'
            meta_bits = [ui.esc(ss.video_name or ss.file_name) or "No recording transcribed yet"]
            dur = ss.audio_info.duration if ss.get("audio_info") else None
            if tr_text and dur:
                meta_bits.append(format_clock(dur))
            meta_bits.append(f"{tr_words:,} words")
            if tr_text and ss.get("voice_saved_at"):
                meta_bits.append("saved " + ui.esc(str(ss.voice_saved_at).replace("T", " ")[:16]))
            st.markdown(ui.h(f"""<div style="padding:.35rem .15rem 0;display:flex;justify-content:space-between;gap:1rem">
              <div style="min-width:0;flex:1"><div class="eyebrow">Voice-to-Text · transcript</div>
              <div class="ws-title">{ui.esc(ss.get('voice_transcript_name') or 'Recording transcript')}</div>
              <div class="ws-meta"><span>{' · '.join(meta_bits)}</span></div></div>
              <div style="padding-top:.2rem">{chip}</div></div>"""), unsafe_allow_html=True)

            if tr_text:
                st.caption("Transcript — edit freely if needed, then Save transcript. Use it in the Learning workspace to "
                           "review/approve the source and generate learning material on demand.")
                st.text_area("Voice transcript", value=tr_text, key=f"voice_edit_{ss.get('voice_nonce', 0)}",
                             height=320, label_visibility="collapsed", disabled=busy,
                             help="Edits are kept in this editor; click Save transcript to update the saved copy.")
                c_save, c_dl, c_use = st.columns([1.4, 1.2, 2.6], gap="small", vertical_alignment="center")
                with c_save:
                    if st.button(":material/save: Save transcript", key="voice_save", width="stretch", disabled=busy):
                        voice_save_current()
                        st.rerun()
                with c_dl:
                    st.download_button(":material/download: Download .txt", data=tr_text.encode("utf-8"),
                                       file_name=f"{file_stem(ss.get('voice_transcript_name') or 'transcript', datetime.now())}.txt",
                                       mime="text/plain", key="voice_download", width="stretch", on_click="ignore")
                with c_use:
                    if st.button(":material/arrow_forward: Send to Learning workspace", key="voice_use",
                                 type="primary", width="stretch", disabled=busy,
                                 help="Opens this transcript in the Learning workspace Teacher edit step — never auto-approved, nothing generated automatically."):
                        if voice_use_current(engine):
                            st.rerun()
                if ss.get("voice_saved_at"):
                    st.markdown(f'<div class="note ok">{ui.icon("check-circle", 13)}<div><b>Saved to the transcript '
                                f'library</b> · {ui.esc(str(ss.voice_saved_at).replace("T", " "))}<br>Reopen it any time '
                                'from “Saved transcripts” on the left, or download it as a standalone .txt file.</div></div>',
                                unsafe_allow_html=True)
            else:
                st.markdown(ui.h(f"""<div class="empty"><div class="empty-card">
                  <div class="empty-head"><span class="eyebrow">Voice-to-Text studio</span>
                  <span class="chip">{ui.icon("mic", 11)} Audio / video only</span></div>
                  <div class="empty-title">Transcribe first. Then teach with it.</div>
                  <p class="empty-lead">Upload an audio or video lecture on the left and press Transcribe. The transcript
                  is saved automatically — download it as .txt or send it to the Learning workspace, where it opens in
                  the Teacher edit step. No learning material is generated automatically.</p>
                  <div class="empty-foot">{ui.icon("check", 12)} Upload → Transcribe → Save → Use in Learning workspace</div>
                  </div></div>"""), unsafe_allow_html=True)

    with left:
        with st.container(key="tr_left"):
            st.markdown(ui.h("""<div style="padding:.35rem .15rem 0">
              <div class="eyebrow">Source recording · audio / video</div>
              <div class="h-card" style="font-size:19px">Voice to text.</div>
              <p class="p-muted">Every recording is converted to speech-grade mono audio. Recordings longer than
              4 minutes are split into ordered 4-minute sections with a 2-second overlap, transcribed in parallel
              (up to 4 at once) and stitched back automatically.</p></div>"""),
                        unsafe_allow_html=True)
            st.markdown('<div class="ftypes">' + "".join(
                f'<span class="ftype">{e.lstrip(".").upper()}</span>' for e in MEDIA_EXTENSIONS) + "</div>",
                unsafe_allow_html=True)
            up_key = f"uploader_{ss.uploader_nonce}"
            st.file_uploader(
                "Lecture recording", type=[e.lstrip(".") for e in MEDIA_EXTENSIONS],
                label_visibility="collapsed", disabled=busy, key=up_key,
                help=f"Audio (MP3, WAV, M4A, AAC) or Video (MP4, MOV, MKV, WEBM, AVI, M4V) · up to {format_bytes(get_max_audio_mb() * 1024 * 1024)}",
                on_change=lambda: accept_upload(ss.get(up_key)) if ss.get(up_key) is not None else None,
            )
            if ss.inline_error:
                st.markdown(f'<div class="note">{ui.icon("alert", 13)}<div>{ui.esc(ss.inline_error)}</div></div>',
                            unsafe_allow_html=True)
            if not engine.transcription_configured:
                st.markdown(f'<div class="note info">{ui.icon("info", 13)}<div>Sifra One is not connected to Google '
                            'Gemini yet. Open <b>Providers</b> in the sidebar to check the connection — '
                            'Voice-to-Text unlocks as soon as Gemini is connected.</div></div>', unsafe_allow_html=True)
            if ss.get("file_path"):
                if ss.is_video and ss.video_name:
                    st.markdown(f'<div class="note ok">{ui.icon("film", 13)}<div><b>Video audio extracted</b> · '
                                f'{ui.esc(ss.video_name)} converted to speech audio via FFmpeg.</div></div>',
                                unsafe_allow_html=True)
                audio_panel()
            if ss.get("voice_error"):
                st.markdown(f'<div class="note">{ui.icon("alert", 13)}<div><b>Transcription needs attention.</b><br>'
                            f'{ui.esc(ss.voice_error)}</div></div>', unsafe_allow_html=True)
            if busy:
                label = ":material/hourglass_top: Transcribing…"
            elif ss.get("voice_error"):
                label = ":material/refresh: Retry transcription"
            else:
                label = ":material/mic: Transcribe audio / video"
            if st.button(label, key="transcribe_btn", type="primary", width="stretch",
                         disabled=(not ss.get("file_path")) or busy):
                run_transcription(engine)
                st.rerun()
            st.caption(f"Each 4-minute section has a {get_transcription_timeout_s()}-second limit with up to "
                       f"{TRANSCRIBE_CHUNK_RETRIES} automatic retries. If a section still fails, the error explains "
                       "what to try next.")

            st.divider()
            st.markdown('<div class="eyebrow" style="margin:.1rem 0 .3rem">Saved transcripts</div>', unsafe_allow_html=True)
            query = st.text_input("Search saved transcripts", key="voice_library_query",
                                  placeholder="Search by title or words in the transcript…",
                                  label_visibility="collapsed")
            records = cache.list_transcripts(50, query.strip())
            if not records:
                if query.strip():
                    st.caption("No saved transcripts match that search.")
                else:
                    st.caption("Saved transcripts appear here so you can reopen, rename or delete them in a later session.")
            else:
                ids = [r["id"] for r in records]
                if ss.get("voice_saved_select") not in ids:
                    # Picking a default for a selectbox must happen before the widget is instantiated.
                    ss["voice_saved_select"] = ids[0]

                def _rec_label(rid: str) -> str:
                    rec = next((r for r in records if r["id"] == rid), None) or {}
                    when = str(rec.get("saved_at_iso") or "").replace("T", " ")[:16]
                    wc = rec.get("word_count") or count_words(rec.get("text", ""))
                    return f"{rec.get('name') or 'Transcript'} · {wc:,} words · {when}"

                sel = st.selectbox("Saved transcripts", ids, format_func=_rec_label,
                                   key="voice_saved_select", label_visibility="collapsed")
                selected = next((r for r in records if r["id"] == sel), None) or {}
                dur = selected.get("duration_s")
                meta_line = f"{selected.get('word_count') or count_words(selected.get('text', '')):,} words"
                if dur:
                    meta_line += f" · {format_clock(float(dur))} recording"
                if selected.get("saved_at_iso"):
                    meta_line += " · saved " + str(selected.get("saved_at_iso")).replace("T", " ")[:16]
                st.caption(meta_line)

                st.text_input("Rename transcript", key="voice_rename_input",
                              placeholder=f"Rename “{selected.get('name') or 'Transcript'}”…",
                              label_visibility="collapsed")
                if st.button(":material/edit: Rename", key="voice_rename_saved", width="stretch", disabled=busy):
                    new_name = (ss.get("voice_rename_input") or "").strip()
                    if not new_name:
                        toast("Type a new name first.", ":material/edit:")
                    else:
                        renamed = cache.rename_transcript(sel, new_name)
                        if renamed:
                            ss.pop("voice_rename_input", None)
                            if ss.get("voice_transcript_id") == sel:
                                ss.voice_transcript_name = renamed.get("name") or new_name
                            toast("Transcript renamed.", ":material/edit:")
                        else:
                            toast("That transcript could not be renamed.", ":material/error:")
                        st.rerun()

                b1, b2 = st.columns(2, gap="small")
                with b1:
                    if st.button(":material/folder_open: Load to editor", key="voice_load_saved", width="stretch",
                                 disabled=busy):
                        rec = cache.load_transcript(sel)
                        if rec and rec.get("text"):
                            ss.update(voice_transcript=clean_transcript(rec["text"]),
                                      voice_transcript_id=rec.get("id", ""),
                                      voice_transcript_name=rec.get("name") or "Recording transcript",
                                      voice_saved_at=rec.get("saved_at_iso", ""), voice_error=None,
                                      voice_nonce=ss.get("voice_nonce", 0) + 1)
                            toast("Saved transcript loaded into the editor.", ":material/folder_open:")
                            st.rerun()
                        else:
                            toast("That saved transcript could not be loaded.", ":material/error:")
                with b2:
                    if st.button(":material/delete: Delete", key="voice_delete_saved", width="stretch", disabled=busy):
                        cache.delete_transcript(sel)
                        ss.pop("voice_saved_select", None)
                        if ss.get("voice_transcript_id") == sel:
                            ss.voice_saved_at = None
                        toast("Saved transcript deleted.", ":material/delete:")
                        st.rerun()
                if st.button(":material/arrow_forward: Send selected to Learning workspace", key="voice_use_saved",
                             width="stretch", disabled=busy):
                    rec = cache.load_transcript(sel)
                    if rec and rec.get("text"):
                        if guard_replace_source():
                            ok = load_source(
                                "voice", clean_transcript(rec["text"]),
                                rec.get("name") or title_from_filename(rec.get("source_file") or "Recording"),
                                rec.get("source_file") or "Saved transcript",
                                meta={"transcript_id": rec.get("id", ""), "origin": "voice-to-text"})
                            if ok:
                                ss.page_nav = "workspace"
                                ss.page = "workspace"
                                toast("Saved transcript loaded into the Learning workspace Teacher edit — review it, "
                                      "then Save & Approve source.", ":material/arrow_forward:")
                                st.rerun()
                    else:
                        toast("That saved transcript could not be loaded.", ":material/error:")


def build_chat_context(use_source: bool | None = None) -> str:
    ss = st.session_state
    if use_source is None:
        use_source = bool(ss.get("chat_use_source", True))
    parts = [f"Lecture topic: {ss.topic or 'Untitled lecture'}"]
    if not use_source:
        parts.append("No Learning workspace source is attached to this conversation. Answer as a helpful "
                     "teaching assistant; if the teacher refers to their source material, tell them to "
                     "switch on 'Use active Learning workspace source'.")
        return "\n\n".join(parts)
    source_text = approved_source_text().strip() or ss.docs.get("transcript", "").strip()
    if source_text:
        parts.append(f"=== CANONICAL TRANSCRIPT ===\n{source_text}")
    for t in TABS:
        content = ss.docs.get(t, "").strip()
        if content:
            flags = []
            if t in ss.touched:
                flags.append("teacher-edited")
            if t in ss.stale:
                flags.append("marked out-of-date")
            suffix = f" ({', '.join(flags)})" if flags else ""
            parts.append(f"=== {VIEW_META[t].export_label.upper()}{suffix} ===\n{content}")
    return "\n\n".join(parts)


def resolve_chat_command(user_text: str) -> str:
    stripped = user_text.strip()
    if not stripped.startswith("/"):
        return stripped
    cmd_word, _, rest = stripped.partition(" ")
    cmd_word = cmd_word.lower()
    for item in CHAT_COMMANDS:
        if item["cmd"] == cmd_word:
            base = item["prompt"]
            return f"{base}\n\nAdditional teacher focus: {rest.strip()}" if rest.strip() else base
    return stripped


def _chat_title_from(text: str) -> str:
    line = " ".join(str(text or "").split()).strip()
    if not line:
        return "New chat"
    return (line[:48].rstrip() + "…") if len(line) > 48 else line


def save_current_chat_thread() -> None:
    """Persist the open conversation so threads survive reloads and can be reopened."""
    ss = st.session_state
    if not ss.get("chat_messages"):
        return
    title = (ss.get("chat_thread_title") or "").strip()
    if not title or title == "New chat":
        first_user = next((m.get("content", "") for m in ss.chat_messages if m.get("role") == "user"), "")
        title = _chat_title_from(first_user)
    rec = cache.save_chat_thread({"id": ss.get("chat_thread_id") or None, "title": title,
                                  "messages": ss.chat_messages})
    if rec.get("save_error"):
        ss.chat_save_error = "This conversation could not be saved to chat history. You can still read it here."
        return
    ss.chat_thread_id = rec.get("id", "")
    ss.chat_thread_title = rec.get("title", title)
    ss.chat_save_error = ""


def new_chat_thread() -> None:
    ss = st.session_state
    ss.chat_messages = []
    ss.chat_thread_id = ""
    ss.chat_thread_title = ""
    ss.pop("chat_rename_input", None)
    ss.pop("chat_pending_prompt", None)
    ss.chat_save_error = ""


def open_chat_thread(thread_id: str) -> bool:
    rec = cache.load_chat_thread(thread_id)
    if not rec:
        return False
    ss = st.session_state
    ss.chat_messages = [dict(m) for m in (rec.get("messages") or [])
                        if isinstance(m, dict) and m.get("role") in ("user", "assistant")]
    ss.chat_thread_id = rec.get("id", "")
    ss.chat_thread_title = rec.get("title") or "New chat"
    ss.pop("chat_rename_input", None)
    ss.pop("chat_pending_prompt", None)
    ss.chat_save_error = ""
    return True


def rename_current_chat(new_name: str) -> bool:
    ss = st.session_state
    name = (new_name or "").strip()
    if not name:
        toast("Type a new chat name first.", ":material/edit:")
        return False
    if not ss.get("chat_messages"):
        toast("Start a conversation before renaming it.", ":material/edit:")
        return False
    save_current_chat_thread()
    tid = ss.get("chat_thread_id")
    if not tid:
        return False
    rec = cache.rename_chat_thread(tid, name)
    if not rec:
        toast("That chat could not be renamed.", ":material/error:")
        return False
    ss.chat_thread_title = rec.get("title", name)
    toast("Chat renamed.", ":material/edit:")
    return True


def delete_current_chat() -> None:
    ss = st.session_state
    tid = ss.get("chat_thread_id")
    if tid:
        cache.delete_chat_thread(tid)
    new_chat_thread()
    toast("Chat deleted." if tid else "Started a new chat.", ":material/delete:")


_FENCE_SPLIT = re.compile(r"(```[\w#+.-]*\n.*?```)", re.S)
_FENCE_FULL = re.compile(r"```([\w#+.-]*)\n(.*?)```", re.S)


def render_chat_content(content: str) -> None:
    """Render Markdown with fenced code blocks as st.code so each block gets a copy button."""
    text = str(content or "")
    if "```" not in text:
        st.markdown(text)
        return
    for part in _FENCE_SPLIT.split(text):
        if not part.strip():
            continue
        match = _FENCE_FULL.fullmatch(part.strip())
        if match:
            st.code(match.group(2).rstrip("\n"), language=match.group(1) or None)
        else:
            st.markdown(part.strip())


def _send_chat_turn(engine: SifraEngine, prompt_text: str, display_text: str | None = None,
                    show_stream: bool = True) -> None:
    ss = st.session_state
    shown = display_text or prompt_text
    ss.chat_messages.append({"role": "user", "content": shown})
    # Error placeholders are shown to the teacher but never sent back to the model as history.
    prior = [m for m in ss.chat_messages[:-1] if not str(m.get("content", "")).startswith("**Error:**")]
    api_messages = [*prior, {"role": "user", "content": prompt_text}]
    context = build_chat_context()
    try:
        if show_stream:
            with st.chat_message("user", avatar=":material/person:"):
                st.markdown(shown)
            with st.chat_message("assistant", avatar=":material/auto_awesome:"):
                reply = st.write_stream(engine.stream_chat(api_messages, context))
            reply = "".join(reply) if isinstance(reply, list) else str(reply or "")
        else:
            with st.spinner("Thinking with the lecture context…"):
                reply = "".join(engine.stream_chat(api_messages, context))
        reply = reply.strip()
        if not reply:
            raise SifraError("EMPTY_RESPONSE", "The assistant returned an empty reply. Please try again.")
        ss.chat_messages.append({"role": "assistant", "content": reply})
    except Exception as exc:  # noqa: BLE001
        err = friendly_error(exc)
        if show_stream:
            with st.chat_message("assistant", avatar=":material/error:"):
                st.markdown(f"**Error:** {err}")
        ss.chat_messages.append({"role": "assistant", "content": f"**Error:** {err}"})
        toast(err, ":material/error:")
    save_current_chat_thread()


# ============================================================== custom commands
CUSTOM_SCOPES = ("Transcript + study materials", "Transcript only", "Notes only")


def build_custom_context(scope: str) -> str:
    ss = st.session_state
    parts = [f"Lecture topic: {ss.topic or 'Untitled lecture'}"]
    transcript = approved_source_text().strip() or ss.docs.get("transcript", "").strip()
    if scope != "Notes only" and transcript:
        parts.append(f"=== CANONICAL TRANSCRIPT ===\n{transcript}")
    if scope == "Notes only":
        notes = ss.docs.get("notes", "").strip()
        if notes:
            parts.append(f"=== STRUCTURED LECTURE NOTES ===\n{notes}")
    elif scope == "Transcript + study materials":
        for t in TABS:
            content = ss.docs.get(t, "").strip()
            if content:
                parts.append(f"=== {VIEW_META[t].export_label.upper()} ===\n{content}")
    return "\n\n".join(parts)


def _persist_artifacts() -> None:
    ss = st.session_state
    if ss.use_cache and ss.file_hash:
        cache.merge(ss.file_hash, {"artifacts": ss.artifacts})


def artifacts_markdown() -> str:
    ss = st.session_state
    lines = [f"# {ss.topic or 'Lecture'} — Custom artefacts", ""]
    for art in ss.artifacts:
        lines += [f"## {art.get('title') or 'Untitled artefact'}", "",
                  f"*Instruction: {art.get('instruction', '')}*", "", art.get("content", ""), ""]
    return "\n".join(lines)


def run_custom_command(engine: SifraEngine, instruction: str, title: str = "",
                       scope: str | None = None) -> bool:
    ss = st.session_state
    instruction = (instruction or "").strip()
    if not instruction:
        toast("Write an instruction for the custom command first.", ":material/edit:")
        return False
    if not (ss.docs.get("transcript", "").strip() or ss.docs.get("notes", "").strip()):
        toast("Load a lecture or article first — custom commands need source material.", ":material/error:")
        return False
    if not engine.generation_configured:
        toast("Connect Google Gemini in the sidebar before running custom commands.", ":material/key:")
        return False
    scope = scope or ss.get("custom_scope", CUSTOM_SCOPES[0])
    context = build_custom_context(scope)
    try:
        with st.spinner("Creating your artefact from the source material…"):
            reply = engine.chat(
                [{"role": "user", "content": f"{instruction}\n\n{CUSTOM_COMMAND_FORMAT}"}],
                context,
            )
    except Exception as exc:  # noqa: BLE001 - surfaced as a friendly message
        toast(friendly_error(exc), ":material/error:")
        return False
    now = datetime.now()
    art_title = (title or "").strip() or instruction.splitlines()[0][:70].strip() or "Custom artefact"
    ss.artifacts.insert(0, {
        "id": f"art_{uuid.uuid4().hex[:10]}",
        "title": art_title,
        "instruction": instruction,
        "scope": scope,
        "content": reply.strip(),
        "created_at": now.isoformat(timespec="seconds"),
        "updated_at": "",
    })
    _persist_artifacts()
    toast(f"Saved “{art_title}” as a separate editable artefact.", ":material/auto_awesome:")
    return True


def custom_page(engine: SifraEngine) -> None:
    ss = st.session_state
    if ss.pop("_reset_custom_form", False):
        for key in ("custom_title_input", "custom_instruction_input"):
            ss.pop(key, None)

    has_context = bool(ss.docs.get("transcript", "").strip() or ss.docs.get("notes", "").strip())
    left, right = st.columns([32, 68], gap="medium")

    with left:
        with st.container(key="custom_left"):
            st.markdown(ui.h("""<div style="padding:.35rem .15rem 0">
              <div class="eyebrow">Open-ended instruction</div>
              <div class="h-card">Ask for anything.</div>
              <p class="p-muted">Run any open-ended command against the source. Each result becomes its
              own editable artefact.</p></div>"""),
                        unsafe_allow_html=True)
            if not has_context:
                st.markdown('<div class="note info">' + ui.icon("info", 13) +
                            '<div>Load or prepare an article first — custom commands need source material.</div></div>',
                            unsafe_allow_html=True)
            elif not engine.generation_configured:
                st.markdown('<div class="note info">' + ui.icon("info", 13) + '<div>Connect Google Gemini in the '
                            'sidebar to run custom commands.</div></div>', unsafe_allow_html=True)

            st.markdown('<div class="eyebrow" style="margin:.4rem 0 .45rem">Test commands · one click</div>',
                        unsafe_allow_html=True)
            for i in range(0, len(CUSTOM_COMMANDS), 2):
                cols = st.columns(2, gap="medium")
                for col, item in zip(cols, CUSTOM_COMMANDS[i:i + 2]):
                    with col:
                        if st.button(f"{item['icon']} {item['label']}", key=f"preset_{item['id']}",
                                     width="stretch",
                                     disabled=not (has_context and engine.generation_configured),
                                     help=item.get("help") or item["prompt"]):
                            if run_custom_command(engine, item["prompt"], item["title"]):
                                st.rerun()

            st.divider()
            st.markdown('<div class="eyebrow" style="margin:.2rem 0 .45rem">Write your own</div>',
                        unsafe_allow_html=True)
            st.text_input("Artefact title", key="custom_title_input",
                          placeholder="e.g. Debate brief for Friday")
            st.text_area("Instruction", key="custom_instruction_input", height=100,
                         placeholder="Create a fresh LinkedIn captioning post based on this article. "
                                     "Give it a strong opening and a closing question.")
            st.selectbox("Source material", CUSTOM_SCOPES, key="custom_scope")
            if st.button(":material/auto_awesome: Generate artefact", key="custom_run", type="primary", width="stretch",
                         disabled=not (has_context and engine.generation_configured)):
                if run_custom_command(engine,
                                      ss.get("custom_instruction_input", ""),
                                      ss.get("custom_title_input", "")):
                    ss._reset_custom_form = True
                    st.rerun()

    with right:
        with st.container(key="custom_main"):
            c_hdr, c_all = st.columns([4, 1.3], vertical_alignment="center")
            with c_hdr:
                st.markdown(ui.h(f"""<div style="padding:.3rem .1rem 0">
                  <div class="eyebrow">Editable artefact library</div>
                  <div class="ws-title" style="font-size:23px">{len(ss.artifacts)} saved artefact{'s' if len(ss.artifacts) != 1 else ''}</div></div>"""),
                            unsafe_allow_html=True)
            with c_all:
                if ss.artifacts:
                    st.download_button(":material/download: All (.md)", artifacts_markdown().encode("utf-8"),
                                       file_name=f"{file_stem(ss.topic or 'custom-artefacts', datetime.now())}.md",
                                       mime="text/markdown", width="stretch", on_click="ignore",
                                       key="dl_all_artifacts")

            if not ss.artifacts:
                st.markdown(ui.h(f"""<div class="empty"><div class="empty-card">
                  <div class="empty-head"><span class="eyebrow">No artefacts yet</span>
                  <span class="chip">Your library</span></div>
                  <div class="empty-title">A library of your own making.</div>
                  <p class="empty-lead">Choose a test command on the left or write your own instruction.
                  Each response is preserved here as a separate, editable artefact.</p>
                  <div class="empty-foot">{ui.icon("sparkles", 12)}
                  Captions, analyses, translations and more</div></div></div>"""),
                    unsafe_allow_html=True,
                )

            for art in list(ss.artifacts):
                aid = art["id"]
                with st.container(border=True, key=f"art_{aid}"):
                    c_title, c_del = st.columns([6, 0.7], vertical_alignment="center")
                    with c_title:
                        st.text_input("Artefact title", value=art.get("title", ""),
                                      key=f"artifact_title_{aid}", label_visibility="collapsed")
                    with c_del:
                        if st.button(":material/delete:", key=f"delete_art_{aid}", help="Delete this artefact",
                                     width="stretch"):
                            ss.artifacts = [a for a in ss.artifacts if a["id"] != aid]
                            for prefix in ("artifact_title_", "artifact_edit_", "save_art_", "dl_art_"):
                                ss.pop(f"{prefix}{aid}", None)
                            _persist_artifacts()
                            toast("Artefact deleted.", ":material/delete:")
                            st.rerun()
                    words = count_words(art.get("content", ""))
                    stamp = art.get("updated_at") or art.get("created_at", "")
                    try:
                        stamp = datetime.fromisoformat(stamp).strftime("%d %b %Y · %H:%M")
                    except (TypeError, ValueError):
                        stamp = ""
                    st.caption(f"{words:,} words · {stamp} · source: {art.get('scope', '')}")
                    preview, edit = st.tabs(["Preview", "Edit"])
                    with preview:
                        st.markdown(art.get("content", ""))
                    with edit:
                        st.text_area("Artefact content", value=art.get("content", ""), height=320,
                                     key=f"artifact_edit_{aid}", label_visibility="collapsed")
                    c_save, c_dl, _ = st.columns([1.2, 1.2, 2])
                    with c_save:
                        if st.button(":material/save: Save", key=f"save_art_{aid}", width="stretch"):
                            art["content"] = ss.get(f"artifact_edit_{aid}", art.get("content", ""))
                            art["title"] = ss.get(f"artifact_title_{aid}", art.get("title", ""))
                            art["updated_at"] = datetime.now().isoformat(timespec="seconds")
                            _persist_artifacts()
                            toast("Artefact saved.", ":material/save:")
                            st.rerun()
                    with c_dl:
                        st.download_button(":material/download: .md", art.get("content", "").encode("utf-8"),
                                           file_name=f"{file_stem(art.get('title') or 'artefact', datetime.now())}.md",
                                           mime="text/markdown", width="stretch", on_click="ignore",
                                           key=f"dl_art_{aid}")
                    with st.expander("Source instruction"):
                        st.code(art.get("instruction", ""), language=None)


def chat_page(engine: SifraEngine) -> None:
    ss = st.session_state
    has_context = any(ss.docs.get(v, "").strip() for v in ALL_VIEWS)
    use_source = bool(ss.get("chat_use_source", True))
    can_chat = bool(engine.generation_configured)
    threads = cache.list_chat_threads(40)
    left, right = st.columns([28, 72], gap="medium")

    with left:
        with st.container(key="chat_ctx"):
            st.markdown(ui.h("""<div style="padding:.3rem .1rem 0">
              <div class="eyebrow">Conversations</div>
              <div class="h-card" style="font-size:19px">Chat history.</div>
              <p class="p-muted">Every chat is saved as its own thread. Start a new chat, reopen an earlier one, or rename and delete threads.</p></div>"""),
                        unsafe_allow_html=True)
            b_new, b_del = st.columns(2, gap="small")
            with b_new:
                if st.button(":material/add: New chat", key="chat_new", width="stretch", type="primary"):
                    new_chat_thread()
                    st.rerun()
            with b_del:
                if st.button(":material/delete: Delete chat", key="chat_delete_thread", width="stretch",
                             disabled=not (ss.get("chat_thread_id") or ss.chat_messages),
                             help="Delete the current conversation from chat history"):
                    delete_current_chat()
                    st.rerun()

            if threads:
                with st.container(height=178, border=False):
                    for rec in threads:
                        tid = rec.get("id", "")
                        active = tid == ss.get("chat_thread_id")
                        label = rec.get("title") or "New chat"
                        icon = ":material/chat_bubble:" if active else ":material/forum:"
                        if st.button(f"{icon} {label}", key=f"chat_thread_{tid}", width="stretch",
                                     type="secondary" if active else "tertiary",
                                     help="Open this conversation"):
                            if open_chat_thread(tid):
                                st.rerun()
            else:
                st.caption("No saved conversations yet — ask something below to start one.")

            if ss.get("chat_thread_id") or ss.chat_messages:
                r_in, r_btn = st.columns([2.5, 1], gap="small", vertical_alignment="bottom")
                with r_in:
                    st.text_input("Rename chat", key="chat_rename_input",
                                  placeholder=f"Rename “{(ss.get('chat_thread_title') or 'New chat')[:30]}”…",
                                  label_visibility="collapsed")
                with r_btn:
                    if st.button("Rename", key="chat_rename_btn", width="stretch"):
                        if rename_current_chat(ss.get("chat_rename_input", "")):
                            ss.pop("chat_rename_input", None)
                            st.rerun()

            st.markdown('<div class="eyebrow" style="margin:.55rem 0 .25rem">Source context</div>', unsafe_allow_html=True)
            st.toggle("Use active Learning workspace source", key="chat_use_source",
                      help="When on, replies are grounded in the transcript and study materials in the Learning workspace.")
            if use_source:
                rows_html = []
                for v in ALL_VIEWS:
                    w = count_words(ss.docs.get(v, ""))
                    badge = "stale" if v in ss.stale else ("ready" if w else "empty")
                    rows_html.append(f'<div class="ctx-row"><span class="nm">{ui.icon(VIEW_META[v].icon, 12)} '
                                     f'{VIEW_META[v].short}</span>'
                                     f'<span class="tiny">{w:,}&nbsp;words · {badge}</span></div>')
                st.markdown(f'<div style="border:1px solid var(--line);border-radius:10px;background:#fff;margin-bottom:.5rem">{"".join(rows_html)}</div>',
                            unsafe_allow_html=True)
                if not has_context:
                    st.caption("No Learning workspace source yet — add one there, or switch the toggle off for general chat.")
            else:
                st.caption("Off — replies will not use your Learning workspace source. Switch on to ground answers in it.")

            st.markdown('<div class="eyebrow" style="margin:.5rem 0 .35rem">Quick prompts</div>', unsafe_allow_html=True)
            for item in CHAT_QUICK_PROMPTS:
                if st.button(f"{item['icon']} {item['label']}", key=f"chat_quick_{item['id']}", width="stretch",
                             disabled=not can_chat, help=item["prompt"]):
                    ss.chat_pending_prompt = {"prompt": item["prompt"], "display": item["label"]}
                    st.rerun()

            with st.expander("Slash commands · seven ready prompts", expanded=False):
                for item in CHAT_COMMANDS:
                    if st.button(
                        f"{item['icon']} {item['cmd']} — {item['label']}",
                        key=f"cmd_{item['cmd'].lstrip('/')}",
                        width="stretch",
                        disabled=not can_chat,
                        help=item["description"],
                    ):
                        ss.chat_pending_prompt = {"prompt": item["prompt"],
                                                  "display": f"{item['cmd']} ({item['label']})"}
                        st.rerun()

    with right:
        with st.container(key="chat_main"):
            title = ss.get("chat_thread_title") or ss.topic or "New chat"
            c_hdr, c_clr = st.columns([4, 1], vertical_alignment="center")
            with c_hdr:
                st.markdown(ui.h(f"""<div style="padding:.3rem .1rem 0">
                  <div class="eyebrow">AI Chat · Google Gemini</div>
                  <div class="ws-title" style="font-size:22px">{ui.esc(title)}</div></div>"""),
                            unsafe_allow_html=True)
            with c_clr:
                if st.button("Clear chat", key="clear_chat", width="stretch", disabled=not ss.chat_messages,
                             help="Clear this conversation and start a new thread"):
                    new_chat_thread()
                    st.rerun()

            if not engine.generation_configured:
                st.markdown('<div class="note info">' + ui.icon("info", 13) +
                            '<div>Sifra One is not connected to Google Gemini yet. Open <b>Providers</b> in the '
                            'sidebar to check the connection — AI Chat unlocks as soon as Gemini is connected.</div></div>',
                            unsafe_allow_html=True)
            if ss.get("chat_save_error"):
                st.markdown(f'<div class="note">{ui.icon("alert", 13)}<div>{ui.esc(ss.chat_save_error)}</div></div>',
                            unsafe_allow_html=True)

            if not ss.chat_messages:
                if has_context and use_source:
                    st.markdown(
                        '<div class="note ok">' + ui.icon("message", 13) + '<div><b>Context ready.</b> '
                        'Ask anything below, pick a quick prompt, or use a slash command: '
                        '<code>/summarize</code>, <code>/explain</code>, <code>/quiz</code>, '
                        '<code>/flashcards</code>, <code>/lesson-plan</code>, <code>/simplify</code>, <code>/gaps</code>.</div></div>',
                        unsafe_allow_html=True,
                    )
                else:
                    lead = ("Switch <b>Use active Learning workspace source</b> on in the left panel to ground answers "
                            "in your transcript and study materials." if has_context else
                            "Add text, a web link, or a PDF in the <b>Learning workspace</b> (or a recording in "
                            "<b>Voice-to-Text</b>) to chat with your source, or simply ask a general teaching question.")
                    st.markdown(ui.h(f"""<div class="empty"><div class="empty-card">
                      <div class="empty-head"><span class="eyebrow">AI chat</span>
                      <span class="chip">Google Gemini</span></div>
                      <div class="empty-title">Ask. Explain. Plan.</div>
                      <p class="empty-lead">{lead}</p>
                      <div class="empty-foot">{ui.icon("arrow-right", 12)} Markdown replies · code blocks with copy · saved threads</div>
                      </div></div>"""), unsafe_allow_html=True)
            else:
                for idx, msg in enumerate(ss.chat_messages):
                    avatar = ":material/person:" if msg["role"] == "user" else ":material/auto_awesome:"
                    with st.chat_message(msg["role"], avatar=avatar):
                        if msg["role"] == "assistant":
                            render_chat_content(msg["content"])
                            if not str(msg["content"]).startswith("**Error:**"):
                                c_note, c_copy = st.columns([1.5, 1.2], gap="small")
                                with c_note:
                                    if st.button(":material/add: Append to Notes", key=f"append_note_{idx}",
                                                 width="stretch"):
                                        existing = ss.docs["notes"].rstrip()
                                        ss.docs["notes"] = (existing + "\n\n" + msg["content"]).strip()
                                        ss.touched.add("notes")
                                        ss.nonce["notes"] += 1
                                        ss.approved, ss.approved_at = False, None
                                        toast("Appended to Notes (save in Workspace to keep & sync).", ":material/notes:")
                                        st.rerun()
                                with c_copy:
                                    with st.popover(":material/content_copy: Copy reply", width="stretch"):
                                        st.caption("Use the copy icon on the code block below.")
                                        st.code(msg["content"], language=None)
                        else:
                            st.markdown(msg["content"])

            pending_prompt = ss.pop("chat_pending_prompt", None)
            if pending_prompt and can_chat:
                _send_chat_turn(engine, pending_prompt.get("prompt", ""),
                                display_text=pending_prompt.get("display"))
                st.rerun()

            user_prompt = st.chat_input(
                "Ask anything… (slash commands: /summarize, /explain, /quiz, /flashcards, /lesson-plan, /simplify, /gaps)",
                disabled=not can_chat,
                key="chat_input_box",
            )
            if user_prompt:
                resolved = resolve_chat_command(user_prompt)
                _send_chat_turn(engine, resolved, display_text=user_prompt)
                st.rerun()


# ============================================================== main
def render_sidebar(engine: SifraEngine) -> None:
    ss = st.session_state
    with st.sidebar:
        st.markdown(ui.sidebar_brand(__version__), unsafe_allow_html=True)
        st.markdown('<div class="nav-label">Workspace</div>', unsafe_allow_html=True)
        for page, label, icon_name in NAV_ITEMS:
            active = ss.page_nav == page
            if st.button(f"{icon_name}  {label}", key=f"nav_{page}", width="stretch",
                         type="primary" if active else "tertiary"):
                ss.page_nav = page
                ss.page = page
                st.rerun()
        st.markdown('<div class="nav-label">Configuration</div>', unsafe_allow_html=True)
        provider_settings_popover(engine)
        st.markdown(ui.sidebar_footer(__version__), unsafe_allow_html=True)


def status_for(ss) -> tuple[str, str]:
    if ss.get("voice_busy"):
        return "Transcribing recording", "working"
    if ss.stage == "generating":
        return "Generating material", "working"
    if ss.get("source_kind"):
        if ss.approved:
            return "Teacher approved", "approved"
        if ss.get("source_approved") and unsaved_material_tabs():
            return "Unsaved changes", "working"
        if not ss.get("source_approved"):
            return "Source needs approval", "ready"
        if any_materials():
            return "Material ready for review", "ready"
        return "Source approved", "ready"
    if ss.get("file_path"):
        return "Recording ready", "ready"
    return "Awaiting source", "idle"


def main() -> None:
    init_state()
    apply_pending()
    sync_editors()
    sync_artifact_edits()
    ss = st.session_state
    _models = get_available_models()
    if _models and ss_get("selected_model") not in _models:
        ss.selected_model = _models[0]
    engine = get_engine()
    ss.page = ss.page_nav if ss.get("page_nav") in PAGES else "workspace"
    date_label = datetime.now().strftime("%a, %d %b")

    section_titles = {
        "workspace": "Learning workspace",
        "transcription": "Voice-to-Text",
        "chat": "AI companion chat",
        "custom": "Custom command studio",
    }
    with st.container(key="hdr"):
        hdr_slot = st.empty()
        label, tone = status_for(ss)
        hdr_slot.markdown(ui.header(label, tone, date_label, section_titles.get(ss.page, "Learning workspace")),
                          unsafe_allow_html=True)

    render_sidebar(engine)

    if ss.page == "transcription":
        transcription_page(engine)
    elif ss.page == "chat":
        chat_page(engine)
    elif ss.page == "custom":
        custom_page(engine)
    else:
        left, right = st.columns([32, 68], gap="medium")
        with right:
            workspace_panel(engine)
        with left:
            source_panel(engine)

    flush_toasts()


main()
