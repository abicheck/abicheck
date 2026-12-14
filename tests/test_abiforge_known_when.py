"""The declarative ``When`` clauses of ``abiforge/known.py``.

Each shipped entry's ``when`` is data. The oracle here is a hand-written table
of configurations per entry, stated in the test, not the implementation's own
helper. The conversion from the former lambdas was checked over the full
configuration grid by a one-off script; these cases keep the scope pinned.
"""

from __future__ import annotations

import pytest

from abiforge.known import KNOWN, When, known_mismatch
from abiforge.model.config import STANDARD_BY_NAME, Config, Flags, Toolchain

GCC = Toolchain("gcc", 14, "gcc-14", "g++-14")
CLANG = Toolchain("clang", 19, "clang-19", "clang++-19")
MSVC = Toolchain("msvc", 19, "cl", "cl")
STD = STANDARD_BY_NAME["c++20"]
ELF = ("linux", "elf")
PE = ("win32", "pe")


def _cfg(
    producer: Toolchain = GCC,
    *,
    platform: tuple[str, str] = ELF,
    stripped: bool = True,
    build_data: bool = False,
    backend: str = "castxml",
    **flags: object,
) -> Config:
    return Config(
        std=STD,
        producer=producer,
        flags=Flags(**flags),  # type: ignore[arg-type]
        platform=platform,
        evidence="headers",
        stripped=stripped,
        build_data=build_data,
        header_backend=backend,
    )


def _entry(name: str):
    return next(e for e in KNOWN if e.op == name)


def test_empty_when_matches_every_config():
    assert When().matches(_cfg())
    assert When().matches(_cfg(GCC, platform=PE, stripped=False, pack=1))


@pytest.mark.parametrize(
    ("config", "expected"),
    [
        (_cfg(pack=1), True),
        (_cfg(pack=1, backend="clang"), True),
        (_cfg(pack=1, build_data=True), False),
        (_cfg(pack=None), False),
        (_cfg(pack=2), False),
        (_cfg(pack=1, stripped=False), False),
    ],
)
def test_array_grown_into_padding_is_stripped_pack1_without_build_data(
    config, expected
):
    assert _entry("array_grown_into_padding").when.matches(config) is expected


@pytest.mark.parametrize(
    ("config", "expected"),
    [
        # No header backend receives the flag: each reads the same gap
        # (measured on castxml and gcc as well as clang, 2026-12-14).
        (_cfg(pack=1, backend="clang"), True),
        (_cfg(pack=1, backend="castxml"), True),
        (_cfg(pack=1, backend="gcc"), True),
        (_cfg(pack=None, backend="clang"), False),
        (_cfg(pack=1, backend="clang", build_data=True), False),
        (_cfg(pack=1, backend="castxml", stripped=False), False),
    ],
)
def test_field_removed_without_shrink_covers_every_header_backend(config, expected):
    assert _entry("field_removed_without_shrink").when.matches(config) is expected


@pytest.mark.parametrize(
    ("config", "expected"),
    [
        (_cfg(short_enums=True), True),
        (_cfg(short_enums=False), False),
        (_cfg(short_enums=True, build_data=True), False),
        (_cfg(short_enums=True, stripped=False), False),
    ],
)
def test_enum_underlying_narrow_is_stripped_short_enums_without_build_data(
    config, expected
):
    assert _entry("enum_underlying_narrow").when.matches(config) is expected


@pytest.mark.parametrize(
    ("config", "expected"),
    [
        (_cfg(GCC, platform=PE), True),
        (_cfg(GCC, platform=ELF), False),
        (_cfg(CLANG, platform=PE), False),
        (_cfg(MSVC, platform=PE), False),
    ],
)
def test_rebuild_optimized_is_pe_on_the_gcc_family(config, expected):
    assert _entry("rebuild_optimized").when.matches(config) is expected


def test_known_mismatch_selects_the_entry_whose_when_holds():
    config = _cfg(GCC, platform=PE)
    hit = known_mismatch("rebuild_optimized", "cxx_stdlib", config)
    assert hit is not None and hit.op == "rebuild_optimized"
    assert (
        known_mismatch("rebuild_optimized", "cxx_stdlib", _cfg(CLANG, platform=PE))
        is None
    )
