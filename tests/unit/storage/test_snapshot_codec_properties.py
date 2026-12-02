# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0

"""Property tests at the snapshot codec's document boundary.

``test_storage_roundtrip_sweep`` checks each dataclass's ``to_dict``/
``from_dict`` pair in isolation. Nothing there checks the whole-document
boundary a user actually crosses: ``AbiSnapshot`` -> file bytes (under each
storage envelope) -> ``AbiSnapshot``. This module generates small snapshots
and asserts four properties across that boundary:

1. **Text idempotence.** ``snapshot_to_json`` -> ``snapshot_from_dict`` ->
   ``snapshot_to_json`` is byte-identical.
2. **Envelope transparency (ADR-059).** Writing through ``write_snapshot``
   with ``none``, ``gzip`` or ``zstd`` and reading back with ``load_snapshot``
   (which detects the envelope from magic bytes) yields the same logical
   document: ``snapshot_to_json`` of the loaded snapshot equals the canonical
   text of the original, for every envelope.
3. **Digest stability.** ``snapshot_content_digest`` is unchanged by the trip.
4. **Declared content survives.** Function and variable identities, and their
   parameter names, come back exactly as written.

The oracle is the stored form itself (its canonical JSON text and digest),
not the helpers under test re-used on both sides.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings, strategies as st

from abicheck.model import AbiSnapshot, Function, Param, Variable
from abicheck.serialization import load_snapshot, snapshot_from_dict, snapshot_to_json
from abicheck.storage.snapshot_codec import write_snapshot
from abicheck.storage.snapshot_encode import snapshot_content_digest

pytestmark = pytest.mark.slow

_IDENT = st.from_regex(r"[A-Za-z_][A-Za-z0-9_]{0,11}", fullmatch=True)
_QUALIFIED = st.builds(lambda a, b: f"{a}::{b}", _IDENT, _IDENT)
_NAME = st.one_of(_IDENT, _QUALIFIED)


@st.composite
def _params(draw: st.DrawFn) -> list[Param]:
    names = draw(st.lists(_IDENT, min_size=0, max_size=4, unique=True))
    return [Param(name=n, type=draw(_NAME)) for n in names]


@st.composite
def _functions(draw: st.DrawFn) -> list[Function]:
    names = draw(st.lists(_IDENT, min_size=0, max_size=5, unique_by=lambda s: s))
    out: list[Function] = []
    for n in names:
        out.append(
            Function(
                name=n,
                mangled=f"_Z{len(n)}{n}v",
                return_type=draw(_NAME),
                params=draw(_params()),
            )
        )
    return out


@st.composite
def _variables(draw: st.DrawFn) -> list[Variable]:
    names = draw(st.lists(_IDENT, min_size=0, max_size=4, unique=True))
    return [Variable(name=n, mangled=f"_V{len(n)}{n}", type=draw(_NAME)) for n in names]


@st.composite
def _snapshots(draw: st.DrawFn) -> AbiSnapshot:
    return AbiSnapshot(
        library=draw(_IDENT),
        version=draw(st.from_regex(r"[0-9]{1,2}\.[0-9]{1,2}", fullmatch=True)),
        functions=draw(_functions()),
        variables=draw(_variables()),
    )


def _identities(snap: AbiSnapshot) -> dict[str, object]:
    """The declared content a reader must recover, as plain comparable data."""
    return {
        "functions": sorted(
            (f.name, f.mangled, f.return_type, tuple(p.name for p in f.params))
            for f in snap.declarations.functions
        ),
        "variables": sorted(
            (v.name, v.mangled, v.type) for v in snap.declarations.variables
        ),
    }


_SETTINGS = settings(
    max_examples=40,
    deadline=None,
    database=None,
    suppress_health_check=[HealthCheck.too_slow],
)


@_SETTINGS
@given(snap=_snapshots())
def test_text_round_trip_is_idempotent(snap: AbiSnapshot) -> None:
    text = snapshot_to_json(snap)
    restored = snapshot_from_dict(json.loads(text))
    assert snapshot_to_json(restored) == text


@_SETTINGS
@given(snap=_snapshots())
def test_every_envelope_round_trips_to_the_same_document(snap: AbiSnapshot) -> None:
    canonical = snapshot_to_json(snap)
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        for compression, suffix in (
            ("none", ".abi.json"),
            ("gzip", ".abi.json.gz"),
            ("zstd", ".abi.json.zst"),
        ):
            path = base / f"snap{suffix}"
            write_snapshot(snap, path, compression=compression)
            restored = load_snapshot(path)
            assert snapshot_to_json(restored) == canonical, compression


@_SETTINGS
@given(snap=_snapshots())
def test_content_digest_is_stable_across_the_trip(snap: AbiSnapshot) -> None:
    restored = snapshot_from_dict(json.loads(snapshot_to_json(snap)))
    assert snapshot_content_digest(restored) == snapshot_content_digest(snap)


@_SETTINGS
@given(snap=_snapshots())
def test_declared_identities_survive_a_file_round_trip(snap: AbiSnapshot) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "snap.abi.json.zst"
        write_snapshot(snap, path, compression="zstd")
        restored = load_snapshot(path)
    assert _identities(restored) == _identities(snap)
