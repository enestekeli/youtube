"""
Unit tests for PipelineContext.

Copy-on-write contract:
  - set()      : deepcopies the value before storing (write protection)
  - get()      : returns stored reference directly — do NOT mutate
  - get_copy() : returns a deepcopy — safe to mutate locally
  - require()  : like get() but raises KeyError when missing
  - freeze()   : prevents any further mutation
  - snapshot() : returns a read-only MappingProxyType deepcopy
"""

import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import pytest
from pathlib import Path
from pipeline.context import PipelineContext


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def make_ctx(**kwargs) -> PipelineContext:
    return PipelineContext(run_id="r1", session_id="s1", attempt=1, **kwargs)


# ---------------------------------------------------------------------------
# set() — write-side protection
# ---------------------------------------------------------------------------

def test_set_isolates_caller_mutation():
    """Mutating the original dict after set() must NOT affect stored value."""
    ctx = make_ctx()
    original = {"tags": ["a"]}
    ctx.set("meta", original)

    original["tags"].append("b")   # caller mutates their own dict

    assert ctx.get("meta") == {"tags": ["a"]}


def test_set_isolates_nested_caller_mutation():
    """Nested mutations by the caller after set() must not affect context."""
    ctx = make_ctx()
    nested = {"inner": [1, 2, 3]}
    ctx.set("data", nested)
    nested["inner"].append(4)

    assert ctx.get("data") == {"inner": [1, 2, 3]}


# ---------------------------------------------------------------------------
# get() — read-side is a direct reference (lazy)
# ---------------------------------------------------------------------------

def test_get_returns_direct_reference_for_mutable():
    """get() returns a reference; mutating it affects the stored value."""
    ctx = make_ctx()
    ctx.set("meta", {"tags": ["a"]})

    ref = ctx.get("meta")
    ref["tags"].append("b")   # intentional in-place mutation via ref

    # Under copy-on-write semantics, this DOES mutate the stored copy.
    assert ctx.get("meta") == {"tags": ["a", "b"]}


def test_get_returns_same_reference_for_immutable():
    """Immutable types should be returned as-is (no copy overhead)."""
    ctx = make_ctx()
    p = Path("outputs/video.mp4")
    ctx.set("path", p)

    assert ctx.get("path") is p


def test_get_returns_default_when_missing():
    ctx = make_ctx()
    assert ctx.get("missing_key") is None
    assert ctx.get("missing_key", "default") == "default"


# ---------------------------------------------------------------------------
# get_copy() — defensive copy for callers that need to mutate locally
# ---------------------------------------------------------------------------

def test_get_copy_returns_defensive_copy():
    """get_copy() must return a copy that can be mutated without touching context."""
    ctx = make_ctx()
    ctx.set("meta", {"tags": ["a"]})

    copy = ctx.get_copy("meta")
    copy["tags"].append("b")

    assert ctx.get("meta") == {"tags": ["a"]}


def test_get_copy_returns_same_for_immutable():
    """For immutable types, get_copy() should return the value as-is."""
    ctx = make_ctx()
    ctx.set("count", 42)
    assert ctx.get_copy("count") == 42


# ---------------------------------------------------------------------------
# require()
# ---------------------------------------------------------------------------

def test_require_raises_on_missing():
    ctx = make_ctx()
    with pytest.raises(KeyError, match="missing_key"):
        ctx.require("missing_key")


def test_require_returns_stored_value():
    ctx = make_ctx()
    ctx.set("score", 0.95)
    assert ctx.require("score") == 0.95


# ---------------------------------------------------------------------------
# freeze()
# ---------------------------------------------------------------------------

def test_freeze_blocks_set():
    ctx = make_ctx()
    ctx.set("k1", "v1")
    ctx.freeze()

    assert ctx.is_frozen is True
    with pytest.raises(RuntimeError):
        ctx.set("k2", "v2")


def test_freeze_blocks_update():
    ctx = make_ctx()
    ctx.freeze()
    with pytest.raises(RuntimeError):
        ctx.update({"k": "v"})


def test_get_still_works_after_freeze():
    ctx = make_ctx()
    ctx.set("answer", 42)
    ctx.freeze()
    assert ctx.get("answer") == 42


# ---------------------------------------------------------------------------
# snapshot()
# ---------------------------------------------------------------------------

def test_snapshot_is_read_only_mapping():
    ctx = make_ctx()
    ctx.set("k1", {"a": 1})
    snap = ctx.snapshot()

    assert snap["k1"] == {"a": 1}
    with pytest.raises(TypeError):
        snap["k2"] = "x"  # type: ignore[index]


def test_snapshot_is_isolated_from_context():
    """Mutating the snapshot must not affect the context and vice-versa."""
    ctx = make_ctx()
    ctx.set("lst", [1, 2, 3])
    snap = ctx.snapshot()

    # Mutate the context after snapshot
    ctx.set("lst", [1, 2, 3, 4])

    assert list(snap["lst"]) == [1, 2, 3]
