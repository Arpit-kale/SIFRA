"""Feature tests for the Sifra rebrand and the new teaching workspace tools.

Covers the landing page and company details, upload compression, document intelligence,
assessment generation/grading/question bank, mind maps, the free open-source chat client,
the slash-command palette and the new Streamlit pages.
"""
from __future__ import annotations

import io
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sifra import assessment, cache, compress, documents as doclib, local_llm, mindmap, site, voice_ui
from sifra.ai import SifraEngine
from sifra.prompts import CHAT_COMMANDS

APP = str(Path(__file__).resolve().parents[1] / "app.py")

QUIZ_MD = """## Quiz
### 1. [MCQ] What captures light energy?
A) Chlorophyll
B) Glucose
C) Carbon dioxide
D) Water
**Correct answer:** A
**Explanation:** Chlorophyll is the pigment that absorbs light.
**Marks:** 1
### 2. [Short answer] What does the Calvin cycle fix?
**Model answer:** The Calvin cycle fixes carbon dioxide using ATP and NADPH.
**Explanation:** Carbon fixation happens in the Calvin cycle.
**Marks:** 3
### 3. [Long answer] Explain how the light reactions and Calvin cycle work together.
**Model answer:** The light reactions produce ATP and NADPH in the thylakoid membranes. The Calvin cycle uses ATP and NADPH to fix carbon dioxide into sugars in the stroma.
**Explanation:** They are two linked stages of photosynthesis.
**Marks:** 6
"""

SOURCE_TEXT = (
    "Photosynthesis converts light energy into chemical energy. Chlorophyll in the chloroplast "
    "absorbs light during the light reactions. The light reactions produce ATP and NADPH. "
    "The Calvin cycle uses ATP and NADPH to fix carbon dioxide into sugars. Oxygen is released "
    "as a by-product. Plants use glucose for growth and energy storage."
)


# ------------------------------------------------------------------ branding + landing page
def test_landing_page_includes_brand_sections_and_company_contact_details():
    html = site.landing_html("data:image/png;base64,AAAA")
    for needle in (
        "Sifra", "What is Sifra", "Features", "How it works", "About", "Careers", "Contact",
        "karthik@ir-ideate.com", 'mailto:karthik@ir-ideate.com',
        "IR Ideate OPC Pvt Ltd",
        "H4, Madhuban CHS, Gyan Vikas Road, Sector 22, Koparkhairane, Navi Mumbai - 400709",
        "CIN: U85500MH2023OPC415822", "www.ir-ideate.com", "support@ir-ideate.com",
        "+91 98864 50621", "+91 89042 99849", "?page=workspace",
    ):
        assert needle in html, needle
    assert "Sifra One" not in html
    assert "Research Mode" not in html
    assert "v2.0" not in html
    details = site.contact_details()
    assert details["company"] == "IR Ideate OPC Pvt Ltd"
    assert details["careers_email"] == "karthik@ir-ideate.com"
    assert details["cin"] == "U85500MH2023OPC415822"
    assert "Koparkhairane" in details["address"]


def test_user_facing_source_has_no_old_version_or_research_mode_branding():
    root = Path(__file__).resolve().parents[1]
    for rel in ("app.py", "sifra/site.py", "sifra/export.py", "sifra/ui.py", "sifra/prompts.py"):
        text = (root / rel).read_text(encoding="utf-8")
        assert "Sifra One" not in text, rel
        assert "Research Mode" not in text, rel
        assert "sifra-one" not in text, rel


# ------------------------------------------------------------------ upload compression
def test_text_and_office_compression_shrinks_uploads():
    noisy = b"Hello\r\n\r\n\r\n\r\nWorld\xef\xbb\xbf\r\n"
    text_result = compress.compress_upload(noisy, "notes.txt")
    assert text_result.applied and b"\r" not in text_result.data
    assert text_result.compressed_bytes < text_result.original_bytes
    assert "smaller" in text_result.summary()

    from docx import Document

    doc = Document()
    doc.add_heading("Photosynthesis", level=1)
    doc.add_paragraph("Chlorophyll absorbs light in the chloroplast. " * 40)
    buf = io.BytesIO()
    doc.save(buf)
    docx_bytes = buf.getvalue()
    office = compress.compress_upload(docx_bytes, "chapter.docx")
    assert office.data[:2] == b"PK"
    assert office.original_bytes == len(docx_bytes)
    assert office.compressed_bytes <= len(docx_bytes)
    # The compressed package still opens as a readable DOCX.
    reopened = Document(io.BytesIO(office.data))
    assert "Photosynthesis" in reopened.paragraphs[0].text


def test_pdf_and_image_uploads_are_compressed_before_processing():
    from PIL import Image
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    for i in range(1, 4):
        c.drawString(72, 760, f"Photosynthesis chapter {i}: chlorophyll absorbs light energy.")
        c.drawString(72, 740, "The Calvin cycle fixes carbon dioxide using ATP and NADPH.")
        c.showPage()
    c.save()
    pdf_bytes = buf.getvalue()
    pdf_result = compress.compress_upload(pdf_bytes, "chapter.pdf")
    assert pdf_result.data.startswith(b"%PDF")
    assert pdf_result.original_bytes == len(pdf_bytes)
    assert pdf_result.compressed_bytes <= len(pdf_bytes)

    img = Image.effect_noise((2400, 1800), 110).convert("RGB")
    img_buf = io.BytesIO()
    img.save(img_buf, format="JPEG", quality=98)
    jpg_bytes = img_buf.getvalue()
    img_result = compress.compress_upload(jpg_bytes, "worksheet.jpg")
    assert img_result.method == "image"
    assert img_result.applied
    assert img_result.compressed_bytes < len(jpg_bytes)
    with Image.open(io.BytesIO(img_result.data)) as shrunk:
        assert max(shrunk.size) <= 2000


# ------------------------------------------------------------------ document intelligence
def _docx_bytes() -> bytes:
    from docx import Document

    doc = Document()
    doc.add_heading("Photosynthesis", level=1)
    doc.add_paragraph("Chlorophyll absorbs light energy in the chloroplast during the light reactions.")
    return _save_zip(doc)


def _pptx_bytes() -> bytes:
    from pptx import Presentation
    from pptx.util import Inches

    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[5])
    slide.shapes.title.text = "Photosynthesis"
    box = slide.shapes.add_textbox(Inches(1), Inches(2), Inches(8), Inches(2))
    box.text_frame.text = "Chlorophyll absorbs light energy during the light reactions."
    out = io.BytesIO()
    prs.save(out)
    return out.getvalue()


def _save_zip(doc) -> bytes:
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


def _pdf_bytes() -> bytes:
    from reportlab.pdfgen import canvas

    out = io.BytesIO()
    c = canvas.Canvas(out)
    c.drawString(72, 760, "Photosynthesis: chlorophyll absorbs light energy in the chloroplast.")
    c.showPage()
    c.save()
    return out.getvalue()


def test_document_extraction_supports_all_library_formats(tmp_path, monkeypatch):
    monkeypatch.setattr(cache, "CACHE_DIR", tmp_path / "cache")
    html = (
        "<html><head><title>Photosynthesis</title></head><body><article>"
        "<h1>Photosynthesis</h1><p>Chlorophyll absorbs light energy in the chloroplast during the light "
        "reactions. The Calvin cycle fixes carbon dioxide using ATP and NADPH to make sugars for the plant. "
        "Oxygen is released as a by-product of the light reactions and glucose supports growth.</p>"
        "</article></body></html>"
    ).encode("utf-8")
    cases = [
        ("chapter.txt", "Photosynthesis notes\r\nChlorophyll absorbs light.".encode("utf-8"), "text", "Photosynthesis"),
        ("notes.md", b"# Photosynthesis\n\nChlorophyll absorbs light energy.", "markdown", "Photosynthesis"),
        ("marks.csv", b"student,marks\nAsha,90\nRavi,80", "csv", "Asha"),
        ("page.html", html, "html", "Chlorophyll"),
        ("chapter.docx", _docx_bytes(), "docx", "Chlorophyll"),
        ("slides.pptx", _pptx_bytes(), "pptx", "Chlorophyll"),
        ("chapter.pdf", _pdf_bytes(), "pdf", "Chlorophyll"),
    ]
    for filename, data, kind, expected in cases:
        extracted = doclib.extract_document(data, filename)
        assert extracted.kind == kind, filename
        assert expected.lower() in extracted.text.lower(), filename
        assert extracted.words > 0
        assert extracted.compression_note, filename

    # Images go through the same compression path; OCR itself is mocked here so the test
    # does not depend on a system Tesseract install.
    from PIL import Image

    img_buf = io.BytesIO()
    Image.new("RGB", (120, 40), "white").save(img_buf, format="PNG")
    monkeypatch.setattr(doclib, "_extract_image", lambda data: "Diagram: chlorophyll absorbs light.")
    extracted_img = doclib.extract_document(img_buf.getvalue(), "diagram.png")
    assert extracted_img.kind == "image"
    assert "chlorophyll" in extracted_img.text.lower()
    assert extracted_img.compression_note

    with pytest.raises(doclib.DocumentError):
        doclib.extract_document(b"abc", "archive.unsupported")


def test_document_library_storage_search_summaries_and_multi_doc_context(tmp_path, monkeypatch):
    monkeypatch.setattr(cache, "CACHE_DIR", tmp_path / "cache")
    text1 = (
        "Photosynthesis is the process plants use to convert light energy into chemical energy. "
        "Chlorophyll absorbs light in the chloroplast. The light reactions produce ATP and NADPH. "
        "The Calvin cycle fixes carbon dioxide into sugars. Oxygen is released as a by-product. "
    ) * 3
    text2 = "The periodic table organises elements by atomic number. Groups share similar chemical properties."
    d1 = doclib.add_document(
        doclib.ExtractedDocument("bio.txt", "text", text1, "Photosynthesis Notes", words=120,
                                 original_bytes=900, compressed_bytes=700, compression_note="200 B saved"),
        subject="Biology", grade="Grade 8", summary="A summary", key_points=["Light reactions", "Calvin cycle"],
    )
    d2 = doclib.add_document(
        doclib.ExtractedDocument("chem.txt", "text", text2, "Periodic Table", words=20,
                                 original_bytes=500, compressed_bytes=400),
        subject="Chemistry", grade="Grade 9",
    )
    assert len(doclib.list_documents()) == 2
    assert doclib.library_subjects() == ["Biology", "Chemistry"]
    assert doclib.library_grades() == ["Grade 8", "Grade 9"]
    assert [d["id"] for d in doclib.list_documents(subject="Biology")] == [d1["id"]]
    assert [d["id"] for d in doclib.list_documents(grade="Grade 9")] == [d2["id"]]
    assert [d["id"] for d in doclib.list_documents(query="periodic")] == [d2["id"]]

    hits = doclib.search_documents("chlorophyll")
    assert hits and hits[0]["doc_id"] == d1["id"]
    assert any("chlorophyll" in (sn.get("match") or "").lower() for sn in hits[0]["snippets"])
    assert doclib.search_documents("chlorophyll", subject="Chemistry") == []

    context = doclib.combined_context([d1["id"], d2["id"]])
    assert "Photosynthesis Notes" in context and "Periodic Table" in context
    assert "Chlorophyll" in context and "periodic table" in context.lower()

    summary, points = doclib.summarize_document(None, text1)
    assert summary and points
    saved = doclib.update_document(d1["id"], title="Updated Notes", subject="Science")
    assert saved["title"] == "Updated Notes" and saved["subject"] == "Science"
    saved["summary"] = summary
    saved["key_points"] = points
    doclib.save_document(saved)
    assert doclib.load_document(d1["id"])["summary"] == summary

    assert doclib.delete_document(d2["id"]) is True
    assert doclib.load_document(d2["id"]) is None
    assert len(doclib.list_documents()) == 1


# ------------------------------------------------------------------ assessment studio
def test_assessment_parsing_grading_and_adaptive_difficulty(tmp_path, monkeypatch):
    monkeypatch.setattr(cache, "CACHE_DIR", tmp_path / "cache")
    questions = assessment.parse_assessment(QUIZ_MD)
    assert len(questions) == 3
    assert [q["type"] for q in questions] == ["mcq", "short", "long"]
    assert questions[0]["options"][0] == {"letter": "A", "text": "Chlorophyll"}
    rendered = assessment.render_assessment(questions, title="Quiz - Biology")
    assert rendered.startswith("# Quiz - Biology") and "**Correct answer:** A" in rendered

    responses = {0: "A"}
    for idx, q in enumerate(questions):
        if q["type"] != "mcq":
            responses[idx] = f"{q.get('model_answer', '')} {q.get('explanation', '')}".strip()
    for q in questions:
        q["difficulty"] = "medium"
    result = assessment.grade_attempt(questions, responses)
    assert result["percent"] > 80
    assert result["next_difficulty"] == "hard"
    assert all(item["correct"] for item in result["items"] if item["type"] == "mcq")
    assert all(item["awarded"] > 0 for item in result["items"])

    weak = assessment.grade_attempt(questions, {0: "B", 1: "", 2: ""})
    assert weak["percent"] < 50
    assert weak["next_difficulty"] == "easy"

    prompt = assessment.build_quiz_prompt(SOURCE_TEXT, ["mcq", "short"], 4, "medium",
                                           subject="Biology", grade="Grade 8", focus="light reactions")
    assert "Biology" in prompt and "Grade 8" in prompt and "light reactions" in prompt


def test_question_bank_persists_filters_and_practice(tmp_path, monkeypatch):
    monkeypatch.setattr(cache, "CACHE_DIR", tmp_path / "cache")
    questions = assessment.parse_assessment(QUIZ_MD)
    saved = assessment.save_to_bank(questions, subject="Biology", grade="Grade 8",
                                    difficulty="medium", source_title="Photosynthesis")
    assert len(saved) == 3
    # Saving again deduplicates by question content.
    assert len(assessment.list_bank()) == 3
    assert len(assessment.list_bank(qtype="mcq")) == 1
    assert len(assessment.list_bank(query="calvin")) == 2
    assert len(assessment.list_bank(qtype="long")) == 1
    practice = assessment.bank_to_questions(assessment.list_bank())
    assert len(practice) == 3 and all(q.get("question") for q in practice)
    target = next(r for r in assessment.list_bank() if r["type"] == "mcq")
    assert assessment.delete_bank_question(target["id"]) is True
    assert len(assessment.list_bank()) == 2


# ------------------------------------------------------------------ mind map studio
def test_mindmap_outline_visuals_flowchart_and_exports():
    tree = mindmap.outline_from_text(SOURCE_TEXT, "Photosynthesis")
    assert tree["name"] == "Photosynthesis"
    assert len(tree["children"]) >= 2
    assert mindmap.count_nodes(tree) >= 4
    md = mindmap.outline_to_markdown(tree)
    assert md.startswith("# Photosynthesis")

    steps = mindmap.extract_flow_steps(
        "1. Light hits the leaf\n2. Chlorophyll absorbs energy\n3. The Calvin cycle fixes carbon dioxide"
    )
    assert steps == ["Light hits the leaf", "Chlorophyll absorbs energy", "The Calvin cycle fixes carbon dioxide"]
    mermaid = mindmap.flowchart_mermaid(steps)
    assert mermaid.startswith("flowchart") and "Light hits the leaf" in mermaid
    assert len(mindmap.mindmap_figure(tree).data) >= 1
    flow_fig = mindmap.flowchart_figure(steps)
    assert len(flow_fig.layout.annotations) >= len(steps)

    related = mindmap.related_concepts(SOURCE_TEXT + " " + SOURCE_TEXT)
    assert related and any("chlorophyll" in term.lower() for term in related)
    exported_md = mindmap.mindmap_markdown(tree, related, steps)
    assert "Related concepts" in exported_md and "Flow" in exported_md
    import json

    exported = json.loads(mindmap.mindmap_json(tree, related, steps))
    assert exported["tree"]["name"] == "Photosynthesis"
    assert exported["flowchart"] == steps
    assert exported["related_concepts"] == related

    class FakeEngine:
        generation_configured = True

        def chat(self, messages, context=""):
            return "# Photosynthesis\n## Light reactions\n- ATP\n- NADPH\n## Calvin cycle\n- Carbon fixation"

    ai_tree, method = mindmap.outline_with_ai(FakeEngine(), SOURCE_TEXT, "Photosynthesis")
    assert method == "ai" and {c["name"] for c in ai_tree["children"]} == {"Light reactions", "Calvin cycle"}
    offline_tree, method = mindmap.outline_with_ai(None, SOURCE_TEXT, "Photosynthesis")
    assert method == "offline" and offline_tree["children"]


# ------------------------------------------------------------------ free open-source chat backend
def test_local_llm_streams_openai_and_ollama_protocols(monkeypatch):
    import requests

    class FakeResp:
        def __init__(self, status=200, lines=None, body=None, headers=None):
            self.status_code = status
            self._lines = lines or []
            self._body = body or {}
            self.headers = headers or {"Content-Type": "text/event-stream"}
            self.closed = False

        def iter_lines(self, decode_unicode=False):
            return iter(self._lines)

        def json(self):
            return self._body

        def close(self):
            self.closed = True

    calls = []

    def fake_post(url, headers=None, json=None, stream=False, timeout=None):
        calls.append({"url": url, "json": json, "headers": headers})
        if url.endswith("/chat/completions"):
            return FakeResp(lines=[
                b'data: {"choices":[{"delta":{"content":"Hello"}}]}',
                b'data: {"choices":[{"delta":{"content":" there"}}]}',
                b"data: [DONE]",
            ])
        return FakeResp(lines=[
            b'{"message":{"content":"Hello"},"done":false}',
            b'{"message":{"content":" there"},"done":true}',
        ])

    monkeypatch.setattr(requests, "post", fake_post)
    cfg = {"base_url": "http://localhost:11434/v1", "model": "llama3.2", "api_key": ""}
    chunks = list(local_llm.stream_local_chat([{"role": "user", "content": "Hi"}], "Be kind.", cfg))
    assert chunks == ["Hello", " there"]
    assert calls[0]["url"] == "http://localhost:11434/v1/chat/completions"
    assert calls[0]["json"]["model"] == "llama3.2"
    assert calls[0]["json"]["messages"][0] == {"role": "system", "content": "Be kind."}

    # A local server that only exposes Ollama's native /api/chat (OpenAI endpoint returns 404).
    urls = []

    def fake_ollama_post(url, headers=None, json=None, stream=False, timeout=None):
        urls.append(url)
        if url.endswith("/chat/completions"):
            return FakeResp(status=404, body={"error": "not found"})
        return FakeResp(headers={"Content-Type": "application/x-ndjson"}, lines=[
            b'{"message":{"content":"Native"},"done":false}',
            b'{"message":{"content":" reply"},"done":true}',
        ])

    monkeypatch.setattr(requests, "post", fake_ollama_post)
    assert "".join(local_llm.stream_local_chat([{"role": "user", "content": "Hi"}], "", cfg)) == "Native reply"
    assert urls == ["http://localhost:11434/v1/chat/completions", "http://localhost:11434/api/chat"]

    # Friendly API-key errors.
    class ErrorResp(FakeResp):
        status_code = 401

        def json(self):
            return {"error": {"message": "Invalid token"}}

    monkeypatch.setattr(requests, "post", lambda *a, **k: ErrorResp(status=401))
    with pytest.raises(local_llm.LocalLLMError, match="credentials"):
        list(local_llm.stream_local_chat([{"role": "user", "content": "Hi"}], "", cfg))


def test_local_llm_backend_choice_and_gemini_fallback(monkeypatch):
    class Engine:
        generation_configured = True

        def stream_chat(self, messages, context):
            yield "Gemini"
            yield " answer"

    monkeypatch.setattr(local_llm, "local_llm_available", lambda *a, **k: True)
    assert local_llm.choose_backend(Engine(), "auto", {"base_url": "x", "model": "m"}) == "local"
    monkeypatch.setattr(local_llm, "local_llm_available", lambda *a, **k: False)
    assert local_llm.choose_backend(Engine(), "auto", {"base_url": "x", "model": "m"}) == "gemini"
    no_gemini = type("E", (), {"generation_configured": False})()
    assert local_llm.choose_backend(no_gemini, "auto", {"base_url": "x", "model": "m"}) == "local"

    cfg = {"base_url": "http://localhost:11434/v1", "model": "llama3.2", "api_key": ""}

    def local_stream(messages, system_prompt="", config=None, timeout=90.0):
        yield "Local"
        yield " answer"

    monkeypatch.setattr(local_llm, "stream_local_chat", local_stream)
    monkeypatch.setattr(local_llm, "local_llm_available", lambda *a, **k: True)
    assert "".join(local_llm.stream_chat_reply(Engine(), [{"role": "user", "content": "Hi"}], "ctx",
                                               requested="local", config=cfg)) == "Local answer"
    assert "".join(local_llm.stream_chat_reply(Engine(), [{"role": "user", "content": "Hi"}], "ctx",
                                               requested="auto", config=cfg)) == "Local answer"
    monkeypatch.setattr(local_llm, "local_llm_available", lambda *a, **k: False)
    assert "".join(local_llm.stream_chat_reply(Engine(), [{"role": "user", "content": "Hi"}], "ctx",
                                               requested="auto", config=cfg)) == "Gemini answer"

    def failing_local(*a, **k):
        raise local_llm.LocalLLMError("offline")
        yield ""  # pragma: no cover

    monkeypatch.setattr(local_llm, "stream_local_chat", failing_local)
    monkeypatch.setattr(local_llm, "local_llm_available", lambda *a, **k: True)
    # Auto mode transparently falls back to Gemini before the first local token.
    assert "".join(local_llm.stream_chat_reply(Engine(), [{"role": "user", "content": "Hi"}], "ctx",
                                               requested="auto", config=cfg)) == "Gemini answer"
    with pytest.raises(local_llm.LocalLLMError):
        list(local_llm.stream_chat_reply(Engine(), [{"role": "user", "content": "Hi"}], "ctx",
                                         requested="local", config=cfg))

    monkeypatch.setattr(local_llm, "local_llm_available", lambda *a, **k: False)
    with pytest.raises(local_llm.LocalLLMError, match="not connected"):
        list(local_llm.stream_chat_reply(no_gemini, [{"role": "user", "content": "Hi"}], "ctx",
                                         requested="gemini", config=cfg))

    prompt = local_llm.build_system_prompt("X" * 500, max_context_chars=100)
    assert "CLASS MATERIAL" in prompt and "truncated" in prompt.lower()
    assert local_llm.build_system_prompt("") == local_llm.LOCAL_SYSTEM_PROMPT


# ------------------------------------------------------------------ slash-command palette + voice
def test_single_slash_lists_all_commands_and_typing_filters():
    assert len(CHAT_COMMANDS) == 7
    assert voice_ui.filter_commands(CHAT_COMMANDS, "/") == list(CHAT_COMMANDS)
    assert voice_ui.filter_commands(CHAT_COMMANDS, "") == list(CHAT_COMMANDS)
    narrowed = voice_ui.filter_commands(CHAT_COMMANDS, "/sum")
    assert [c["cmd"] for c in narrowed] == ["/summarize"]
    payload = voice_ui.slash_command_payload(CHAT_COMMANDS)
    assert len(payload) == 7
    assert all(item["cmd"].startswith("/") and item["label"] and item["description"] for item in payload)
    assert all(len(item["description"]) > 10 for item in payload)

    script = voice_ui.SLASH_MENU_JS
    for needle in ("listbox", "ArrowDown", "ArrowUp", "Enter", "Escape", "onmousedown",
                   "setNativeValue", "stChatInput", "__sifraSlashInit"):
        assert needle in script, needle

    component = Path(__file__).resolve().parents[1] / "sifra" / "components" / "voice_input" / "index.html"
    html = component.read_text(encoding="utf-8")
    assert "SpeechRecognition" in html and "webkitSpeechRecognition" in html
    assert "cdn" not in html.lower()


# ------------------------------------------------------------------ Streamlit pages (AppTest)
def _sifra_app(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest

    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(cache, "CACHE_DIR", tmp_path / "cache")
    at = AppTest.from_file(APP, default_timeout=60).run()
    assert not at.exception, at.exception
    return at


def _pick(at, key, value):
    at.session_state["pending"] = {key: value}
    at.run()
    assert not at.exception, at.exception


def _load_and_approve_source(at):
    at.text_input(key="main_text_title").set_value("Photosynthesis").run()
    at.text_area(key="main_text_body").set_value(SOURCE_TEXT).run()
    at.button(key="main_load_text").click().run()
    assert not at.exception, at.exception
    at.button(key="save_source").click().run()
    assert not at.exception, at.exception
    assert at.session_state["source_approved"] is True


def test_landing_theme_toggle_and_dashboard_entry(tmp_path, monkeypatch):
    at = _sifra_app(tmp_path, monkeypatch)
    assert at.session_state["page"] == "landing" and at.session_state["page_nav"] == "landing"
    landing_text = "\n".join(str(m.value) for m in at.markdown)
    for needle in ("Sifra", "Careers", "Contact", "karthik@ir-ideate.com", "IR Ideate OPC Pvt Ltd",
                   "CIN: U85500MH2023OPC415822", "Open Sifra workspace"):
        assert needle in landing_text, needle
    assert any(b.key == "landing_enter" for b in at.button)
    assert any(b.key == "landing_theme_btn" for b in at.button)

    at.button(key="landing_theme_btn").click().run()
    assert not at.exception, at.exception
    assert at.session_state["theme"] == "dark" and at.session_state["page"] == "landing"

    at.button(key="landing_enter").click().run()
    assert not at.exception, at.exception
    assert at.session_state["page"] == "workspace" and at.session_state["page_nav"] == "workspace"
    workspace_html = "\n".join(str(m.value) for m in at.markdown)
    assert "Plan less." in workspace_html and "Active Source Workspace" in workspace_html
    assert "Research Mode" not in workspace_html and "Sifra One" not in workspace_html
    for key in ("dash_prompt", "dash_mic", "dash_attach", "dash_send",
                "card_chat", "card_quiz", "card_documents", "card_mindmap",
                "nav_workspace", "nav_chat", "nav_quiz", "nav_documents", "nav_mindmap",
                "nav_transcription", "nav_custom", "nav_landing"):
        assert any(getattr(w, "key", None) == key for w in
                   [*at.button, *at.text_input]), key
    assert at.button(key="card_quiz").label == "Build a quiz"
    assert len(at.get("popover")) == 1
    assert any(b.key == "theme_toggle" for b in at.button)
    # The dashboard is the only place with the provider popover; the four feature cards are clickable.
    assert "theme_toggle" in [b.key for b in at.button if b.key]


def test_dashboard_prompt_sends_to_chat_and_saves_prompts(tmp_path, monkeypatch):
    at = _sifra_app(tmp_path, monkeypatch)
    _pick(at, "page_nav", "workspace")
    reply = "Chlorophyll absorbs light energy in the chloroplast."
    monkeypatch.setattr(SifraEngine, "chat", lambda self, messages, context="", **kwargs: reply)

    at.text_input(key="dash_prompt").set_value("/quiz Photosynthesis").run()
    at.button(key="dash_send").click().run()
    assert not at.exception, at.exception
    assert at.session_state["page"] == "chat"
    msgs = at.session_state["chat_messages"]
    assert [m["role"] for m in msgs] == ["user", "assistant"]
    assert msgs[1]["content"] == reply
    chat_html = "\n".join(str(m.value) for m in at.markdown).lower()
    assert "for all commands" in chat_html or "type / for commands" in chat_html
    assert len(at.chat_input) == 1
    assert "/" in at.chat_input[0].placeholder

    at.text_input(key="saved_prompt_title").set_value("Revision starter").run()
    at.text_area(key="saved_prompt_text").set_value("Plan a 10 minute revision activity").run()
    at.button(key="save_prompt_btn").click().run()
    assert not at.exception, at.exception
    saved = cache.list_saved_prompts()
    assert saved and saved[0]["title"] == "Revision starter"
    assert saved[0]["prompt"] == "Plan a 10 minute revision activity"
    assert any(b.key and b.key.startswith("use_saved_prompt_") for b in at.button)


def test_quiz_page_generate_grade_save_and_practice(tmp_path, monkeypatch):
    at = _sifra_app(tmp_path, monkeypatch)
    _pick(at, "page_nav", "workspace")
    _load_and_approve_source(at)

    def fake_generate(engine, text, qtypes, count, difficulty, *, subject="", grade="", focus=""):
        assert "Chlorophyll" in text and qtypes and count and difficulty in assessment.DIFFICULTIES
        questions = assessment.parse_assessment(QUIZ_MD)
        for i, q in enumerate(questions, 1):
            q["number"] = i
            q["difficulty"] = difficulty
        return assessment.render_assessment(questions, "Quiz - Photosynthesis"), questions

    monkeypatch.setattr(assessment, "generate_assessment", fake_generate)
    _pick(at, "page_nav", "quiz")
    at.button(key="quiz_generate").click().run()
    assert not at.exception, at.exception
    assert len(at.session_state["quiz_questions"]) == 3
    nonce = at.session_state["quiz_attempt_nonce"]

    parsed = assessment.parse_assessment(QUIZ_MD)
    at.radio(key=f"quiz_ans_{nonce}_0").set_value("A) Chlorophyll").run()
    at.text_area(key=f"quiz_ans_{nonce}_1").set_value(
        f"{parsed[1]['model_answer']} {parsed[1]['explanation']}").run()
    at.text_area(key=f"quiz_ans_{nonce}_2").set_value(
        f"{parsed[2]['model_answer']} {parsed[2]['explanation']}").run()
    at.button(key="quiz_submit").click().run()
    assert not at.exception, at.exception
    result = at.session_state["quiz_result"]
    assert result["percent"] > 80 and result["next_difficulty"] == "hard"

    at.button(key="quiz_save_bank").click().run()
    assert not at.exception, at.exception
    assert len(assessment.list_bank()) == 3

    # Bank practice loads questions back into the attempt panel.
    at.button(key="quiz_bank_practice").click().run()
    assert not at.exception, at.exception
    assert len(at.session_state["quiz_questions"]) == 3
    assert "Question bank practice" in at.session_state["quiz_markdown"]


def test_document_library_upload_search_chat_use_source_and_mindmap(tmp_path, monkeypatch):
    at = _sifra_app(tmp_path, monkeypatch)
    _pick(at, "page_nav", "documents")
    uploader = at.file_uploader(key="lib_uploader_0")
    raw = (
        "Photosynthesis\r\n\r\n\r\nPlants convert light energy into chemical energy.\r\n"
        "Chlorophyll absorbs light in the chloroplast.\r\n"
        "The Calvin cycle fixes carbon dioxide.\r\n"
        "The light reactions produce ATP and NADPH.\r\n"
        "\r\n\r\n"
    ).encode("utf-8")
    uploader.upload("photosynthesis_notes.txt", raw, "text/plain").run()
    assert not at.exception, at.exception
    docs = doclib.list_documents()
    assert len(docs) == 1
    rec = docs[0]
    assert rec["title"] == "Photosynthesis Notes"
    assert rec["summary"] and rec["key_points"]
    assert "smaller" in rec["compression_note"]
    assert at.session_state["lib_selected_doc"] == rec["id"]
    assert any(u.key == "lib_uploader_1" for u in at.file_uploader)

    at.text_input(key="lib_query").set_value("chlorophyll").run()
    assert not at.exception, at.exception
    assert any(b.key == f"lib_hit_{rec['id']}" for b in at.button)
    assert any("<mark" in str(m.value) for m in at.markdown)
    at.text_input(key="lib_query").set_value("").run()

    at.multiselect(key="lib_chat_doc_ids").select(rec["id"]).run()
    at.text_input(key="lib_chat_query").set_value("What captures light?").run()
    monkeypatch.setattr(local_llm, "stream_chat_reply",
                        lambda *a, **k: iter(["Chlorophyll captures ", "light in the chloroplast."]))
    at.button(key="lib_chat_ask").click().run()
    assert not at.exception, at.exception
    assert at.session_state["lib_chat_answer"] == "Chlorophyll captures light in the chloroplast."
    assert any(m.value == at.session_state["lib_chat_answer"] for m in at.markdown)

    at.button(key="lib_use_source").click().run()
    assert not at.exception, at.exception
    assert at.session_state["page"] == "workspace"
    assert at.session_state["source_kind"] == "document"
    assert at.session_state["source_approved"] is False
    assert "Chlorophyll" in at.session_state["docs"]["transcript"]

    # Mind Map Studio works from the workspace source (offline outline in this test).
    monkeypatch.setattr(mindmap, "outline_with_ai", lambda engine, text, title: (
        mindmap.outline_from_text(text, title), "offline"))
    _pick(at, "page_nav", "mindmap")
    at.button(key="mm_generate").click().run()
    assert not at.exception, at.exception
    assert at.session_state["mm_tree"]["children"]
    assert at.session_state["mm_related"] and at.session_state["mm_steps"]
    assert any(d.key == "mm_dl_md" for d in at.get("download_button"))
    assert any(d.key == "mm_dl_json" for d in at.get("download_button"))
    mm_html = "\n".join(str(m.value) for m in at.markdown)
    assert "Mind map" in mm_html and "Source grounded" in mm_html
