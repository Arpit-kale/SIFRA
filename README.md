# SIFRA Teacher Companion (v2)

Source-first Streamlit companion for teachers. Bring in **text, a text document, a web link or a PDF** in the
**Learning workspace**, review and approve the source, then generate **only the learning material you choose**.
Audio/video transcription lives in a **separate Voice-to-Text tab**.

**Flow:** source (text / URL / PDF — never transcription) → optional AI cleanup (URL & text documents) →
**Original / AI-Cleaned** review + teacher edits → **Save & Approve source** → independently generate
**Notes / Summary / Flashcards / Quizzes** → save, approve and export.

Nothing is generated automatically. Saving or editing the source never regenerates the four outputs; it only
flags existing material as out of date so you can regenerate a specific view when you want.

## Run
```bash
pip install -r requirements.txt
cp .streamlit/secrets.toml.example .streamlit/secrets.toml   # add GEMINI_API_KEY (or use .env)
streamlit run app.py
```
`ffmpeg` enables audio preview/waveforms, video-audio extraction and splitting. OCR extras are installed from
`requirements.txt` (`pytesseract`, `pdf2image`, `pillow`) plus the system binaries listed below. Docker:
`docker build -t sifra-one . && docker run -p 8501:8501 -e GEMINI_API_KEY=... sifra-one`

**AI provider:** Google **Gemini** only (source cleanup, learning material, chat and transcription), behind a
small provider adapter (`sifra/providers.py`) so another vendor can be registered later without touching app
logic. The sidebar **Providers · Gemini** panel lists Gemini models only; the chosen model is used first and the
remaining Gemini models act as automatic fallbacks. `GEMINI_API_KEY` (plus optional `_2` / `_FALLBACK` keys),
`GEMINI_MODELS`, `GEMINI_TRANSCRIPTION_MODELS`, `TRANSCRIBE_TIMEOUT_S` and `MAX_AUDIO_MB` are read from secrets
or the environment and are never shown in the app UI.

**Upload limits:** `.streamlit/config.toml` sets `maxUploadSize = 200` (200 MB). The Voice-to-Text helper also
uses a 200 MB default; raise both together (e.g. `MAX_AUDIO_MB=500` and `maxUploadSize = 500`) if you need
larger recordings. Streamlit keeps an upload in server RAM while receiving it.

## What's in v2
| Area | Behaviour |
|---|---|
| Source — text | Paste a title + text in the Learning workspace. A deterministic cleaner removes noisy artefacts; the raw text is kept untouched for review. |
| Source — text document | Upload `.txt` / `.md` (max 5 MB, UTF-8/UTF-16/Latin-1). The file is cleaned locally, then optional low-token Gemini cleanup runs with a progress indicator (long documents are cleaned in ordered chunks). Original preserved. |
| Source — web link | "Get Link" fetches the page (`requests`), extracts the **main article** (removes nav, ads, scripts, menus, footers; `trafilatura` when installed — it is in `requirements.txt` — then `lxml` heuristics, then a stdlib fallback), caps size and gives clear errors for invalid URLs, blocked pages, timeouts, non-HTML and empty pages. Long 10+ page articles are cleaned in ordered chunks and reported as such. |
| Source — PDF | Digital PDFs are extracted in page order with **PyMuPDF** first, falling back to **pypdf**. Size/encryption/page-limit/corrupt/empty errors are explicit. Scanned PDFs fall back to OCR (PyMuPDF page rendering, or `pdf2image` + Poppler) with Tesseract; otherwise the error explains exactly what is missing. Large PDFs are chunked while preserving headings and page structure. PDFs are auto-approved on extraction; editing is optional — **Skip Edit & Generate** collapses the editor and goes straight to the output buttons. |
| Teacher edit | **AI-Cleaned / Original** segmented toggle. The working copy is editable; the original is read-only, downloadable and can be explicitly copied back into the editor (never overwritten by cleanup or approval). **Save & Approve source** locks in the teacher's version and flags existing material as out of date (never overwrites it). Unsaved edits block replacing the source. |
| Four independent outputs | **Generate Notes**, **Generate Summary**, **Generate Flashcards**, **Generate Quizzes** are separate buttons, enabled only after the source is approved. Each generates only its own view. Regenerating one never touches the others. |
| Quizzes | Multiple-choice (A–D) with explanation. The prompt requires four distinct plausible options and exactly one clearly correct answer; the engine stores the correct answer text explicitly, **programmatically shuffles** options per question (balanced A–D targets, no immediate repeat), recalculates the correct index/letter and remaps letter references in explanations. Generated quizzes are logged with their answer-position distribution. The quiz view verifies the stored answer index against the options. |
| Flashcards | Concept/answer pairs parsed from Markdown with a flip/review UI (Show answer, Previous/Next, reviewed counter, restart) alongside the editable Markdown source for export. |
| Voice-to-Text (separate tab) | Upload audio or video. FFmpeg converts to mono 16 kHz 32–48 kbps MP3 speech audio. Recordings longer than **4 minutes** are split into ordered **4-minute chunks with a 2-second overlap**, transcribed in parallel (up to **4 workers**) with the fastest Gemini Flash model (fallback chain), and stitched in order with overlaps de-duplicated. Each chunk has a **90-second timeout** with up to **3 exponential-backoff retries** and clear errors. Live progress shows **Converting → Splitting → Transcribing chunk X/Y → Stitching**. Transcripts are auto-saved with timestamp, duration and word count to a searchable library (rename, delete, reopen), with **Download .txt** and **Send to Learning workspace** (opens Teacher Edit, never auto-approved, nothing auto-generated). |
| Caching & persistence | SHA-256 source cache (7 days, `SIFRA_CACHE=0` to disable) restores saved material and custom artefacts for the same source, never auto-generates. Transcripts and chat threads are stored as JSON files in the cache library. |
| Editing | Edit / Split (live preview) / Preview per material tab, undo history, "reset to first draft". |
| Save & Approve | **Save** commits material edits and flags downstream hand-edited/untouched views as out of date; it never regenerates. **Approve** marks the material for export (pending material edits are saved, source approval required). Editing afterwards clears approval. |
| Export | Approved material only (re-checked server-side): **PDF** (ReportLab), **Word**, **Markdown**, **TXT** (clean plain text) and **JSON** (structured sections with Markdown and plain text). |
| AI Chat | ChatGPT-style workspace: streaming replies (`st.write_stream`), persistent **multi-thread history** with New chat / Rename / Delete, pinned bottom input, Markdown with fenced code blocks rendered as copyable code blocks, optional **Use active Learning workspace source** toggle, and quick prompt chips (**Simplify for Grade 8**, **Create a 5-minute bell ringer**, **Explain with an analogy**). The seven slash commands remain available in a collapsible panel. |
| Custom commands | Open-ended instructions against the canonical source; every response is its own editable, saveable, deletable artefact with `.md` download. |

## Layout
```
app.py            UI, state, source panel, workspace, voice-to-text, chat
sifra/ai.py       Gemini engine (cleanup, generation, chunked transcription, chat, failover)
sifra/providers.py provider adapter layer (Gemini today; new vendors plug in here)
sifra/ingest.py   URL article extraction, text documents, PDF extraction (PyMuPDF → pypdf) + OCR fallback
sifra/textutils.py text cleaning, chunking, quiz parsing/shuffling/rendering, flashcards parsing
sifra/audio.py    waveform + duration + FFmpeg conversion/chunking helpers
sifra/export.py   PDF / DOCX / Markdown / TXT / JSON
sifra/ui.py       CSS design system + HTML components
sifra/cache.py    disk cache + transcript library + chat threads
sifra/config.py   Gemini-only settings, limits, chunking and timeouts
sifra/prompts.py  personas, prompts and formats
tests/            headless UI tests (mocked model), unit tests + mock launcher
```
Test: `python -m pytest tests -q` (includes live PDF/URL/OCR tests using the real installed libraries and
binaries). Preview without an API key: `streamlit run tests/mock_run.py`.

## PDF, OCR and article extraction
`requirements.txt` installs every Python side of ingestion: **PyMuPDF** (primary PDF reader and OCR page
renderer), **pypdf** (reliable fallback reader), **pytesseract** + **pdf2image** + **pillow** (OCR),
**lxml** and **trafilatura** (main-article extraction for web links). Digital PDFs need no system binary;
scanned/image-only PDFs need the Tesseract engine, and the `pdf2image` fallback renderer additionally needs
Poppler:
```bash
pip install -r requirements.txt
# Debian/Ubuntu: sudo apt-get install tesseract-ocr tesseract-ocr-eng poppler-utils
# macOS:         brew install tesseract poppler
# Windows:       install Tesseract and Poppler (the app also auto-detects the standard
#                "C:\Program Files\Tesseract-OCR" and WinGet Poppler folders)
```
`packages.txt` and the `Dockerfile` already install `tesseract-ocr`, `tesseract-ocr-eng`, `poppler-utils` and
`ffmpeg`. Without OCR dependencies a scanned PDF fails with a clear message naming the missing dependency
instead of returning an empty document. If both PDF reader libraries are missing, the error names
`requirements.txt`, PyMuPDF and pypdf; if pypdf alone is unavailable, PyMuPDF still reads the PDF.

The test suite includes live-dependency tests that exercise real PyMuPDF extraction, real pypdf fallback,
real `trafilatura` article cleanup and real scanned-PDF OCR through both renderers; they skip with a clear
reason only on machines where those optional system tools are absent.

**Deploying to Streamlit Community Cloud:** keep `requirements.txt` and `packages.txt` at the repo root —
both are installed on boot. After pulling a dependency change into an already-running app, open
**Manage app → Reboot app** (or clear the app cache) so Streamlit rebuilds the environment. A PDF error that
mentions `pypdf` / `requirements.txt` means the old dependency set was still active, not that the PDF itself
is broken.

## Custom commands
Open **Custom commands** after a source is loaded/approved. Run any of the eight built-in commands in one
click, or type your own title and open-ended instruction. Each result is saved as a separate editable
artefact and restored with the same source's cache.

1. LinkedIn captioning post
2. Find weak arguments
3. Identify assumptions
4. Generate opposing viewpoints
5. Simplify the language
6. Critical analysis
7. Translate the output to Hindi
8. Generate discussion questions

Custom commands are generation-only and use the canonical source. Standard outputs stay in English; a custom
command can explicitly request another language.

## Notes & limitations
- Model names default to the app's Gemini Flash set (`gemini-3.6-flash`, `gemini-3.5-flash`);
  `GEMINI_MODELS` overrides the general list and `GEMINI_TRANSCRIPTION_MODELS` the voice chain (fastest Flash
  model first, default `gemini-2.5-flash-lite`).
- Streamlit has no rich-text widget, so content is edited as Markdown with live preview.
- AI cleanup is strictly instructed not to invent facts, but it is still a model: always review the AI-Cleaned
  source before **Save & Approve**. The **Original** view is always one toggle away and is never overwritten.
- URL extraction cannot read paywalled, login-only or JavaScript-rendered pages; the error message explains
  that the page could not be read. Audio/video files larger than the upload cap or Gemini's 2 GB limit are
  rejected with guidance.
- Big audio/video uploads: keep `.streamlit/config.toml` (`maxUploadSize`, in MB) and `MAX_AUDIO_MB` in step;
  behind nginx also raise `client_max_body_size`. Streamlit holds an upload in server RAM while it is received.
- Voice chunks overlap by 2 seconds by design so words at boundaries are not lost; the stitcher removes the
  repeated phrase and then joins chunks in recording order. Review section boundaries in very long transcripts.
- Saved drafts, transcripts and chat threads are stored locally in the cache directory; set `SIFRA_CACHE=0`
  to disable draft caching. There is no authentication — protect a public deployment.
