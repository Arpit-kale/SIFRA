"""Gemini engine: key + model failover, retry with backoff, parallel generation.

Everything here is Streamlit-free so it can run inside worker threads. All vendor calls go
through the provider adapter layer in ``sifra.providers``.
"""
from __future__ import annotations

import logging
import random
import re
import shutil
import tempfile
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from typing import Callable, Iterator, Sequence

from google import genai
from google.genai import types

from .audio import convert_to_speech_mp3, ffmpeg_exe, split_audio_chunks
from .config import (
    CLEANUP_CHUNK_CHARS,
    CLEANUP_MAX_CHUNKS,
    DEFAULT_TRANSCRIBE_TIMEOUT_S,
    MAX_TOKENS,
    NOT_CONNECTED_MESSAGE,
    TRANSCRIBE_CHUNK_OVERLAP_S,
    TRANSCRIBE_CHUNK_RETRIES,
    TRANSCRIBE_CHUNK_SECONDS,
    TRANSCRIBE_MAX_WORKERS,
    get_transcription_timeout_s,
)
from .prompts import (
    CHAT_SYSTEM_PROMPT,
    SECTION_PROMPTS,
    SIFRA_PERSONA,
    SOURCE_CLEANUP_FORMAT,
    SOURCE_CLEANUP_PROMPT,
    TRANSCRIPT_FORMAT,
    TRANSCRIPT_PROMPT,
)
from .keypool import KeyPool, get_key_pool
from .providers import (
    ProviderAdapter,
    ProviderError,
    build_provider,
    classify_provider_error,
    is_transient_error,
)
from .textutils import (
    chunk_text,
    clean_extracted_text,
    clean_markdown,
    quiz_answer_distribution,
    shuffle_quiz_options,
)

logger = logging.getLogger("sifra.ai")

MAX_PARALLEL_PARTS = TRANSCRIBE_MAX_WORKERS   # max 4 transcription workers
POLL_INTERVAL_S = 0.5
RETRIES_PER_MODEL = 2
# When every key is cooling down after a quota error, wait up to this many seconds for the
# nearest key to recover before surfacing an error. Multiple keys/workers rarely hit this.
KEY_POOL_MAX_WAIT_S = 120.0
FILE_READY_TIMEOUT_S = DEFAULT_TRANSCRIBE_TIMEOUT_S
TRANSCRIBE_HTTP_TIMEOUT_MS = int(FILE_READY_TIMEOUT_S * 1000)
# Backwards-compatible alias: chunks are 4 minutes (240 s) with a 2 s overlap.
SEGMENT_SECONDS = TRANSCRIBE_CHUNK_SECONDS


class SifraError(Exception):
    """Error carrying a teacher-friendly message."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


FRIENDLY = {
    "NOT_CONFIGURED": NOT_CONNECTED_MESSAGE,
    "AUDIO_UNREADABLE": "This recording could not be read. Try a different MP3, WAV, "
                        "M4A or AAC file.",
    "AUDIO_TIMEOUT": "A recording section took too long to process after automatic retries. "
                     "Check your connection and try again, or split very long recordings "
                     "into shorter files.",
    "TRANSCRIBE_FAILED": "A recording section could not be transcribed after automatic "
                         "retries. Please try again, or try a shorter or clearer recording.",
    "EMPTY_RESPONSE": "Sifra returned an empty draft. Please try again.",
    "KEY_QUOTA": "All Gemini keys are temporarily busy or rate-limited. Sifra rotates keys "
                 "automatically; please try again in about a minute.",
    "KEY_AUTH": "Google Gemini could not authenticate the workspace keys. Ask your workspace "
                "administrator to update the Gemini keys in the deployment settings, then refresh.",
    "GENERIC": "Sifra could not finish that request. Please try again.",
}


def friendly_error(exc: BaseException) -> str:
    if isinstance(exc, SifraError):
        return exc.message
    if isinstance(exc, ProviderError):
        return exc.message
    text = str(exc).lower()
    if any(t in text for t in ("connection", "timed out", "timeout", "network")):
        return "Sifra could not reach the model service. Check your connection and try again."
    kind = classify_provider_error(exc)[0]
    if kind == "quota":
        return FRIENDLY["KEY_QUOTA"]
    if kind == "auth":
        return FRIENDLY["KEY_AUTH"]
    return FRIENDLY["GENERIC"]


@dataclass
class EngineConfig:
    api_keys: Sequence[str]
    models: Sequence[str]
    transcription_provider: str = "gemini"
    transcription_models: Sequence[str] | None = None
    provider: str = "gemini"


@dataclass
class CleanupResult:
    """Outcome of AI-assisted source cleanup. Raw source text is always kept by the caller."""

    text: str
    used_ai: bool
    warning: str = ""


def merge_transcript_parts(parts: Sequence[str], max_overlap_words: int = 40) -> str:
    """Stitch ordered chunk transcripts, removing the repeated words from the 2 s overlap.

    Chunks were split with a small overlap so words at the boundary are never dropped. That
    means the end of section N and the start of section N+1 can contain the same phrase; this
    removes the duplicate suffix/prefix (up to ``max_overlap_words`` words) before joining.
    """
    def norm(word: str) -> str:
        return re.sub(r"^[^\w]+|[^\w]+$", "", word.lower())

    merged = ""
    for raw in parts:
        part = (raw or "").strip()
        if not part:
            continue
        if not merged:
            merged = part
            continue
        merged_words = merged.split()
        part_words = part.split()
        limit = min(int(max_overlap_words), len(merged_words), len(part_words))
        overlap = 0
        for k in range(limit, 0, -1):
            tail = [norm(w) for w in merged_words[-k:]]
            head = [norm(w) for w in part_words[:k]]
            if any(head) and tail == head:
                overlap = k
                break
        remainder = " ".join(part_words[overlap:]).strip()
        if remainder:
            merged = merged.rstrip() + "\n\n" + remainder
    return merged.strip()


class SifraEngine:
    def __init__(self, config: EngineConfig):
        self.keys = list(dict.fromkeys(
            str(key).strip() for key in config.api_keys if str(key).strip()
        ))
        self.models = list(config.models)
        self.provider_name = (getattr(config, "provider", "") or "gemini").lower()
        self.transcription_provider = (config.transcription_provider or "gemini").lower()
        t_models = list(getattr(config, "transcription_models", None) or [])
        self.transcription_models = t_models or list(self.models)
        # Shared process-wide pool so cooldowns survive Streamlit reruns and coordinate threads.
        self._key_pool: KeyPool = get_key_pool(self.keys)

    # ------------------------------------------------------------------ plumbing
    @property
    def transcription_configured(self) -> bool:
        return bool(self.keys)

    @property
    def generation_configured(self) -> bool:
        return bool(self.keys)

    @property
    def configured(self) -> bool:
        return self.generation_configured

    @staticmethod
    def _client(key: str, timeout_ms: int) -> genai.Client:
        # System instructions need the v1beta API.
        return genai.Client(
            api_key=key,
            http_options=types.HttpOptions(api_version="v1beta", timeout=timeout_ms),
        )

    def _as_provider(self, client_or_provider) -> ProviderAdapter:
        if isinstance(client_or_provider, ProviderAdapter):
            return client_or_provider
        return build_provider(self.provider_name, client_or_provider)

    def _with_key(self, op: Callable[[ProviderAdapter], str | dict], timeout_ms: int = 120_000):
        """Run ``op`` across the rotating key pool; the first success wins.

        Keys are picked round-robin. Quota/rate-limit failures bench that key for its
        cooldown and immediately move to the next key; invalid keys are benched for longer.
        If every key is briefly cooling from quota, wait for the nearest recovery (bounded)
        and retry rather than failing the bulk job.
        """
        if not self.keys:
            raise SifraError("NOT_CONFIGURED", FRIENDLY["NOT_CONFIGURED"])
        pool = self._key_pool
        last: BaseException | None = None
        budget = max(0.0, float(KEY_POOL_MAX_WAIT_S))
        attempted: set[str] = set()
        while True:
            key = pool.next_key(exclude=attempted)
            if key is not None:
                attempted.add(key)
                try:
                    provider = build_provider(self.provider_name, self._client(key, timeout_ms))
                    result = op(provider)
                    pool.mark_success(key)
                    return result
                except SifraError as exc:
                    if exc.code in {"AUDIO_UNREADABLE"}:
                        raise
                    pool.mark_failure(key, exc)
                    last = exc
                except ProviderError as exc:
                    if exc.code == "AUDIO_UNREADABLE":
                        raise SifraError("AUDIO_UNREADABLE", exc.message) from exc
                    pool.mark_failure(key, exc)
                    last = exc
                except Exception as exc:  # noqa: BLE001 - classified by the key pool
                    pool.mark_failure(key, exc)
                    last = exc
                continue
            wait_s = pool.recoverable_wait()
            if wait_s is not None and wait_s <= budget:
                logger.info("All Gemini keys are cooling down; waiting %.1fs for quota reset.", wait_s)
                time.sleep(wait_s)
                budget -= wait_s
                attempted.clear()
                continue
            break
        if last is None:
            last = SifraError("EMPTY_RESPONSE", FRIENDLY["EMPTY_RESPONSE"])
        raise last

    def _generate(
        self, client, contents, max_tokens: int, temperature: float = 0.2
    ) -> str:
        """Model fallback chain + exponential backoff with jitter on transient errors."""
        provider = self._as_provider(client)
        last: BaseException | None = None
        for model in self.models:
            for attempt in range(RETRIES_PER_MODEL):
                try:
                    text = provider.generate(
                        model,
                        contents,
                        system_instruction=SIFRA_PERSONA,
                        max_tokens=max_tokens,
                        temperature=temperature,
                    )
                    if text:
                        return text
                    last = SifraError("EMPTY_RESPONSE", FRIENDLY["EMPTY_RESPONSE"])
                    break  # empty -> try next model rather than retrying
                except Exception as exc:  # noqa: BLE001 - classified below
                    last = exc
                    # Quota/auth failures belong to this key: let _with_key rotate immediately
                    # instead of burning retries and every model on the same exhausted key.
                    if classify_provider_error(exc)[0] in {"quota", "auth"}:
                        raise
                    if not is_transient_error(exc):
                        break
                    if attempt + 1 < RETRIES_PER_MODEL:
                        time.sleep(min(8.0, (2 ** attempt) + random.random()))
        if last is None:
            last = SifraError("EMPTY_RESPONSE", FRIENDLY["EMPTY_RESPONSE"])
        raise last

    # ------------------------------------------------------------------ audio
    def _transcribe_file(
        self,
        client,
        path: str,
        mime_type: str,
        display_name: str,
        note: str,
        timeout_s: float | None = None,
    ) -> str:
        """Upload one chunk, transcribe it with the fastest available Flash model, clean up.

        The whole model fallback for this chunk shares one ``timeout_s`` deadline (90 s by
        default). Each model gets only the time that remains, so a slow first model cannot
        multiply the per-chunk budget.
        """
        provider = self._as_provider(client)
        budget = float(timeout_s or FILE_READY_TIMEOUT_S)
        deadline = time.monotonic() + max(0.05, budget)
        prompt = f"{TRANSCRIPT_PROMPT}{note}\n\n{TRANSCRIPT_FORMAT}"
        last: BaseException | None = None
        for model in self.transcription_models:
            remaining = deadline - time.monotonic()
            if remaining <= 0.05:
                last = SifraError("AUDIO_TIMEOUT", FRIENDLY["AUDIO_TIMEOUT"])
                break
            try:
                text = provider.upload_and_transcribe(
                    model,
                    path,
                    mime_type=mime_type,
                    display_name=display_name or "recording",
                    prompt=prompt,
                    system_instruction=SIFRA_PERSONA,
                    max_tokens=MAX_TOKENS["transcript"],
                    timeout_s=remaining,
                )
                if text:
                    return text
                last = SifraError("EMPTY_RESPONSE", FRIENDLY["EMPTY_RESPONSE"])
            except ProviderError as exc:
                if exc.code == "AUDIO_UNREADABLE":
                    raise SifraError("AUDIO_UNREADABLE", exc.message) from exc
                if classify_provider_error(exc)[0] in {"quota", "auth"}:
                    raise
                last = exc
                if exc.code == "AUDIO_TIMEOUT":
                    break
            except Exception as exc:  # noqa: BLE001 - try the next model/key
                # Quota/auth belongs to this key: _with_key benches it and rotates immediately.
                if classify_provider_error(exc)[0] in {"quota", "auth"}:
                    raise
                last = exc
        if last is None:
            last = SifraError("TRANSCRIBE_FAILED", FRIENDLY["TRANSCRIBE_FAILED"])
        raise last

    @staticmethod
    def _chunk_failure(exc: BaseException | None, chunk_no: int, total: int,
                       attempts: int) -> SifraError:
        label = f"Section {chunk_no} of {total}" if total > 1 else "The recording"
        if isinstance(exc, SifraError) and exc.code == "AUDIO_UNREADABLE":
            return exc
        msg = (getattr(exc, "message", "") or str(exc) or "").lower()
        code = getattr(exc, "code", "")
        timed_out = code == "AUDIO_TIMEOUT" or any(
            t in msg for t in ("timeout", "timed out", "deadline")
        )
        if timed_out:
            return SifraError(
                "AUDIO_TIMEOUT",
                f"{label} took too long to process after {attempts} attempt"
                f"{'s' if attempts != 1 else ''}. Check your connection and try again.",
            )
        return SifraError(
            "TRANSCRIBE_FAILED",
            f"{label} could not be transcribed after {attempts} attempt"
            f"{'s' if attempts != 1 else ''}. Please retry; if it keeps failing, try a shorter or "
            "clearer recording.",
        )

    def _transcribe_chunk(self, path: str, mime_type: str, display_name: str, note: str,
                          index: int, total: int, timeout_s: float) -> str:
        """One chunk: 90 s timeout per attempt, up to 3 attempts with exponential backoff."""
        attempts = max(1, int(TRANSCRIBE_CHUNK_RETRIES))
        last: BaseException | None = None
        for attempt in range(1, attempts + 1):
            deadline = time.monotonic() + timeout_s
            try:
                def op(provider):
                    remaining = deadline - time.monotonic()
                    if remaining <= 0.05:
                        raise SifraError("AUDIO_TIMEOUT", FRIENDLY["AUDIO_TIMEOUT"])
                    text = self._transcribe_file(
                        provider, path, mime_type, display_name, note, timeout_s=remaining
                    )
                    if time.monotonic() > deadline:
                        raise SifraError("AUDIO_TIMEOUT", FRIENDLY["AUDIO_TIMEOUT"])
                    return text

                return self._with_key(op, timeout_ms=max(1000, int(timeout_s * 1000)))
            except SifraError as exc:
                if exc.code == "AUDIO_UNREADABLE":
                    raise
                last = exc
            except Exception as exc:  # noqa: BLE001 - retried with backoff
                last = exc
            if attempt < attempts:
                time.sleep(min(8.0, float(2 ** (attempt - 1))) + random.random() * 0.25)
        raise self._chunk_failure(last, index + 1, total, attempts)

    def transcribe(self, path: str, mime_type: str, display_name: str, suffix: str = "",
                   duration: float | None = None, progress: dict | None = None,
                   timeout_s: float | None = None) -> str:
        """Fast, reliable Voice-to-Text pipeline.

        1. FFmpeg converts the recording to mono 16 kHz 32 kbps MP3 (speech grade, small upload).
        2. Recordings longer than 4 minutes are split into ordered 4-minute chunks with a
           2-second overlap so words at boundaries are never dropped.
        3. Chunks are transcribed in parallel (at most 4 workers) using the fastest Gemini
           Flash model, each with its own 90-second timeout and up to 3 exponential-backoff
           retries.
        4. Chunk transcripts are stitched back in order and the overlap is de-duplicated.

        ``progress`` receives real-time stage updates: converting -> splitting -> transcribing
        (done/total) -> stitching -> done. ``timeout_s`` overrides the per-chunk timeout.
        """
        per_chunk = float(timeout_s or get_transcription_timeout_s())
        workdir = tempfile.mkdtemp(prefix="sifra_tr_")
        lock = threading.Lock()

        def set_progress(**values) -> None:
            if progress is not None:
                with lock:
                    progress.update(values)

        try:
            set_progress(stage="converting", done=0, total=1, chunk=0)
            speech_path, converted, speech_duration = convert_to_speech_mp3(path, workdir, duration)
            speech_mime = "audio/mpeg" if converted else mime_type

            set_progress(stage="splitting", done=0, total=1, chunk=0)
            chunk_paths = split_audio_chunks(
                speech_path,
                workdir,
                speech_duration,
                chunk_seconds=TRANSCRIBE_CHUNK_SECONDS,
                overlap_s=TRANSCRIBE_CHUNK_OVERLAP_S,
            )
            total = max(1, len(chunk_paths))
            set_progress(stage="transcribing", done=0, total=total, chunk=1)

            def one(i: int) -> str:
                note = (
                    f"\n\nThis audio is section {i + 1} of {total} of one continuous recording. "
                    "Transcribe only what is in this section; do not add headings or labels."
                    if total > 1 else ""
                )
                text = self._transcribe_chunk(
                    chunk_paths[i], speech_mime, display_name, note, i, total, per_chunk
                )
                with lock:
                    if progress is not None:
                        progress["done"] = int(progress.get("done", 0)) + 1
                        progress["chunk"] = min(total, int(progress["done"]) + 1)
                return text

            if total == 1:
                parts = [one(0)]
            else:
                workers = max(1, min(MAX_PARALLEL_PARTS, total))
                with ThreadPoolExecutor(max_workers=workers) as pool:
                    parts = list(pool.map(one, range(total)))

            set_progress(stage="stitching", total=total)
            if total == 1:
                merged = (parts[0] if parts else "").strip()
            else:
                merged = merge_transcript_parts(parts)
            set_progress(stage="done", done=total, total=total)
            return merged
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

    # ------------------------------------------------------------------ source cleanup
    def clean_source(self, text: str, on_progress: Callable[[int, int], None] | None = None) -> CleanupResult:
        """AI-assisted cleanup of extracted source text, grounded in the original.

        Deterministic cleanup (`clean_extracted_text`) always runs first. When Gemini is
        configured, long text is split into ordered chunks and each chunk is cleaned with a
        strict fidelity prompt. If AI cleanup fails or returns suspiciously short text for a
        chunk, the locally cleaned original for that chunk is kept and a warning is returned so
        the caller can show it. Raw source text is never discarded by this method.
        """
        base = clean_extracted_text(text)
        if not base:
            return CleanupResult("", False, "No readable text to clean.")
        if len(base) < 40:
            return CleanupResult(base, False, "")
        if not self.generation_configured:
            return CleanupResult(
                base, False,
                "AI cleanup was skipped because Google Gemini is not connected yet. "
                "Local text cleanup was applied.",
            )
        chunks = chunk_text(base, CLEANUP_CHUNK_CHARS)
        to_clean = chunks[:CLEANUP_MAX_CHUNKS]
        overflow = chunks[CLEANUP_MAX_CHUNKS:]
        cleaned_parts: list[str] = []
        used_ai = False
        warnings: list[str] = []
        if overflow:
            warnings.append(
                f"Long source: AI cleanup covered the first {CLEANUP_MAX_CHUNKS} sections; "
                "the remaining text was kept with local cleanup only."
            )
        for idx, chunk in enumerate(to_clean):
            if on_progress is not None:
                on_progress(idx + 1, len(to_clean))
            prompt = f"{SOURCE_CLEANUP_PROMPT}\n\nText:\n{chunk}\n\n{SOURCE_CLEANUP_FORMAT}"
            try:
                out = self._with_key(
                    lambda c: self._generate(c, prompt, MAX_TOKENS["cleanup"], temperature=0.0)
                )
                out = clean_markdown(out)
                if len(out) < max(40, int(len(chunk) * 0.5)):
                    warnings.append(
                        "AI cleanup returned unusually short text for one section; the locally "
                        "cleaned original was kept for that section."
                    )
                    cleaned_parts.append(chunk)
                else:
                    cleaned_parts.append(out)
                    used_ai = True
            except Exception as exc:  # noqa: BLE001 - surfaced as a warning, source is kept
                warnings.append(
                    f"AI cleanup failed ({friendly_error(exc)}). The locally cleaned text was kept "
                    "for the remaining sections."
                )
                cleaned_parts.extend(to_clean[idx:])
                break
        if overflow:
            cleaned_parts.extend(overflow)
        result = clean_extracted_text("\n\n".join(part.strip() for part in cleaned_parts if part.strip()))
        return CleanupResult(result, used_ai, " ".join(dict.fromkeys(warnings)))

    # ------------------------------------------------------------------ text sections
    def generate_section(self, section: str, transcript: str, notes: str | None = None) -> str:
        """`notes` = teacher-edited notes; when given they take precedence over the transcript."""
        prompt, fmt = SECTION_PROMPTS[section]
        extra = ""
        if notes and notes.strip():
            extra = ("\n\nTeacher-edited lecture notes (authoritative; where they differ from the "
                     f"transcript, follow the notes):\n{notes}")
        payload = f"{prompt}\n\nTeacher-approved lecture source:\n{transcript}{extra}\n\n{fmt}"
        out = self._with_key(lambda c: self._generate(c, payload, MAX_TOKENS[section]))
        if section == "quizzes":
            # Programmatic answer-position randomization (never rely on the LLM prompt alone).
            out = shuffle_quiz_options(clean_markdown(out))
            logger.info("Quiz answer-position distribution: %s", quiz_answer_distribution(out))
        return out

    def chat(self, messages: list[dict[str, str]], context: str) -> str:
        """Answer a teacher chat turn grounded in the canonical transcript and materials."""
        system_prompt = f"{CHAT_SYSTEM_PROMPT}\n\n{context}" if context else CHAT_SYSTEM_PROMPT

        formatted = [
            types.Content(
                role="model" if m.get("role") == "assistant" else "user",
                parts=[types.Part.from_text(text=m.get("content", ""))],
            )
            for m in messages
        ]

        def _op(client) -> str:
            provider = self._as_provider(client)
            last: BaseException | None = None
            for model in self.models:
                for attempt in range(RETRIES_PER_MODEL):
                    try:
                        text = provider.generate(
                            model,
                            formatted,
                            system_instruction=system_prompt,
                            max_tokens=MAX_TOKENS["chat"],
                            temperature=0.3,
                        )
                        if text:
                            return text
                        last = SifraError("EMPTY_RESPONSE", FRIENDLY["EMPTY_RESPONSE"])
                        break
                    except Exception as exc:  # noqa: BLE001 - classified below
                        last = exc
                        if classify_provider_error(exc)[0] in {"quota", "auth"}:
                            raise
                        if not is_transient_error(exc):
                            break
                        if attempt + 1 < RETRIES_PER_MODEL:
                            time.sleep(min(8.0, (2 ** attempt) + random.random()))
            if last is None:
                last = SifraError("EMPTY_RESPONSE", FRIENDLY["EMPTY_RESPONSE"])
            raise last

        return self._with_key(_op)

    # ------------------------------------------------------------------ conversational streaming
    def stream_chat(self, messages: list[dict[str, str]], context: str) -> Iterator[str]:
        """Yield the assistant reply token-by-token for a ChatGPT-like chat experience.

        Tests and the mock runner replace ``chat`` on the class; in that case we stream the
        patched chat result in one piece so the existing deterministic harness still works.
        """
        if type(self).chat is not _CHAT_ORIGINAL:
            yield self.chat(messages, context)
            return

        system_prompt = f"{CHAT_SYSTEM_PROMPT}\n\n{context}" if context else CHAT_SYSTEM_PROMPT
        formatted = [
            types.Content(
                role="model" if m.get("role") == "assistant" else "user",
                parts=[types.Part.from_text(text=m.get("content", ""))],
            )
            for m in messages
        ]
        if not self.keys:
            raise SifraError("NOT_CONFIGURED", FRIENDLY["NOT_CONFIGURED"])

        pool = self._key_pool
        last: BaseException | None = None
        budget = max(0.0, float(KEY_POOL_MAX_WAIT_S))
        attempted: set[str] = set()
        while True:
            key = pool.next_key(exclude=attempted)
            if key is None:
                wait_s = pool.recoverable_wait()
                if wait_s is not None and wait_s <= budget:
                    logger.info("All Gemini keys are cooling down; waiting %.1fs for quota reset.", wait_s)
                    time.sleep(wait_s)
                    budget -= wait_s
                    attempted.clear()
                    continue
                break
            attempted.add(key)
            key_failed = False
            provider = build_provider(self.provider_name, self._client(key, 300_000))
            for model in self.models:
                for attempt in range(RETRIES_PER_MODEL):
                    produced = False
                    try:
                        for text in provider.stream(
                            model,
                            formatted,
                            system_instruction=system_prompt,
                            max_tokens=MAX_TOKENS["chat"],
                            temperature=0.3,
                        ):
                            produced = True
                            yield text
                        if produced:
                            pool.mark_success(key)
                            return
                        last = SifraError("EMPTY_RESPONSE", FRIENDLY["EMPTY_RESPONSE"])
                        break
                    except Exception as exc:  # noqa: BLE001 - surfaced after all fallbacks
                        last = exc
                        if produced:
                            # Text was already streamed to the teacher: retrying another model
                            # would duplicate the partial reply, so surface the error instead.
                            pool.mark_failure(key, exc)
                            raise
                        kind = classify_provider_error(exc)[0]
                        if kind in {"quota", "auth"} or not is_transient_error(exc):
                            pool.mark_failure(key, exc)
                            key_failed = True
                            break
                        if attempt + 1 < RETRIES_PER_MODEL:
                            time.sleep(min(8.0, (2 ** attempt) + random.random()))
                if key_failed:
                    break
        if last is None:
            last = SifraError("EMPTY_RESPONSE", FRIENDLY["EMPTY_RESPONSE"])
        raise last

    def generate_sections(
        self,
        jobs: dict[str, tuple[str, str | None]],
        on_done: Callable[[str], None] | None = None,
        poll: Callable[[], None] | None = None,
    ) -> dict[str, str]:
        """Run {section: (transcript, notes_or_None)} in parallel. `poll` is called ~2x/sec from the
        caller's thread so the UI can tick; `on_done(section)` fires as each lands."""
        results: dict[str, str] = {}
        if not jobs:
            return results
        with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
            futures: dict[str, Future] = {
                s: pool.submit(self.generate_section, s, t, n) for s, (t, n) in jobs.items()
            }
            pending = set(jobs)
            while pending:
                for s in list(pending):
                    if futures[s].done():
                        results[s] = futures[s].result()  # raises on failure
                        pending.discard(s)
                        if on_done:
                            on_done(s)
                if pending:
                    if poll:
                        poll()
                    time.sleep(0.4)
        return results

    def generate_materials(self, transcript: str, on_done=None, poll=None) -> dict[str, str]:
        return self.generate_sections(
            {s: (transcript, None) for s in ("notes", "summary", "flashcards", "quizzes")},
            on_done=on_done, poll=poll,
        )


# Sentinel used to detect chat monkeypatches in tests / the mock runner.
_CHAT_ORIGINAL = SifraEngine.chat


# ---------------------------------------------------------------------- ffmpeg helpers
def have_ffmpeg() -> bool:
    return ffmpeg_exe() is not None


def prepare_segments(path: str, workdir: str, duration: float | None) -> list[tuple[str, str | None]]:
    """Backwards-compatible helper: [(chunk_file, mime)] from the speech MP3 conversion.

    The full pipeline lives in ``SifraEngine.transcribe``; this wrapper is handy for tests
    and diagnostics.
    """
    speech_path, converted, speech_duration = convert_to_speech_mp3(path, workdir, duration)
    chunks = split_audio_chunks(
        speech_path, workdir, speech_duration,
        chunk_seconds=TRANSCRIBE_CHUNK_SECONDS, overlap_s=TRANSCRIBE_CHUNK_OVERLAP_S,
    )
    mime = "audio/mpeg" if converted or len(chunks) > 1 else None
    return [(p, mime) for p in chunks]
