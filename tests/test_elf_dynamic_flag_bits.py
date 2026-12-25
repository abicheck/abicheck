# SPDX-License-Identifier: Apache-2.0
"""Each bit of DT_FLAGS and DT_FLAGS_1 states one fact and no other."""

from __future__ import annotations

from itertools import combinations
from types import SimpleNamespace

import pytest

from abicheck.elf_metadata import ElfMetadata
from abicheck.extract.elf_dynamic_tags import (
    apply_dt_flags,
    apply_dt_flags_1,
    apply_simple_dynamic_tag,
)

#: Bit -> fact, from the ELF gABI (DT_FLAGS) and glibc's <elf.h> (DT_FLAGS_1).
_DT_FLAGS = {
    0x1: "ORIGIN",
    0x2: "is_symbolic",
    0x4: "has_textrel",
    0x8: "bind_now",
    0x10: "has_static_tls",
}
_DT_FLAGS_1 = {
    0x1: "bind_now",
    0x8: "NODELETE",
    0x10: "NOOPEN",
    0x80: "ORIGIN",
    0x08000000: "is_pie",
}
_FACTS = ("bind_now", "has_static_tls", "is_symbolic", "has_textrel", "is_pie")


def _read(meta: ElfMetadata) -> set[str]:
    return {name for name in _FACTS if getattr(meta, name)}


@pytest.mark.parametrize(
    ("apply", "bits"), [(apply_dt_flags, _DT_FLAGS), (apply_dt_flags_1, _DT_FLAGS_1)]
)
def test_every_combination_of_bits_states_exactly_its_facts(apply, bits) -> None:
    for size in range(len(bits) + 1):
        for chosen in combinations(bits, size):
            meta, names = ElfMetadata(), set()
            # A bit abicheck does not use must change nothing.
            apply(sum(chosen) | 0x40000000, meta, names)
            assert _read(meta) | names == {bits[bit] for bit in chosen}


@pytest.mark.parametrize(
    ("tag", "fact"),
    [
        ("DT_SYMBOLIC", "is_symbolic"),
        ("DT_TEXTREL", "has_textrel"),
        ("DT_BIND_NOW", "bind_now"),
    ],
)
def test_a_tag_of_its_own_states_the_same_fact(tag: str, fact: str) -> None:
    meta = ElfMetadata()
    assert apply_simple_dynamic_tag(tag, SimpleNamespace(), meta)
    assert _read(meta) == {fact}


def test_an_unknown_tag_is_left_to_the_caller() -> None:
    meta = ElfMetadata()
    for tag in ("DT_HASH", 0x6FFFFFFF):
        assert not apply_simple_dynamic_tag(tag, SimpleNamespace(), meta)
    assert _read(meta) == set()
