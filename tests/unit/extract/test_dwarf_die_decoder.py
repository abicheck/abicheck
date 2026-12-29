# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0

"""The byte-level DIE decoder against pyelftools' own ``DIE``.

The oracle is ``DIE(cu, stream, offset)``, which shares no code with
``dwarf_die_decoder``, over the binaries of ``test_dwarf_subtree_index``."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest
from elftools.dwarf.die import DIE
from elftools.elf.elffile import ELFFile

from abicheck import demangle as demangle_module
from abicheck.extract import dwarf_demangle_ahead, dwarf_die_decoder
from abicheck.extract.dwarf_subtree_index import open_indexed_dwarf_info, parent_die
from tests.test_dwarf_subtree_index import _BUILDS, _all_dies, _build

pytestmark = pytest.mark.skipif(
    not sys.platform.startswith("linux"), reason="compiles ELF shared objects"
)

_GCC = [b for b in _BUILDS if b[0] == "g++"] + [
    ("g++", ["-O2", "-gdwarf-5", "-gdwarf64"]),
    ("g++", ["-O1", "-gdwarf-5", "-gsplit-dwarf"]),
    ("g++", ["-O1", "-gdwarf-3", "-fdebug-types-section"]),
]


@pytest.fixture(params=_GCC, ids=lambda b: "".join(b[1]))
def binary(request: pytest.FixtureRequest, tmp_path: Path) -> Path:
    return _build(tmp_path, *request.param)


def _state(die: Any) -> tuple[Any, ...]:
    values = tuple((name, tuple(a)) for name, a in die.attributes.items())
    return die.offset, die.size, die.tag, die.has_children, die.abbrev_code, values


def test_every_entry_equals_the_one_pyelftools_builds(binary: Path) -> None:
    with binary.open("rb") as fh:
        compared = 0
        for cu in open_indexed_dwarf_info(ELFFile(fh)).iter_CUs():
            decoder = dwarf_die_decoder.decoder_for(cu)
            assert decoder is not None
            for die in _all_dies(cu):
                stock = _state(DIE(cu, cu.dwarfinfo.debug_info_sec.stream, die.offset))
                assert _state(die) == stock
                # Not through ``decode``, whose fallback is the oracle itself.
                assert _state(decoder._decode(die.offset)) == stock
                compared += 1
        assert compared > 3


def test_the_parent_of_an_entry_reached_by_offset(binary: Path) -> None:
    with binary.open("rb") as fh:
        parents: dict[int, int | None] = {}
        stock = ELFFile(fh).get_dwarf_info()
        for cu in stock.iter_CUs():
            for die in _all_dies(cu):
                parent = die.get_parent()
                parents[die.offset] = parent.offset if parent is not None else None
        for cu in open_indexed_dwarf_info(ELFFile(fh)).iter_CUs():
            end = dwarf_die_decoder.unit_end(cu)
            for offset in [o for o in parents if cu.cu_offset < o < end][::-1]:
                found = parent_die(cu.get_DIE_from_refaddr(offset))
                assert (found.offset if found is not None else None) == parents[offset]


def test_a_damaged_entry_raises_what_pyelftools_raises(tmp_path: Path) -> None:
    path = _build(tmp_path, "g++", ["-O0", "-gdwarf-5"])
    with path.open("rb") as fh:
        cu = next(iter(open_indexed_dwarf_info(ELFFile(fh)).iter_CUs()))
        decoder = dwarf_die_decoder.decoder_for(cu)
        assert decoder is not None
        stream = cu.dwarfinfo.debug_info_sec.stream
        raised = 0
        for offset in range(cu.cu_die_offset, cu.cu_die_offset + 300):
            results = []
            for read in (decoder.decode, lambda at: DIE(cu, stream, at)):
                try:
                    results.append(_state(read(offset)))
                except Exception as exc:  # noqa: BLE001 - the type is the result
                    results.append((type(exc), str(exc)))
                    raised += 1
            assert results[0] == results[1], hex(offset)
        assert raised


def test_another_attribute_record_is_left_to_pyelftools(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = _build(tmp_path, "g++", ["-O0", "-gdwarf-5"])
    monkeypatch.setattr(dwarf_die_decoder, "_KNOWN_RECORD", False)
    with path.open("rb") as fh:
        for cu in open_indexed_dwarf_info(ELFFile(fh)).iter_CUs():
            assert dwarf_die_decoder.decoder_for(cu) is None
            assert len(_all_dies(cu)) > 100


@pytest.mark.parametrize("count", [3, 300])
def test_unexported_functions_share_one_demangler_run(
    monkeypatch: pytest.MonkeyPatch, count: int
) -> None:
    texts = {f"_Z{len(f'f{i}')}f{i}v": f"f{i}()" for i in range(count)}
    names = list(texts)
    monkeypatch.setattr(dwarf_demangle_ahead, "linkage_name_strings", lambda _: names)
    batches: list[int] = []

    def batch(asked: list[str]) -> dict[str, str]:
        batches.append(len(asked))
        return {n: texts[n] for n in asked}

    singles: list[str] = []
    monkeypatch.setattr(demangle_module, "demangle_batch", batch)
    monkeypatch.setattr(demangle_module, "demangle", lambda n: singles.append(n))
    ask = dwarf_demangle_ahead.demangler_for(object(), {names[0]}, {"f1()"})
    answers = [ask(n) for n in names[1:]]
    assert batches == [count - 1] and singles == []
    assert answers == ["f1()", *[""] * (count - 2)]
    ask("_Z7unknownv")
    assert singles == ["_Z7unknownv"]


def test_reference_mode_reads_through_pyelftools(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ABICHECK_REFERENCE_MODE", "1")
    path = _build(tmp_path, "g++", ["-O0", "-gdwarf-5"])
    with path.open("rb") as fh:
        for cu in open_indexed_dwarf_info(ELFFile(fh)).iter_CUs():
            assert _all_dies(cu)
            assert not {"_get_cached_DIE", "_abicheck_children"} & set(vars(cu))
