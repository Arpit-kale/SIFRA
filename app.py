"""Sifra - AI Teaching Workspace (Streamlit edition).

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

from sifra import assessment, audio, cache, compress, ingest, local_llm, mindmap, site, ui, voice_ui
from sifra import documents as doclib
from sifra.ai import (
    FRIENDLY, KEY_POOL_MAX_WAIT_S, EngineConfig, SifraEngine, SifraError, friendly_error, have_ffmpeg,
)
from sifra.config import (
    CHAT_BACKENDS, CLEANUP_CHUNK_CHARS, DOC_EXTENSIONS, LOCAL_LLM_DEFAULT_BASE_URL,
    LOCAL_LLM_DEFAULT_MODEL, MEDIA_EXTENSIONS, MEDIA_MIME_BY_EXTENSION, NOT_CONNECTED_MESSAGE,
    TAB_META, TABS, TEXT_DOC_EXTENSIONS, TRANSCRIBE_CHUNK_OVERLAP_S, TRANSCRIBE_CHUNK_SECONDS,
    TRANSCRIBE_CHUNK_RETRIES, TRANSCRIBE_MAX_WORKERS, VIDEO_EXTENSIONS, TabMeta,
    cache_enabled, get_api_keys, get_available_models, get_chat_backend, get_local_llm_config,
    get_max_audio_mb, get_models, get_provider_name, get_transcription_models,
    get_transcription_provider, get_transcription_timeout_s, list_media_inbox_files,
    resolve_media_inbox_file,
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

APP_LOGO = os.path.join(os.path.dirname(__file__), "assets", "logo.png")
if not os.path.exists(APP_LOGO):
    APP_LOGO = os.path.join(os.path.dirname(__file__), "Logo.jpg")
st.set_page_config(
    page_title="Sifra - AI Teaching Workspace", page_icon=APP_LOGO, layout="wide",
    initial_sidebar_state="expanded",
)
ui.inject_css()

MAX_HISTORY = 8
MODES = ["Edit", "Split", "Preview"]
PAGES = ("landing", "workspace", "transcription", "chat", "quiz", "documents", "mindmap", "custom")
PAGE_LABELS = {
    "landing": ":material/home: Home",
    "workspace": ":material/folder_open: Learning workspace",
    "transcription": ":material/mic: Voice-to-Text",
    "chat": ":material/forum: AI Chat",
    "quiz": ":material/quiz: Quiz & Assessment",
    "documents": ":material/library_books: Document Library",
    "mindmap": ":material/hub: Mind Map Studio",
    "custom": ":material/auto_awesome: Custom commands",
}
NAV_ITEMS = (
    ("workspace", "Learning workspace", ":material/folder_open:"),
    ("chat", "AI Assistant", ":material/forum:"),
    ("quiz", "Quiz & Assessment", ":material/quiz:"),
    ("documents", "Document Library", ":material/library_books:"),
    ("mindmap", "Mind Map Studio", ":material/hub:"),
    ("transcription", "Voice-to-Text", ":material/mic:"),
    ("custom", "Custom commands", ":material/auto_awesome:"),
)
NAV_PRIMARY = ("workspace", "chat", "quiz", "documents", "mindmap")
NAV_TOOLS = ("transcription", "custom")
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
        page="landing", page_nav="landing", theme="light",
        # --- main tab: Text / URL / PDF workflow
        main_src_mode="text",
        source_kind="", source_title="", source_label="", source_hash="",
        source_raw="", source_cleaned="", source_meta={},
        source_approved=False, source_saved_at=None, source_warning="", source_dirty=False,
        source_uploader_nonce=0, source_view_mode="cleaned", pdf_skip_edit=False,
        text_source_input="", text_source_title="", source_url_input="",
        source_compression="",
        # --- dashboard prompt bar + quick upload
        dash_prompt="", show_quick_upload=False, upload_note="", upload_compression="",
        # --- AI assistant extras
        chat_backend=get_chat_backend(), chat_docs=[], chat_last_voice="",
        chat_voice_key=0, chat_saved_title="", chat_tts_open=False, chat_stream_error="",
        # --- quiz & assessment studio
        quiz_questions=[], quiz_markdown="", quiz_result=None, quiz_answers={},
        quiz_types=["mcq", "short", "long"], quiz_count=5, quiz_difficulty="medium",
        quiz_focus="", quiz_subject="", quiz_grade="", quiz_source_mode="workspace",
        quiz_doc_id="", quiz_attempt_nonce=0, quiz_bank_query="", quiz_bank_type="",
        quiz_use_ai_grade=False, quiz_saved_msg="",
        # --- document library
        lib_subject_filter="All", lib_grade_filter="All", lib_query="", lib_summary_doc="",
        lib_summary_text="", lib_summary_points=[], lib_chat_query="", lib_chat_answer="",
        lib_chat_doc_ids=[], lib_chat_nonce=0, lib_upload_nonce=0, lib_selected_doc="",
        lib_edit_title="", lib_edit_subject="", lib_edit_grade="",
        # --- mind map studio
        mm_tree=None, mm_title="", mm_related=[], mm_steps=[], mm_method="",
        mm_source_mode="workspace", mm_doc_id="", mm_pasted="", mm_flow_steps=[],
        # --- landing bottom action
        landing_open=False,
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
    # Landing CTA links use ?page=workspace. Consume the query parameter once per session.
    if not ss.get("_qp_seen"):
        ss._qp_seen = True
        try:
            qp_page = st.query_params.get("page")
        except Exception:
            qp_page = None
        if isinstance(qp_page, (list, tuple)):
            qp_page = qp_page[0] if qp_page else None
        if qp_page in PAGES and qp_page != "landing":
            ss.page_nav = qp_page
            ss.page = qp_page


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
        ss.page_nav = ss.get("page", "landing") if ss.get("page") in PAGES else "landing"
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


def _media_extension(name: str) -> str:
    return "." + name.rsplit(".", 1)[-1].lower() if "." in name else ""


def _validate_media(name: str, size: int) -> tuple[str, str | None]:
    """Return ``(extension, problem)`` for an audio/video upload of any practical size."""
    ext = _media_extension(name)
    limit = get_max_audio_mb() * 1024 * 1024
    is_video = ext in VIDEO_EXTENSIONS
    problem = None
    if ext not in MEDIA_EXTENSIONS:
        problem = "Choose an audio (MP3, WAV, M4A, AAC) or video (MP4, MOV, MKV, WEBM, AVI, M4V) file."
    elif size <= 0:
        problem = "This recording appears to be empty. Please choose another file."
    elif size > limit:
        problem = (f"This recording is larger than the {format_bytes(limit)} upload limit. "
                   "Choose a smaller file or compress it first.")
    elif is_video and not have_ffmpeg():
        problem = "Video files require ffmpeg installed on the server so Sifra can extract the audio track."
    elif size > GEMINI_FILE_LIMIT and not have_ffmpeg():
        problem = "Files over 1.9 GB need ffmpeg installed on the server so Sifra can compress them first."
    return ext, problem


def _reject_media(problem: str) -> None:
    ss = st.session_state
    ss.inline_error = problem
    toast(problem, ":material/error:")


def _process_media_source(path: str, name: str, ext: str, size: int, digest: str) -> None:
    """Prepare an already-on-disk recording (speech MP3 extraction/compression + session state)."""
    ss = st.session_state
    is_video = ext in VIDEO_EXTENSIONS
    os.makedirs(AUDIO_DIR, exist_ok=True)
    audio_path, audio_ext, audio_mime, audio_size = path, ext, MEDIA_MIME_BY_EXTENSION[ext], size
    video_path, video_name = "", ""
    compression_note = ""
    if is_video:
        video_path, video_name = path, name
        try:
            audio_path = audio.extract_audio_from_video(video_path, digest, AUDIO_DIR)
            audio_ext = ".mp3"
            audio_mime = "audio/mpeg"
            audio_size = os.path.getsize(audio_path)
            compression_note = f"Video audio extracted · {format_bytes(size)} → {format_bytes(audio_size)}"
        except Exception as exc:
            _reject_media(str(exc))
            return
    elif ext != ".mp3":
        # Compress audio uploads to speech-grade mono MP3 before any processing begins.
        conv_dir = os.path.join(AUDIO_DIR, f"conv_{digest[:12]}")
        try:
            speech, converted, _ = audio.convert_to_speech_mp3(path, conv_dir)
            if converted and os.path.exists(speech) and 0 < os.path.getsize(speech) < size:
                final_path = os.path.join(AUDIO_DIR, f"{digest[:24]}_speech.mp3")
                os.replace(speech, final_path)
                compression_note = (f"Upload compressed · {format_bytes(size)} → "
                                    f"{format_bytes(os.path.getsize(final_path))}")
                audio_path, audio_ext, audio_mime = final_path, ".mp3", "audio/mpeg"
                audio_size = os.path.getsize(final_path)
        except Exception:
            pass
        finally:
            try:
                if os.path.isdir(conv_dir):
                    for leftover in glob.glob(os.path.join(conv_dir, "*")):
                        os.unlink(leftover)
                    os.rmdir(conv_dir)
            except OSError:
                pass

    had = bool(ss.get("file_hash"))
    # Uploading in the Voice-to-Text tab never touches the Learning workspace source or edits.
    ss.update(
        is_video=is_video, video_name=video_name, video_path=video_path,
        file_name=name, file_path=audio_path, file_size=audio_size, file_hash=digest,
        file_ext=audio_ext, inline_error=None, mime=audio_mime,
        audio_info=load_audio_info(digest, audio_path, audio_ext), preview_path="",
        upload_compression=compression_note,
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


def accept_upload(uploaded) -> None:
    """Validate, stream a browser upload to disk once (never keep GBs in session RAM) and extract
    audio if video. Voice uploads never touch the Learning workspace source, edits or materials.

    For multi-GB recordings prefer the server inbox path (``accept_inbox_upload``) because the
    browser/Streamlit uploader buffers the request before this function runs.
    """
    ss = st.session_state
    name = getattr(uploaded, "name", "") or "recording"
    size = int(getattr(uploaded, "size", 0) or 0)
    ext, problem = _validate_media(name, size)
    if problem:
        _reject_media(problem)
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
    _process_media_source(path, name, ext, size, digest)


def accept_inbox_upload(filename: str) -> None:
    """Load a recording already copied into the server media inbox (no browser upload).

    This is the recommended path for very large files (for example a 3-hour raw video):
    the file stays on disk/mounted storage and is processed in place.
    """
    ss = st.session_state
    path = resolve_media_inbox_file(filename)
    if not path:
        _reject_media("That recording was not found in the server inbox, or its file type is not "
                      "supported. Copy an audio or video file into the inbox and try again.")
        return
    name = os.path.basename(path)
    size = os.path.getsize(path)
    ext, problem = _validate_media(name, size)
    if problem:
        _reject_media(problem)
        return
    os.makedirs(AUDIO_DIR, exist_ok=True)
    purge_old_audio()
    digest = audio.sha256_file(path)
    if digest == ss.file_hash:
        toast("That recording is already loaded and ready to transcribe.", ":material/check_circle:")
        return
    _process_media_source(path, name, ext, size, digest)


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
        packed = compress.compress_text_bytes(data)
        raw = read_text_document(packed.data, uploaded.name)
    except SourceError as exc:
        ss.inline_error = str(exc)
        toast(ss.inline_error, ":material/error:")
        return
    if not guard_replace_source():
        _clear_source_uploaders()   # user must save or clear first, then re-upload
        return
    title = title_from_filename(uploaded.name)
    comp_note = packed.summary() if packed.applied else ""
    ss.source_compression = comp_note
    with st.status(f"Preparing {uploaded.name}…", expanded=True) as status:
        if not load_source("document", raw, title, uploaded.name,
                           meta={"upload": uploaded.name, "bytes": len(data), "compression": comp_note}):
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
    # Compress the PDF before extraction to keep processing fast and light.
    packed = compress.compress_pdf(data)
    comp_note = packed.summary() if packed.applied else ""
    ss.source_compression = comp_note
    bar = st.progress(0.0, text="Compressing and extracting text from PDF…")

    def on_progress(page: int, total: int) -> None:
        bar.progress(min(0.95, page / max(1, total)), text=f"Extracting page {page} of {total}…")

    try:
        with st.spinner("Extracting PDF text…"):
            extraction = extract_pdf(packed.data, uploaded.name, on_progress=on_progress)
    except SourceError as exc:
        ss.inline_error = str(exc)
        toast(ss.inline_error, ":material/error:")
        return
    bar.progress(1.0, text=f"Extracted {extraction.pages} page(s)")
    title = title_from_filename(uploaded.name)
    meta = {"pages": extraction.pages, "total_pages": extraction.total_pages,
            "ocr_pages": extraction.ocr_pages, "method": extraction.method,
            "original_bytes": len(data), "compressed_bytes": len(packed.data),
            "compression": comp_note}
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


def handle_generic_document(engine: SifraEngine, uploaded, *, add_to_library: bool = True) -> bool:
    """DOCX / PPTX / CSV / HTML / other library formats: compress, extract, save to library,
    then load into the workspace source workflow with AI cleanup."""
    ss = st.session_state
    try:
        data = uploaded.getvalue()
        extracted = doclib.extract_document(data, uploaded.name)
    except doclib.DocumentError as exc:
        ss.inline_error = str(exc)
        toast(ss.inline_error, ":material/error:")
        return False
    except Exception as exc:  # noqa: BLE001
        ss.inline_error = f"Could not read that document: {exc}"
        toast(ss.inline_error, ":material/error:")
        return False
    summary = doclib.extractive_summary(extracted.text)
    key_points = doclib.extractive_key_points(extracted.text)
    if add_to_library:
        doclib.add_document(extracted, subject="", grade="", summary=summary, key_points=key_points)
    if not guard_replace_source():
        return False
    comp_note = extracted.compression_note or ""
    ss.source_compression = comp_note
    title = extracted.title or title_from_filename(uploaded.name)
    with st.status(f"Preparing {uploaded.name}…", expanded=True) as status:
        if not load_source("document", extracted.text, title, uploaded.name,
                           meta={"upload": uploaded.name, "bytes": len(data),
                                 "pages": extracted.pages, "compression": comp_note}):
            status.update(label="Could not use that document", state="error")
            return False
        status.update(label="Running AI cleanup (deterministic cleanup first)…")
        result = _clean_with_progress(engine, extracted.text, "Cleaning document")
        apply_cleanup_result(result, source=extracted.text)
        ss.source_warning = result.warning or ""
        status.update(label="Document cleaned — review and approve the source text", state="complete")
    toast("Document loaded and cleaned. Review it, then Save & Approve source.", ":material/check_circle:")
    return True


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
            st.markdown(f'<div class="note info">{ui.icon("info", 13)}<div>Sifra is not connected to Google '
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
    if ss.source_meta.get("compression"):
        bits.append("upload compressed")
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
        st.markdown(ui.pipeline_horizontal(ss.stage, ss.approved, ss.failed_phase), unsafe_allow_html=True)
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
                            'The source or an upstream view changed, or you edited this view yourself. Sifra never '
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
        st.markdown("**Google Gemini** powers source cleanup, study material generation, quiz generation, "
                    "summaries and transcription.")
        models = get_available_models()
        if models:
            st.selectbox(
                "Gemini model", models, key="selected_model",
                help="Google Gemini models only. The selected model is tried first; the remaining Gemini models "
                     "act as automatic fallbacks.",
            )
        if engine.keys:
            pool_info = engine._key_pool.snapshot()
            key_line = f"Connection: {len(engine.keys)} Gemini key{'s' if len(engine.keys) != 1 else ''} active"
            if len(engine.keys) > 1:
                key_line += " in rotation"
            if pool_info.get("cooling"):
                next_retry = pool_info.get("next_retry_s")
                key_line += f" · {pool_info['available']} ready"
                if next_retry is not None:
                    key_line += f" · next cooldown {next_retry:.0f}s"
            else:
                key_line += " · all ready"
            st.caption(key_line)
        else:
            st.caption("Connection: Gemini key not added yet")
        st.divider()
        st.markdown('<div class="eyebrow">Free open-source chat</div>', unsafe_allow_html=True)
        cfg = get_local_llm_config()
        available = local_llm.local_llm_available(cfg)
        st.caption("The AI Assistant can also run on a free open-source model through any OpenAI-compatible "
                   "endpoint (for example Ollama on your machine). It falls back to Gemini when reachable.")
        st.caption(f"Open-source endpoint: {'ready' if available else 'not detected'} · model {cfg.get('model', '')}")
        st.divider()
        st.markdown('<div class="eyebrow">Voice-to-Text</div>', unsafe_allow_html=True)
        st.caption("Recordings are converted to speech audio with FFmpeg, split into 4-minute sections with a "
                   "2-second overlap, and transcribed in parallel with Gemini.")
        st.caption(f"Each section has a {get_transcription_timeout_s()}-second limit with up to "
                   f"{TRANSCRIBE_CHUNK_RETRIES} automatic retries.")
        st.caption("Status: " + ("Ready" if engine.transcription_configured else "Gemini key not added yet"))
        st.caption("Source cleanup, study materials, quizzes and summaries always use Google Gemini; the assistant chat can use a free open-source model.")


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
    # Include per-wave key-pool cooldown waits so a long job with several rate-limited keys
    # is not killed by the watchdog just before queued keys recover.
    return 300.0 + waves * (retries * (timeout_s + 8.0) + KEY_POOL_MAX_WAIT_S) + 60.0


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
            inbox_files = list_media_inbox_files()
            if inbox_files:
                names = [item["name"] for item in inbox_files]
                if ss.get("voice_inbox_select") not in names:
                    ss["voice_inbox_select"] = names[0]
                size_by_name = {item["name"]: item["size"] for item in inbox_files}
                st.selectbox(
                    "Server inbox recording", names, key="voice_inbox_select",
                    format_func=lambda n: f"{n} · {format_bytes(size_by_name.get(n, 0))}",
                    disabled=busy, help="Multi-GB recordings placed in the server inbox folder — "
                                       "processed directly from disk without a browser upload.",
                )
                if st.button(":material/folder_open: Use inbox recording", key="voice_inbox_load",
                             width="stretch", disabled=busy):
                    accept_inbox_upload(ss.get("voice_inbox_select") or "")
                    st.rerun()
            else:
                st.caption("Very large lecture? Copy it into the server inbox folder on the host "
                           "(mounted volume) and it will appear here — no browser upload needed.")
            if ss.inline_error:
                st.markdown(f'<div class="note">{ui.icon("alert", 13)}<div>{ui.esc(ss.inline_error)}</div></div>',
                            unsafe_allow_html=True)
            if not engine.transcription_configured:
                st.markdown(f'<div class="note info">{ui.icon("info", 13)}<div>Sifra is not connected to Google '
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
    doc_ids = [str(d) for d in (ss.get("chat_docs") or []) if d]
    doc_ctx = doclib.combined_context(doc_ids) if doc_ids else ""
    if not use_source and not doc_ctx:
        parts.append("No Learning workspace source is attached to this conversation. Answer as a helpful "
                     "teaching assistant; if the teacher refers to their source material, tell them to "
                     "switch on 'Use active Learning workspace source'.")
        return "\n\n".join(parts)
    if not use_source:
        parts.append("No Learning workspace source is attached; answer using the attached library documents.")
    source_text = approved_source_text().strip() or ss.docs.get("transcript", "").strip() if use_source else ""
    if source_text:
        parts.append(f"=== CANONICAL TRANSCRIPT ===\n{source_text}")
    if use_source:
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
    if doc_ctx:
        parts.append(f"=== ATTACHED LIBRARY DOCUMENTS ===\n{doc_ctx}")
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


def chat_ready(engine: SifraEngine) -> bool:
    """True when either Google Gemini or a free local/open-source chat endpoint can answer."""
    if engine.generation_configured:
        return True
    return local_llm.local_llm_available(get_local_llm_config())


def _send_chat_turn(engine: SifraEngine, prompt_text: str, display_text: str | None = None,
                    show_stream: bool = True) -> None:
    ss = st.session_state
    shown = display_text or prompt_text
    ss.chat_messages.append({"role": "user", "content": shown})
    # Error placeholders are shown to the teacher but never sent back to the model as history.
    prior = [m for m in ss.chat_messages[:-1] if not str(m.get("content", "")).startswith("**Error:**")]
    api_messages = [*prior, {"role": "user", "content": prompt_text}]
    context = build_chat_context()
    backend = local_llm.choose_backend(engine, ss.get("chat_backend"))
    try:
        stream = local_llm.stream_chat_reply(engine, api_messages, context, requested=ss.get("chat_backend"))
        if show_stream:
            with st.chat_message("user", avatar=":material/person:"):
                st.markdown(shown)
            with st.chat_message("assistant", avatar=":material/auto_awesome:"):
                reply = st.write_stream(stream)
            reply = "".join(reply) if isinstance(reply, list) else str(reply or "")
        else:
            with st.spinner("Thinking with the lecture context…"):
                reply = "".join(stream)
        reply = reply.strip()
        if not reply:
            raise SifraError("EMPTY_RESPONSE", "The assistant returned an empty reply. Please try again.")
        ss.chat_messages.append({"role": "assistant", "content": reply, "backend": backend})
    except local_llm.LocalLLMError as exc:
        err = str(exc)
        if show_stream:
            with st.chat_message("assistant", avatar=":material/error:"):
                st.markdown(f"**Error:** {err}")
        ss.chat_messages.append({"role": "assistant", "content": f"**Error:** {err}"})
        toast(err, ":material/error:")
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
    can_chat = chat_ready(engine)
    threads = cache.list_chat_threads(40)
    cfg = get_local_llm_config()
    local_ok = local_llm.local_llm_available(cfg)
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
                st.markdown(f'<div style="border:1px solid var(--line);border-radius:10px;background:var(--surface);margin-bottom:.5rem">{"".join(rows_html)}</div>',
                            unsafe_allow_html=True)
                if not has_context:
                    st.caption("No Learning workspace source yet — add one there, or switch the toggle off for general chat.")
            else:
                st.caption("Off — replies will not use your Learning workspace source. Switch on to ground answers in it.")

            # --- multiple library documents attached to the chat
            library = doclib.list_documents(limit=200)
            valid_ids = [str(r.get("id")) for r in library if r.get("id")]
            current_docs = [str(d) for d in (ss.get("chat_docs") or []) if str(d) in valid_ids]
            if current_docs != list(ss.get("chat_docs") or []):
                ss.chat_docs = current_docs
            if library:
                title_by_id = {str(r.get("id")): r.get("title") or "Document" for r in library}
                st.multiselect(
                    "Attach library documents", valid_ids, key="chat_docs",
                    format_func=lambda i: title_by_id.get(str(i), "Document"),
                    placeholder="Chat with one or more PDFs / docs…",
                    help="Answers are grounded in every selected library document (subject to a total context budget).",
                )
            else:
                st.caption("Tip: upload PDFs, DOCX, PPTX or notes in the Document Library to chat with multiple documents here.")

            # --- backend selector (free open-source model or Google Gemini)
            st.markdown('<div class="eyebrow" style="margin:.5rem 0 .25rem">Chat backend</div>', unsafe_allow_html=True)
            st.segmented_control(
                "Chat backend", list(CHAT_BACKENDS), key="chat_backend",
                format_func=lambda b: {"auto": "Auto", "local": "Open-source", "gemini": "Gemini"}.get(b, b),
                label_visibility="collapsed",
            )
            if local_ok:
                st.caption(f"Free open-source model ready: {cfg.get('model', 'local model')} at {cfg.get('base_url', '')}")
            else:
                st.caption("No free local model detected. Start Ollama (or set up any OpenAI-compatible endpoint) to use open-source chat; Gemini is used when connected.")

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

            # --- saved prompts
            st.markdown('<div class="eyebrow" style="margin:.55rem 0 .3rem">Saved prompts</div>', unsafe_allow_html=True)
            saved = cache.list_saved_prompts()
            if saved:
                for rec in saved[:8]:
                    pid = rec.get("id", "")
                    c_use, c_del = st.columns([4.2, 1], gap="small", vertical_alignment="center")
                    with c_use:
                        if st.button(f":material/bookmark: {rec.get('title') or 'Saved prompt'}",
                                     key=f"use_saved_prompt_{pid}", width="stretch", disabled=not can_chat,
                                     help=rec.get("prompt", "")):
                            ss.chat_pending_prompt = {"prompt": rec.get("prompt", ""),
                                                      "display": f"{rec.get('title') or 'Saved prompt'}: {rec.get('prompt', '')}"}
                            st.rerun()
                    with c_del:
                        if st.button(":material/delete:", key=f"del_saved_prompt_{pid}", width="stretch",
                                     help="Remove this saved prompt"):
                            cache.delete_saved_prompt(pid)
                            toast("Saved prompt removed.", ":material/delete:")
                            st.rerun()
            else:
                st.caption("Save prompts you reuse often and start them with one click.")
            with st.expander("Save a reusable prompt", expanded=False):
                st.text_input("Prompt title", key="saved_prompt_title", placeholder="e.g. Weekly revision quiz")
                st.text_area("Prompt text", key="saved_prompt_text", height=80,
                             placeholder="Write the prompt you want to reuse…")
                if st.button(":material/bookmark_add: Save prompt", key="save_prompt_btn", width="stretch"):
                    prompt_val = (ss.get("saved_prompt_text") or "").strip()
                    if not prompt_val:
                        toast("Write the prompt text first.", ":material/edit:")
                    else:
                        cache.save_prompt(ss.get("saved_prompt_title") or "Saved prompt", prompt_val)
                        ss.pop("saved_prompt_title", None)
                        ss.pop("saved_prompt_text", None)
                        toast("Prompt saved.", ":material/bookmark:")
                        st.rerun()

    with right:
        with st.container(key="chat_main"):
            title = ss.get("chat_thread_title") or ss.topic or "New chat"
            backend_key = ss.get("chat_backend") or "auto"
            backend_label = {"auto": "Auto · free open-source or Gemini", "local": "Free open-source model",
                             "gemini": "Google Gemini"}.get(backend_key, "Auto")
            c_hdr, c_clr = st.columns([4, 1], vertical_alignment="center")
            with c_hdr:
                st.markdown(ui.h(f"""<div style="padding:.3rem .1rem 0">
                  <div class="eyebrow">AI Assistant · {ui.esc(backend_label)}</div>
                  <div class="ws-title" style="font-size:22px">{ui.esc(title)}</div></div>"""),
                            unsafe_allow_html=True)
            with c_clr:
                if st.button("Clear chat", key="clear_chat", width="stretch", disabled=not ss.chat_messages,
                             help="Clear this conversation and start a new thread"):
                    new_chat_thread()
                    st.rerun()

            if not can_chat:
                st.markdown('<div class="note info">' + ui.icon("info", 13) +
                            '<div>Sifra is not connected to Google Gemini yet. Open <b>Providers</b> in the '
                            'sidebar to check the connection, or start a free local open-source model (for example '
                            'Ollama) to chat without a paid key.</div></div>',
                            unsafe_allow_html=True)
            if ss.get("chat_save_error"):
                st.markdown(f'<div class="note">{ui.icon("alert", 13)}<div>{ui.esc(ss.chat_save_error)}</div></div>',
                            unsafe_allow_html=True)

            if not ss.chat_messages:
                if (has_context and use_source) or ss.get("chat_docs"):
                    st.markdown(
                        '<div class="note ok">' + ui.icon("message", 13) + '<div><b>Context ready.</b> '
                        'Ask anything below, pick a quick prompt, or type a single <code>/</code> in the chat box to '
                        'see every command: <code>/summarize</code>, <code>/explain</code>, <code>/quiz</code>, '
                        '<code>/flashcards</code>, <code>/lesson-plan</code>, <code>/simplify</code>, <code>/gaps</code>.</div></div>',
                        unsafe_allow_html=True,
                    )
                else:
                    lead = ("Switch <b>Use active Learning workspace source</b> on in the left panel to ground answers "
                            "in your transcript and study materials." if has_context else
                            "Add text, a web link, or a PDF in the <b>Learning workspace</b> (or upload documents in the "
                            "<b>Document Library</b>) to chat with your material, or simply ask a general teaching question.")
                    st.markdown(ui.h(f"""<div class="empty"><div class="empty-card">
                      <div class="empty-head"><span class="eyebrow">AI Assistant</span>
                      <span class="chip">Type / for commands</span></div>
                      <div class="empty-title">Ask. Explain. Plan.</div>
                      <p class="empty-lead">{lead}</p>
                      <div class="empty-foot">{ui.icon("arrow-right", 12)} Streaming replies · slash command menu · voice input · read aloud · saved threads &amp; prompts · multi-document chat</div>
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
                                voice_ui.speak_button(str(msg["content"]), height=34, label="Read aloud")
                        else:
                            st.markdown(msg["content"])

            # Voice input (browser speech recognition) — fills and sends the transcript.
            with st.container(key="chat_voice_row"):
                c_mic, c_hint = st.columns([1.4, 4], vertical_alignment="center")
                with c_mic:
                    heard = voice_ui.voice_input(theme=ss.theme, key="chat_voice_input")
                with c_hint:
                    st.markdown('<div class="tiny">Type <b>/</b> in the chat box for all commands · use Speak for voice input · Read aloud on replies</div>',
                                unsafe_allow_html=True)
            if heard and heard != ss.get("chat_last_voice") and can_chat:
                ss.chat_last_voice = heard
                ss.chat_pending_prompt = {"prompt": heard, "display": f"🎙 {heard}"}
                st.rerun()

            pending_prompt = ss.pop("chat_pending_prompt", None)
            if pending_prompt and can_chat:
                _send_chat_turn(engine, pending_prompt.get("prompt", ""),
                                display_text=pending_prompt.get("display"))
                st.rerun()

            # Live slash-command palette: a single "/" in the chat box shows everything the assistant can do.
            voice_ui.slash_command_menu(list(CHAT_COMMANDS))
            user_prompt = st.chat_input(
                "Ask anything… type / to see all commands",
                disabled=not can_chat,
                key="chat_input_box",
            )
            if user_prompt:
                resolved = resolve_chat_command(user_prompt)
                _send_chat_turn(engine, resolved, display_text=user_prompt)
                st.rerun()


# ============================================================== dashboard + landing helpers
def _set_page(page: str) -> None:
    ss = st.session_state
    ss.page_nav = page
    ss.page = page


def _workspace_source_text() -> str:
    ss = st.session_state
    return approved_source_text().strip() or ss.docs.get("transcript", "").strip()


def _greeting_html() -> str:
    hour = datetime.now().hour
    part = "Good morning" if hour < 12 else ("Good afternoon" if hour < 17 else "Good evening")
    when = datetime.now().strftime("%A, %d %B")
    return ui.h(f"""<div class="sf-greeting">
      <div class="hello">{part}, teacher &nbsp;·&nbsp; {when}</div>
      <h1>Plan less. <em>Teach more.</em><br>What are we preparing today?</h1>
    </div>""")


def _feature_card_html(card: dict) -> str:
    return ui.h(f"""<div class="sf-feature-card {card.get('tone', '')}">
      <div class="fc-icon">{ui.icon(card['icon'], 18)}</div>
      <div class="fc-title">{ui.esc(card['title'])}</div>
      <div class="fc-desc">{ui.esc(card['desc'])}</div>
      <div class="fc-arrow">{ui.icon("arrow-up-right", 15)}</div>
    </div>""")


def _route_quick_upload(engine: SifraEngine, uploaded) -> None:
    ss = st.session_state
    name = getattr(uploaded, "name", "") or "upload"
    ext = os.path.splitext(name)[1].lower()
    ss._last_quick_upload = f"{name}:{getattr(uploaded, 'size', 0)}"
    if ext in MEDIA_EXTENSIONS:
        accept_upload(uploaded)
        if ss.get("inline_error"):
            return
        _set_page("transcription")
        note = ss.get("upload_compression") or ""
        toast("Recording ready in Voice-to-Text" + (f" · {note}" if note else "") + ". Press Transcribe when ready.",
              ":material/mic:")
        return
    if ext == ".pdf":
        handle_pdf_upload(engine, uploaded)
        return
    if ext in (".txt", ".md", ".markdown"):
        handle_text_document(engine, uploaded)
        return
    if ext in DOC_EXTENSIONS:
        handle_generic_document(engine, uploaded, add_to_library=True)
        return
    toast("That file type is not supported here. Upload a PDF, DOCX, PPTX, TXT, MD, CSV, HTML, an image, or an audio/video file.",
          ":material/error:")


def dashboard_prompt_bar(engine: SifraEngine) -> None:
    ss = st.session_state
    send = False
    with st.container(key="promptbar"):
        c_in, c_mic, c_att, c_send = st.columns([8.2, 0.8, 0.8, 0.9], gap="small", vertical_alignment="center")
        with c_in:
            st.text_input(
                "Ask Sifra", key="dash_prompt", label_visibility="collapsed",
                placeholder="Ask Sifra anything, or type / for commands…",
            )
        with c_mic:
            if st.button(":material/mic:", key="dash_mic", width="stretch", help="Voice input"):
                ss.show_dash_voice = not bool(ss.get("show_dash_voice"))
                st.rerun()
        with c_att:
            if st.button(":material/attach_file:", key="dash_attach", width="stretch", help="Upload a file"):
                ss.show_quick_upload = not bool(ss.get("show_quick_upload"))
                st.rerun()
        with c_send:
            send = st.button(":material/send:", key="dash_send", type="primary", width="stretch", help="Ask Sifra")

    if send:
        text = (ss.get("dash_prompt") or "").strip()
        if not text:
            toast("Type a question, or type / to see everything the assistant can do.", ":material/edit:")
            st.rerun()
        ss.chat_pending_prompt = {"prompt": resolve_chat_command(text), "display": text}
        ss.chat_use_source = True
        _set_page("chat")
        st.rerun()

    if ss.get("show_dash_voice"):
        with st.container(key="dash_voice_row"):
            c1, c2 = st.columns([1.6, 5], vertical_alignment="center")
            with c1:
                heard = voice_ui.voice_input(theme=ss.theme, key="dash_voice_input")
            with c2:
                st.markdown('<div class="tiny">Press Speak and ask your question — voice uses your browser '
                            'speech recognition (Chrome or Edge).</div>', unsafe_allow_html=True)
        if heard and heard != ss.get("dash_last_voice"):
            ss.dash_last_voice = heard
            ss.pending = {"dash_prompt": heard}
            st.rerun()

    if ss.get("show_quick_upload"):
        with st.container(key="quick_upload"):
            accepted = [e.lstrip(".") for e in (*DOC_EXTENSIONS, *MEDIA_EXTENSIONS)]
            up = st.file_uploader(
                "Quick upload — PDF, DOCX, PPTX, TXT, MD, CSV, HTML, audio or video",
                type=accepted, key="quick_uploader",
            )
            st.caption("Everything is compressed before processing. Audio and video open in Voice-to-Text; "
                       "PDFs and documents become your active source (office files are also saved to the Document Library).")
            if up is not None:
                data_len = int(getattr(up, "size", 0) or 0)
                if not data_len:
                    data_len = len(up.getvalue())
                sig = f"{up.name}:{data_len}"
                if sig != ss.get("_last_quick_upload"):
                    ss._last_quick_upload = sig
                    _route_quick_upload(engine, up)
                    st.rerun()


def dashboard_feature_cards() -> None:
    cards = [
        {"key": "chat", "page": "chat", "icon": "message", "tone": "", "title": "AI Assistant",
         "desc": "Chat with your source or library docs. Type / for every command.", "cta": "Open assistant"},
        {"key": "quiz", "page": "quiz", "icon": "list-checks", "tone": "gold", "title": "Quiz & Assessment",
         "desc": "Generate MCQ, short and long questions, auto-grade and grow a question bank.", "cta": "Build a quiz"},
        {"key": "documents", "page": "documents", "icon": "library", "tone": "", "title": "Document Library",
         "desc": "Upload PDF, DOCX, PPTX and notes. Search, summarise and chat across documents.", "cta": "Open library"},
        {"key": "mindmap", "page": "mindmap", "icon": "network", "tone": "gold", "title": "Mind Map Studio",
         "desc": "Turn material into mind maps, flowcharts and related-concept maps.", "cta": "Map a topic"},
    ]
    cols = st.columns(4, gap="small")
    for col, card in zip(cols, cards):
        with col:
            with st.container(key=f"cardbtn_{card['key']}"):
                st.markdown(_feature_card_html(card), unsafe_allow_html=True)
                if st.button(card["cta"], key=f"card_{card['key']}", width="stretch"):
                    _set_page(card["page"])
                    st.rerun()


def workspace_page(engine: SifraEngine) -> None:
    st.markdown(_greeting_html(), unsafe_allow_html=True)
    dashboard_prompt_bar(engine)
    dashboard_feature_cards()
    st.markdown(
        '<div style="display:flex;align-items:flex-end;justify-content:space-between;gap:1rem;'
        'margin:1.5rem .1rem .55rem"><div><div class="eyebrow" style="margin:0">Active Source Workspace</div>'
        '<div class="tiny">One approved source, four study outputs — you review and approve every step.</div></div>'
        '<span class="chip">' + ui.icon("shield", 11) + ' Teacher in control</span></div>',
        unsafe_allow_html=True,
    )
    left, right = st.columns([32, 68], gap="medium")
    with right:
        workspace_panel(engine)
    with left:
        source_panel(engine)


def render_landing() -> None:
    from sifra import react_landing

    ss = st.session_state
    st.markdown(
        '<style>'
        '.st-key-landing_cta{display:flex;justify-content:center;padding:16px 0 32px;width:100%!important;position:relative;z-index:10;}'
        '.st-key-landing_cta button{border-radius:999px!important;min-height:44px!important;padding:0 24px!important;'
        'background:var(--ld-accent,#F59E0B)!important;color:#0B0F19!important;border:none!important;font-weight:700!important;'
        'box-shadow:0 8px 24px rgba(245,158,11,.25)!important;transition:transform .2s ease,box-shadow .2s ease!important;}'
        '.st-key-landing_cta button:hover{transform:translateY(-2px)!important;box-shadow:0 12px 28px rgba(245,158,11,.35)!important;}'
        '.st-key-landing_cta button:active{transform:scale(0.98)!important;}'
        '</style>',
        unsafe_allow_html=True,
    )
    react_landing.render_react_landing(theme=ss.theme, logo_uri=ui._logo_data_uri(), height=860)
    with st.container(key="landing_theme"):
        label = ":material/light_mode:" if ss.theme == "dark" else ":material/dark_mode:"
        if st.button(label, key="landing_theme_btn",
                     help="Switch to light theme" if ss.theme == "dark" else "Switch to dark theme"):
            ss.theme = "dark" if ss.theme == "light" else "light"
            st.rerun()
    with st.container(key="landing_cta"):
        if st.button(":material/arrow_forward: Open Sifra workspace", key="landing_enter", type="primary"):
            _set_page("workspace")
            st.rerun()


# ============================================================== quiz & assessment studio
def _quiz_source(ss) -> tuple[str, str, str]:
    mode = ss.get("quiz_source_mode") or "workspace"
    if mode == "library":
        doc_id = ss.get("quiz_doc_id") or ""
        rec = doclib.load_document(doc_id) if doc_id else None
        if rec:
            return str(rec.get("text", "")), str(rec.get("title") or "Library document"), str(rec.get("title") or "Library document")
        return "", "Library document", ""
    if mode == "paste":
        return (ss.get("quiz_pasted_text") or "").strip(), "Pasted material", "Pasted material"
    text = _workspace_source_text()
    return text, ss.topic or "Learning workspace source", ss.get("source_label") or "Learning workspace"


def _generate_quiz_into_state(engine: SifraEngine, text: str, qtypes: list[str], count: int,
                              difficulty: str, *, subject: str, grade: str, focus: str,
                              source_label: str) -> bool:
    ss = st.session_state
    if not text.strip():
        toast("Add or approve a source first so there is material to assess.", ":material/edit:")
        return False
    if not engine.generation_configured:
        toast("Connect Google Gemini in Providers to generate a quiz.", ":material/info:")
        return False
    if not qtypes:
        toast("Choose at least one question type.", ":material/edit:")
        return False
    try:
        with st.spinner("Designing your assessment…"):
            markdown, questions = assessment.generate_assessment(
                engine, text, qtypes, int(count), difficulty,
                subject=subject, grade=grade, focus=focus,
            )
    except ValueError as exc:
        toast(str(exc), ":material/error:")
        return False
    except Exception as exc:  # noqa: BLE001
        toast(friendly_error(exc), ":material/error:")
        return False
    ss.quiz_markdown = markdown
    ss.quiz_questions = questions
    ss.quiz_result = None
    ss.quiz_answers = {}
    ss.quiz_attempt_nonce = int(ss.get("quiz_attempt_nonce") or 0) + 1
    ss.quiz_difficulty_used = difficulty if difficulty in assessment.DIFFICULTIES else "medium"
    ss.quiz_source_label = source_label
    toast(f"Generated {len(questions)} question(s) at {ss.quiz_difficulty_used} difficulty.", ":material/quiz:")
    return True


def quiz_page(engine: SifraEngine) -> None:
    ss = st.session_state
    library = doclib.list_documents(limit=200)
    left, right = st.columns([31, 69], gap="medium")

    with left:
        with st.container(key="quiz_left"):
            st.markdown(ui.h("""<div style="padding:.25rem .1rem 0">
              <div class="eyebrow">Quiz &amp; Assessment</div>
              <div class="h-card">Assess what matters.</div>
              <p class="p-muted">Generate source-grounded MCQ, short-answer and long-answer questions.
              Attempt them here for automatic grading, explanations and adaptive next-step difficulty.</p></div>"""),
                        unsafe_allow_html=True)
            if not engine.generation_configured:
                st.markdown('<div class="note info">' + ui.icon("info", 13) +
                            '<div>Connect Google Gemini in Providers to generate new quizzes. '
                            'You can still practise questions already saved in the question bank.</div></div>',
                            unsafe_allow_html=True)

            st.markdown('<div class="eyebrow" style="margin:.45rem 0 .25rem">Source material</div>', unsafe_allow_html=True)
            st.radio("Source material", ["workspace", "library", "paste"], key="quiz_source_mode", horizontal=True,
                     format_func=lambda m: {"workspace": "Workspace source", "library": "Library doc",
                                            "paste": "Paste text"}.get(m, m),
                     label_visibility="collapsed")
            if ss.quiz_source_mode == "library":
                if library:
                    ids = [str(r.get("id")) for r in library]
                    if ss.get("quiz_doc_id") not in ids:
                        ss.quiz_doc_id = ids[0]
                    titles = {str(r.get("id")): r.get("title") or "Document" for r in library}
                    st.selectbox("Library document", ids, key="quiz_doc_id",
                                 format_func=lambda i: titles.get(str(i), "Document"))
                else:
                    st.caption("No library documents yet. Upload one in the Document Library first.")
            elif ss.quiz_source_mode == "paste":
                st.text_area("Paste study material", key="quiz_pasted_text", height=120,
                             placeholder="Paste notes, a transcript or a passage to assess…")
            else:
                ws_text = _workspace_source_text()
                if ws_text:
                    st.caption(f"Using the active Learning workspace source ({count_words(ws_text):,} words).")
                else:
                    st.caption("No approved Learning workspace source yet. Add text, a link or a PDF there, or use Library/Paste.")

            st.markdown('<div class="eyebrow" style="margin:.55rem 0 .25rem">Assessment settings</div>', unsafe_allow_html=True)
            st.multiselect("Question types", list(assessment.QUIZ_TYPES), key="quiz_types",
                           format_func=lambda t: assessment.TYPE_LABELS.get(t, t))
            c1, c2 = st.columns(2, gap="small")
            with c1:
                st.number_input("Questions", min_value=1, max_value=20, step=1, key="quiz_count")
            with c2:
                st.selectbox("Difficulty", ["adaptive", *assessment.DIFFICULTIES], key="quiz_difficulty",
                             format_func=lambda d: "Adaptive" if d == "adaptive" else d.title())
            c3, c4 = st.columns(2, gap="small")
            with c3:
                st.text_input("Subject (optional)", key="quiz_subject", placeholder="e.g. Biology")
            with c4:
                st.text_input("Class / level (optional)", key="quiz_grade", placeholder="e.g. Grade 8")
            st.text_input("Focus (optional)", key="quiz_focus", placeholder="e.g. only the light reactions")
            st.toggle("Use AI to grade written answers", key="quiz_use_ai_grade",
                      help="Off: fast keyword + completeness grading. On: Gemini also reviews short/long answers when connected.")
            source_text, _title, source_label = _quiz_source(ss)
            want_diff = ss.get("quiz_difficulty") or "medium"
            actual_diff = want_diff
            if want_diff == "adaptive":
                actual_diff = (ss.get("quiz_result") or {}).get("next_difficulty") or "medium"
            generate = st.button("Generate quiz", key="quiz_generate", type="primary", width="stretch",
                                 disabled=not engine.generation_configured,
                                 help="Create questions grounded only in the selected source material.")
            if generate:
                if _generate_quiz_into_state(engine, source_text, list(ss.get("quiz_types") or []),
                                             int(ss.get("quiz_count") or 5), actual_diff,
                                             subject=(ss.get("quiz_subject") or "").strip(),
                                             grade=(ss.get("quiz_grade") or "").strip(),
                                             focus=(ss.get("quiz_focus") or "").strip(),
                                             source_label=source_label):
                    st.rerun()

            questions = ss.get("quiz_questions") or []
            if st.button("Save all questions to question bank", key="quiz_save_bank", width="stretch",
                         disabled=not questions, help="Reuse these questions across quizzes and practice sets."):
                saved_recs = assessment.save_to_bank(
                    questions, subject=(ss.get("quiz_subject") or "").strip(),
                    grade=(ss.get("quiz_grade") or "").strip(),
                    difficulty=ss.get("quiz_difficulty_used") or "medium",
                    source_title=ss.get("quiz_source_label") or "",
                )
                ss.quiz_saved_msg = f"Saved {len(saved_recs)} question(s) to the bank."
                toast(ss.quiz_saved_msg, ":material/bookmark_add:")
                st.rerun()
            if ss.get("quiz_saved_msg"):
                st.caption(ss.quiz_saved_msg)

            st.divider()
            st.markdown('<div class="eyebrow" style="margin:.1rem 0 .25rem">Question bank</div>', unsafe_allow_html=True)
            st.text_input("Search saved questions", key="quiz_bank_query", placeholder="Search question text…",
                          label_visibility="collapsed")
            st.selectbox("Filter bank by type", ["All", *assessment.QUIZ_TYPES], key="quiz_bank_type",
                         format_func=lambda t: "All types" if t == "All" else assessment.TYPE_LABELS.get(t, t),
                         label_visibility="collapsed")
            bank_records = assessment.list_bank(
                qtype="" if (ss.get("quiz_bank_type") or "All") == "All" else ss.get("quiz_bank_type"),
                query=(ss.get("quiz_bank_query") or "").strip(), limit=120,
            )
            if bank_records:
                st.caption(f"{len(bank_records)} saved question(s).")
                if st.button(f"Practise from bank ({min(len(bank_records), 10)})", key="quiz_bank_practice",
                             width="stretch", help="Load saved bank questions into the attempt panel."):
                    selected_recs = bank_records[: min(len(bank_records), 10)]
                    bank_qs = assessment.bank_to_questions(selected_recs)
                    ss.quiz_questions = bank_qs
                    ss.quiz_markdown = assessment.render_assessment(bank_qs, title="Question bank practice")
                    ss.quiz_result = None
                    ss.quiz_answers = {}
                    ss.quiz_attempt_nonce = int(ss.get("quiz_attempt_nonce") or 0) + 1
                    ss.quiz_source_label = "Question bank"
                    toast(f"Loaded {len(bank_qs)} question(s) from the bank.", ":material/library_books:")
                    st.rerun()
                for rec in bank_records[:25]:
                    rid = rec.get("id", "")
                    short_q = str(rec.get("question", ""))[:64]
                    with st.expander(f"{assessment.TYPE_LABELS.get(rec.get('type'), 'Q')} · {short_q}", expanded=False):
                        st.markdown(f"**{rec.get('question', '')}**")
                        if rec.get("type") == "mcq":
                            for opt in rec.get("options") or []:
                                st.caption(f"{opt.get('letter', '')}) {opt.get('text', '')}")
                            st.caption(f"Correct answer: {rec.get('answer', '')}")
                        else:
                            st.caption(f"Model answer: {rec.get('model_answer', '')}")
                        if rec.get("difficulty"):
                            st.caption(f"Difficulty: {rec.get('difficulty')} · Marks: {rec.get('marks', 1)}")
                        if st.button("Remove from bank", key=f"del_bank_{rid}", width="stretch"):
                            assessment.delete_bank_question(rid)
                            toast("Question removed from the bank.", ":material/delete:")
                            st.rerun()
            else:
                st.caption("No questions saved yet. Generate a quiz and save it here for reuse.")

    with right:
        with st.container(key="quiz_main"):
            questions = ss.get("quiz_questions") or []
            if not questions:
                st.markdown(ui.h("""<div class="empty"><div class="empty-card">
                  <div class="empty-head"><span class="eyebrow">Assessment studio</span>
                  <span class="chip">MCQ · Short · Long</span></div>
                  <div class="empty-title">Generate a quiz. Grade it instantly.</div>
                  <p class="empty-lead">Choose your source and settings on the left. Sifra writes questions grounded
                  only in your material, then you can attempt them here for automatic grading, model answers,
                  explanations and a recommended next difficulty. Save strong questions to the question bank to
                  reuse them later.</p>
                  <div class="empty-foot">""" + ui.icon("arrow-right", 12) +
                  """ Adaptive difficulty · answer keys · auto-evaluation · persistent bank</div>
                  </div></div>"""), unsafe_allow_html=True)
            else:
                total_marks = sum(int(q.get("marks") or 1) for q in questions)
                type_counts = ", ".join(
                    f"{sum(1 for q in questions if q.get('type') == t)} {assessment.TYPE_LABELS[t]}"
                    for t in assessment.QUIZ_TYPES if any(q.get("type") == t for q in questions)
                )
                diff_label = ss.get("quiz_difficulty_used") or ss.get("quiz_difficulty") or "medium"
                st.markdown(ui.h(f"""<div style="display:flex;justify-content:space-between;gap:1rem;flex-wrap:wrap;padding:.1rem .1rem .5rem">
                  <div><div class="eyebrow">Generated assessment</div>
                  <div class="ws-title" style="font-size:24px">{len(questions)} questions</div>
                  <div class="ws-meta"><span>{ui.esc(type_counts)}</span><i></i><span>{total_marks} marks</span><i></i>
                  <span>{ui.esc(str(diff_label).title())} difficulty</span></div></div>
                  <div><span class="chip ok">{ui.icon("shield", 11)} Source grounded</span></div></div>"""),
                            unsafe_allow_html=True)
                result = ss.get("quiz_result")
                nonce = int(ss.get("quiz_attempt_nonce") or 0)
                tabs = st.tabs(["Attempt & auto-grade", "Answer key", "Markdown"])

                with tabs[0]:
                    if result:
                        pct = float(result.get("percent") or 0)
                        tone = "ok" if pct >= 60 else ""
                        st.markdown(
                            f'<div class="note {tone}">' + ui.icon("check", 13) +
                            f'<div><b>Score: {result.get("total_awarded", 0)} / {result.get("total_marks", 0)} '
                            f'({pct:.1f}%)</b> · Recommended next difficulty: '
                            f'<b>{ui.esc(str(result.get("next_difficulty", "medium")).title())}</b><br>'
                            '<span class="tiny">Automatic feedback is shown under each question. '
                            'Adjust the difficulty or generate the next adaptive quiz.</span></div></div>',
                            unsafe_allow_html=True,
                        )
                        c_retry, c_adapt = st.columns(2, gap="small")
                        with c_retry:
                            if st.button("Clear attempt", key="quiz_reset_attempt", width="stretch"):
                                ss.quiz_result = None
                                ss.quiz_answers = {}
                                ss.quiz_attempt_nonce = nonce + 1
                                st.rerun()
                        with c_adapt:
                            next_diff = str(result.get("next_difficulty") or "medium")
                            if st.button(f"Next quiz · {next_diff.title()}", key="quiz_adapt_next",
                                         type="primary", width="stretch",
                                         disabled=not engine.generation_configured,
                                         help="Generate a fresh quiz at the recommended next difficulty."):
                                src_text, _t, src_label = _quiz_source(ss)
                                if _generate_quiz_into_state(
                                    engine, src_text, list(ss.get("quiz_types") or []),
                                    int(ss.get("quiz_count") or 5), next_diff,
                                    subject=(ss.get("quiz_subject") or "").strip(),
                                    grade=(ss.get("quiz_grade") or "").strip(),
                                    focus=(ss.get("quiz_focus") or "").strip(),
                                    source_label=src_label,
                                ):
                                    st.rerun()

                    st.markdown('<div class="tiny" style="margin:.35rem 0 .55rem">Answer every question you can, then press '
                                '<b>Submit &amp; auto-grade</b>. Written answers are graded on key-concept coverage '
                                '(and optionally by AI).</div>', unsafe_allow_html=True)
                    result_items = {int(it.get("index", -1)): it for it in (result or {}).get("items", [])}
                    for idx, q in enumerate(questions):
                        qtype = q.get("type", "short")
                        key = f"quiz_ans_{nonce}_{idx}"
                        st.markdown(
                            f'<div class="quiz-q"><div class="quiz-num">Question {idx + 1} · '
                            f'{assessment.TYPE_LABELS.get(qtype, "Question")} · {int(q.get("marks") or 1)} marks</div>'
                            f'<div style="font-weight:600;color:var(--ink);margin-top:.25rem">{ui.esc(str(q.get("question", "")))}</div></div>',
                            unsafe_allow_html=True,
                        )
                        if qtype == "mcq":
                            options = [f"{o.get('letter', '')}) {o.get('text', '')}" for o in (q.get("options") or [])]
                            st.radio(f"Answer for question {idx + 1}", options, index=None, key=key,
                                     label_visibility="collapsed")
                        else:
                            st.text_area(f"Answer for question {idx + 1}", key=key, height=110 if qtype == "short" else 160,
                                         label_visibility="collapsed",
                                         placeholder="Write your answer here…")
                        item = result_items.get(idx)
                        if item:
                            is_ok = bool(item.get("correct")) or (
                                int(item.get("marks") or 1) > 0 and
                                int(item.get("awarded") or 0) >= max(1, int(item.get("marks") or 1) // 2)
                            )
                            cls = "ok" if is_ok else "err"
                            extra = ""
                            if qtype != "mcq" and item.get("matched"):
                                extra = " · matched: " + ", ".join(item.get("matched") or [])
                            st.markdown(
                                f'<div class="quiz-feedback {cls}"><b>{int(item.get("awarded", 0))}/{int(item.get("marks", 1))} marks</b> · '
                                f'{ui.esc(str(item.get("feedback", "")))}{ui.esc(extra)}</div>',
                                unsafe_allow_html=True,
                            )
                    st.write("")
                    if st.button("Submit & auto-grade", key="quiz_submit", type="primary", width="stretch"):
                        responses = {i: ss.get(f"quiz_ans_{nonce}_{i}", "") for i in range(len(questions))}
                        if not any(str(v or "").strip() for v in responses.values()):
                            toast("Answer at least one question before submitting.", ":material/edit:")
                        else:
                            with st.spinner("Grading your attempt…"):
                                graded = assessment.grade_attempt(
                                    questions, responses, engine=engine,
                                    use_ai=bool(ss.get("quiz_use_ai_grade")),
                                )
                            ss.quiz_result = graded
                            ss.quiz_answers = responses
                            toast(f"Auto-graded: {graded.get('total_awarded', 0)}/{graded.get('total_marks', 0)} marks.",
                                  ":material/check_circle:")
                            st.rerun()

                with tabs[1]:
                    for idx, q in enumerate(questions, 1):
                        qtype = q.get("type", "short")
                        st.markdown(f"**Q{idx}. [{assessment.TYPE_LABELS.get(qtype, 'Question')}]** {q.get('question', '')}")
                        if qtype == "mcq":
                            for opt in q.get("options") or []:
                                st.markdown(f"- {opt.get('letter', '')}) {opt.get('text', '')}")
                            st.markdown(f"**Correct answer:** {q.get('answer', '')}")
                        else:
                            st.markdown(f"**Model answer:** {q.get('model_answer', '')}")
                        if q.get("explanation"):
                            st.caption(f"Explanation: {q.get('explanation')}")
                        st.caption(f"Marks: {int(q.get('marks') or 1)} · Difficulty: {q.get('difficulty') or diff_label}")
                        st.divider()

                with tabs[2]:
                    st.caption("Plain Markdown — edit, copy or download for your own records.")
                    st.code(ss.get("quiz_markdown") or assessment.render_assessment(questions), language="markdown")
                    st.download_button(
                        "Download quiz (.md)",
                        data=(ss.get("quiz_markdown") or assessment.render_assessment(questions)).encode("utf-8"),
                        file_name="sifra-quiz.md", mime="text/markdown", key="quiz_download_md", width="stretch",
                    )


# ============================================================== document library
def _download_stem(title: str) -> str:
    clean = re.sub(r"[^A-Za-z0-9._-]+", "-", str(title or "document")).strip("-._")[:64]
    return clean or "document"


def handle_library_upload(engine: SifraEngine, uploaded) -> None:
    ss = st.session_state
    data = uploaded.getvalue()
    try:
        extracted = doclib.extract_document(data, uploaded.name)
    except doclib.DocumentError as exc:
        toast(str(exc), ":material/error:")
        return
    except Exception as exc:  # noqa: BLE001
        toast(f"Could not read that file: {exc}", ":material/error:")
        return
    summary = doclib.extractive_summary(extracted.text)
    key_points = doclib.extractive_key_points(extracted.text)
    rec = doclib.add_document(
        extracted,
        subject=(ss.get("lib_upload_subject") or "").strip(),
        grade=(ss.get("lib_upload_grade") or "").strip(),
        summary=summary, key_points=key_points,
    )
    ss.lib_selected_doc = rec["id"]
    ss.lib_upload_nonce = int(ss.get("lib_upload_nonce") or 0) + 1
    ss._last_lib_upload = ""
    note = extracted.compression_note or "No further compression was needed"
    toast(f"Added “{rec['title']}” to the library · {note}.", ":material/library_books:")


def documents_page(engine: SifraEngine) -> None:
    ss = st.session_state
    library = doclib.list_documents(limit=300)
    if ss.get("lib_subject_filter") not in {"All", *doclib.library_subjects()}:
        ss.lib_subject_filter = "All"
    if ss.get("lib_grade_filter") not in {"All", *doclib.library_grades()}:
        ss.lib_grade_filter = "All"
    ids = [str(r.get("id")) for r in library]
    selected_chat = [str(d) for d in (ss.get("lib_chat_doc_ids") or []) if str(d) in ids]
    if selected_chat != list(ss.get("lib_chat_doc_ids") or []):
        ss.lib_chat_doc_ids = selected_chat

    left, right = st.columns([31, 69], gap="medium")
    with left:
        with st.container(key="lib_left"):
            st.markdown(ui.h("""<div style="padding:.25rem .1rem 0">
              <div class="eyebrow">Document Library</div>
              <div class="h-card">Your course, searchable.</div>
              <p class="p-muted">Upload PDF, DOCX, PPTX, TXT, Markdown, CSV, HTML or image files. Sifra compresses each
              upload, extracts the text, writes an automatic summary and key points, and lets you search or chat
              across several documents at once. Images use OCR when available on the server.</p></div>"""), unsafe_allow_html=True)

            st.markdown('<div class="eyebrow" style="margin:.45rem 0 .25rem">Add a document</div>', unsafe_allow_html=True)
            c_sub, c_grade = st.columns(2, gap="small")
            with c_sub:
                st.text_input("Subject", key="lib_upload_subject", placeholder="e.g. Biology")
            with c_grade:
                st.text_input("Class / grade", key="lib_upload_grade", placeholder="e.g. Grade 8")
            uploaded = st.file_uploader(
                "Upload PDF, DOCX, PPTX, TXT, MD, CSV, HTML or image",
                type=[e.lstrip(".") for e in DOC_EXTENSIONS],
                key=f"lib_uploader_{ss.get('lib_upload_nonce', 0)}",
                help="Uploads are compressed before processing. Large files are limited to keep the library fast.",
            )
            if uploaded is not None:
                data = uploaded.getvalue()
                sig = f"{uploaded.name}:{len(data)}"
                if sig != ss.get("_last_lib_upload"):
                    ss._last_lib_upload = sig
                    handle_library_upload(engine, uploaded)
                    st.rerun()

            st.markdown('<div class="eyebrow" style="margin:.55rem 0 .25rem">Search &amp; filter</div>', unsafe_allow_html=True)
            st.text_input("Search documents", key="lib_query",
                          placeholder="Search titles, subjects, grades, tags or full text…", label_visibility="collapsed")
            c_fs, c_fg = st.columns(2, gap="small")
            with c_fs:
                st.selectbox("Subject filter", ["All", *doclib.library_subjects()], key="lib_subject_filter",
                             label_visibility="collapsed")
            with c_fg:
                st.selectbox("Grade filter", ["All", *doclib.library_grades()], key="lib_grade_filter",
                             label_visibility="collapsed")

            # Multi-document chat
            st.markdown('<div class="eyebrow" style="margin:.55rem 0 .25rem">Chat with documents</div>', unsafe_allow_html=True)
            if library:
                title_map = {str(r.get("id")): f"{r.get('title') or 'Document'}" for r in library}
                st.multiselect("Select documents", ids, key="lib_chat_doc_ids",
                               format_func=lambda i: title_map.get(str(i), "Document"),
                               placeholder="Choose one or more documents…", label_visibility="collapsed")
                st.text_input("Ask across selected documents", key="lib_chat_query",
                              placeholder="Ask a question across the selected documents…", label_visibility="collapsed")
                c_ask, c_open = st.columns(2, gap="small")
                with c_ask:
                    ask = st.button("Ask now", key="lib_chat_ask", width="stretch", type="primary",
                                    disabled=not bool(ss.get("lib_chat_doc_ids")))
                with c_open:
                    if st.button("Open in AI Assistant", key="lib_chat_open", width="stretch",
                                 disabled=not bool(ss.get("lib_chat_doc_ids")),
                                 help="Continue this conversation in the full AI Assistant with these documents attached."):
                        ss.chat_docs = list(ss.get("lib_chat_doc_ids") or [])
                        q_open = (ss.get("lib_chat_query") or "").strip()
                        if q_open:
                            ss.chat_pending_prompt = {"prompt": q_open, "display": q_open}
                        _set_page("chat")
                        st.rerun()
                if ask:
                    q = (ss.get("lib_chat_query") or "").strip()
                    chosen = list(ss.get("lib_chat_doc_ids") or [])
                    if not q:
                        toast("Write a question for the selected documents.", ":material/edit:")
                    elif not chat_ready(engine):
                        toast("Sifra is not connected. Connect Google Gemini in Providers or start a free local model.",
                              ":material/info:")
                    else:
                        context = doclib.combined_context(chosen)
                        try:
                            with st.spinner("Reading selected documents…"):
                                stream = local_llm.stream_chat_reply(
                                    engine, [{"role": "user", "content": q}], context,
                                    requested=ss.get("chat_backend"),
                                )
                                answer = "".join(stream).strip()
                            ss.lib_chat_answer = answer or "The model returned an empty reply. Try rephrasing the question."
                        except Exception as exc:  # noqa: BLE001
                            msg = str(exc) if isinstance(exc, local_llm.LocalLLMError) else friendly_error(exc)
                            ss.lib_chat_answer = f"**Error:** {msg}"
                        st.rerun()
            else:
                st.caption("Upload at least one document to search it and chat across multiple documents.")

            st.divider()
            st.markdown('<div class="eyebrow" style="margin:.1rem 0 .3rem">Your documents</div>', unsafe_allow_html=True)
            filtered = doclib.list_documents(
                query=(ss.get("lib_query") or "").strip(),
                subject="" if ss.lib_subject_filter == "All" else ss.lib_subject_filter,
                grade="" if ss.lib_grade_filter == "All" else ss.lib_grade_filter,
                limit=300,
            )
            if not filtered:
                st.caption("No documents match yet. Upload a file above or adjust the search and filters.")
            else:
                st.caption(f"{len(filtered)} of {len(library)} document(s) shown")
                with st.container(height=360, border=False):
                    for rec in filtered:
                        rid = str(rec.get("id"))
                        active = rid == str(ss.get("lib_selected_doc") or "")
                        c_btn, c_del = st.columns([5, 1], gap="small", vertical_alignment="center")
                        with c_btn:
                            label = f":material/description: {rec.get('title') or 'Document'}"
                            if st.button(label, key=f"lib_open_{rid}", width="stretch",
                                         type="primary" if active else "tertiary",
                                         help=f"{rec.get('kind', 'document')} · {rec.get('words', 0):,} words"):
                                ss.lib_selected_doc = rid
                                st.rerun()
                        with c_del:
                            if st.button(":material/delete:", key=f"lib_delete_{rid}", width="stretch",
                                         help="Delete this document"):
                                doclib.delete_document(rid)
                                if str(ss.get("lib_selected_doc")) == rid:
                                    ss.lib_selected_doc = ""
                                toast("Document deleted from the library.", ":material/delete:")
                                st.rerun()
                        meta = " · ".join(x for x in [
                            rec.get("subject") or "", rec.get("grade") or "",
                            f"{rec.get('words', 0):,} words",
                        ] if x)
                        if meta:
                            st.caption(meta)

    with right:
        with st.container(key="lib_main"):
            query = (ss.get("lib_query") or "").strip()
            if ss.get("lib_chat_answer"):
                st.markdown('<div class="eyebrow">Chat answer across selected documents</div>', unsafe_allow_html=True)
                with st.container(key="lib_chat_answer"):
                    st.markdown(ss.lib_chat_answer)
                if st.button("Clear answer", key="lib_chat_clear"):
                    ss.lib_chat_answer = ""
                    st.rerun()
                st.divider()

            if query:
                hits = doclib.search_documents(
                    query,
                    subject="" if ss.lib_subject_filter == "All" else ss.lib_subject_filter,
                    grade="" if ss.lib_grade_filter == "All" else ss.lib_grade_filter,
                    max_hits=25,
                )
                st.markdown(f'<div class="eyebrow">Search results for “{ui.esc(query)}”</div>', unsafe_allow_html=True)
                if not hits:
                    st.markdown('<div class="note">' + ui.icon("search", 13) +
                                '<div>No matches in the library. Try a different keyword or clear the filters.</div></div>',
                                unsafe_allow_html=True)
                for hit in hits:
                    hid = str(hit.get("doc_id"))
                    st.markdown(ui.h(f'<div style="padding:.5rem .1rem 0"><b>{ui.esc(str(hit.get("title", "Document")))}</b> '
                                     f'<span class="tiny"> · {hit.get("matches", 0)} match(es) · {ui.esc(str(hit.get("subject", "")))} '
                                     f'{ui.esc(str(hit.get("grade", "")))}</span></div>'), unsafe_allow_html=True)
                    for sn in hit.get("snippets") or []:
                        st.markdown(
                            '<div style="font-size:12px;line-height:1.55;background:var(--surface-2);border:1px solid var(--line);'
                            'border-radius:10px;padding:.5rem .65rem;margin:.25rem 0">…' +
                            ui.esc(str(sn.get("before", ""))) +
                            '<mark style="background:var(--accent-soft);color:var(--accent-ink);padding:0 2px;border-radius:4px">' +
                            ui.esc(str(sn.get("match", ""))) + '</mark>' +
                            ui.esc(str(sn.get("after", ""))) + '…</div>',
                            unsafe_allow_html=True,
                        )
                    if st.button("Open this document", key=f"lib_hit_{hid}", help="Open the full document"):
                        ss.pending = {"lib_query": "", "lib_selected_doc": hid}
                        st.rerun()
                    st.divider()

            active = doclib.load_document(ss.get("lib_selected_doc")) if ss.get("lib_selected_doc") else None
            if not active:
                if query:
                    pass
                elif not library:
                    st.markdown(ui.h("""<div class="empty"><div class="empty-card">
                      <div class="empty-head"><span class="eyebrow">Document Intelligence</span>
                      <span class="chip">PDF · DOCX · PPTX · TXT · MD · CSV · HTML · Images</span></div>
                      <div class="empty-title">Upload once. Search, summarise, chat.</div>
                      <p class="empty-lead">Add your textbook chapters, worksheets or notes. Sifra compresses the upload,
                      extracts clean text, prepares an automatic summary and key points, and organises everything by
                      subject and class. Search inside documents, ask questions across several files, or send a
                      document straight into the workspace or Mind Map Studio.</p>
                      <div class="empty-foot">""" + ui.icon("arrow-right", 12) +
                      """ Upload compression · in-document search · auto summaries · multi-document chat</div>
                      </div></div>"""), unsafe_allow_html=True)
                else:
                    st.markdown(ui.h(f"""<div class="empty"><div class="empty-card">
                      <div class="empty-head"><span class="eyebrow">Library overview</span>
                      <span class="chip">{len(library)} document(s)</span></div>
                      <div class="empty-title">Pick a document to begin.</div>
                      <p class="empty-lead">Choose a document on the left to preview its extracted text, edit its
                      title, subject or class, regenerate an AI summary, search inside it, or open it in the
                      Learning workspace and Mind Map Studio.</p>
                      <div class="empty-foot">{ui.icon("arrow-right", 12)} Auto summaries and key points are ready for each file</div>
                      </div></div>"""), unsafe_allow_html=True)
            else:
                rid = str(active.get("id"))
                title = active.get("title") or "Document"
                st.markdown(ui.h(f"""<div style="display:flex;justify-content:space-between;gap:1rem;flex-wrap:wrap;padding:.1rem .1rem .5rem">
                  <div style="min-width:0"><div class="eyebrow">Document intelligence</div>
                  <div class="ws-title" style="font-size:24px">{ui.esc(title)}</div>
                  <div class="ws-meta"><span>{ui.esc(str(active.get('kind', 'document')).upper())}</span><i></i>
                  <span>{active.get('pages', 1)} page(s)</span><i></i>
                  <span>{active.get('words', 0):,} words</span><i></i>
                  <span>{ui.esc(active.get('subject') or 'No subject yet')}</span><i></i>
                  <span>{ui.esc(active.get('grade') or 'No class yet')}</span></div></div>
                  <div><span class="chip ok">{ui.icon("check", 11)} Ready to chat</span></div></div>"""),
                            unsafe_allow_html=True)
                comp_note = active.get("compression_note") or ""
                if comp_note:
                    st.markdown('<div class="tiny">Upload processing: ' + ui.esc(comp_note) + '</div>',
                                unsafe_allow_html=True)
                if active.get("warnings"):
                    st.markdown('<div class="note">' + ui.icon("alert", 13) + '<div>' +
                                "<br>".join(ui.esc(str(w)) for w in active.get("warnings")[:4]) + '</div></div>',
                                unsafe_allow_html=True)

                c_ws, c_mm = st.columns(2, gap="small")
                with c_ws:
                    if st.button("Use as workspace source", key="lib_use_source", width="stretch",
                                 help="Load this document into the Learning workspace source review."):
                        if guard_replace_source():
                            if load_source(
                                "document", active.get("text", ""), title,
                                active.get("filename") or title,
                                meta={"pages": active.get("pages", 1), "subject": active.get("subject", ""),
                                      "grade": active.get("grade", ""), "library_doc": rid,
                                      "compression": comp_note},
                            ):
                                ss.source_compression = comp_note
                                _set_page("workspace")
                                toast("Document loaded into the Learning workspace — review and approve the source.",
                                      ":material/folder_open:")
                                st.rerun()
                with c_mm:
                    if st.button("Open in Mind Map Studio", key="lib_to_mindmap", width="stretch",
                                 help="Use this document as the mind map source."):
                        ss.mm_source_mode = "library"
                        ss.mm_doc_id = rid
                        _set_page("mindmap")
                        st.rerun()

                # Summary + key points
                summary = active.get("summary") or ""
                points = active.get("key_points") or []
                c_sum_head, c_sum_btn = st.columns([3, 1.2], vertical_alignment="center")
                with c_sum_head:
                    st.markdown('<div class="eyebrow" style="margin-top:.5rem">Summary &amp; key points</div>',
                                unsafe_allow_html=True)
                with c_sum_btn:
                    if st.button("Refresh with AI", key="lib_summarize_btn", width="stretch",
                                 help="Regenerate the summary and key points (Gemini when connected, extractive otherwise)."):
                        with st.spinner("Summarising document…"):
                            new_summary, new_points = doclib.summarize_document(engine, active.get("text", ""))
                        if new_summary:
                            active["summary"] = new_summary
                            active["key_points"] = new_points or points
                            doclib.save_document(active)
                            toast("Summary and key points refreshed.", ":material/auto_awesome:")
                            st.rerun()
                if summary or points:
                    if summary:
                        st.markdown(f'<div class="note info">' + ui.icon("sparkles", 13) +
                                    f'<div>{ui.esc(summary)}</div></div>', unsafe_allow_html=True)
                    if points:
                        st.markdown("".join(f"<li style='font-size:12.5px;line-height:1.6'>{ui.esc(str(p))}</li>" for p in points[:8])
                                    .join(["<ul style='margin:.25rem 0 .5rem 1.1rem;padding:0'>", "</ul>"]),
                                    unsafe_allow_html=True)
                else:
                    st.caption("No summary yet — press Refresh with AI.")

                with st.expander("Organise: title, subject and class", expanded=False):
                    e_title = st.text_input("Title", value=title, key=f"lib_edit_title_{rid}")
                    c_es, c_eg = st.columns(2, gap="small")
                    with c_es:
                        e_subject = st.text_input("Subject", value=active.get("subject") or "",
                                                  key=f"lib_edit_subject_{rid}", placeholder="e.g. Biology")
                    with c_eg:
                        e_grade = st.text_input("Class / grade", value=active.get("grade") or "",
                                                key=f"lib_edit_grade_{rid}", placeholder="e.g. Grade 8")
                    if st.button("Save details", key="lib_save_meta", width="stretch"):
                        doclib.update_document(rid, title=e_title.strip() or title,
                                               subject=e_subject.strip(), grade=e_grade.strip())
                        toast("Document details updated.", ":material/save:")
                        st.rerun()

                c_dl1, c_dl2 = st.columns(2, gap="small")
                with c_dl1:
                    st.download_button("Download .md", data=active.get("text", "").encode("utf-8"),
                                       file_name=f"{_download_stem(title)}.md", mime="text/markdown",
                                       key=f"lib_dl_md_{rid}", width="stretch")
                with c_dl2:
                    st.download_button("Download .txt", data=active.get("text", "").encode("utf-8"),
                                       file_name=f"{_download_stem(title)}.txt", mime="text/plain",
                                       key=f"lib_dl_txt_{rid}", width="stretch")

                st.markdown('<div class="eyebrow" style="margin:.55rem 0 .25rem">Extracted text</div>',
                            unsafe_allow_html=True)
                st.text_area("Extracted text preview", value=active.get("text", ""), height=340, disabled=True,
                             key=f"lib_preview_{rid}", label_visibility="collapsed")


# ============================================================== mind map studio
def _mindmap_source(ss) -> tuple[str, str, str]:
    mode = ss.get("mm_source_mode") or "workspace"
    if mode == "library":
        doc_id = ss.get("mm_doc_id") or ""
        rec = doclib.load_document(doc_id) if doc_id else None
        if rec:
            return str(rec.get("text", "")), str(rec.get("title") or "Mind map"), str(rec.get("title") or "Library document")
        return "", "Mind map", ""
    if mode == "paste":
        return (ss.get("mm_pasted") or "").strip(), "Mind map", "Pasted material"
    text = _workspace_source_text()
    return text, ss.topic or "Mind map", ss.get("source_label") or "Learning workspace"


def mindmap_page(engine: SifraEngine) -> None:
    ss = st.session_state
    library = doclib.list_documents(limit=200)
    left, right = st.columns([30, 70], gap="medium")
    with left:
        with st.container(key="mm_left"):
            st.markdown(ui.h("""<div style="padding:.25rem .1rem 0">
              <div class="eyebrow">Mind Map &amp; Concept Studio</div>
              <div class="h-card">See the whole idea.</div>
              <p class="p-muted">Turn a source into a radial mind map, an ordered flowchart and a related-concept map.
              Sifra builds a strong offline outline from your material and uses Gemini for richer outlines when connected.</p></div>"""),
                        unsafe_allow_html=True)
            st.markdown('<div class="eyebrow" style="margin:.45rem 0 .25rem">Source material</div>', unsafe_allow_html=True)
            st.radio("Source material", ["workspace", "library", "paste"], key="mm_source_mode", horizontal=True,
                     format_func=lambda m: {"workspace": "Workspace source", "library": "Library doc",
                                            "paste": "Paste text"}.get(m, m),
                     label_visibility="collapsed")
            if ss.mm_source_mode == "library":
                if library:
                    ids = [str(r.get("id")) for r in library]
                    if ss.get("mm_doc_id") not in ids:
                        ss.mm_doc_id = ids[0]
                    titles = {str(r.get("id")): r.get("title") or "Document" for r in library}
                    st.selectbox("Library document", ids, key="mm_doc_id",
                                 format_func=lambda i: titles.get(str(i), "Document"))
                else:
                    st.caption("No library documents yet. Upload one in the Document Library first.")
            elif ss.mm_source_mode == "paste":
                st.text_area("Paste text to map", key="mm_pasted", height=150,
                             placeholder="Paste a chapter summary, notes or an article…")
            else:
                ws = _workspace_source_text()
                if ws:
                    st.caption(f"Using the active Learning workspace source ({count_words(ws):,} words).")
                else:
                    st.caption("No approved Learning workspace source yet. Add one there, or use Library/Paste.")

            text, src_title, _label = _mindmap_source(ss)
            if st.button("Generate mind map", key="mm_generate", type="primary", width="stretch",
                         disabled=not bool(_mindmap_source(ss)[0].strip()),
                         help="Build a mind map, flowchart and related-concept chips from the selected material."):
                if not text.strip():
                    toast("Add or paste some material first.", ":material/edit:")
                else:
                    with st.spinner("Mapping the material…"):
                        tree, method = mindmap.outline_with_ai(engine, text, src_title)
                    ss.mm_tree = tree
                    ss.mm_title = tree.get("name") or src_title
                    ss.mm_method = method
                    ss.mm_related = mindmap.related_concepts(text)
                    ss.mm_steps = mindmap.extract_flow_steps(text)
                    ss.mm_flow_steps = list(ss.mm_steps)
                    toast(f"Mind map ready ({mindmap.count_nodes(tree)} nodes).", ":material/hub:")
                    st.rerun()

            if ss.get("mm_tree"):
                method_label = "Gemini-enhanced outline" if ss.get("mm_method") == "ai" else "Offline outline from your source"
                st.markdown(f'<div class="note info" style="margin-top:.5rem">' + ui.icon("network", 13) +
                            f'<div><b>{ui.esc(ss.mm_title or "Mind map")}</b><br>'
                            f'<span class="tiny">{mindmap.count_nodes(ss.mm_tree)} nodes · {method_label} · '
                            f'{len(ss.get("mm_related") or [])} related concepts · {len(ss.get("mm_steps") or [])} flow steps</span>'
                            '</div></div>', unsafe_allow_html=True)
                if not engine.generation_configured:
                    st.caption("Connect Google Gemini in Providers for richer AI-written outlines; the offline map already works from your source.")

            st.markdown('<div class="eyebrow" style="margin:.55rem 0 .25rem">How it works</div>', unsafe_allow_html=True)
            st.markdown('<div class="tiny">1. Choose a source.<br>2. Generate the map.<br>'
                        '3. Explore the radial mind map, ordered flowchart and related concepts.<br>'
                        '4. Download Markdown/JSON or append the outline to your Notes.</div>', unsafe_allow_html=True)

    with right:
        with st.container(key="mm_main"):
            tree = ss.get("mm_tree")
            if not tree:
                st.markdown(ui.h("""<div class="empty"><div class="empty-card">
                  <div class="empty-head"><span class="eyebrow">Visual study studio</span>
                  <span class="chip">Mind map · Flowchart · Concepts</span></div>
                  <div class="empty-title">Turn a chapter into a visual map.</div>
                  <p class="empty-lead">Choose the Learning workspace source, a document from your library, or paste text.
                  Sifra extracts the central topic, main branches and leaves into a radial mind map, detects an ordered
                  process for a flowchart, and lists the related concepts worth connecting next.</p>
                  <div class="empty-foot">""" + ui.icon("arrow-right", 12) +
                  """ Radial mind map · flowchart visualisation · related concepts · Markdown &amp; JSON export</div>
                  </div></div>"""), unsafe_allow_html=True)
            else:
                related = list(ss.get("mm_related") or [])
                steps = list(ss.get("mm_steps") or [])
                title = ss.get("mm_title") or tree.get("name") or "Mind map"
                st.markdown(ui.h(f"""<div style="display:flex;justify-content:space-between;gap:1rem;flex-wrap:wrap;padding:.1rem .1rem .4rem">
                  <div><div class="eyebrow">Mind map &amp; visualisation</div>
                  <div class="ws-title" style="font-size:24px">{ui.esc(title)}</div>
                  <div class="ws-meta"><span>{mindmap.count_nodes(tree)} nodes</span><i></i>
                  <span>{len(related)} related concepts</span><i></i><span>{len(steps)} flow steps</span></div></div>
                  <div><span class="chip ok">{ui.icon("shield", 11)} Source grounded</span></div></div>"""),
                            unsafe_allow_html=True)
                tabs = st.tabs(["Mind map", "Flowchart", "Related concepts", "Export"])
                with tabs[0]:
                    st.plotly_chart(mindmap.mindmap_figure(tree, theme=ss.theme), width="stretch",
                                    config={"displayModeBar": False}, key="mm_plot")
                    with st.expander("Outline as text", expanded=False):
                        st.markdown(mindmap.outline_to_markdown(tree))
                with tabs[1]:
                    if steps:
                        st.plotly_chart(mindmap.flowchart_figure(steps, theme=ss.theme), width="stretch",
                                        config={"displayModeBar": False}, key="mm_flow_plot")
                        st.caption("Mermaid flowchart source — copy into any Mermaid-aware editor.")
                        st.code(mindmap.flowchart_mermaid(steps), language="mermaid")
                    else:
                        st.markdown('<div class="note">' + ui.icon("info", 13) +
                                    '<div>No ordered steps were detected in this material. Try a process-oriented '
                                    'source (for example a cycle or method) to see a flowchart.</div></div>',
                                    unsafe_allow_html=True)
                with tabs[2]:
                    if related:
                        chips = "".join(
                            f'<span style="display:inline-flex;align-items:center;gap:.3rem;font-size:12px;font-weight:600;'
                            f'background:var(--surface-2);border:1px solid var(--line);border-radius:999px;padding:.35rem .75rem;'
                            f'color:var(--ink)">{ui.icon("sparkles", 11)} {ui.esc(c)}</span>'
                            for c in related
                        )
                        st.markdown('<div style="display:flex;flex-wrap:wrap;gap:.45rem;padding:.25rem 0 .65rem">' +
                                    chips + '</div>', unsafe_allow_html=True)
                        st.caption("These terms recur most often alongside the central idea and make useful discussion prompts or revision links.")
                    else:
                        st.caption("No related concepts were detected.")
                with tabs[3]:
                    md = mindmap.mindmap_markdown(tree, related, steps)
                    js = mindmap.mindmap_json(tree, related, steps)
                    c_md, c_js = st.columns(2, gap="small")
                    with c_md:
                        st.download_button("Download Markdown", data=md.encode("utf-8"),
                                           file_name="sifra-mindmap.md", mime="text/markdown",
                                           key="mm_dl_md", width="stretch")
                    with c_js:
                        st.download_button("Download JSON", data=js.encode("utf-8"),
                                           file_name="sifra-mindmap.json", mime="application/json",
                                           key="mm_dl_json", width="stretch")
                    if st.button("Append outline to Learning workspace Notes", key="mm_append_notes",
                                 width="stretch",
                                 help="Add the Markdown outline to the Notes output in the Learning workspace."):
                        existing = ss.docs.get("notes", "").rstrip()
                        ss.docs["notes"] = (existing + ("\n\n" if existing else "") + md).strip()
                        ss.touched.add("notes")
                        ss.nonce["notes"] = int(ss.nonce.get("notes") or 0) + 1
                        ss.approved = False
                        ss.approved_at = None
                        toast("Outline appended to Learning workspace Notes.", ":material/notes:")
                        st.rerun()
                    st.caption("The Markdown keeps the hierarchy as headings and bullets; the JSON is useful for other tools.")


# ============================================================== shell: sidebar, topbar, main
def render_sidebar(engine: SifraEngine) -> None:
    ss = st.session_state
    labels = {page: (label, icon_name) for page, label, icon_name in NAV_ITEMS}
    with st.sidebar:
        st.markdown(ui.sidebar_brand(), unsafe_allow_html=True)
        if st.button(":material/home: Home page", key="nav_landing", width="stretch", type="tertiary",
                     help="Back to the Sifra landing page"):
            _set_page("landing")
            st.rerun()
        st.markdown('<div class="nav-label">Workspace</div>', unsafe_allow_html=True)
        for page in NAV_PRIMARY:
            label, icon_name = labels[page]
            active = ss.page_nav == page
            if st.button(f"{icon_name}  {label}", key=f"nav_{page}", width="stretch",
                         type="primary" if active else "tertiary"):
                _set_page(page)
                st.rerun()
        st.markdown('<div class="nav-label">Tools</div>', unsafe_allow_html=True)
        for page in NAV_TOOLS:
            label, icon_name = labels[page]
            active = ss.page_nav == page
            if st.button(f"{icon_name}  {label}", key=f"nav_{page}", width="stretch",
                         type="primary" if active else "tertiary"):
                _set_page(page)
                st.rerun()
        st.markdown('<div class="nav-label">Configuration</div>', unsafe_allow_html=True)
        provider_settings_popover(engine)
        st.markdown(ui.sidebar_footer(), unsafe_allow_html=True)


def render_topbar(page_title: str) -> None:
    ss = st.session_state
    with st.container(key="topbar"):
        c_title, c_right = st.columns([8.2, 1.8], vertical_alignment="center")
        with c_title:
            st.markdown(f'<div class="sf-topbar-title"><span class="dot"></span>{ui.esc(page_title)}</div>',
                        unsafe_allow_html=True)
        with c_right:
            c_theme, c_avatar = st.columns([1, 1], gap="small", vertical_alignment="center")
            with c_theme:
                label = ":material/light_mode:" if ss.theme == "dark" else ":material/dark_mode:"
                help_text = "Switch to light theme" if ss.theme == "dark" else "Switch to dark theme"
                if st.button(label, key="theme_toggle", help=help_text):
                    ss.theme = "dark" if ss.theme == "light" else "light"
                    st.rerun()
            with c_avatar:
                st.markdown('<div style="display:flex;justify-content:flex-end">'
                            '<span class="sf-avatar" title="Teacher">S</span></div>', unsafe_allow_html=True)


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
    ss.page = ss.page_nav if ss.get("page_nav") in PAGES else "landing"
    ui.apply_theme(ss.theme, landing=(ss.page == "landing"))

    if ss.page == "landing":
        render_landing()
        flush_toasts()
        return

    _models = get_available_models()
    if _models and ss_get("selected_model") not in _models:
        ss.selected_model = _models[0]
    engine = get_engine()

    section_titles = {
        "workspace": "Learning workspace",
        "transcription": "Voice-to-Text",
        "chat": "AI Assistant",
        "quiz": "Quiz & Assessment",
        "documents": "Document Library",
        "mindmap": "Mind Map Studio",
        "custom": "Custom command studio",
    }

    render_sidebar(engine)
    render_topbar(section_titles.get(ss.page, "Learning workspace"))

    if ss.page == "transcription":
        transcription_page(engine)
    elif ss.page == "chat":
        chat_page(engine)
    elif ss.page == "quiz":
        quiz_page(engine)
    elif ss.page == "documents":
        documents_page(engine)
    elif ss.page == "mindmap":
        mindmap_page(engine)
    elif ss.page == "custom":
        custom_page(engine)
    else:
        workspace_page(engine)

    flush_toasts()


main()
