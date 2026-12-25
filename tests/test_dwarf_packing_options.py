# SPDX-License-Identifier: Apache-2.0
"""Which compiler options given to a dump leave record alignment undecided."""

from __future__ import annotations

import shlex
from pathlib import Path

import pytest

from abicheck.compile_context import CompileContext
from abicheck.extract import dwarf_variable_alignment as alignment
from abicheck.model import AbiSnapshot
from abicheck.workflows.dump.image_dwarf import with_image_dwarf

#: Command line -> whether GCC and Clang pack a plain record under it.
_LINES = {
    "": False,
    "-O2 -g": False,
    "-fpack-struct": True,
    "-fpack-struct=1": True,
    "-fno-pack-struct": False,
    "-fpack-struct -fno-pack-struct": False,
    "-fno-pack-struct -fpack-struct": True,
    "-fpack-struct=2 -fno-pack-struct": True,
    "-fpack-struct=2 -O2 -fno-pack-struct -g": True,
    # Double quotes: Windows takes a single quote as text.
    '-DMSG="a -fpack-struct=1 b"': False,
    '-DMSG="-fpack-struct -g"': False,
    '"-fpack-struct=1" -g': True,
}


class _Unit:
    """A compilation unit whose producer states no option."""

    def get_top_DIE(self) -> _Unit:
        return self

    attributes: dict[str, object] = {}


@pytest.mark.parametrize("as_tokens", [False, True])
@pytest.mark.parametrize("line", _LINES)
def test_the_options_of_the_dump_hold_for_its_units(line: str, as_tokens: bool) -> None:
    @alignment.build_packing_scoped
    def dump(**_options: object) -> bool:
        return alignment._packs_records(_Unit())

    options = (
        {"gcc_option_tokens": tuple(shlex.split(line))}
        if as_tokens
        else {"gcc_options": line}
    )
    assert dump(**options) is _LINES[line]
    # Nothing of one dump is left for the next.
    assert dump() is False


@pytest.mark.parametrize("tokens", [(), ("-fpack-struct=1",)])
def test_a_malformed_option_string_leaves_the_tokens(tokens: tuple[str, ...]) -> None:
    @alignment.build_packing_scoped
    def dump(**_options: object) -> bool:
        return alignment._packs_records(_Unit())

    broken = '-DNAME="unterminated'
    assert dump(gcc_options=broken, gcc_option_tokens=tokens) is bool(tokens)


@pytest.mark.parametrize("line", _LINES)
def test_a_mach_o_or_pe_dump_reads_its_compile_context(line: str) -> None:
    seen = []

    def builder(_path: Path, **_options: object) -> AbiSnapshot:
        seen.append(alignment._packs_records(_Unit()))
        return AbiSnapshot(library="l", version="1", from_headers=True)

    dump = with_image_dwarf(builder)
    dump(Path("l"), compile=CompileContext(gcc_options=line))
    dump(Path("l"), compile=CompileContext(gcc_option_tokens=tuple(shlex.split(line))))
    dump(Path("l"), compile=None)
    assert seen == [_LINES[line], _LINES[line], False]


def test_an_unreadable_unit_is_left_to_the_walk_that_reports_it() -> None:
    class Broken:
        dwarfinfo = property(lambda self: 1 / 0)

        def get_top_DIE(self) -> None:
            raise ValueError("corrupt unit")

    assert alignment._packs_records(Broken()) is False
