"""Access widening is reported as a COMPATIBLE change (ADR-096).

Oracle: the C++ access lattice private < protected < public. Any move up the
lattice must be reported as ``*_ACCESS_WIDENED`` (never as the narrowing
kind), any move down as ``*_ACCESS_CHANGED``, and no move as neither. The
test sweeps all nine (old, new) pairs for both fields and methods instead of
one reported input.
"""

from __future__ import annotations

import itertools

import pytest

from abicheck.checker import ChangeKind, Verdict, compare
from abicheck.model import AbiSnapshot, AccessLevel, Function, RecordType, TypeField

_RANK = {AccessLevel.PRIVATE: 0, AccessLevel.PROTECTED: 1, AccessLevel.PUBLIC: 2}
_PAIRS = list(itertools.product(_RANK, _RANK))


def _snap(**kw: object) -> AbiSnapshot:
    return AbiSnapshot(
        library="libtest.so.1",
        version="1",
        from_headers=True,
        ast_producer="castxml",
        **kw,
    )


def _kinds(r) -> set[ChangeKind]:
    return {c.kind for c in r.changes}


def _field_snap(access: AccessLevel) -> AbiSnapshot:
    t = RecordType(
        name="Cls",
        kind="class",
        size_bits=32,
        fields=[TypeField("data", "int", 0, access=access)],
    )
    return _snap(types=[t])


def _method_snap(access: AccessLevel) -> AbiSnapshot:
    f = Function(
        name="Cls::run",
        mangled="_ZN3Cls3runEv",
        return_type="void",
        is_extern_c=False,
        access=access,
    )
    t = RecordType(name="Cls", kind="class", size_bits=8)
    return _snap(functions=[f], types=[t])


@pytest.mark.parametrize(
    ("build", "changed", "widened"),
    [
        (_field_snap, ChangeKind.FIELD_ACCESS_CHANGED, ChangeKind.FIELD_ACCESS_WIDENED),
        (
            _method_snap,
            ChangeKind.METHOD_ACCESS_CHANGED,
            ChangeKind.METHOD_ACCESS_WIDENED,
        ),
    ],
    ids=["field", "method"],
)
@pytest.mark.parametrize(("old", "new"), _PAIRS, ids=lambda a: a.value)
def test_access_lattice(build, changed, widened, old, new) -> None:
    kinds = _kinds(compare(build(old), build(new)))
    up = _RANK[new] > _RANK[old]
    down = _RANK[new] < _RANK[old]
    assert (widened in kinds) is up
    assert (changed in kinds) is down


@pytest.mark.parametrize("build", [_field_snap, _method_snap], ids=["field", "method"])
def test_widening_alone_is_compatible(build) -> None:
    r = compare(build(AccessLevel.PRIVATE), build(AccessLevel.PUBLIC))
    assert r.verdict == Verdict.COMPATIBLE
