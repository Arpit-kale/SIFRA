"""Gemini key-pool rotation, upload inbox safety and the exact company contact block."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest
from google.genai import errors as genai_errors

from sifra import ai, config, keypool, providers, site
from sifra.keypool import KeyPool, reset_key_pools


@pytest.fixture(autouse=True)
def _reset_pools():
    reset_key_pools()
    yield
    reset_key_pools()


def _clear_key_env(monkeypatch) -> None:
    for name in ("GEMINI_API_KEY", "GEMINI_API_KEY_2", "GEMINI_API_KEY_FALLBACK",
                 "GEMINI_API_KEYS"):
        monkeypatch.delenv(name, raising=False)
    for index in range(1, 51):
        monkeypatch.delenv(f"GEMINI_API_KEY_{index}", raising=False)


def test_api_keys_support_numbered_keys_and_list_form(monkeypatch):
    _clear_key_env(monkeypatch)
    monkeypatch.setenv("GEMINI_API_KEY", "base-key")
    for index in range(1, 6):
        monkeypatch.setenv(f"GEMINI_API_KEY_{index}", f"numbered-{index}")
    monkeypatch.setenv("GEMINI_API_KEYS", "list-1, list-2;list-3\nlist-4, base-key")
    assert config.get_api_keys() == [
        "list-1", "list-2", "list-3", "list-4", "base-key",
        "numbered-1", "numbered-2", "numbered-3", "numbered-4", "numbered-5",
    ]


def test_api_keys_can_be_five_individual_numbered_keys(monkeypatch):
    _clear_key_env(monkeypatch)
    for index in range(1, 6):
        monkeypatch.setenv(f"GEMINI_API_KEY_{index}", f"key-{index}")
    assert config.get_api_keys() == [f"key-{i}" for i in range(1, 6)]


def test_provider_error_classification_for_quota_and_auth():
    quota = genai_errors.APIError(
        429, {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED",
                        "message": "Rate limit exceeded", "details": [{"retryDelay": "12s"}]}},
    )
    assert providers.classify_provider_error(quota) == ("quota", 13.0)
    assert providers.is_quota_error(quota)

    auth = genai_errors.APIError(
        400, {"error": {"code": 400, "status": "INVALID_ARGUMENT",
                        "message": "API key not valid. Please pass a valid API key."}},
    )
    assert providers.classify_provider_error(auth) == ("auth", providers.AUTH_COOLDOWN_S)
    assert providers.is_auth_error(auth)

    assert providers.classify_provider_error(RuntimeError("503 unavailable"))[0] == "transient"
    assert providers.classify_provider_error(ValueError("bad argument"))[0] == "other"


def test_key_pool_round_robin_and_cooldowns():
    now = [100.0]
    pool = KeyPool(["k1", "k2", "k3"], clock=lambda: now[0])
    assert [pool.next_key() for _ in range(4)] == ["k1", "k2", "k3", "k1"]

    kind, cooldown = pool.mark_failure("k2", RuntimeError("429 RESOURCE_EXHAUSTED"))
    assert kind == "quota" and cooldown == providers.QUOTA_COOLDOWN_S
    assert pool.snapshot()["available"] == 2 and pool.snapshot()["cooling"] == 1
    assert pool.next_key() == "k3"            # skips the cooled key
    assert pool.recoverable_wait() == pytest.approx(providers.QUOTA_COOLDOWN_S, abs=0.01)

    now[0] += providers.QUOTA_COOLDOWN_S + 1
    assert pool.next_key() in {"k1", "k2"}
    assert pool.recoverable_wait() is None
    assert pool.snapshot()["available"] == 3

    pool.mark_failure("k1", RuntimeError("API key not valid"))
    assert pool.recoverable_wait() is None   # auth failures are not quota-recoverable
    assert pool.snapshot()["available"] == 2


def _fake_provider_engine(monkeypatch, keys, fake_provider_cls):
    engine = ai.SifraEngine(ai.EngineConfig(list(keys), ["m"]))
    monkeypatch.setattr(engine, "_client", lambda key, timeout_ms: key)
    monkeypatch.setattr(ai, "build_provider", lambda name, client: fake_provider_cls(client))
    return engine


def test_engine_rotates_to_next_key_and_skips_cooled_key(monkeypatch):
    calls = []

    class FakeProvider:
        def __init__(self, client):
            self.client = client

        def generate(self, *args, **kwargs):
            calls.append(self.client)
            if self.client == "k1":
                raise RuntimeError("429 RESOURCE_EXHAUSTED")
            return f"ok:{self.client}"

    engine = _fake_provider_engine(monkeypatch, ["k1", "k2", "k3"], FakeProvider)
    assert engine._with_key(lambda p: p.generate()) == "ok:k2"
    assert engine._with_key(lambda p: p.generate()) == "ok:k3"
    assert calls[:3] == ["k1", "k2", "k3"]
    assert engine._key_pool.snapshot()["cooling"] == 1


def test_engine_rotates_distinct_keys_across_parallel_bulk_calls(monkeypatch):
    class FakeProvider:
        def __init__(self, client):
            self.client = client

        def generate(self, *args, **kwargs):
            return self.client

    keys = [f"key-{i}" for i in range(1, 6)]
    engine = _fake_provider_engine(monkeypatch, keys, FakeProvider)
    with ThreadPoolExecutor(max_workers=5) as pool:
        results = list(pool.map(lambda _: engine._with_key(lambda p: p.generate()), range(5)))
    assert sorted(results) == keys              # five calls used five distinct keys
    assert engine._key_pool.snapshot()["cooling"] == 0


def test_stream_chat_rotates_key_on_quota_error(monkeypatch):
    calls = []

    class FakeProvider:
        def __init__(self, client):
            self.client = client

        def stream(self, *args, **kwargs):
            calls.append(self.client)
            if self.client == "k1":
                raise RuntimeError("429 RESOURCE_EXHAUSTED")
            yield "hello "
            yield "class"

    engine = _fake_provider_engine(monkeypatch, ["k1", "k2"], FakeProvider)
    answer = "".join(engine.stream_chat([{"role": "user", "content": "Hi"}], ""))
    assert answer == "hello class"
    assert calls == ["k1", "k2"]
    assert engine._key_pool.snapshot()["cooling"] == 1


def test_engine_waits_for_nearest_quota_recovery_then_succeeds(monkeypatch):
    now = [500.0]
    sleeps = []

    class FlakyProvider:
        def __init__(self, client):
            self.attempts = getattr(self, "attempts", 0)

        def generate(self, *args, **kwargs):
            # First provider/key attempt hits quota; retry after cooldown succeeds.
            if not sleeps:
                raise RuntimeError("429 RESOURCE_EXHAUSTED")
            return "recovered"

    engine = _fake_provider_engine(monkeypatch, ["k1"], FlakyProvider)
    engine._key_pool._clock = lambda: now[0]
    monkeypatch.setattr(ai, "KEY_POOL_MAX_WAIT_S", 120.0)

    def fake_sleep(seconds):
        sleeps.append(seconds)
        now[0] += seconds

    monkeypatch.setattr(ai.time, "sleep", fake_sleep)
    assert engine._with_key(lambda p: p.generate()) == "recovered"
    assert sleeps and sleeps[0] == pytest.approx(providers.QUOTA_COOLDOWN_S, abs=0.1)
    assert engine._key_pool.snapshot()["cooling"] == 0


def test_media_inbox_blocks_traversal_and_lists_only_media(tmp_path, monkeypatch):
    monkeypatch.setenv("MEDIA_INBOX_DIR", str(tmp_path / "inbox"))
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    (inbox / "lecture.mp4").write_bytes(b"video-bytes")
    (inbox / "notes.txt").write_text("not media", encoding="utf-8")
    outside = tmp_path / "outside.mp4"
    outside.write_bytes(b"secret")

    assert config.resolve_media_inbox_file("lecture.mp4") == str((inbox / "lecture.mp4").resolve())
    assert config.resolve_media_inbox_file("../outside.mp4") is None
    assert config.resolve_media_inbox_file(str(outside)) is None
    assert config.resolve_media_inbox_file("notes.txt") is None
    listed = config.list_media_inbox_files()
    assert [item["name"] for item in listed] == ["lecture.mp4"]
    assert listed[0]["size"] == len(b"video-bytes")


def test_exact_company_contact_block_is_rendered():
    html = site.landing_html("data:image/png;base64,AAAA")
    block = [
        "IR Ideate OPC Pvt Ltd",
        "H4, Madhuban CHS, Gyan Vikas Road, Sector 22,",
        "Koparkhairane, Navi Mumbai - 400709",
        "CIN: U85500MH2023OPC415822",
        "karthik@ir-ideate.com  |  www.ir-ideate.com |  support@ir-ideate.com",
        "Contact Numbers: +91 98864 50621 / +91 89042 99849",
    ]
    for line in block:
        assert line in html, line
    details = site.contact_details()
    assert details["contact_block_lines"] == block
    assert details["contact_line"] == "karthik@ir-ideate.com  |  www.ir-ideate.com |  support@ir-ideate.com"
    assert details["contact_numbers"] == "Contact Numbers: +91 98864 50621 / +91 89042 99849"
