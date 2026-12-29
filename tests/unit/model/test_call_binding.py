# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0

"""``model.call_binding``: the same key ``inspect.Signature`` would give."""

from __future__ import annotations

import inspect
import itertools
from collections.abc import Callable
from typing import Any

import pytest

from abicheck.model.call_binding import name_binder


def _plain(a, b): ...
def _defaults(a, b=2, c=3): ...
def _keyword_only(a, *, k, m=5): ...
def _positional_only(a, b=2, /, c=3, *, k=4): ...
def _none(): ...


_POSITIONAL = [(), (1,), (1, 7), (1, 7, 8), (1, 7, 8, 9)]
_NAMES = ("a", "b", "c", "k", "m", "", "zz")


@pytest.mark.parametrize(
    "fn", [_plain, _defaults, _keyword_only, _positional_only, _none]
)
def test_every_call_binds_as_inspect_binds_it(fn: Callable[..., Any]) -> None:
    signature = inspect.signature(fn)
    bind = name_binder(list(signature.parameters.values()))
    accepted = rejected = 0
    for args in _POSITIONAL:
        for size in range(4):
            for names in itertools.combinations(_NAMES, size):
                kwargs = {name: f"kw-{name}" for name in names}
                try:
                    bound = signature.bind(*args, **kwargs)
                except TypeError:
                    assert bind(args, kwargs) is None, (args, kwargs)
                    rejected += 1
                    continue
                bound.apply_defaults()
                assert bind(args, kwargs) == tuple(bound.arguments.values())
                accepted += 1
    assert accepted and rejected
