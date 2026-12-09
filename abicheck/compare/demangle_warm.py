# SPDX-License-Identifier: Apache-2.0
"""Warm the process-wide demangle cache once per comparison.

About forty call sites demangle one name at a time (``demangle``,
``demangle_one_batched``). Each is a cache hit when some earlier batch
covered the name. On a miss it runs its own ``c++filt`` process, because
the optional in-process ``cxxfilt`` module is usually absent. Which names
a batch has already covered depends on detector order. On a 2,500-class
library, one site that ran before any batch forked ``c++filt`` 7,500
times, about 30% of the comparison.

Batching every name the comparison can ask about up front makes every
later single-name call a hit, whatever the order. The demangled text is
the same: ``demangle_batch`` and the single-name path share one cache.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

__all__ = ["comparison_demangle_scope"]

# Bound memory while allowing a full batch for large release pairs such as oneCCL.
_COMPARISON_CACHE_MAX = 262_144
_retain_batch: ContextVar[bool] = ContextVar(
    "retain_comparison_demangle_batch", default=False
)


def comparison_mangled_names(*snapshots: Any) -> list[str]:
    """Every declaration and exported-symbol name of *snapshots*, deduplicated,
    in first-seen order."""
    seen: dict[str, None] = {}
    for snap in snapshots:
        if snap is None:
            continue
        # A stand-in subject without declarations (a test double, a
        # partially built view) contributes nothing rather than failing.
        decls = getattr(snap, "declarations", None)
        if decls is None:
            continue
        for group in (decls.functions, decls.variables):
            for decl in group:
                if decl.mangled:
                    seen[decl.mangled] = None
        elf = getattr(snap, "elf", None)
        if elf is not None:
            for sym in elf.symbols:
                if sym.name:
                    seen[sym.name] = None
    return list(seen)


@contextmanager
def comparison_demangle_scope(*snapshots: Any) -> Iterator[None]:
    """Keep oversized demangle batches alive for one comparison."""
    from ..demangle import _BATCH_CACHE_MAX, _comparison_demangled, demangle_batch
    from ..model.execution_cache import reference_mode

    if reference_mode():
        yield
        return
    names = comparison_mangled_names(*snapshots)
    if len(names) <= _BATCH_CACHE_MAX:
        demangle_batch(names)
    elif len(names) <= _COMPARISON_CACHE_MAX:
        retain = _retain_batch.get() and _comparison_demangled.get() is None
        token = _comparison_demangled.set(demangle_batch(names))
        try:
            yield
        finally:
            if not retain:
                _comparison_demangled.reset(token)
        return
    yield


@contextmanager
def retain_demangled_names() -> Iterator[None]:
    """Keep the detector batch available to later stages of a comparison."""
    from ..demangle import _comparison_demangled

    batch_token = _comparison_demangled.set(None)
    scope_token = _retain_batch.set(True)
    try:
        yield
    finally:
        _retain_batch.reset(scope_token)
        _comparison_demangled.reset(batch_token)
