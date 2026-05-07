"""
Pipeline execution context.

Copy-on-write semantics
-----------------------
* set() / update() — deepcopy the incoming value before storing it.
  This guarantees the caller cannot accidentally mutate the stored copy
  after assignment (write protection on the *write* path).

* get() / require() — return the stored reference directly (no extra copy).
  Callers MUST treat returned values as read-only.  Mutating a mutable
  value returned by get() will affect the context's internal state.
  Use get_copy() when you need a safe, mutable copy.

* get_copy() — returns a deepcopy; use for embeddings, large lists, etc.
  that you intend to mutate locally.

This eliminates the most expensive overhead (deepcopy on every get call)
while preserving the write-side guarantee.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Any, Dict, Mapping, Optional


@dataclass
class PipelineContext:
    run_id: str
    session_id: str
    attempt: int
    clip_url: Optional[str] = None
    data: Dict[str, Any] = field(default_factory=dict)
    _frozen: bool = field(default=False, init=False, repr=False)
    _IMMUTABLE_TYPES = (
        str,
        bytes,
        int,
        float,
        bool,
        complex,
        type(None),
        Path,
        frozenset,
        range,
    )

    @staticmethod
    def _safe_copy(value: Any) -> Any:
        """Deepcopy mutable containers; return immutables as-is."""
        if isinstance(value, PipelineContext._IMMUTABLE_TYPES):
            return value
        if isinstance(value, (dict, list, set, tuple)):
            try:
                return deepcopy(value)
            except Exception:
                return value
        return value

    def _ensure_mutable(self) -> None:
        if self._frozen:
            raise RuntimeError("PipelineContext is frozen and cannot be mutated.")

    # ------------------------------------------------------------------
    # Write path — always deepcopies to protect internal state
    # ------------------------------------------------------------------

    def set(self, key: str, value: Any) -> None:
        self._ensure_mutable()
        self.data[key] = self._safe_copy(value)

    def update(self, values: Mapping[str, Any]) -> None:
        self._ensure_mutable()
        for key, value in values.items():
            self.data[key] = self._safe_copy(value)

    # ------------------------------------------------------------------
    # Read path — lazy (no extra copy)
    # ------------------------------------------------------------------

    def get(self, key: str, default: Any = None) -> Any:
        """Return the stored value directly.  Do NOT mutate the result."""
        return self.data.get(key, default)

    def get_copy(self, key: str, default: Any = None) -> Any:
        """Return a deepcopy of the stored value — safe to mutate locally."""
        value = self.data.get(key, default)
        return self._safe_copy(value)

    def require(self, key: str) -> Any:
        """Return the stored value or raise KeyError.  Do NOT mutate the result."""
        if key not in self.data:
            raise KeyError(f"PipelineContext missing required key: {key}")
        return self.data[key]

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def freeze(self) -> None:
        self._frozen = True

    @property
    def is_frozen(self) -> bool:
        return self._frozen

    def snapshot(self) -> Mapping[str, Any]:
        """Return an immutable, deep-copied view of the current data."""
        return MappingProxyType(deepcopy(self.data))
