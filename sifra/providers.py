"""Provider adapters: one clean seam between Sifra's app logic and the AI vendor.

The rest of the app only talks to ``SifraEngine``. Each provider implements
``ProviderAdapter`` so a new vendor can be added later by registering another adapter
without rewriting app logic. Google Gemini is the only registered provider today.
"""
from __future__ import annotations

import re
import time
from abc import ABC, abstractmethod
from typing import Iterator

from google.genai import types


class ProviderError(Exception):
    """Provider-level failure carrying a small machine-readable code and safe message."""

    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code
        self.message = message or code


TRANSIENT_ERROR_MARKERS = (
    "429", "500", "502", "503", "504", "unavailable", "overloaded", "deadline",
    "timeout", "timed out", "reset", "temporarily",
)


def is_transient_error(exc: BaseException) -> bool:
    """True when retrying the same call with backoff is worthwhile."""
    if isinstance(exc, ProviderError):
        return exc.code in {"TRANSIENT", "RATE_LIMITED", "TIMEOUT", "EMPTY_RESPONSE"}
    msg = str(exc).lower()
    if any(token in msg for token in TRANSIENT_ERROR_MARKERS):
        return True
    return isinstance(exc, (TimeoutError, ConnectionError))


# ------------------------------------------------------------------ key-rotation error classes
QUOTA_COOLDOWN_S = 65.0
AUTH_COOLDOWN_S = 3600.0

_QUOTA_MARKERS = (
    "429", "resource_exhausted", "resource exhausted", "rate limit", "rate_limit",
    "ratelimit", "too many requests", "quota", "exceeded your current quota",
    "requests_per_minute", "requests per minute", "free_tier", "free tier",
)
_AUTH_MARKERS = (
    "api_key_invalid", "api key not valid", "api key invalid", "invalid api key",
    "api key expired", "invalid_api_key", "unauthenticated", "unauthorized",
    "permission_denied", "permission denied", "forbidden", "401", "403",
    "billing", "service disabled", "api is not enabled",
)
_SERVER_MARKERS = (
    "500", "502", "503", "504", "unavailable", "overloaded", "deadline",
    "timeout", "timed out", "connection reset", "connection aborted", "temporarily",
)
_RETRY_DELAY_RE = re.compile(
    r"(?:retry[_ ]?delay|retry[_ ]?after|retry in|retry after)['\"]?\s*[:=]?\s*['\"]?"
    r"(\d+(?:\.\d+)?)\s*(?:ms|s)?",
    re.IGNORECASE,
)


def _error_blob(exc: BaseException) -> str:
    """Compact error text for classification. Never logged or shown to users."""
    parts = [type(exc).__name__, str(exc)]
    if isinstance(exc, ProviderError):
        parts.append(str(exc.code))
        parts.append(str(exc.message))
    for attr in ("code", "status", "status_code", "message"):
        value = getattr(exc, attr, None)
        if value is not None:
            parts.append(str(value))
    for attr in ("details", "response_json"):
        value = getattr(exc, attr, None)
        if value is not None:
            try:
                parts.append(str(value)[:4000])
            except Exception:
                pass
    return " ".join(parts).lower()


def _retry_delay_s(blob: str) -> float | None:
    match = _RETRY_DELAY_RE.search(blob)
    if not match:
        return None
    try:
        value = float(match.group(1))
    except ValueError:
        return None
    if "ms" in match.group(0).lower():
        value /= 1000.0
    return value if value > 0 else None


def classify_provider_error(exc: BaseException) -> tuple[str, float]:
    """Classify a provider failure as quota / auth / transient / other.

    The returned number is a suggested per-key cooldown in seconds. Quota errors are
    rate or daily-limit exhaustion (rotate immediately and cool the key down); auth errors
    are invalid/disabled keys (skip for a long time); transient server/network failures
    are retried without benching the key; other client errors do not poison the key.
    """
    if isinstance(exc, ProviderError):
        code = str(exc.code).upper()
        if code == "AUDIO_UNREADABLE":
            return "other", 0.0
        if code == "RATE_LIMITED":
            return "quota", QUOTA_COOLDOWN_S
        if code == "TRANSIENT":
            return "transient", 0.0
        if code == "TIMEOUT":
            return "transient", 0.0
        if code == "EMPTY_RESPONSE":
            return "other", 0.0
    blob = _error_blob(exc)
    if any(marker in blob for marker in _QUOTA_MARKERS):
        delay = _retry_delay_s(blob)
        cooldown = max(5.0, min((delay + 1.0) if delay else QUOTA_COOLDOWN_S, 900.0))
        return "quota", cooldown
    if any(marker in blob for marker in _AUTH_MARKERS):
        return "auth", AUTH_COOLDOWN_S
    if isinstance(exc, (TimeoutError, ConnectionError)) or any(
        marker in blob for marker in _SERVER_MARKERS
    ):
        return "transient", 0.0
    return "other", 0.0


def is_quota_error(exc: BaseException) -> bool:
    return classify_provider_error(exc)[0] == "quota"


def is_auth_error(exc: BaseException) -> bool:
    return classify_provider_error(exc)[0] == "auth"


class ProviderAdapter(ABC):
    """Minimal vendor-neutral interface used by SifraEngine."""

    name: str = "provider"

    @abstractmethod
    def generate(
        self,
        model: str,
        contents,
        *,
        system_instruction: str,
        max_tokens: int,
        temperature: float = 0.2,
    ) -> str:
        """Return one completed text response."""

    @abstractmethod
    def stream(
        self,
        model: str,
        contents,
        *,
        system_instruction: str,
        max_tokens: int,
        temperature: float = 0.3,
    ) -> Iterator[str]:
        """Yield text deltas for a streaming response."""

    @abstractmethod
    def upload_and_transcribe(
        self,
        model: str,
        path: str,
        *,
        mime_type: str,
        display_name: str,
        prompt: str,
        system_instruction: str,
        max_tokens: int,
        timeout_s: float = 90.0,
    ) -> str:
        """Upload one audio segment, transcribe it within ``timeout_s`` and clean it up."""


class GeminiProvider(ProviderAdapter):
    """Google Gemini adapter (google-genai SDK)."""

    name = "gemini"
    poll_interval_s = 0.5

    def __init__(self, client):
        self.client = client

    def generate(
        self,
        model: str,
        contents,
        *,
        system_instruction: str,
        max_tokens: int,
        temperature: float = 0.2,
    ) -> str:
        response = self.client.models.generate_content(
            model=model,
            contents=contents,
            config=types.GenerateContentConfig(
                system_instruction=system_instruction,
                temperature=temperature,
                max_output_tokens=max_tokens,
            ),
        )
        return (getattr(response, "text", "") or "").strip()

    def stream(
        self,
        model: str,
        contents,
        *,
        system_instruction: str,
        max_tokens: int,
        temperature: float = 0.3,
    ) -> Iterator[str]:
        stream = self.client.models.generate_content_stream(
            model=model,
            contents=contents,
            config=types.GenerateContentConfig(
                system_instruction=system_instruction,
                temperature=temperature,
                max_output_tokens=max_tokens,
            ),
        )
        for chunk in stream:
            text = getattr(chunk, "text", "") or ""
            if text:
                yield text

    def _wait_ready(self, name: str, timeout_s: float):
        started = time.monotonic()
        while time.monotonic() - started < max(0.1, timeout_s):
            current = self.client.files.get(name=name)
            state = getattr(current.state, "name", str(current.state))
            if state == "ACTIVE":
                return current
            if state == "FAILED":
                raise ProviderError(
                    "AUDIO_UNREADABLE",
                    "This recording could not be read. Try a different MP3, WAV, M4A or AAC file.",
                )
            time.sleep(self.poll_interval_s)
        raise ProviderError(
            "AUDIO_TIMEOUT",
            "The recording section took too long to process. Please retry, or try a shorter file.",
        )

    def upload_and_transcribe(
        self,
        model: str,
        path: str,
        *,
        mime_type: str,
        display_name: str,
        prompt: str,
        system_instruction: str,
        max_tokens: int,
        timeout_s: float = 90.0,
    ) -> str:
        deadline = time.monotonic() + max(0.1, float(timeout_s))
        uploaded = None
        try:
            uploaded = self.client.files.upload(
                file=path,
                config=types.UploadFileConfig(mime_type=mime_type, display_name=display_name[:180]),
            )
            if not uploaded or not uploaded.name:
                raise ProviderError(
                    "AUDIO_UNREADABLE",
                    "This recording could not be read. Try a different MP3, WAV, M4A or AAC file.",
                )
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ProviderError("AUDIO_TIMEOUT", "The recording section timed out while uploading.")
            ready = self._wait_ready(uploaded.name, remaining)
            if not getattr(ready, "uri", None) or not getattr(ready, "mime_type", None):
                raise ProviderError(
                    "AUDIO_UNREADABLE",
                    "This recording could not be read. Try a different MP3, WAV, M4A or AAC file.",
                )
            contents = [
                types.Part.from_uri(file_uri=ready.uri, mime_type=ready.mime_type),
                prompt,
            ]
            response = self.client.models.generate_content(
                model=model,
                contents=contents,
                config=types.GenerateContentConfig(
                    system_instruction=system_instruction,
                    temperature=0.0,
                    max_output_tokens=max_tokens,
                ),
            )
            text = (getattr(response, "text", "") or "").strip()
            if not text:
                raise ProviderError("EMPTY_RESPONSE", "The transcription service returned an empty response.")
            if time.monotonic() > deadline:
                raise ProviderError(
                    "AUDIO_TIMEOUT",
                    "The recording section took too long to process. Please retry, or try a shorter file.",
                )
            return text
        finally:
            if uploaded is not None and getattr(uploaded, "name", None):
                try:
                    self.client.files.delete(name=uploaded.name)
                except Exception:
                    pass


# Registry: add future providers here without touching app logic.
PROVIDER_ADAPTERS: dict[str, type[ProviderAdapter]] = {
    "gemini": GeminiProvider,
}


def build_provider(name: str, client) -> ProviderAdapter:
    key = (name or "gemini").strip().lower()
    cls = PROVIDER_ADAPTERS.get(key)
    if cls is None:
        raise ProviderError("UNSUPPORTED_PROVIDER", "That AI provider is not available in this app.")
    return cls(client)
