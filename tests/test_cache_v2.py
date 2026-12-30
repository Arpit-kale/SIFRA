"""Persistence v2: transcript library metadata/search/rename and multi-thread chat history."""
import time
from datetime import datetime

import pytest

from sifra import cache


@pytest.fixture()
def lib(tmp_path, monkeypatch):
    monkeypatch.setattr(cache, "CACHE_DIR", tmp_path / "cache")
    return tmp_path / "cache"


def test_transcript_records_store_timestamp_duration_word_count_and_search(lib):
    first = cache.save_transcript({"text": "Plants convert light into chemical energy.", "name": "Photosynthesis intro",
                                   "source_file": "lecture1.mp3", "duration_s": 123.456, "saved_at": 1000.0})
    assert first["id"].startswith("tr_")
    assert first["word_count"] == 6 and first["duration_s"] == 123.5
    assert first["saved_at"] == 1000.0
    assert first["saved_at_iso"] == datetime.fromtimestamp(1000.0).isoformat(timespec="seconds")
    second = cache.save_transcript({"text": "The Calvin cycle fixes carbon dioxide.", "name": "Calvin cycle",
                                    "source_file": "lecture2.wav", "saved_at": 2000.0})
    assert "duration_s" not in second            # unknown duration is simply omitted

    assert [r["id"] for r in cache.list_transcripts()] == [second["id"], first["id"]]   # newest first
    assert [r["id"] for r in cache.list_transcripts(50, "calvin")] == [second["id"]]      # text + name search
    assert [r["id"] for r in cache.list_transcripts(50, "LECTURE1")] == [first["id"]]     # source file search
    assert cache.list_transcripts(50, "no-such-term") == []
    assert len(cache.list_transcripts(1)) == 1


def test_transcript_rename_and_delete(lib):
    rec = cache.save_transcript({"text": "One two three.", "name": "Old name"})
    assert cache.rename_transcript(rec["id"], "   ") is None
    renamed = cache.rename_transcript(rec["id"], "  New   name  ")
    assert renamed["name"] == "New name" and renamed["word_count"] == 3
    # Renaming rewrites the same record, so its saved timestamp and ISO label stay in step.
    assert datetime.fromtimestamp(renamed["saved_at"]).isoformat(timespec="seconds") == renamed["saved_at_iso"]
    assert cache.load_transcript(rec["id"])["name"] == "New name"
    assert cache.delete_transcript(rec["id"]) is True
    assert cache.load_transcript(rec["id"]) is None
    assert cache.delete_transcript(rec["id"]) is False
    assert cache.delete_transcript("../../etc/passwd") is False


def test_chat_threads_crud_and_ordering(lib):
    first = cache.save_chat_thread({"title": "First chat", "messages": [
        {"role": "user", "content": "Hello"}, {"role": "assistant", "content": "Hi"},
        {"role": "tool", "content": "ignored"}, "not a dict",
    ]})
    assert first["id"].startswith("chat_") and first["title"] == "First chat"
    assert first["messages"] == [{"role": "user", "content": "Hello"}, {"role": "assistant", "content": "Hi"}]

    time.sleep(0.01)
    second = cache.save_chat_thread({"title": "", "messages": [{"role": "user", "content": "Second"}]})
    assert second["title"] == "New chat"
    threads = cache.list_chat_threads()
    assert [t["id"] for t in threads] == [second["id"], first["id"]]

    # Updating an existing thread keeps its id and moves it to the top.
    time.sleep(0.01)
    updated = cache.save_chat_thread({"id": first["id"], "title": "First chat",
                                      "messages": first["messages"] + [{"role": "user", "content": "More"}]})
    assert updated["id"] == first["id"] and len(updated["messages"]) == 3
    assert updated["created_at"] == first["created_at"] and updated["updated_at"] >= first["updated_at"]
    assert [t["id"] for t in cache.list_chat_threads()] == [first["id"], second["id"]]

    renamed = cache.rename_chat_thread(first["id"], "Renamed chat")
    assert renamed["title"] == "Renamed chat" and cache.rename_chat_thread("missing", "x") is None
    assert cache.load_chat_thread(first["id"])["title"] == "Renamed chat"
    assert cache.delete_chat_thread(first["id"]) is True
    assert cache.load_chat_thread(first["id"]) is None
    assert cache.list_chat_threads()[0]["id"] == second["id"]


def test_chat_thread_title_is_trimmed_and_bounded(lib):
    rec = cache.save_chat_thread({"title": "  " + "x" * 200, "messages": []})
    assert len(rec["title"]) == 90
