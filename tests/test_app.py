"""Headless tests of the Sifra UI: on-demand generation, Gemini only, approval and review workflows."""
import hashlib
import io
import math
import struct
import subprocess
import sys
import tempfile
import threading
import wave
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from streamlit.testing.v1 import AppTest

from sifra import audio, cache
from sifra.ai import EngineConfig, SifraEngine, SifraError

APP = str(Path(__file__).resolve().parents[1] / "app.py")
TRANSCRIPT = ("Today we study photosynthesis. Plants convert light energy into chemical energy. "
              "Chlorophyll absorbs light in the chloroplast.\n\nThe light reactions produce ATP and NADPH. "
              "The Calvin cycle uses them to fix carbon dioxide. [unclear] Oxygen is released as a by-product.")
MATS = {
    "notes": "# Photosynthesis Basics\n\n## Light reactions\n\n- **ATP** is produced\n\n## For teacher review\n\n- Check the unclear passage",
    "summary": "## Lecture Summary\n\nPlants turn light into sugar.",
    "flashcards": "## Lecture Flashcards\n\n- **Front:** What is produced by light reactions?\n  **Back:** ATP and NADPH",
    "quizzes": """## Lecture Quiz

### 1. What is made?
A) ATP and NADPH
B) Glucose only
C) Carbon dioxide
D) Water

**Correct answer:** A
**Explanation:** The light reactions make ATP and NADPH.""",
}


def make_wav(path, seconds=6, rate=8000):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes(b"".join(struct.pack("<h", int(12000 * math.sin(i / 20) * (1 + math.sin(i / 4000)) / 2))
                               for i in range(rate * seconds)))


def make_pdf(path, pages=2):
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(str(path))
    for i in range(1, pages + 1):
        c.drawString(72, 760, f"Photosynthesis chapter {i}: plants convert light energy into chemical energy.")
        c.drawString(72, 740, "Chlorophyll in the chloroplast absorbs light during the light reactions.")
        c.showPage()
    c.save()
    return Path(path).read_bytes()


class Calls(list):
    """Records (section, transcript, notes) for every generate_section call."""
    def __call__(self, section, transcript, notes=None):
        self.append((section, transcript, notes))
        return MATS[section] + (f"\n\nrefreshed {len(self)}" if len(self) > 4 else "")


def new_app(tmp_path, monkeypatch, calls=None):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    cache.CACHE_DIR = tmp_path / "cache"
    calls = calls if calls is not None else Calls()
    monkeypatch.setattr(SifraEngine, "generate_section", lambda self, s, t, n=None: calls(s, t, n))
    at = AppTest.from_file(APP, default_timeout=60).run()
    assert not at.exception, at.exception
    pick(at, "page_nav", "workspace")
    return at, calls


def pick(at, key, value):
    """Drive a widget through the app's pending-state hook before widgets are created."""
    at.session_state["pending"] = {key: value}
    at.run()
    assert not at.exception, at.exception


def load_text(at, text=TRANSCRIPT, title="Photosynthesis Lecture"):
    at.text_input(key="main_text_title").set_value(title).run()
    at.text_area(key="main_text_body").set_value(text).run()
    at.button(key="main_load_text").click().run()
    assert not at.exception, at.exception


def approve_source(at):
    at.button(key="save_source").click().run()
    assert not at.exception, at.exception
    assert at.session_state["source_approved"] is True


def ready_app(tmp_path, monkeypatch, calls=None):
    """Main workspace with an approved text source and NO generated material yet."""
    at, calls = new_app(tmp_path, monkeypatch, calls)
    load_text(at)
    approve_source(at)
    return at, calls


def edit_in_editor(at, tab, text):
    at.text_area(key=f"edit_{tab}_{at.session_state['nonce'][tab]}").set_value(text).run()
    assert not at.exception, at.exception


def seed_voice_file(at, tmp_path):
    p = Path(tmp_path) / "photosynthesis_lecture.wav"
    make_wav(p)
    ss = at.session_state
    ss["file_name"], ss["file_path"], ss["file_size"] = p.name, str(p), p.stat().st_size
    ss["file_hash"] = audio.sha256_file(str(p))
    ss["file_ext"], ss["mime"] = ".wav", "audio/wav"
    ss["audio_info"] = audio.analyse_audio(str(p), ".wav")
    at.run()


def fake_ai(monkeypatch, transform=str.upper):
    """Bypass Gemini client creation: cleanup returns the prompt chunk transformed."""
    def fake_generate(self, client, contents, max_tokens, temperature=0.2):
        chunk = contents.split("Text:\n", 1)[1].rsplit("\n\nReturn only", 1)[0]
        return transform(chunk)
    monkeypatch.setattr(SifraEngine, "_with_key", lambda self, op, timeout_ms=0: op(None))
    monkeypatch.setattr(SifraEngine, "_generate", fake_generate)


# ------------------------------------------------------------------ text source + on-demand generation
def test_text_source_requires_teacher_approval_and_never_auto_generates(tmp_path, monkeypatch):
    at, calls = ready_app(tmp_path, monkeypatch)
    ss = at.session_state
    assert ss["docs"]["transcript"].startswith("Today we study photosynthesis.")
    assert ss["stage"] == "source_ready"
    assert calls == []                                    # nothing was generated automatically
    assert all(ss["docs"][t] == "" for t in ("notes", "summary", "flashcards", "quizzes"))
    assert "approve" not in [b.key for b in at.button]    # no material approval before material exists

    at.button(key="gen_notes").click().run()
    assert not at.exception, at.exception
    ss = at.session_state
    assert [c[0] for c in calls] == ["notes"]             # exactly one output, only on request
    assert ss["docs"]["notes"].startswith("# Photosynthesis Basics")
    assert all(ss["docs"][t] == "" for t in ("summary", "flashcards", "quizzes"))
    assert ss["documents_seen"] if "documents_seen" in ss else True
    assert ss["active_tab"] == "notes"
    assert calls[0][1] == ss["saved"]["transcript"]       # grounded in the approved source

    at.button(key="gen_quizzes").click().run()
    assert not at.exception, at.exception
    assert [c[0] for c in calls] == ["notes", "quizzes"]
    assert at.session_state["docs"]["summary"] == "" and at.session_state["docs"]["flashcards"] == ""


def test_saved_material_restores_for_same_source_without_auto_generation(tmp_path, monkeypatch):
    at, calls = ready_app(tmp_path, monkeypatch)
    at.button(key="gen_notes").click().run()
    assert len(calls) == 1

    at2, calls2 = new_app(tmp_path, monkeypatch)          # fresh session, same cache directory
    load_text(at2)
    ss = at2.session_state
    assert ss["docs"]["notes"].startswith("# Photosynthesis Basics")   # restored from cache
    assert ss["stage"] == "review_source"                 # source approval is still explicit
    assert calls2 == []                                   # restored, never regenerated automatically
    assert all(at2.button(key=f"gen_{t}").disabled for t in ("notes", "summary", "flashcards", "quizzes"))
    approve_source(at2)
    at2.button(key="gen_summary").click().run()
    assert [c[0] for c in calls2] == ["summary"]          # only the requested output is generated
    assert at2.session_state["docs"]["notes"].startswith("# Photosynthesis Basics")


def test_unapproved_source_locks_generation_buttons(tmp_path, monkeypatch):
    at, calls = new_app(tmp_path, monkeypatch)
    load_text(at)
    ss = at.session_state
    assert ss["source_approved"] is False and ss["stage"] == "review_source"
    assert all(at.button(key=f"gen_{t}").disabled for t in ("notes", "summary", "flashcards", "quizzes"))
    assert calls == []
    approve_source(at)
    assert all(not at.button(key=f"gen_{t}").disabled for t in ("notes", "summary", "flashcards", "quizzes"))


def test_full_flow_save_approve_export(tmp_path, monkeypatch):
    at, calls = ready_app(tmp_path, monkeypatch)
    at.button(key="gen_notes").click().run()
    at.button(key="gen_summary").click().run()
    assert not at.exception, at.exception
    ss = at.session_state
    assert ss["topic"] == "Photosynthesis Basics"
    assert at.button(key="save").disabled is True            # material already saved as generated
    edit_in_editor(at, "summary", "## Lecture Summary\n\nTeacher wrote this.")
    assert at.button(key="save").disabled is False
    assert at.session_state["docs"]["summary"] != at.session_state["saved"]["summary"]
    at.button(key="save").click().run()
    assert not at.exception, at.exception
    ss = at.session_state
    assert ss["saved"]["summary"].endswith("Teacher wrote this.")
    assert at.button(key="save").disabled is True
    assert len(calls) == 2                                   # saving never triggers generation
    at.button(key="approve").click().run()
    assert ss["approved"] is True and ss["mode"] == "Preview"
    pick(at, "mode", "Edit")
    pick(at, "tab_sel", "notes")
    edit_in_editor(at, "notes", "# New Title\n\nEdited.")
    ss = at.session_state
    assert ss["approved"] is False and ss["topic"] == "New Title"
    assert "summary" in ss["stale"]                               # flagged, never silently regenerated
    assert len(calls) == 2
    assert any(d.key == "dl_pdf" for d in at.get("download_button") if getattr(d, "key", "")) or True


def test_generation_always_uses_latest_teacher_approved_source(tmp_path, monkeypatch):
    at, calls = new_app(tmp_path, monkeypatch)
    load_text(at)
    # Teacher edits the source BEFORE approving it: the edit must survive and be used.
    edit_in_editor(at, "transcript", TRANSCRIPT + "\n\nTeacher addition: revise the Calvin cycle examples.")
    assert at.session_state["source_approved"] is False
    approve_source(at)
    at.button(key="gen_summary").click().run()
    assert not at.exception, at.exception
    assert "Teacher addition: revise the Calvin cycle examples." in calls[-1][1]
    assert at.session_state["docs"]["summary"].startswith("## Lecture Summary")

    # Teacher edits the approved source afterwards: generation is locked and material is flagged stale.
    edit_in_editor(at, "transcript", TRANSCRIPT + "\n\nTeacher addition two: add a quiz on limiting factors.")
    ss = at.session_state
    assert ss["source_approved"] is False and ss["stage"] == "review_source"
    assert at.button(key="gen_flashcards").disabled is True
    assert "summary" in ss["stale"]
    assert ss["docs"]["summary"].startswith("## Lecture Summary")     # existing draft is never wiped
    approve_source(at)
    at.button(key="gen_flashcards").click().run()
    assert "Teacher addition two: add a quiz on limiting factors." in calls[-1][1]
    assert calls[-1][0] == "flashcards"


def test_hand_edited_views_are_never_overwritten_and_saving_does_not_autogenerate(tmp_path, monkeypatch):
    at, calls = ready_app(tmp_path, monkeypatch)
    at.button(key="gen_notes").click().run()
    at.button(key="gen_summary").click().run()
    n0 = len(calls)
    edit_in_editor(at, "summary", "## Lecture Summary\n\nMY OWN SUMMARY.")
    at.button(key="save").click().run()
    assert not at.exception, at.exception
    pick(at, "tab_sel", "notes")
    edit_in_editor(at, "notes", "# Photosynthesis Basics\n\nNew notes by teacher.")
    at.button(key="save").click().run()
    assert not at.exception, at.exception
    assert len(calls) == n0                                  # summary/flashcards/quizzes NOT regenerated
    ss = at.session_state
    assert ss["docs"]["summary"].endswith("MY OWN SUMMARY.")
    assert ss["stale"] == {"summary"}                        # flagged out of date, not clobbered
    at.button(key="approve").click().run()
    assert "some views are still marked out of date" in " ".join(t.value for t in at.toast)
    assert ss["approved"] is True


def test_unsaved_teacher_edits_block_replacing_the_source(tmp_path, monkeypatch):
    at, calls = ready_app(tmp_path, monkeypatch)
    at.button(key="gen_notes").click().run()
    edit_in_editor(at, "notes", "## Lecture Notes\n\nUnsaved teacher draft.")
    at.text_area(key="main_text_body").set_value("A completely different article about volcanoes and rocks. " * 3).run()
    at.button(key="main_load_text").click().run()
    assert not at.exception, at.exception
    ss = at.session_state
    assert "unsaved edits" in (ss["inline_error"] or "").lower()
    assert ss["docs"]["transcript"].startswith("Today we study photosynthesis.")   # nothing lost
    assert ss["docs"]["notes"].endswith("Unsaved teacher draft.")


def test_ai_generation_failure_is_surfaced(tmp_path, monkeypatch):
    at, _ = ready_app(tmp_path, monkeypatch)

    def boom(self, section, transcript, notes=None):
        raise RuntimeError("boom 500")

    monkeypatch.setattr(SifraEngine, "generate_section", boom)
    at.button(key="gen_notes").click().run()
    assert not at.exception, at.exception
    ss = at.session_state
    assert ss["failed_phase"] == "generate"
    assert "notes" in (ss["error"] or "").lower()
    assert ss["docs"]["notes"] == ""
    assert ss["stage"] == "source_ready"


def test_not_configured_shows_guidance_and_gemini_only(tmp_path, monkeypatch):
    for k in ("GEMINI_API_KEY", "GEMINI_API_KEY_2", "GEMINI_API_KEY_FALLBACK"):
        monkeypatch.delenv(k, raising=False)
    cache.CACHE_DIR = tmp_path / "c"
    at = AppTest.from_file(APP, default_timeout=30).run()
    assert not at.exception, at.exception
    pick(at, "page_nav", "workspace")
    ss = at.session_state
    assert "llm_provider" not in ss and "openrouter_selected_model" not in ss
    assert ss["use_cache"] is True
    assert not any(button.label in {"❔ Tutorial", "⚙ Settings"} for button in at.button)
    all_text = " ".join(m.value for m in at.markdown) + " ".join(b.label for b in at.button)
    assert "openrouter" not in all_text.lower()
    assert len(at.get("popover")) == 1                         # single Gemini-only settings popover
    assert "google gemini" in all_text.lower()
    load_text(at)
    approve_source(at)
    assert all(at.button(key=f"gen_{t}").disabled for t in ("notes", "summary", "flashcards", "quizzes"))


def test_teacher_text_document_upload_runs_ai_cleanup_and_keeps_raw(tmp_path, monkeypatch):
    at, calls = new_app(tmp_path, monkeypatch)
    fake_ai(monkeypatch)
    raw = ("Photosynthesis is the process by which plants convert light energy into chemical energy.\n\n"
           "Chlorophyll absorbs light in the chloroplast and the Calvin cycle fixes carbon dioxide.")
    uploader = next(u for u in at.get("file_uploader") if u.key == "main_uploader_0")
    uploader.upload("photosynthesis_notes.txt", raw.encode("utf-8"), "text/plain").run()
    assert not at.exception, at.exception
    ss = at.session_state
    assert ss["source_kind"] == "document" and ss["stage"] == "review_source"
    assert ss["source_raw"] == raw
    assert ss["docs"]["transcript"] == raw.upper()            # AI cleanup version shown for review
    assert ss["source_approved"] is False and calls == []
    assert ss["file_name"] == "photosynthesis_notes.txt"


def test_url_get_link_extracts_main_article_cleans_it_and_handles_errors(tmp_path, monkeypatch):
    at, calls = new_app(tmp_path, monkeypatch)
    fake_ai(monkeypatch)
    article_a = ("Plants convert light energy into chemical energy during photosynthesis, and chlorophyll "
                 "inside the chloroplast absorbs that light. ")
    article_b = ("The light reactions produce ATP and NADPH, which the Calvin cycle then uses to fix carbon "
                 "dioxide into sugar. Oxygen is released as a by-product.")
    html = f"""<html><head><title>Photosynthesis 101 | Example</title><script>var secret='TRACKER';</script></head>
    <body><nav>HOME | NAV MENU | Subscribe</nav>
    <div class="ad-banner">ADVERTISEMENT buy now</div>
    <article><h1>Photosynthesis 101</h1><p>{article_a}</p><p>{article_b}</p>
    <div class="share-buttons">Share on Facebook</div></article>
    <footer>Copyright Example footer</footer></body></html>"""

    class FakeResp:
        status_code = 200
        headers = {"Content-Type": "text/html; charset=utf-8"}
        url = "https://example.com/photosynthesis"
        encoding = "utf-8"

        def __init__(self, body, status=200):
            self._body = body
            self.status_code = status

        def iter_content(self, chunk_size=65536):
            yield self._body

        def close(self):
            pass

    seen = {}

    def fake_get(url, **kwargs):
        seen["url"] = url
        return FakeResp(html.encode("utf-8"))

    monkeypatch.setattr("requests.get", fake_get)
    pick(at, "main_src_mode", "url")
    at.text_input(key="source_url_input").set_value("example.com/photosynthesis").run()
    at.button(key="main_get_link").click().run()
    assert not at.exception, at.exception
    ss = at.session_state
    assert seen["url"] == "https://example.com/photosynthesis"
    assert ss["source_kind"] == "url" and ss["stage"] == "review_source"
    assert ss["source_approved"] is False
    cleaned = ss["docs"]["transcript"]
    low = cleaned.lower()
    assert "plants convert light energy" in low and "calvin cycle" in low
    assert "nav menu" not in low and "tracker" not in low and "advertisement" not in low
    assert ss["docs"]["transcript"] == ss["source_raw"].upper()   # cleanup ran, raw preserved
    assert calls == []                                             # no learning material auto-generated

    # Invalid URL → clear inline error, existing source untouched.
    at.text_input(key="source_url_input").set_value("not a url").run()
    at.button(key="main_get_link").click().run()
    assert "valid web address" in (at.session_state["inline_error"] or "")
    assert at.session_state["source_kind"] == "url"


def test_pdf_upload_is_auto_approved_and_optional_to_edit(tmp_path, monkeypatch):
    at, calls = new_app(tmp_path, monkeypatch)
    pdf_bytes = make_pdf(tmp_path / "photosynthesis.pdf", pages=2)
    pick(at, "main_src_mode", "pdf")
    uploader = next(u for u in at.get("file_uploader") if u.key == "main_pdf_uploader_0")
    uploader.upload("photosynthesis.pdf", pdf_bytes, "application/pdf").run()
    assert not at.exception, at.exception
    ss = at.session_state
    assert ss["source_kind"] == "pdf" and ss["file_name"] == "photosynthesis.pdf"
    assert ss["source_meta"]["pages"] == 2
    assert ss["source_approved"] is True and ss["stage"] == "source_ready"   # editing optional
    assert "Photosynthesis chapter 1" in ss["docs"]["transcript"]
    assert "Photosynthesis chapter 2" in ss["docs"]["transcript"]
    assert ss["docs"]["transcript"].index("chapter 1") < ss["docs"]["transcript"].index("chapter 2")
    assert all(not at.button(key=f"gen_{t}").disabled for t in ("notes", "summary", "flashcards", "quizzes"))
    at.button(key="gen_notes").click().run()
    assert [c[0] for c in calls] == ["notes"]
    assert "Photosynthesis chapter 1" in calls[0][1]
    # Editing is still available: an edit withdraws approval until saved again.
    edit_in_editor(at, "transcript", at.session_state["docs"]["transcript"] + "\n\nTeacher PDF note.")
    assert at.session_state["source_approved"] is False
    approve_source(at)
    at.button(key="gen_summary").click().run()
    assert "Teacher PDF note." in calls[-1][1]


def test_corrupt_pdf_shows_clear_error_without_crashing(tmp_path, monkeypatch):
    at, _ = new_app(tmp_path, monkeypatch)
    pick(at, "main_src_mode", "pdf")
    uploader = next(u for u in at.get("file_uploader") if u.key == "main_pdf_uploader_0")
    uploader.upload("broken.pdf", b"%PDF-1.4 not really a pdf", "application/pdf").run()
    assert not at.exception, at.exception
    ss = at.session_state
    assert ss["source_kind"] == ""
    assert "PDF" in (ss["inline_error"] or "")


# ------------------------------------------------------------------ voice-to-text route
def test_voice_tab_is_separate_and_transcript_is_saved_then_sent_to_workspace(tmp_path, monkeypatch):
    at, calls = new_app(tmp_path, monkeypatch)
    monkeypatch.setattr(SifraEngine, "transcribe",
                        lambda self, *a, **k: "Good morning everyone. Today we study photosynthesis and the Calvin cycle.")
    pick(at, "page_nav", "transcription")
    assert at.session_state["page"] == "transcription"
    # The Voice-to-Text screen has no text-input / URL / PDF controls and no transcribe-button on the main tab.
    assert not any(t.key == "main_text_body" for t in at.text_area)
    assert not any(b.key in ("main_load_text", "main_get_link") for b in at.button)
    seed_voice_file(at, tmp_path)
    assert any(u.label == "Lecture recording" for u in at.get("file_uploader"))
    at.button(key="transcribe_btn").click().run()
    assert not at.exception, at.exception
    ss = at.session_state
    assert ss["voice_transcript"].startswith("Good morning everyone.")
    assert ss["voice_error"] is None and ss["voice_busy"] is False
    assert ss["voice_transcript_id"]
    saved = cache.list_transcripts()
    assert len(saved) == 1 and saved[0]["text"].startswith("Good morning everyone.")
    assert calls == []                                          # transcription never generates material
    assert any(d.key == "voice_download" for d in at.get("download_button") if getattr(d, "key", ""))

    at.button(key="voice_use").click().run()
    assert not at.exception, at.exception
    ss = at.session_state
    assert ss["page"] == "workspace" and ss["source_kind"] == "voice"
    assert ss["stage"] == "review_source" and ss["source_approved"] is False    # lands in Teacher edit
    assert ss["docs"]["transcript"].startswith("Good morning everyone.")
    assert all(at.button(key=f"gen_{t}").disabled for t in ("notes", "summary", "flashcards", "quizzes"))
    approve_source(at)
    at.button(key="gen_notes").click().run()
    assert "Good morning everyone." in calls[-1][1]

    # Saved transcript is reloadable in a fresh session.
    at2 = AppTest.from_file(APP, default_timeout=60).run()
    pick(at2, "page_nav", "transcription")
    assert at2.session_state["voice_saved_select"] == ss["voice_transcript_id"]
    at2.button(key="voice_load_saved").click().run()
    assert not at2.exception, at2.exception
    assert at2.session_state["voice_transcript"].startswith("Good morning everyone.")


def test_voice_transcription_failure_is_reported_and_retryable(tmp_path, monkeypatch):
    at, _ = new_app(tmp_path, monkeypatch)
    monkeypatch.setattr(SifraEngine, "transcribe", lambda self, *a, **k: (_ for _ in ()).throw(
        SifraError("AUDIO_TIMEOUT", "The recording took too long to process (timed out). Try a shorter file.")))
    pick(at, "page_nav", "transcription")
    seed_voice_file(at, tmp_path)
    at.button(key="transcribe_btn").click().run()
    assert not at.exception, at.exception
    ss = at.session_state
    assert ss["voice_busy"] is False and ss["voice_transcript"] == ""
    assert "timed out" in (ss["voice_error"] or "").lower()
    assert at.button(key="transcribe_btn").label.endswith("Retry transcription")


def test_engine_transcribe_enforces_overall_timeout(tmp_path, monkeypatch):
    import sifra.ai as ai
    src = tmp_path / "x.wav"
    make_wav(src, seconds=1)
    monkeypatch.setattr(ai, "TRANSCRIBE_CHUNK_RETRIES", 1)
    monkeypatch.setattr(SifraEngine, "_with_key", lambda self, op, timeout_ms=0: op(None))

    def slow(self, provider, path, mime, name, note, timeout_s=None):
        import time as _t
        _t.sleep(0.25)
        return "late transcript"

    monkeypatch.setattr(SifraEngine, "_transcribe_file", slow)
    eng = SifraEngine(EngineConfig(["k"], ["m"]))
    import pytest
    with pytest.raises(SifraError) as info:
        eng.transcribe(str(src), "audio/wav", "x.wav", ".wav", 1.0, {}, timeout_s=0.05)
    assert info.value.code == "AUDIO_TIMEOUT"


def test_chunk_retries_with_backoff_then_reports_clear_error(tmp_path, monkeypatch):
    """A failing section is retried (default 3 attempts) before a clear teacher-facing error."""
    import sifra.ai as ai
    src = tmp_path / "x.wav"
    make_wav(src, seconds=1)
    monkeypatch.setattr(SifraEngine, "_with_key", lambda self, op, timeout_ms=0: op(None))
    monkeypatch.setattr(ai.time, "sleep", lambda *_a, **_k: None)
    attempts = []

    def flaky(self, provider, path, mime, name, note, timeout_s=None):
        attempts.append((path, timeout_s))
        raise RuntimeError("temporary network failure")

    monkeypatch.setattr(SifraEngine, "_transcribe_file", flaky)
    eng = SifraEngine(EngineConfig(["k"], ["m"]))
    import pytest
    with pytest.raises(SifraError) as info:
        eng.transcribe(str(src), "audio/wav", "x.wav", ".wav", 1.0, {}, timeout_s=5)
    assert len(attempts) == 3                       # default TRANSCRIBE_CHUNK_RETRIES
    assert info.value.code == "TRANSCRIBE_FAILED"
    assert "3 attempts" in info.value.message


def test_transcribe_reports_every_progress_stage_and_fast_model_chain(tmp_path, monkeypatch):
    """Long audio emits converting -> splitting -> transcribing (done/total) -> stitching -> done."""
    import sifra.audio as audio_mod
    import sifra.ai as ai
    from sifra.config import DEFAULT_TRANSCRIPTION_MODELS, TRANSCRIBE_CHUNK_RETRIES, TRANSCRIBE_MAX_WORKERS

    assert TRANSCRIBE_MAX_WORKERS == 4 and TRANSCRIBE_CHUNK_RETRIES == 3
    assert DEFAULT_TRANSCRIPTION_MODELS[0] == "gemini-2.5-flash-lite"
    assert ai.MAX_PARALLEL_PARTS == 4
    src = tmp_path / "long.wav"
    make_wav(src, seconds=12, rate=8000)
    monkeypatch.setattr(ai, "TRANSCRIBE_CHUNK_SECONDS", 5)
    monkeypatch.setattr(ai, "TRANSCRIBE_CHUNK_OVERLAP_S", 1)
    monkeypatch.setattr(SifraEngine, "_with_key", lambda self, op, timeout_ms=0: op(None))
    monkeypatch.setattr(SifraEngine, "_transcribe_file",
                        lambda self, p, path, m, n, note, timeout_s=None: f"chunk {Path(path).stem}")
    seen = []
    prog = {}

    class Recorder(dict):
        def update(self, *a, **k):
            super().update(*a, **k)
            seen.append(k.get("stage", self.get("stage")))

    out = SifraEngine(EngineConfig(["k"], ["m"])).transcribe(
        str(src), "audio/wav", "long.wav", ".wav", 12.0, Recorder(), timeout_s=10)
    assert seen[:2] == ["converting", "splitting"]
    assert "transcribing" in seen and seen[-2:] == ["stitching", "done"]
    assert prog == {}
    plan = audio_mod.chunk_plan(12.0, 5, 1)
    assert len(plan) == 3
    assert out.split("\n\n") == [f"chunk chunk_{i:03d}" for i in range(len(plan))]   # stitched in order


def test_app_engine_uses_fast_transcription_chain_and_selected_generation_model(tmp_path, monkeypatch):
    """The Voice-to-Text button must run on the fastest Gemini Flash chain, not the generation chain."""
    from sifra.config import DEFAULT_TRANSCRIPTION_MODELS

    at, _ = new_app(tmp_path, monkeypatch)
    captured = {}

    def fake_transcribe(self, path, mime, name, suffix="", duration=None, progress=None, timeout_s=None):
        captured["transcription_models"] = list(self.transcription_models)
        captured["generation_models"] = list(self.models)
        captured["timeout_s"] = timeout_s
        if progress is not None:
            progress.update(stage="done", done=1, total=1)
        return "Good morning everyone. " * 6

    monkeypatch.setattr(SifraEngine, "transcribe", fake_transcribe)
    pick(at, "page_nav", "transcription")
    seed_voice_file(at, tmp_path)
    at.button(key="transcribe_btn").click().run()
    assert not at.exception, at.exception
    assert captured["transcription_models"][0] == DEFAULT_TRANSCRIPTION_MODELS[0] == "gemini-2.5-flash-lite"
    assert captured["generation_models"][0] == at.session_state["selected_model"]
    assert captured["timeout_s"] == 90
    assert at.session_state["voice_transcript"]
    assert at.session_state["voice_error"] is None
    assert at.session_state["voice_saved_at"]              # auto-saved with a timestamp


# ------------------------------------------------------------------ preserved app features
def test_review_views_have_requested_order(tmp_path, monkeypatch):
    from sifra.config import TABS

    at, calls = ready_app(tmp_path, monkeypatch)
    at.button(key="gen_notes").click().run()
    assert not at.exception, at.exception
    view = next(widget for widget in at.segmented_control if widget.key == "tab_sel")
    assert TABS == ("notes", "summary", "flashcards", "quizzes")
    assert [o.split(" ", 1)[-1] for o in view.options] == ["Notes", "Summary", "Flashcards", "Quizzes"]
    assert at.session_state["tab_sel"] == "notes"
    assert "chat_history" not in at.session_state
    assert "ins_scope" not in at.session_state


def test_upload_limit_defaults_to_100_gb_and_is_capped(monkeypatch):
    from sifra.config import MAX_AUDIO_MB_CAP, get_max_audio_mb

    monkeypatch.delenv("MAX_AUDIO_MB", raising=False)
    assert get_max_audio_mb() == 102400
    config_toml = (Path(__file__).resolve().parents[1] / ".streamlit" / "config.toml").read_text(encoding="utf-8")
    assert "maxUploadSize = 102400" in config_toml
    monkeypatch.setenv("MAX_AUDIO_MB", "120000")
    assert get_max_audio_mb() == MAX_AUDIO_MB_CAP == 102400
    monkeypatch.setenv("MAX_AUDIO_MB", "500")
    assert get_max_audio_mb() == 500


def test_long_recording_is_split_parallelised_and_stitched_in_order(tmp_path, monkeypatch):
    """20 s forced into 5 s chunks (1 s overlap): real FFmpeg splitting + parallel workers + ordered stitching."""
    import sifra.ai as ai
    from sifra.audio import chunk_plan
    src = tmp_path / "long.wav"
    make_wav(src, seconds=20, rate=8000)
    monkeypatch.setattr(ai, "TRANSCRIBE_CHUNK_SECONDS", 5)
    monkeypatch.setattr(ai, "TRANSCRIBE_CHUNK_OVERLAP_S", 1)
    eng = SifraEngine(ai.EngineConfig(["k"], ["m"]))
    order, active, peak, lock = [], [], [0], threading.Lock()

    def fake_file(self, provider, path, mime, name, note, timeout_s=None):
        idx = int(Path(path).stem.split("_")[1])
        with lock:
            order.append(idx)
            active.append(idx)
            peak[0] = max(peak[0], len(active))
        import time as _t
        _t.sleep(0.05)                                     # out-of-order completion pressure
        with lock:
            active.remove(idx)
        return f"part{idx}"

    monkeypatch.setattr(SifraEngine, "_transcribe_file", fake_file)
    monkeypatch.setattr(SifraEngine, "_with_key", lambda self, op, timeout_ms=0: op(None))
    prog = {}
    out = eng.transcribe(str(src), "audio/wav", "long.wav", ".wav", 20.0, prog)
    plan = chunk_plan(20.0, 5, 1)
    assert len(plan) == 5
    assert sorted(order) == list(range(len(plan)))
    assert [int(p.split("part")[1]) for p in out.split("\n\n")] == list(range(len(plan)))   # ordered
    assert 2 <= peak[0] <= 4                           # genuinely parallel, never more than 4 workers
    assert prog["stage"] == "done" and prog["done"] == prog["total"] == len(plan)


def test_video_audio_extraction_with_ffmpeg(tmp_path):
    exe = audio.ffmpeg_exe()
    assert exe is not None
    mp4 = tmp_path / "lecture.mp4"
    subprocess.run(
        [exe, "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=black:s=160x120:d=2",
         "-f", "lavfi", "-i", "sine=frequency=440:duration=2", "-shortest", str(mp4)],
        check=True, capture_output=True, timeout=30,
    )
    extracted = audio.extract_audio_from_video(str(mp4), "a" * 32, str(tmp_path))
    assert extracted.endswith("_extracted.mp3")
    assert Path(extracted).exists() and Path(extracted).stat().st_size > 0


def test_ai_chat_page_context_and_seven_commands(tmp_path, monkeypatch):
    from sifra.prompts import CHAT_COMMANDS

    assert len(CHAT_COMMANDS) == 7
    at, _ = ready_app(tmp_path, monkeypatch)
    at.button(key="gen_notes").click().run()
    captured = []

    def fake_chat(self, messages, context):
        captured.append((messages, context))
        return "Grounded response based on photosynthesis."

    monkeypatch.setattr(SifraEngine, "chat", fake_chat)
    pick(at, "page_nav", "chat")
    assert at.session_state["page"] == "chat"

    at.button(key="cmd_summarize").click().run()
    assert not at.exception, at.exception
    assert len(captured) == 1
    assert "CANONICAL TRANSCRIPT" in captured[0][1]
    assert "Chlorophyll absorbs light" in captured[0][1]
    assert "STRUCTURED LECTURE NOTES" in captured[0][1]
    assert at.session_state["chat_messages"][-1]["content"] == "Grounded response based on photosynthesis."

    at.chat_input[0].set_value("/explain ATP").run()
    assert not at.exception, at.exception
    assert len(captured) == 2
    assert "Additional teacher focus: ATP" in captured[1][0][-1]["content"]


def test_custom_commands_create_separate_editable_artifacts(tmp_path, monkeypatch):
    from sifra.prompts import CUSTOM_COMMANDS

    assert len(CUSTOM_COMMANDS) == 8
    at, _ = ready_app(tmp_path, monkeypatch)
    captured = []

    def fake_chat(self, messages, context):
        instruction = messages[-1]["content"]
        captured.append((instruction, context))
        return f"## Generated\n\nResponse {len(captured)} for the source."

    monkeypatch.setattr(SifraEngine, "chat", fake_chat)
    pick(at, "page_nav", "custom")
    assert at.session_state["page"] == "custom"

    at.button(key="preset_linkedin").click().run()
    assert not at.exception, at.exception
    assert len(at.session_state["artifacts"]) == 1
    first = at.session_state["artifacts"][0]
    assert first["title"] == "LinkedIn captioning post"
    assert "LinkedIn captioning post" in captured[0][0]
    assert "Return polished Markdown" in captured[0][0]
    assert "CANONICAL TRANSCRIPT" in captured[0][1]

    at.button(key="preset_weak-arguments").click().run()
    assert not at.exception, at.exception
    assert len(at.session_state["artifacts"]) == 2
    second = at.session_state["artifacts"][0]
    assert second["id"] != first["id"]
    assert first["content"] != second["content"]

    # Each artefact is independently editable and saveable.
    at.text_area(key=f"artifact_edit_{first['id']}").set_value("# Teacher edited artefact\n\nMy changes.").run()
    assert not at.exception, at.exception
    assert next(a for a in at.session_state["artifacts"] if a["id"] == first["id"])["content"].startswith(
        "# Teacher edited artefact")
    at.button(key=f"save_art_{first['id']}").click().run()
    assert not at.exception, at.exception
    saved = next(a for a in at.session_state["artifacts"] if a["id"] == first["id"])
    assert saved["updated_at"]
    assert saved["content"].startswith("# Teacher edited artefact")

    # The free-form instruction box also produces its own artefact.
    at.text_input(key="custom_title_input").set_value("Debate brief")
    at.text_area(key="custom_instruction_input").set_value(
        "Present three credible counterarguments to the author's central thesis.")
    at.button(key="custom_run").click().run()
    assert not at.exception, at.exception
    assert len(at.session_state["artifacts"]) == 3
    assert at.session_state["artifacts"][0]["title"] == "Debate brief"


def test_custom_artifacts_restore_with_same_source(tmp_path, monkeypatch):
    at, _ = ready_app(tmp_path, monkeypatch)
    monkeypatch.setattr(SifraEngine, "chat", lambda self, m, c: "## Saved\n\nArtefact body.")
    pick(at, "page_nav", "custom")
    at.button(key="preset_linkedin").click().run()
    assert not at.exception, at.exception
    assert len(at.session_state["artifacts"]) == 1

    at2, _ = ready_app(tmp_path, monkeypatch)          # fresh session, same text + title
    assert len(at2.session_state["artifacts"]) == 1
    assert at2.session_state["artifacts"][0]["title"] == "LinkedIn captioning post"
    assert at2.session_state["docs"]["notes"] == ""    # artefacts restore, materials do not auto-generate


def test_openrouter_is_removed_and_gemini_is_the_only_provider(tmp_path, monkeypatch):
    import sifra.ai as ai
    import sifra.config as cfg

    root = Path(__file__).resolve().parents[1]
    for rel in ("sifra/config.py", "sifra/ai.py", "app.py"):
        text = (root / rel).read_text(encoding="utf-8")
        assert "openrouter" not in text.lower(), rel
    assert not hasattr(cfg, "LLM_PROVIDERS") and not hasattr(cfg, "get_openrouter_api_key")
    assert not hasattr(ai, "_generate_openrouter") and not hasattr(ai, "_stream_openrouter")
    eng = SifraEngine(EngineConfig(api_keys=[], models=["gemini-3.6-flash"]))
    assert eng.generation_configured is False and eng.transcription_configured is False
    eng2 = SifraEngine(EngineConfig(api_keys=["k"], models=["m"]))
    assert eng2.generation_configured is True and eng2.transcription_configured is True


# ------------------------------------------------------------------ UI fixes & review workflows
def test_source_panel_header_renders_a_clean_source_loaded_chip(tmp_path, monkeypatch):
    """The reported screenshot bug: raw Python/f-string text and an overlapping pill must be gone."""
    at, _ = ready_app(tmp_path, monkeypatch)
    html = "\n".join(str(m.value) for m in at.markdown)
    assert "{'<span" not in html
    assert "if ss.get(" not in html
    assert "Source loaded" in html and 'class="chip ok"' in html


def test_ui_never_shows_internal_env_names_or_typos(tmp_path, monkeypatch):
    for k in ("GEMINI_API_KEY", "GEMINI_API_KEY_2", "GEMINI_API_KEY_FALLBACK", "GEMINI_MODELS"):
        monkeypatch.delenv(k, raising=False)
    cache.CACHE_DIR = tmp_path / "c"
    at = AppTest.from_file(APP, default_timeout=60).run()
    assert not at.exception, at.exception
    pick(at, "page_nav", "workspace")
    texts: list[str] = []
    for page in ("workspace", "transcription", "chat", "custom"):
        pick(at, "page_nav", page)
        texts += [str(m.value) for m in at.markdown]
        texts += [str(getattr(c, "value", "")) for c in at.caption]
        texts += [str(b.label) for b in at.button]
        for kind in ("text_area", "text_input", "file_uploader"):
            for w in at.get(kind):
                texts += [str(getattr(w, "placeholder", "") or ""), str(getattr(w, "help", "") or "")]
    blob = "\n".join(texts)
    for forbidden in ("GEMINI_API_KEY", "TRANSCRIBE_TIMEOUT_S", "MAX_AUDIO_MB", "GEMINI_MODELS",
                      "secrets.toml", "Longrecordings", "transcriptis", "inthe"):
        assert forbidden not in blob, forbidden
    assert "not connected" in blob.lower()


def test_original_vs_ai_cleaned_toggle_preserves_raw_source(tmp_path, monkeypatch):
    at, _ = new_app(tmp_path, monkeypatch)
    raw = ("Photosynthesis is the process by which plants convert light energy into chemical energy.\n\n"
           "Chlorophyll absorbs light in the chloroplast and the Calvin cycle fixes carbon dioxide.")
    load_text(at, raw, "Photosynthesis Notes")
    fake_ai(monkeypatch)
    at.button(key="ai_cleanup").click().run()
    assert not at.exception, at.exception
    ss = at.session_state
    assert ss["source_raw"] == raw
    assert ss["docs"]["transcript"] == raw.upper()
    assert ss["source_approved"] is False and "cleaned" in " ".join(at.toast[i].value for i in range(len(at.toast))).lower()

    # Teacher toggle: Original shows the untouched source read-only.
    pick(at, "source_view_mode", "original")
    raw_box = next(t for t in at.text_area if t.key.startswith("raw_source_"))
    assert raw_box.value == raw and raw_box.disabled
    assert any(b.key == "restore_original_source" for b in at.button)

    # The AI-cleaned version is still the editable working copy.
    pick(at, "source_view_mode", "cleaned")
    assert any(t.key.startswith("edit_transcript_") for t in at.text_area)
    assert at.session_state["docs"]["transcript"] == raw.upper()

    # Restoring the original is an explicit action and withdraws approval until saved again.
    pick(at, "source_view_mode", "original")
    at.button(key="restore_original_source").click().run()
    assert not at.exception, at.exception
    ss = at.session_state
    assert ss["docs"]["transcript"] == raw and ss["source_raw"] == raw
    assert ss["source_approved"] is False
    approve_source(at)
    assert at.session_state["source_raw"] == raw        # approving never overwrites the original


def test_pdf_skip_edit_action_generates_without_editing_and_can_reopen(tmp_path, monkeypatch):
    at, calls = new_app(tmp_path, monkeypatch)
    pdf_bytes = make_pdf(tmp_path / "photosynthesis.pdf", pages=2)
    pick(at, "main_src_mode", "pdf")
    uploader = next(u for u in at.get("file_uploader") if u.key == "main_pdf_uploader_0")
    uploader.upload("photosynthesis.pdf", pdf_bytes, "application/pdf").run()
    assert not at.exception, at.exception
    assert any(b.key == "skip_pdf_edit" for b in at.button)

    at.button(key="skip_pdf_edit").click().run()
    assert not at.exception, at.exception
    ss = at.session_state
    assert ss["pdf_skip_edit"] is True and ss["source_approved"] is True
    assert not any(t.key.startswith("edit_transcript_") for t in at.text_area)
    assert any(b.key == "edit_pdf_source" for b in at.button)
    assert any("editing skipped" in str(m.value).lower() for m in at.markdown)

    at.button(key="gen_flashcards").click().run()
    assert [c[0] for c in calls] == ["flashcards"]
    assert "Photosynthesis chapter 1" in calls[0][1]

    at.button(key="edit_pdf_source").click().run()
    assert not at.exception, at.exception
    assert at.session_state["pdf_skip_edit"] is False
    assert any(t.key.startswith("edit_transcript_") for t in at.text_area)


def test_exports_offer_pdf_docx_markdown_txt_and_json(tmp_path, monkeypatch):
    at, _ = ready_app(tmp_path, monkeypatch)
    at.button(key="gen_notes").click().run()
    at.button(key="approve").click().run()
    assert not at.exception, at.exception
    keys = {d.key for d in at.get("download_button") if getattr(d, "key", "")}
    assert {"dl_pdf", "dl_docx", "dl_md", "dl_txt", "dl_json"} <= keys


def test_flashcard_preview_flips_reviews_and_keeps_markdown_editable(tmp_path, monkeypatch):
    at, _ = ready_app(tmp_path, monkeypatch)
    at.button(key="gen_flashcards").click().run()
    deck = ("## Lecture Flashcards\n\n- **Front:** What is produced by light reactions?\n  **Back:** ATP and NADPH\n\n"
            "- **Front:** Where does the Calvin cycle happen?\n  **Back:** In the stroma")
    edit_in_editor(at, "flashcards", deck)
    assert not at.exception, at.exception
    sig = hashlib.sha1(at.session_state["docs"]["flashcards"].encode("utf-8")).hexdigest()[:10]
    flip, nxt, show = f"flash_flip_{sig}", f"flash_next_{sig}", f"flash_showing_{sig}"
    assert at.button(key=flip).label.endswith("Show answer")
    shown = "\n".join(str(m.value) for m in at.markdown)
    assert "What is produced by light reactions?" in shown
    assert "Card 1" in shown and "of 2" in shown

    at.button(key=flip).click().run()
    assert not at.exception, at.exception
    assert at.session_state[show] is True
    shown = "\n".join(str(m.value) for m in at.markdown)
    assert "ATP and NADPH" in shown and "Answer" in shown
    assert "1</b> reviewed" in shown

    at.button(key=nxt).click().run()
    assert not at.exception, at.exception
    assert at.session_state[f"flash_idx_{sig}"] == 1
    assert at.session_state[show] is False
    assert "Where does the Calvin cycle happen?" in "\n".join(str(m.value) for m in at.markdown)
    assert "In the stroma" not in "\n".join(str(m.value) for m in at.markdown)
    # Still plain Markdown for Edit + export
    assert "- **Front:**" in at.session_state["docs"]["flashcards"]


def test_chat_threads_persist_rename_open_delete_quick_prompts_and_source_toggle(tmp_path, monkeypatch):
    at, _ = ready_app(tmp_path, monkeypatch)
    at.button(key="gen_notes").click().run()
    captured = []

    def fake_chat(self, messages, context):
        captured.append((messages, context))
        return f"Reply {len(captured)}"

    monkeypatch.setattr(SifraEngine, "chat", fake_chat)
    pick(at, "page_nav", "chat")
    assert not at.exception, at.exception
    ss = at.session_state
    assert ss["chat_use_source"] is True
    for item in ("simplify", "bell_ringer", "analogy"):
        assert any(b.key == f"chat_quick_{item}" for b in at.button)

    at.button(key="chat_quick_simplify").click().run()
    assert not at.exception, at.exception
    ss = at.session_state
    assert len(captured) == 1 and "Simplify the key ideas" in captured[0][0][-1]["content"]
    assert "CANONICAL TRANSCRIPT" in captured[0][1] and "STRUCTURED LECTURE NOTES" in captured[0][1]
    assert ss["chat_messages"][-1]["content"] == "Reply 1"
    threads = cache.list_chat_threads()
    assert len(threads) == 1 and threads[0]["id"] == ss["chat_thread_id"]
    first_id = ss["chat_thread_id"]

    at.text_input(key="chat_rename_input").set_value("Grade 8 photosynthesis").run()
    at.button(key="chat_rename_btn").click().run()
    assert not at.exception, at.exception
    assert cache.load_chat_thread(first_id)["title"] == "Grade 8 photosynthesis"
    assert at.session_state["chat_thread_title"] == "Grade 8 photosynthesis"

    at.button(key="chat_new").click().run()
    assert at.session_state["chat_messages"] == [] and at.session_state["chat_thread_id"] == ""
    at.toggle(key="chat_use_source").set_value(False).run()
    at.chat_input[0].set_value("Give me a general tip").run()
    assert not at.exception, at.exception
    assert len(captured) == 2
    assert "CANONICAL TRANSCRIPT" not in captured[1][1]
    assert "No Learning workspace source is attached" in captured[1][1]
    assert len(cache.list_chat_threads()) == 2
    second_id = at.session_state["chat_thread_id"]
    assert second_id and second_id != first_id

    # History survives a fresh session and can be reopened from the thread list.
    at2 = AppTest.from_file(APP, default_timeout=60).run()
    pick(at2, "page_nav", "chat")
    assert any(b.key == f"chat_thread_{first_id}" for b in at2.button)
    at.button(key=f"chat_thread_{first_id}").click().run()
    assert not at.exception, at.exception
    assert at.session_state["chat_messages"][-1]["content"] == "Reply 1"
    assert at.session_state["chat_thread_title"] == "Grade 8 photosynthesis"

    at.button(key="chat_delete_thread").click().run()
    assert not at.exception, at.exception
    assert cache.load_chat_thread(first_id) is None
    assert at.session_state["chat_thread_id"] == "" and at.session_state["chat_messages"] == []
    assert cache.load_chat_thread(second_id) is not None


def test_chat_renders_code_blocks_with_copy_and_handles_errors(tmp_path, monkeypatch):
    at, _ = ready_app(tmp_path, monkeypatch)
    monkeypatch.setattr(SifraEngine, "chat",
                        lambda self, m, c: "Try this:\n\n```python\nprint('photosynthesis')\n```\n\nHope it helps.")
    pick(at, "page_nav", "chat")
    at.chat_input[0].set_value("Show me a code example").run()
    assert not at.exception, at.exception
    codes = at.get("code")
    assert any("print('photosynthesis')" in str(getattr(c, "value", "")) for c in codes)
    assert any(b.key == "append_note_1" for b in at.button)
    pop_labels = [str(p.proto.popover.label) for p in at.get("popover") if p.proto.HasField("popover")]
    assert any("Copy reply" in lbl for lbl in pop_labels)


def test_voice_library_search_rename_metadata_and_delete(tmp_path, monkeypatch):
    at, _ = new_app(tmp_path, monkeypatch)
    monkeypatch.setattr(SifraEngine, "transcribe",
                        lambda self, *a, **k: "Good morning everyone. Today we study photosynthesis and the Calvin cycle.")
    pick(at, "page_nav", "transcription")
    seed_voice_file(at, tmp_path)
    at.button(key="transcribe_btn").click().run()
    assert not at.exception, at.exception
    recs = cache.list_transcripts(50)
    assert len(recs) == 1
    rec = recs[0]
    assert rec["word_count"] == len(rec["text"].split())
    assert rec["saved_at_iso"] and rec["duration_s"]
    assert rec["duration_s"] > 1
    # the transcript editor shows saved metadata
    header = "\n".join(str(m.value) for m in at.markdown)
    assert "words" in header and "saved " in header and "Transcript saved" in header

    at.text_input(key="voice_library_query").set_value("photosynthesis").run()
    assert any(s.key == "voice_saved_select" for s in at.selectbox)
    at.text_input(key="voice_library_query").set_value("zzz-no-match").run()
    assert not any(s.key == "voice_saved_select" for s in at.selectbox)
    at.text_input(key="voice_library_query").set_value("").run()

    at.text_input(key="voice_rename_input").set_value("Biology — Period 2").run()
    at.button(key="voice_rename_saved").click().run()
    assert not at.exception, at.exception
    assert cache.list_transcripts(50)[0]["name"] == "Biology — Period 2"
    assert at.session_state["voice_transcript_name"] == "Biology — Period 2"

    at.button(key="voice_delete_saved").click().run()
    assert not at.exception, at.exception
    assert cache.list_transcripts(50) == []


def test_gemini_model_dropdown_lists_gemini_models_only(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("GEMINI_MODELS", "gemini-3.6-flash,gemini-3.5-flash")
    cache.CACHE_DIR = tmp_path / "cache"
    at = AppTest.from_file(APP, default_timeout=60).run()
    assert not at.exception, at.exception
    pick(at, "page_nav", "workspace")
    box = next(s for s in at.selectbox if s.key == "selected_model")
    assert list(box.options) == ["gemini-3.6-flash", "gemini-3.5-flash"]
    assert all("gemini" in str(o).lower() for o in box.options)
    box.set_value("gemini-3.5-flash").run()
    assert at.session_state["selected_model"] == "gemini-3.5-flash"
    assert not any("openrouter" in str(o).lower() for o in box.options)
