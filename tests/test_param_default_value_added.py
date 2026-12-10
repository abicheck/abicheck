"""``param_default_value_added``: a parameter that gains a default argument
is reported (COMPATIBLE), under the same header-awareness and producer
guards as its removal and change."""

from __future__ import annotations

from abicheck.checker import compare
from abicheck.checker_policy import ChangeKind
from abicheck.model import AbiSnapshot, Param
from tests.test_diff_symbols_deep import _kinds, _pub_func, _snap


def test_default_value_added() -> None:
    f_v1 = _pub_func(
        "connect",
        "_Z7connectv",
        params=[Param(name="timeout", type="int", default=None)],
    )
    f_v2 = _pub_func(
        "connect",
        "_Z7connectv",
        params=[Param(name="timeout", type="int", default="30")],
    )
    r = compare(_snap(functions=[f_v1]), _snap(functions=[f_v2]))
    added = [c for c in r.changes if c.kind is ChangeKind.PARAM_DEFAULT_VALUE_ADDED]
    assert len(added) == 1
    assert (added[0].old_value, added[0].new_value) == (None, "30")
    assert r.verdict.value == "COMPATIBLE"


def test_clang_only_hybrid_function_not_reported_as_added() -> None:
    # The mirror of the removal guard below: clang-provenanced defaults on
    # the old side and castxml's on the new side are different producers,
    # so a default only castxml recorded is not an addition.
    f_v1 = _pub_func(
        "connect",
        "_Z7connectv",
        params=[Param(name="timeout", type="int", default=None)],
    )
    f_v2 = _pub_func(
        "connect",
        "_Z7connectv",
        params=[Param(name="timeout", type="int", default="30")],
    )
    common = {"from_headers": True, "ast_producer": "hybrid"}
    old = AbiSnapshot(
        library="libtest.so.1",
        version="1.0",
        functions=[f_v1],
        fact_provenance={"func:_Z7connectv:param_defaults": "clang"},
        **common,
    )
    new = AbiSnapshot(
        library="libtest.so.1",
        version="1.0",
        functions=[f_v2],
        fact_provenance={"func:_Z7connectv:param_defaults": "castxml"},
        **common,
    )
    assert ChangeKind.PARAM_DEFAULT_VALUE_ADDED not in _kinds(compare(old, new))
