"""Content-addressed disk cache: re-preparing the same recording is instant and free."""
from __future__ import annotations

import json
import os
import re
import tempfile
import time
import uuid
from datetime import datetime
from pathlib import Path

CACHE_DIR = Path(os.environ.get("SIFRA_CACHE_DIR", ".sifra_cache"))
TTL_SECONDS = 7 * 24 * 3600  # matches the original app's 7-day retention


def _path(key: str) -> Path:
    return CACHE_DIR / f"{key}.json"


def load(key: str) -> dict | None:
    p = _path(key)
    try:
        if not p.exists() or time.time() - p.stat().st_mtime > TTL_SECONDS:
            return None
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def save(key: str, payload: dict) -> None:
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=CACHE_DIR, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh)
        os.replace(tmp, _path(key))  # atomic
    except Exception:
        pass


def purge(expired_only: bool = True) -> int:
    removed = 0
    if not CACHE_DIR.exists():
        return 0
    for p in CACHE_DIR.glob("*.json"):
        try:
            if not expired_only or time.time() - p.stat().st_mtime > TTL_SECONDS:
                p.unlink()
                removed += 1
        except OSError:
            pass
    return removed


def merge(key: str, extra: dict) -> None:
    """Add/overwrite fields (e.g. the teacher's saved edits) without losing the AI draft."""
    base = load(key) or {}
    base.update(extra)
    save(key, base)


# ------------------------------------------------------------------ saved voice transcripts
def _transcript_dir() -> Path:
    return CACHE_DIR / "transcripts"


def _safe_id(transcript_id: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]", "", str(transcript_id or ""))


def _safe_float(value) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def save_transcript(record: dict) -> dict:
    """Persist a standalone voice/video transcript record and return it (with id + timestamps).

    Records always carry a timestamp (``saved_at`` / ``saved_at_iso``), the recording duration
    when known (``duration_s``) and a ``word_count`` so the library can show and search them.
    """
    rec = dict(record or {})
    rec["id"] = _safe_id(rec.get("id") or "") or f"tr_{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}"
    text = str(rec.get("text") or "")
    rec["text"] = text
    rec.setdefault("name", "Recording transcript")
    rec["saved_at"] = float(rec.get("saved_at") or time.time())
    # Always derive the display/sort ISO timestamp from the stored epoch so the two agree.
    rec["saved_at_iso"] = datetime.fromtimestamp(rec["saved_at"]).isoformat(timespec="seconds")
    words = len(text.split())
    try:
        rec["word_count"] = max(int(rec.get("word_count") or 0), words)
    except (TypeError, ValueError):
        rec["word_count"] = words
    duration = _safe_float(rec.get("duration_s"))
    if duration is not None:
        rec["duration_s"] = round(duration, 1)
    else:
        rec.pop("duration_s", None)
    directory = _transcript_dir()
    try:
        directory.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=directory, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(rec, fh, ensure_ascii=False)
        os.replace(tmp, directory / f"{rec['id']}.json")  # atomic
    except Exception as exc:  # surfaced by the caller instead of pretending it was saved
        rec["save_error"] = str(exc)
        return rec
    rec.pop("save_error", None)
    return rec


def load_transcript(transcript_id: str) -> dict | None:
    safe = _safe_id(transcript_id)
    if not safe:
        return None
    path = _transcript_dir() / f"{safe}.json"
    try:
        if not path.exists():
            return None
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def list_transcripts(limit: int = 50, query: str = "") -> list[dict]:
    """Newest saved transcripts first; optional case-insensitive search over name and text."""
    directory = _transcript_dir()
    if not directory.exists():
        return []
    needle = (query or "").strip().lower()
    records: list[dict] = []
    for path in directory.glob("*.json"):
        try:
            rec = json.loads(path.read_text(encoding="utf-8"))
            if not (isinstance(rec, dict) and rec.get("text")):
                continue
            rec.setdefault("word_count", len(str(rec.get("text", "")).split()))
            if needle:
                haystack = " ".join(
                    str(rec.get(k, "")) for k in ("name", "text", "source_file")
                ).lower()
                if needle not in haystack:
                    continue
            records.append(rec)
        except Exception:
            continue
    records.sort(key=lambda r: float(r.get("saved_at") or 0), reverse=True)
    return records[: max(1, int(limit))]


def rename_transcript(transcript_id: str, new_name: str) -> dict | None:
    rec = load_transcript(transcript_id)
    if not rec:
        return None
    name = re.sub(r"\s+", " ", str(new_name or "")).strip()
    if not name:
        return None
    rec["name"] = name[:120]
    return save_transcript(rec)


def delete_transcript(transcript_id: str) -> bool:
    safe = _safe_id(transcript_id)
    if not safe:
        return False
    path = _transcript_dir() / f"{safe}.json"
    try:
        if path.exists():
            path.unlink()
            return True
    except OSError:
        pass
    return False


# ------------------------------------------------------------------ persistent AI chat threads
def _chat_dir() -> Path:
    return CACHE_DIR / "chats"


def _save_chat_record(rec: dict) -> dict:
    directory = _chat_dir()
    try:
        directory.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=directory, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(rec, fh, ensure_ascii=False)
        os.replace(tmp, directory / f"{rec['id']}.json")
    except Exception as exc:
        rec["save_error"] = str(exc)
        return rec
    rec.pop("save_error", None)
    return rec


def save_chat_thread(record: dict) -> dict:
    """Create or update a persistent chat conversation (multi-thread history)."""
    rec = dict(record or {})
    rec["id"] = _safe_id(rec.get("id") or "") or f"chat_{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}"
    now = time.time()
    existing = load_chat_thread(rec["id"]) if record and record.get("id") else None
    if existing and existing.get("created_at") is not None:
        rec.setdefault("created_at", existing["created_at"])
    rec.setdefault("created_at", now)
    rec["updated_at"] = now
    title = re.sub(r"\s+", " ", str(rec.get("title") or "")).strip()
    rec["title"] = (title or "New chat")[:90]
    rec["messages"] = [
        {"role": str(m.get("role", "user")), "content": str(m.get("content", ""))}
        for m in (rec.get("messages") or [])
        if isinstance(m, dict) and m.get("role") in ("user", "assistant")
    ]
    return _save_chat_record(rec)


def load_chat_thread(thread_id: str) -> dict | None:
    safe = _safe_id(thread_id)
    if not safe:
        return None
    path = _chat_dir() / f"{safe}.json"
    try:
        if not path.exists():
            return None
        rec = json.loads(path.read_text(encoding="utf-8"))
        return rec if isinstance(rec, dict) else None
    except Exception:
        return None


def list_chat_threads(limit: int = 50) -> list[dict]:
    directory = _chat_dir()
    if not directory.exists():
        return []
    records: list[dict] = []
    for path in directory.glob("*.json"):
        try:
            rec = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(rec, dict) and rec.get("id"):
                records.append(rec)
        except Exception:
            continue
    records.sort(key=lambda r: float(r.get("updated_at") or 0), reverse=True)
    return records[: max(1, int(limit))]


def rename_chat_thread(thread_id: str, title: str) -> dict | None:
    rec = load_chat_thread(thread_id)
    if not rec:
        return None
    name = re.sub(r"\s+", " ", str(title or "")).strip()
    if not name:
        return None
    rec["title"] = name[:90]
    return _save_chat_record(rec)


def delete_chat_thread(thread_id: str) -> bool:
    safe = _safe_id(thread_id)
    if not safe:
        return False
    path = _chat_dir() / f"{safe}.json"
    try:
        if path.exists():
            path.unlink()
            return True
    except OSError:
        pass
    return False


# ------------------------------------------------------------------ saved prompts
def _prompts_path() -> Path:
    return CACHE_DIR / "saved_prompts.json"


def list_saved_prompts() -> list[dict]:
    try:
        path = _prompts_path()
        if not path.exists():
            return []
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            return []
        records = [r for r in data if isinstance(r, dict) and r.get("prompt")]
        records.sort(key=lambda r: float(r.get("saved_at") or 0), reverse=True)
        return records
    except Exception:
        return []


def save_prompt(title: str, prompt: str) -> dict:
    """Persist a reusable prompt for the AI assistant (deduplicated by prompt text)."""
    clean_prompt = re.sub(r"\s+", " ", str(prompt or "")).strip()
    clean_title = re.sub(r"\s+", " ", str(title or "")).strip()[:80] or "Saved prompt"
    rec = {"id": f"pr_{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}", "title": clean_title,
           "prompt": clean_prompt[:4000], "saved_at": time.time()}
    rec["saved_at_iso"] = datetime.fromtimestamp(rec["saved_at"]).isoformat(timespec="seconds")
    records = [r for r in list_saved_prompts() if str(r.get("prompt", "")).strip() != clean_prompt]
    records.insert(0, rec)
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=CACHE_DIR, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(records[:100], fh, ensure_ascii=False)
        os.replace(tmp, _prompts_path())
    except Exception as exc:
        rec["save_error"] = str(exc)
    return rec


def delete_saved_prompt(prompt_id: str) -> bool:
    safe = _safe_id(prompt_id)
    records = list_saved_prompts()
    kept = [r for r in records if r.get("id") != safe]
    if len(kept) == len(records):
        return False
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=CACHE_DIR, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(kept, fh, ensure_ascii=False)
        os.replace(tmp, _prompts_path())
        return True
    except Exception:
        return False
