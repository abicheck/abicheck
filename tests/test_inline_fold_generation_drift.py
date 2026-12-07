"""A stored header snapshot from before extractor generation 137 against a
fresh dump: no inline transition for an unchanged declaration.

Before generation 137 clang's redeclaration fold set ``is_inline`` without
``is_inline_fact``, so a stored clang (or hybrid) snapshot recorded a
function declared once and later defined ``inline`` as non-inline. The
oracle is the declaration itself: it did not change, so neither operand
order may report FUNC_BECAME_INLINE/FUNC_LOST_INLINE, while a real
transition between two current snapshots, and any castxml pair, still is.
"""

from __future__ import annotations

import itertools

import pytest

from abicheck.checker import compare
from abicheck.model import AbiSnapshot, Function, ScopeOrigin, Visibility
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.storage.snapshot_codec import decode_snapshot, snapshot_to_dict

_INLINE_KINDS = {ChangeKind.FUNC_BECAME_INLINE, ChangeKind.FUNC_LOST_INLINE}


def _snap(
    producer: str, *, inline: bool, version: str = "1", source: str = "clang"
) -> AbiSnapshot:
    """*source*: for a hybrid snapshot, the backend the function came from."""
    return AbiSnapshot(
        library="libh.so.1",
        version=version,
        functions=[
            Function(
                name="helper",
                mangled="_Z6helperv",
                return_type="int",
                visibility=Visibility.PUBLIC,
                origin=ScopeOrigin.PUBLIC_HEADER,
                is_inline=inline,
            )
        ],
        from_headers=True,
        ast_producer=producer,
        fact_provenance=(
            {"func:_Z6helperv:visibility": source} if producer == "hybrid" else {}
        ),
    )


def _stored(snap: AbiSnapshot, generation: int) -> AbiSnapshot:
    snap.fact_generations = (generation, 6, 0)
    return decode_snapshot(snapshot_to_dict(snap))[0]


def _inline_findings(old: AbiSnapshot, new: AbiSnapshot) -> set[ChangeKind]:
    return {c.kind for c in compare(old, new).changes} & _INLINE_KINDS


#: (producer, the hybrid function's source backend): the artifact lives in
#: clang's fold, so only a clang-produced inline fact is untrustworthy.
_SOURCES = (
    ("clang", "clang"),
    ("hybrid", "clang"),
    ("hybrid", "castxml"),
    ("castxml", "castxml"),
)
_GENERATIONS = (0, 120, 136, 137, 138)


@pytest.mark.parametrize(
    ("producer", "source", "generation", "stored_is_old"),
    [
        (p, s, g, o)
        for (p, s), g, o in itertools.product(_SOURCES, _GENERATIONS, (True, False))
    ],
)
def test_stored_generation_decides_whether_inline_is_trusted(
    producer: str, source: str, generation: int, stored_is_old: bool
) -> None:
    # The stored side carries the pre-137 artifact (non-inline); the fresh
    # dump records the same declaration as inline.
    stored = _stored(_snap(producer, inline=False, source=source), generation)
    fresh = _snap(producer, inline=True, version="2", source=source)
    old, new = (stored, fresh) if stored_is_old else (fresh, stored)
    stale = source == "clang" and generation < 137
    # A clang snapshot's whole family is stale; a hybrid one keeps the family
    # and declines only its clang-produced declarations.
    assert ("inline" in stored.stale_fact_families) is (stale and producer == "clang")
    findings = _inline_findings(old, new)
    if stale:
        assert findings == set()
    else:
        assert findings == {
            ChangeKind.FUNC_BECAME_INLINE
            if stored_is_old
            else ChangeKind.FUNC_LOST_INLINE
        }


@pytest.mark.parametrize("producer", ("clang", "hybrid", "castxml"))
def test_a_fresh_dump_is_never_stale(producer: str) -> None:
    assert _snap(producer, inline=True).stale_fact_families == frozenset()


def test_staleness_survives_a_re_save() -> None:
    stored = _stored(_snap("clang", inline=False), 136)
    again = decode_snapshot(snapshot_to_dict(stored))[0]
    assert "inline" in again.stale_fact_families
