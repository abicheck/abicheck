# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""Simulate a generation head for a test, in every module that reads it.

The generation heads are bound by name in more than one module (the clock in
``generation_ledger``, the reader decision in ``reader_compatibility``, the
rewrite selection in ``generation_migrations``). Patching only the ledger would
leave the reader and the migrations on the real value, so a test that pretends
this build is one generation newer would not be testing the code it names.
"""

from __future__ import annotations

from typing import Any

import pytest

from abicheck.storage import (
    generation_ledger,
    generation_migrations,
    reader_compatibility,
)

#: Every module that holds a generation head as its own module attribute.
_BINDING_MODULES = (generation_ledger, reader_compatibility, generation_migrations)


def patch_generation_axis(
    monkeypatch: pytest.MonkeyPatch, name: str, value: Any
) -> None:
    """Set the head *name* (e.g. ``"EXTRACTOR_GENERATION"``) to *value* wherever
    a module reads it by name. A module that does not bind that head is skipped."""
    for module in _BINDING_MODULES:
        if hasattr(module, name):
            monkeypatch.setattr(module, name, value)
