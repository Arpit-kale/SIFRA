"""Thread-safe Gemini API-key rotation with per-key cooldowns and shared state.

Sifra is used from several worker threads at once (parallel material generation and
parallel transcription chunks) and Streamlit creates a fresh engine on every rerun.
Keeping the rotation state in one process-wide pool per key set means a key that just hit
its quota is skipped by every thread and every rerun until its cooldown expires.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass

from .providers import classify_provider_error


@dataclass
class KeyState:
    cooldown_until: float = 0.0
    cooldown_kind: str = ""
    failures: int = 0
    uses: int = 0
    last_used: int = 0


class KeyPool:
    """Round-robin pool of API keys with lock-protected cooldown bookkeeping."""

    def __init__(self, keys, *, clock=time.monotonic):
        self._keys = tuple(dict.fromkeys(str(k).strip() for k in keys if str(k).strip()))
        self._clock = clock
        self._states = {key: KeyState() for key in self._keys}
        self._lock = threading.RLock()
        self._cursor = 0
        self._sequence = 0

    @property
    def keys(self) -> tuple[str, ...]:
        return self._keys

    @property
    def size(self) -> int:
        return len(self._keys)

    def next_key(self, exclude: set[str] | frozenset[str] | None = None) -> str | None:
        """Pick the next ready key in round-robin order, skipping cooling/excluded keys."""
        if not self._keys:
            return None
        with self._lock:
            now = self._clock()
            count = len(self._keys)
            for offset in range(count):
                index = (self._cursor + offset) % count
                key = self._keys[index]
                if exclude and key in exclude:
                    continue
                state = self._states[key]
                if state.cooldown_until > now:
                    continue
                self._cursor = (index + 1) % count
                self._sequence += 1
                state.uses += 1
                state.last_used = self._sequence
                return key
            return None

    def mark_success(self, key: str) -> None:
        with self._lock:
            state = self._states.get(key)
            if state is None:
                return
            state.cooldown_until = 0.0
            state.cooldown_kind = ""
            state.failures = 0

    def mark_failure(self, key: str, exc: BaseException) -> tuple[str, float]:
        """Record a failure on ``key`` and apply a cooldown when appropriate."""
        kind, cooldown = classify_provider_error(exc)
        with self._lock:
            state = self._states.get(key)
            if state is None:
                return kind, cooldown
            state.failures += 1
            if kind in {"quota", "auth"} and cooldown > 0:
                now = self._clock()
                until = now + max(0.0, float(cooldown))
                if until > state.cooldown_until:
                    state.cooldown_until = until
                    state.cooldown_kind = kind
                elif state.cooldown_kind == "":
                    state.cooldown_kind = kind
        return kind, cooldown

    def recoverable_wait(self) -> float | None:
        """Seconds until the nearest quota-cooled key becomes usable, if any."""
        with self._lock:
            now = self._clock()
            waits = [
                state.cooldown_until - now
                for state in self._states.values()
                if state.cooldown_kind == "quota" and state.cooldown_until > now
            ]
        return min(waits) if waits else None

    def snapshot(self) -> dict[str, int | float | None]:
        """Safe public status for the settings panel (never includes key material)."""
        with self._lock:
            now = self._clock()
            cooling = [state for state in self._states.values() if state.cooldown_until > now]
            waits = [state.cooldown_until - now for state in cooling]
            return {
                "total": len(self._keys),
                "available": len(self._keys) - len(cooling),
                "cooling": len(cooling),
                "next_retry_s": round(min(waits), 1) if waits else None,
                "uses": sum(state.uses for state in self._states.values()),
                "failures": sum(state.failures for state in self._states.values()),
            }


_POOLS: dict[tuple[str, ...], KeyPool] = {}
_POOLS_LOCK = threading.Lock()


def get_key_pool(keys) -> KeyPool:
    """Return the process-wide pool for this exact ordered set of keys."""
    clean = tuple(dict.fromkeys(str(k).strip() for k in keys if str(k).strip()))
    with _POOLS_LOCK:
        pool = _POOLS.get(clean)
        if pool is None:
            pool = KeyPool(clean)
            _POOLS[clean] = pool
        return pool


def reset_key_pools() -> None:
    """Clear cached pools (tests / config reload)."""
    with _POOLS_LOCK:
        _POOLS.clear()
