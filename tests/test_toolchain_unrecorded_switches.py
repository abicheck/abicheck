# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""A side whose producer string records no switches says nothing about flags.

clang, and gcc with ``-gno-record-gcc-switches``, write a producer string
with no command line. A flag absent there was not removed (or not newly
added); it was unrecorded. Every flag bucket the toolchain diffs read is
covered in both directions, against an oracle that reads the producer
strings directly.
"""

from __future__ import annotations

import pytest

from abicheck.checker import ChangeKind, compare
from abicheck.dwarf_advanced import AdvancedDwarfMetadata, ToolchainInfo
from abicheck.model import AbiSnapshot, Function, Visibility

#: (bucket, flag, finding the diff emits when the flag appears or vanishes)
_BUCKETS = [
    ("abi_flags", "-fshort-enums", ChangeKind.TOOLCHAIN_FLAG_DRIFT),
    ("vector_abi_flags", "-mveclibabi=svml", ChangeKind.VECTOR_ABI_CHANGED),
    ("wchar_flags", "-fshort-wchar", ChangeKind.WCHAR_MODEL_CHANGED),
]
_PRODUCERS = {
    "recorded": "GNU C17 13.3.0 -mtune=generic -O2",
    "unrecorded-gcc": "GNU C17 13.3.0",
    "unrecorded-clang": "clang version 18.1.3",
    # A producer string with only a version and target but a switch-shaped
    # token is still a recorded command line.
    "recorded-minimal": "GNU C17 13.3.0 -O0",
}
# A side with no producer string and no flags is not here: it reads as
# advanced DWARF never collected, which disables the toolchain diffs
# altogether (``dwarf_facts`` presence check), recorded or not.


def _snap(producer: str, bucket: str, flags: set[str]) -> AbiSnapshot:
    toolchain = ToolchainInfo(producer_string=producer, compiler="GCC")
    setattr(toolchain, bucket, set(flags))
    return AbiSnapshot(
        library="lib.so",
        version="1.0",
        functions=[
            Function(
                name="foo",
                mangled="foo",
                return_type="void",
                visibility=Visibility.PUBLIC,
            )
        ],
        dwarf_advanced=AdvancedDwarfMetadata(has_dwarf=True, toolchain=toolchain),
    )


def _flags_known(producer: str) -> bool:
    """Oracle: the producer string carries a ``-`` switch."""
    return any(t.startswith("-") for t in producer.split())


@pytest.mark.parametrize(("bucket", "flag", "kind"), _BUCKETS)
@pytest.mark.parametrize("bare", list(_PRODUCERS))
@pytest.mark.parametrize("direction", ["removed", "added"])
def test_a_flag_is_changed_only_where_the_bare_side_records_switches(
    bucket, flag, kind, bare, direction
):
    with_flag = _snap(_PRODUCERS["recorded"] + f" {flag}", bucket, {flag})
    without = _snap(_PRODUCERS[bare], bucket, set())
    old, new = (with_flag, without) if direction == "removed" else (without, with_flag)
    kinds = {c.kind for c in compare(old, new).changes}
    assert (kind in kinds) is _flags_known(_PRODUCERS[bare])


@pytest.mark.parametrize(("bucket", "flag", "kind"), _BUCKETS)
def test_a_flag_parsed_on_the_bare_side_makes_its_switches_known(bucket, flag, kind):
    """A side that yielded any flag did record its command line, even if its
    producer string is a bare label (an MSVC PDB producer, say)."""
    other = "-fno-common" if bucket != "abi_flags" else "-mabi=ms"
    with_flag = _snap(_PRODUCERS["recorded"] + f" {flag}", bucket, {flag})
    without = _snap("MSVC 19.40 (x64)", bucket, {other})
    assert kind in {c.kind for c in compare(with_flag, without).changes}
