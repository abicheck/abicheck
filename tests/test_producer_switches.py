# SPDX-License-Identifier: Apache-2.0
"""The command line in ``DW_AT_producer``: text inside an argument is no switch."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from abicheck.compare.glibcxx_dual_abi import selection_from_producer_flags
from abicheck.extract.dwarf_reduced_units import omits_declarations
from abicheck.extract.dwarf_vector_passing import register_bytes
from abicheck.model.producer_switches import producer_words
from abicheck.model.stack_protector import level_from_producer
from abicheck.model.target_isa import parse_producer_target_isa

_CLANG = "clang version 18.1.3 /usr/bin/clang -O2 "


def _escaped(argument: str) -> str:
    """As Clang's ``EscapeSpacesAndBackslashes`` writes *argument*."""
    return "".join(f"\\{c}" if c in " \\" else c for c in argument)


@pytest.mark.parametrize(
    "arguments",
    [
        ["-g", "-O2"],
        ["-D", "NOTE=hi -mavx", "-g1"],
        ["-D", "PATH=C:\\", "-mavx"],
        ["-D", "a \\ b\\\\ c", "-x"],
    ],
)
def test_each_argument_stays_whole(arguments: list[str]) -> None:
    words = producer_words(" ".join(map(_escaped, arguments)))
    assert words == [_escaped(a) for a in arguments]


@pytest.mark.parametrize(
    "front_end", ["GNU C17 13.3.0", "GNU GIMPLE 7.5.0", "GNU C++14"]
)
@pytest.mark.parametrize("end", ["\\", "\\\\"])
def test_gcc_escapes_nothing(front_end: str, end: str) -> None:
    said = f"{front_end} -fprofile-dir=C:{end} -fstack-protector-all -mavx -g"
    plain = said.replace(end, "")
    assert producer_words(said) == said.split()
    assert level_from_producer(said) == level_from_producer(plain)
    assert register_bytes(said) == register_bytes(plain)


@pytest.mark.parametrize(
    ("switch", "read"),
    [
        ("-mavx", register_bytes),
        ("-march=skylake-avx512", register_bytes),
        ("-mavx2", parse_producer_target_isa),
        ("-fstack-protector-all", level_from_producer),
        (
            "-D_GLIBCXX_USE_CXX11_ABI=0",
            lambda p: selection_from_producer_flags(producer_words(p)),
        ),
    ],
)
def test_a_switch_inside_an_argument_is_not_applied(switch: str, read) -> None:
    assert read(_CLANG + rf"-D NOTE=hi\ {switch}") == read(_CLANG)
    assert read(f"{_CLANG}{switch}") != read(_CLANG)


@pytest.mark.parametrize(
    ("text", "omitted"), [(r"-D X=a\ -g1 -g", False), ("-g -g1", True)]
)
def test_a_debug_level_inside_an_argument_is_not_applied(
    text: str, omitted: bool
) -> None:
    named = {"DW_AT_producer": SimpleNamespace(value=(_CLANG + text).encode())}
    top = SimpleNamespace(attributes=named, iter_children=lambda: iter(()))
    assert omits_declarations(top) is omitted


@pytest.mark.parametrize("tail", ["load", "store"])
@pytest.mark.parametrize("sign", ["", "no-"])
@pytest.mark.parametrize("arch", ["x86-64", "haswell", "skylake-avx512"])
def test_a_tuning_switch_enables_no_register(tail: str, sign: str, arch: str) -> None:
    base = f"GNU C17 13.3.0 -march={arch} -g"
    tuned = f"{base} -m{sign}avx256-split-unaligned-{tail}"
    assert register_bytes(tuned) == register_bytes(base)
