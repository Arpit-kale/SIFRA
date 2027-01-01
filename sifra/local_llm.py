"""Free, open-source chat backend for Sifra.

Speaks the OpenAI-compatible ``/chat/completions`` protocol, so any free/open model server
works: Ollama running locally (the default), vLLM, LM Studio, llama.cpp server, or a hosted
open model such as Hugging Face Inference Providers with a free token.

Gemini remains the provider for source cleanup, material generation and transcription. This
module only powers the conversational assistant, and falls back to Gemini when available.
"""
from __future__ import annotations

import json
import os
import time
from typing import Iterator
from urllib.parse import urlparse

from .config import get_chat_backend, get_local_llm_config

LOCAL_SYSTEM_PROMPT = (
    "You are Sifra, a warm, precise and practical teaching assistant for teachers and students. "
    "Answer like a top-tier assistant: lead with the direct answer, structure longer replies with "
    "short Markdown headings or bullets, include worked examples when useful, and keep the tone "
    "clear and encouraging. When class material is provided below, ground your answer in it, say "
    "when something is not covered, and never invent facts that contradict it. Use Markdown. "
    "For maths or code, use fenced code blocks where appropriate."
)


class LocalLLMError(Exception):
    """User-safe failure talking to the free open-source chat endpoint."""


_PROBE_CACHE: dict[str, tuple[float, bool]] = {}
_PROBE_TTL_S = 60.0


def _is_local_url(url: str) -> bool:
    try:
        host = (urlparse(url).hostname or "").lower()
    except Exception:
        return False
    return host in {"localhost", "127.0.0.1", "0.0.0.0", "::1"}


def _models_url(base_url: str) -> str:
    base = base_url.rstrip("/")
    return f"{base}/models"


def _probe_endpoint(base_url: str, api_key: str, timeout: float) -> bool:
    try:
        import requests
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        resp = requests.get(_models_url(base_url), headers=headers, timeout=timeout)
        return 200 <= resp.status_code < 400
    except Exception:
        return False


def local_llm_available(config: dict | None = None, timeout: float = 0.35) -> bool:
    """Cheap, cached reachability check for the free/open-source chat endpoint.

    - A hosted endpoint with an API key is treated as configured (no probe required).
    - An explicitly configured local endpoint is probed with a short timeout.
    - With no configuration at all, localhost Ollama is auto-detected.
    """
    if os.environ.get("SIFRA_DISABLE_LOCAL_LLM", "").strip().lower() in {"1", "true", "yes"}:
        return False
    cfg = config or get_local_llm_config()
    base_url = cfg.get("base_url", "").strip()
    api_key = cfg.get("api_key", "").strip()
    if not base_url:
        return False
    if api_key and not _is_local_url(base_url):
        return True
    explicit = bool(os.environ.get("LOCAL_LLM_BASE_URL", "").strip()
                    or os.environ.get("OLLAMA_MODEL", "").strip()
                    or os.environ.get("LOCAL_LLM_MODEL", "").strip())
    key = f"{base_url}|{bool(api_key)}"
    now = time.time()
    cached = _PROBE_CACHE.get(key)
    if cached and now - cached[0] < _PROBE_TTL_S:
        return cached[1]
    ok = _probe_endpoint(base_url, api_key, timeout if not explicit else min(timeout, 0.8))
    _PROBE_CACHE[key] = (now, ok)
    return ok


def clear_local_llm_cache() -> None:
    _PROBE_CACHE.clear()


def _headers(api_key: str) -> dict[str, str]:
    headers = {"Content-Type": "application/json", "Accept": "text/event-stream"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    return headers


def _friendly_connection_error(cfg: dict, exc: BaseException | None = None) -> LocalLLMError:
    base = cfg.get("base_url", "")
    local = _is_local_url(base)
    if local:
        return LocalLLMError(
            "Could not reach the free local AI endpoint at "
            f"{base}. Start Ollama with `ollama serve` and pull a model with "
            f"`ollama pull {cfg.get('model', 'llama3.2')}`, or switch the chat backend to Gemini."
        )
    return LocalLLMError(
        "The open-source chat endpoint could not be reached. Check the endpoint URL, model name "
        "and key, or switch the chat backend to Gemini."
    )


def _iter_sse(resp) -> Iterator[str]:
    """Parse OpenAI-style server-sent events and yield text deltas."""
    for raw in resp.iter_lines(decode_unicode=False):
        if raw is None:
            continue
        if isinstance(raw, bytes):
            try:
                line = raw.decode("utf-8")
            except UnicodeDecodeError:
                line = raw.decode("utf-8", errors="replace")
        else:
            line = str(raw)
        line = line.strip()
        if not line:
            continue
        if line.startswith("data:"):
            line = line[5:].strip()
        if line == "[DONE]":
            break
        if not line.startswith("{"):
            continue
        try:
            payload = json.loads(line)
        except json.JSONDecodeError:
            continue
        choices = payload.get("choices") or []
        if not choices:
            continue
        choice = choices[0] or {}
        delta = choice.get("delta") or {}
        text = delta.get("content")
        if text is None:
            text = (choice.get("message") or {}).get("content")
        if text:
            yield str(text)


def _iter_ollama_native(resp) -> Iterator[str]:
    """Parse Ollama native ``/api/chat`` newline-delimited JSON."""
    for raw in resp.iter_lines(decode_unicode=False):
        if not raw:
            continue
        line = raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else str(raw)
        line = line.strip()
        if not line:
            continue
        try:
            payload = json.loads(line)
        except json.JSONDecodeError:
            continue
        msg = payload.get("message") or {}
        text = msg.get("content")
        if text:
            yield str(text)
        if payload.get("done"):
            break


def stream_local_chat(messages: list[dict], system_prompt: str = "",
                      config: dict | None = None, timeout: float = 90.0) -> Iterator[str]:
    """Stream a chat completion from the free open-source endpoint."""
    cfg = config or get_local_llm_config()
    base_url = cfg.get("base_url", "").rstrip("/")
    model = cfg.get("model", "")
    api_key = cfg.get("api_key", "")
    if not base_url or not model:
        raise _friendly_connection_error(cfg)
    api_messages = []
    if system_prompt:
        api_messages.append({"role": "system", "content": system_prompt})
    for m in messages or []:
        if not isinstance(m, dict):
            continue
        role = m.get("role", "user")
        if role not in ("system", "user", "assistant"):
            continue
        content = str(m.get("content", "") or "")
        if content.strip():
            api_messages.append({"role": role, "content": content})

    try:
        import requests
    except Exception as exc:  # pragma: no cover
        raise LocalLLMError("The requests library is required for the open-source chat backend.") from exc

    payload = {
        "model": model, "messages": api_messages, "stream": True, "temperature": 0.35,
    }
    url = f"{base_url}/chat/completions"
    try:
        resp = requests.post(url, headers=_headers(api_key), json=payload,
                             stream=True, timeout=(4.0, timeout))
    except Exception as exc:
        raise _friendly_connection_error(cfg, exc) from exc

    if resp.status_code == 404 and _is_local_url(base_url):
        try:
            resp.close()
        except Exception:
            pass
        native_url = base_url[:-3].rstrip("/") + "/api/chat" if base_url.endswith("/v1") else f"{base_url}/api/chat"
        try:
            resp = requests.post(native_url, headers={"Content-Type": "application/json"},
                                 json={"model": model, "messages": api_messages, "stream": True},
                                 stream=True, timeout=(4.0, timeout))
        except Exception as exc:
            raise _friendly_connection_error(cfg, exc) from exc
        if resp.status_code >= 400:
            raise _friendly_endpoint_error(resp, cfg)
        try:
            yield from _iter_ollama_native(resp)
        finally:
            try:
                resp.close()
            except Exception:
                pass
        return

    if resp.status_code >= 400:
        raise _friendly_endpoint_error(resp, cfg)

    content_type = (resp.headers.get("Content-Type") or "").lower() if hasattr(resp, "headers") else ""
    if "application/json" in content_type and "event-stream" not in content_type:
        # Some servers ignore stream=True and return one JSON document.
        try:
            data = resp.json()
            text = (((data.get("choices") or [{}])[0].get("message") or {}).get("content") or "")
            if text:
                yield str(text)
            return
        except Exception as exc:
            raise _friendly_connection_error(cfg, exc) from exc
    try:
        yield from _iter_sse(resp)
    finally:
        try:
            resp.close()
        except Exception:
            pass


def _friendly_endpoint_error(resp, cfg: dict) -> LocalLLMError:
    code = getattr(resp, "status_code", 0)
    detail = ""
    try:
        body = resp.json()
        err = body.get("error") if isinstance(body, dict) else None
        if isinstance(err, dict):
            detail = str(err.get("message") or "")
        elif err:
            detail = str(err)
    except Exception:
        try:
            detail = (resp.text or "")[:200]
        except Exception:
            detail = ""
    base = cfg.get("base_url", "")
    if code in (401, 403):
        return LocalLLMError("The open-source chat endpoint rejected the credentials. Check the API key for that endpoint.")
    if code == 404 or "not found" in detail.lower() or "pull" in detail.lower():
        hint = f" Pull it first with `ollama pull {cfg.get('model', '')}`." if _is_local_url(base) else ""
        return LocalLLMError(
            f"The open-source model '{cfg.get('model', '')}' is not available at this endpoint.{hint}"
        )
    if code == 429:
        return LocalLLMError("The free open-source chat endpoint is rate-limited right now. Please try again shortly.")
    msg = f"The open-source chat endpoint returned an error ({code})."
    if detail:
        msg += f" {detail[:180]}"
    return LocalLLMError(msg)


def chat_local_once(messages: list[dict], system_prompt: str = "", config: dict | None = None,
                    timeout: float = 90.0) -> str:
    return "".join(stream_local_chat(messages, system_prompt, config, timeout)).strip()


def build_system_prompt(context: str = "", max_context_chars: int = 9000) -> str:
    context = (context or "").strip()
    if not context:
        return LOCAL_SYSTEM_PROMPT
    if len(context) > max_context_chars:
        context = context[:max_context_chars].rstrip() + "\n\n[Class material truncated for length]"
    return f"{LOCAL_SYSTEM_PROMPT}\n\n=== CLASS MATERIAL (use when relevant) ===\n{context}"


def choose_backend(engine, requested: str | None = None, config: dict | None = None) -> str:
    """Resolve which chat backend to use: 'local' or 'gemini'."""
    preference = (requested or "").strip().lower() or get_chat_backend()
    cfg = config or get_local_llm_config()
    gemini_ok = bool(getattr(engine, "generation_configured", False))
    local_ok = local_llm_available(cfg)
    if preference == "local":
        return "local"
    if preference == "gemini":
        return "gemini"
    # auto: prefer the free open-source endpoint when it is reachable; otherwise Gemini.
    if local_ok:
        return "local"
    return "gemini" if gemini_ok else "local"


def stream_chat_reply(engine, messages: list[dict], context: str, requested: str | None = None,
                      config: dict | None = None) -> Iterator[str]:
    """Unified streaming chat entry point with automatic fallback.

    - explicit local or reachable local endpoint -> free open-source model
    - otherwise -> Gemini through SifraEngine.stream_chat (keeps existing retry/failover logic)
    - in auto mode, if the local endpoint fails before its first token and Gemini is
      configured, transparently falls back to Gemini.
    """
    cfg = config or get_local_llm_config()
    preference = (requested or "").strip().lower() or get_chat_backend()
    backend = choose_backend(engine, preference, cfg)
    if backend == "gemini" and getattr(engine, "generation_configured", False):
        yield from engine.stream_chat(messages, context)
        return
    if backend == "gemini":
        # Asked for Gemini but no key is configured: try local if reachable for a graceful reply.
        if not local_llm_available(cfg):
            raise LocalLLMError("Sifra is not connected to Google Gemini yet, and no free local model is reachable.")
        backend = "local"
    system_prompt = build_system_prompt(context)
    stream = stream_local_chat(messages, system_prompt, cfg)
    try:
        first = next(stream)
    except StopIteration:
        return
    except Exception as exc:
        if preference == "auto" and getattr(engine, "generation_configured", False):
            yield from engine.stream_chat(messages, context)
            return
        if isinstance(exc, LocalLLMError):
            raise
        raise _friendly_connection_error(cfg, exc) from exc
    yield first
    yield from stream
