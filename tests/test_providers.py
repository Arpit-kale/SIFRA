"""Provider adapter layer: Gemini is the only registered provider and future ones plug in cleanly."""
from types import SimpleNamespace

import pytest

from sifra import config
from sifra.providers import (
    GeminiProvider, ProviderAdapter, ProviderError, PROVIDER_ADAPTERS, build_provider,
    is_transient_error,
)


class FakeModels:
    def __init__(self, reply="hello", stream_chunks=("Hel", "", "lo"), fail=False):
        self.reply = reply
        self.stream_chunks = stream_chunks
        self.fail = fail
        self.calls = []

    def generate_content(self, **kwargs):
        self.calls.append(("generate", kwargs))
        if self.fail:
            raise RuntimeError("503 unavailable")
        return SimpleNamespace(text=self.reply)

    def generate_content_stream(self, **kwargs):
        self.calls.append(("stream", kwargs))
        for chunk in self.stream_chunks:
            yield SimpleNamespace(text=chunk)


class FakeFiles:
    def __init__(self, state="ACTIVE"):
        self.state = state
        self.deleted = []
        self.uploaded = []

    def upload(self, file, config):
        self.uploaded.append((file, config))
        return SimpleNamespace(name="files/abc")

    def get(self, name):
        return SimpleNamespace(name=name, state=SimpleNamespace(name=self.state), uri="https://files/abc",
                               mime_type="audio/mpeg")

    def delete(self, name):
        self.deleted.append(name)


def _client(models=None, files=None):
    return SimpleNamespace(models=models or FakeModels(), files=files or FakeFiles())


def test_only_gemini_is_registered_but_new_adapters_can_be_added(monkeypatch):
    assert set(PROVIDER_ADAPTERS) == {"gemini"}
    assert config.PROVIDERS == ("gemini",)
    assert config.get_provider_name() == "gemini"
    assert config.get_transcription_provider() == "gemini"
    provider = build_provider("gemini", _client())
    assert isinstance(provider, GeminiProvider) and isinstance(provider, ProviderAdapter)

    with pytest.raises(ProviderError) as info:
        build_provider("openrouter", _client())
    assert info.value.code == "UNSUPPORTED_PROVIDER"

    class Dummy(ProviderAdapter):
        name = "dummy"
        def __init__(self, client): self.client = client
        def generate(self, *a, **k): return "x"
        def stream(self, *a, **k): yield "x"
        def upload_and_transcribe(self, *a, **k): return "x"

    monkeypatch.setitem(PROVIDER_ADAPTERS, "dummy", Dummy)
    assert type(build_provider("dummy", None)).__name__ == "Dummy"


def test_gemini_provider_generate_and_stream_use_the_injected_client():
    models = FakeModels(reply="  Hello teacher  ")
    provider = build_provider("gemini", _client(models=models))
    out = provider.generate("gemini-3.6-flash", ["contents"], system_instruction="sys", max_tokens=123)
    assert out == "Hello teacher"
    kind, kwargs = models.calls[0]
    assert kind == "generate" and kwargs["model"] == "gemini-3.6-flash"
    assert kwargs["config"].max_output_tokens == 123
    assert list(provider.stream("gemini-3.5-flash", ["contents"], system_instruction="sys", max_tokens=50)) == \
        ["Hel", "lo"]


def test_gemini_provider_transcribes_and_always_deletes_the_uploaded_file():
    files, models = FakeFiles(), FakeModels(reply="  transcript text  ")
    provider = build_provider("gemini", _client(models=models, files=files))
    out = provider.upload_and_transcribe(
        "gemini-2.5-flash-lite", "chunk.mp3", mime_type="audio/mpeg", display_name="chunk.mp3",
        prompt="Transcribe", system_instruction="sys", max_tokens=100, timeout_s=10,
    )
    assert out == "transcript text"
    assert files.deleted == ["files/abc"]
    assert models.calls[-1][1]["model"] == "gemini-2.5-flash-lite"

    # Even when the model call fails, the uploaded file is cleaned up and the error bubbles up.
    failing = FakeModels(fail=True)
    files2 = FakeFiles()
    provider2 = build_provider("gemini", _client(models=failing, files=files2))
    with pytest.raises(RuntimeError, match="503"):
        provider2.upload_and_transcribe(
            "gemini-2.5-flash-lite", "chunk.mp3", mime_type="audio/mpeg", display_name="chunk.mp3",
            prompt="Transcribe", system_instruction="sys", max_tokens=100, timeout_s=10,
        )
    assert files2.deleted == ["files/abc"]


def test_gemini_provider_maps_failed_upload_to_audio_unreadable_and_timeout():
    files = FakeFiles(state="FAILED")
    provider = build_provider("gemini", _client(files=files))
    with pytest.raises(ProviderError) as info:
        provider.upload_and_transcribe(
            "gemini-2.5-flash-lite", "chunk.mp3", mime_type="audio/mpeg", display_name="chunk.mp3",
            prompt="Transcribe", system_instruction="sys", max_tokens=100, timeout_s=10,
        )
    assert info.value.code == "AUDIO_UNREADABLE"
    assert files.deleted == ["files/abc"]


def test_transient_error_classification():
    assert is_transient_error(ProviderError("TIMEOUT", "slow"))
    assert is_transient_error(ProviderError("RATE_LIMITED", "slow"))
    assert is_transient_error(RuntimeError("503 Service Unavailable"))
    assert is_transient_error(TimeoutError("read timed out"))
    assert not is_transient_error(ProviderError("AUDIO_UNREADABLE", "bad file"))
    assert not is_transient_error(ValueError("invalid argument"))


def test_config_lists_gemini_only_models_and_reads_env(monkeypatch):
    monkeypatch.delenv("GEMINI_MODELS", raising=False)
    monkeypatch.delenv("GEMINI_TRANSCRIPTION_MODELS", raising=False)
    assert all(m.startswith("gemini") for m in config.get_available_models())
    assert config.get_available_models() == config.DEFAULT_MODELS
    assert config.get_transcription_models()[0] == "gemini-2.5-flash-lite"
    assert all(m.startswith("gemini") for m in config.get_transcription_models())
    monkeypatch.setenv("GEMINI_MODELS", "gemini-3.6-flash, gemini-3.5-flash")
    assert config.get_available_models() == ("gemini-3.6-flash", "gemini-3.5-flash")
    monkeypatch.setenv("GEMINI_TRANSCRIPTION_MODELS", "gemini-2.5-flash-lite, gemini-2.5-flash")
    assert config.get_transcription_models() == ("gemini-2.5-flash-lite", "gemini-2.5-flash")
