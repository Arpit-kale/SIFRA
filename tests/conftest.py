"""Shared pytest setup for Sifra tests."""
import pytest


@pytest.fixture(autouse=True)
def _disable_local_llm_autodetect(monkeypatch):
    """Keep unit/UI tests deterministic even if a local Ollama happens to be running."""
    monkeypatch.setenv("SIFRA_DISABLE_LOCAL_LLM", "1")
