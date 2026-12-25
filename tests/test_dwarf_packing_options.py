# SPDX-License-Identifier: Apache-2.0
"""Which compiler options given to a dump leave record alignment undecided."""

from __future__ import annotations

import shlex

import pytest

from abicheck.extract import dwarf_variable_alignment as alignment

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
    # Quotes join and are removed, as the compiler driver's caller does.
    "-DMSG='a -fpack-struct=1 b'": False,
    '-DMSG="-fpack-struct -g"': False,
    "'-fpack-struct=1' -g": True,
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


def test_an_unreadable_unit_is_left_to_the_walk_that_reports_it() -> None:
    class Broken:
        dwarfinfo = property(lambda self: 1 / 0)

        def get_top_DIE(self) -> None:
            raise ValueError("corrupt unit")

    assert alignment._packs_records(Broken()) is False
