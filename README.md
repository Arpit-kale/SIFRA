# Sifra — AI Teaching Workspace

Sifra is a source-first teaching workspace. Bring in **text, a web link, a PDF, an Office file or a recording**,
review and approve the source, then generate the study material you need — notes, summaries, flashcards, quizzes,
assessments, mind maps and document intelligence. Teachers stay in control at every step.

A product of **IR Ideate OPC Pvt Ltd**.

## Highlights

- **Landing page first** with light/dark theme toggle, then the workspace app (`?page=workspace` deep link supported).
- **Navy, royal blue, gold and ivory design system** with a fixed sidebar, active nav pill, sticky top bar
  (page title, theme toggle, avatar) and a two-line dashboard greeting.
- **Learning workspace** — add a source (text, URL, PDF, text document, DOCX/PPTX/CSV/HTML/other document, image OCR),
  optionally clean it with AI, review/edit, **Save & Approve**, then generate **only** the outputs you choose.
  Nothing is generated automatically; editing the source never overwrites hand-edited views.
- **Upload compression before processing** for audio/video, PDFs, Office documents, text files and images.
- **Voice-to-Text** separate tab: recordings and videos are converted to speech-grade mono MP3, split into
  4-minute overlap chunks, transcribed in parallel and stitched in order.
- **AI Assistant (ChatGPT-like chat)** with streaming replies, saved threads, rename/delete, saved prompts,
  voice input, read-aloud (TTS), quick prompts and a **slash-command menu**: type a single `/` in the chat box
  to see every command with its description; keep typing to filter; use arrow keys/Enter/Esc or click.
- **Free open-source chat backend** for the assistant through any OpenAI-compatible endpoint (Ollama locally by
  default, also vLLM, LM Studio, llama.cpp server, or a hosted open model such as Hugging Face Inference Providers
  with a free token). Automatic fallback to Gemini when reachable.
- **Grounded chat** in the active workspace source, and multi-document chat across several library documents.
- **Quiz & Assessment Studio** — MCQ, short-answer and long-answer generation with difficulty (including
  adaptive next-step difficulty), answer keys, explanations, automatic grading, optional AI review of written
  answers, attempt feedback and a persistent question bank with practice sets.
- **Document Intelligence / Library** — upload PDF, DOCX, PPTX, TXT, MD, CSV, HTML and images (OCR when Tesseract
  is available). Sifra compresses uploads, extracts text, writes an automatic summary and key points, organises
  by subject and class, searches inside documents, and lets you chat across multiple documents.
- **Mind Map & Concept Studio** — radial mind maps, ordered flowcharts with Mermaid source, related-concept chips,
  and Markdown/JSON export. Works offline from the source; Gemini makes richer outlines when connected.
- **Custom command studio** for reusable, editable custom artifacts.
- **Export** approved material as Markdown, TXT, JSON, PDF or DOCX.

## Run

```bash
pip install -r requirements.txt
cp .streamlit/secrets.toml.example .streamlit/secrets.toml   # add Gemini keys (or use .env)
streamlit run app.py
```

Open the app: the landing page appears first. Choose **Open Sifra workspace** or any launch link with
`?page=workspace`. Docker Compose (recommended for a server, with a persistent inbox/cache volume):

```bash
cp .env.example .env        # add GEMINI_API_KEYS=key1,key2,key3,key4,key5
mkdir -p data/sifra_inbox data/sifra_cache
docker compose up -d --build
```

Or plain Docker:

```bash
docker build -t sifra . && docker run -p 8501:8501 --env-file .env sifra
```

**Deployment and domains:** see **[DEPLOYMENT.md](DEPLOYMENT.md)** for exact steps to deploy on Oracle Cloud
Always Free with Docker + Caddy, use a free DuckDNS subdomain, connect your own domain such as
`sifra.ir-ideate.com`, use Streamlit Community Cloud, or expose a local PC through Cloudflare Tunnel.

`ffmpeg` enables audio preview/waveforms, video-audio extraction and splitting. OCR extras are installed from
`requirements.txt` (`pytesseract`, `pdf2image`, `pillow`, `python-pptx`) plus the system binaries listed in
`packages.txt` / the Dockerfile (Tesseract OCR and Poppler). Without them, audio and document workflows still
work; image and scanned-PDF OCR report a clear message.

## AI providers

- **Google Gemini** — required for source cleanup, learning material generation, quiz generation, AI summaries
  and transcription. The sidebar provider panel lists Gemini models only; the chosen model is used first and
  the remaining Gemini models act as automatic fallbacks.
- **Multi-key Gemini rotation** — add **5 or more keys** and Sifra rotates them automatically across every
  operation: chat, cleanup, notes, summaries, flashcards, quizzes, assessments, mind maps, document summaries,
  quiz grading and parallel transcription chunks. All threads and Streamlit reruns share one thread-safe key
  pool per key set. A key that hits a quota/rate limit is benched for its cooldown (using Gemini's suggested
  retry delay when present) and the request immediately moves to the next key; invalid/auth keys are benched
  for longer; transient server errors do not poison keys. If every key is briefly quota-cooling, Sifra waits
  for the nearest recovery within a bounded budget before reporting a friendly message. Supported settings:

  ```dotenv
  # One list (commas, semicolons or newlines), or a TOML list in secrets.toml:
  GEMINI_API_KEYS=AIza...key1,AIza...key2,AIza...key3,AIza...key4,AIza...key5

  # Or individual names: GEMINI_API_KEY, GEMINI_API_KEY_1 ... GEMINI_API_KEY_50,
  # legacy GEMINI_API_KEY_2 and GEMINI_API_KEY_FALLBACK.
  ```

  `GEMINI_MODELS`, `GEMINI_TRANSCRIPTION_MODELS`, `TRANSCRIBE_TIMEOUT_S`, `MAX_AUDIO_MB` and
  `MEDIA_INBOX_DIR` are read from the environment or Streamlit secrets. The Providers panel shows how many
  keys are active, how many are ready and any cooldown countdown, without exposing key values or internal
  setting names. Keys stay in the environment/secrets and are never written to logs.
- **Free open-source chat (optional)** — the AI Assistant can run on a free local model so teachers can chat
  without a paid key. Ollama is auto-detected at `http://localhost:11434/v1`:

```bash
ollama serve
ollama pull llama3.2
```

  Any OpenAI-compatible endpoint works via `LOCAL_LLM_BASE_URL`, `LOCAL_LLM_MODEL` (or `OLLAMA_MODEL`) and
  `LOCAL_LLM_API_KEY`. For Hugging Face Inference Providers with a free token, set `HF_TOKEN` or provide the
  endpoint and model explicitly. `SIFRA_CHAT_BACKEND` can be `auto` (default), `local` or `gemini`. In `auto`
  mode Sifra prefers a reachable local endpoint, otherwise uses Gemini, and falls back to Gemini automatically
  if the local endpoint fails before its first token. If neither is available the assistant explains how to
  connect one.

Streamlit secrets can carry the same values (see `.streamlit/secrets.toml.example`).

## Large uploads and worst-case 3-hour video

- Upload limits default to **102,400 MB (100 GiB)** in both the app and `.streamlit/config.toml`
  (`server.maxUploadSize = 102400`), adjustable down with `MAX_AUDIO_MB`. Uploaded library documents accept
  up to 512 MB, PDFs up to 600 pages, and plain-text source documents up to 5 MB.
- Videos are never sent whole to Gemini. FFmpeg extracts a **mono 16 kHz 32 kbps MP3** speech track; a 3-hour
  lecture becomes roughly **43 MB** of speech audio. Audio is split into **4-minute chunks with a 2-second
  overlap** (~45 chunks for 3 hours), transcribed in parallel with up to 4 workers using the rotating key pool,
  and stitched in order. Chunks have a 90-second timeout and up to 3 attempts.
- Browser uploads pass through Streamlit first, which buffers the request in RAM. For multi-GB files use the
  **server inbox**: copy the recording into `sifra_inbox/` (or `MEDIA_INBOX_DIR`, mounted at
  `/data/sifra_inbox` in Docker Compose) and pick it under **Voice-to-Text → Server inbox recording**. The
  original is processed in place from disk, so a 10–100 GB file never needs to fit in browser or app memory.
  Inbox lookups are confined to that folder (no absolute paths or `..` traversal) and only audio/video types
  are listed.
- Give the host enough disk for the source recording plus the small speech MP3/chunks. Oracle Cloud Always
  Free's 200 GB storage is enough for worst-case lecture videos; see [DEPLOYMENT.md](DEPLOYMENT.md) for sizing,
  security and lowest-cost hosting. This local-extraction + Gemini-audio-chunk design avoids uploading large
  video files to any paid storage or AI service.

## Flow

```text
Landing page → Learning workspace
  source (text / URL / PDF / text doc / Office / CSV / HTML / image)
    → optional AI cleanup (URL & text documents)
    → Original / AI-Cleaned review + teacher edits
    → Save & Approve source
    → independently generate Notes / Summary / Flashcards / Quizzes
    → save, approve and export

Dashboard prompt bar → AI Assistant (source + attached library docs)
Dashboard feature cards → AI Assistant · Quiz & Assessment · Document Library · Mind Map Studio
```

- Saving or editing the source never regenerates the four outputs; it only flags existing material as out of date
  so specific views can be regenerated when you choose.
- Hand-edited views are preserved and never overwritten by source saves.
- The source is always the latest teacher-approved version; generation buttons stay locked until approval.

## Storage & privacy

- Generated drafts, saved transcripts, chat threads, saved prompts and the document library are cached locally
  under `.sifra_cache/` (or `SIFRA_CACHE_DIR`) for 7 days (configurable with `SIFRA_CACHE=0` to disable).
  Because this cache is shared by everyone using one deployed app, protect a public deployment with basic auth
  or Cloudflare Access as described in [DEPLOYMENT.md](DEPLOYMENT.md).
- API keys stay in the environment or `.streamlit/secrets.toml`; the UI never displays internal setting names.
- Deletes remove local records only; exported files and anything you have downloaded stay on your machine.
- The server media inbox (`sifra_inbox/` or `MEDIA_INBOX_DIR`) is ignored by Git and Docker builds; place only
  recordings you intend to process there.

## Tests

```bash
python -m pytest tests -q
```

Headless Streamlit tests (`tests/test_app.py`) cover the source → approve → generate → export workflow, voice,
chat, custom commands and the new pages. Pure-Python tests cover compression, document extraction, assessment
grading and banks, mind maps, the local LLM client, the landing page and slash-command filtering.

## Contact

IR Ideate OPC Pvt Ltd  
H4, Madhuban CHS, Gyan Vikas Road, Sector 22,  
Koparkhairane, Navi Mumbai - 400709  
CIN: U85500MH2023OPC415822  
karthik@ir-ideate.com  |  www.ir-ideate.com |  support@ir-ideate.com  
Contact Numbers: +91 98864 50621 / +91 89042 99849
