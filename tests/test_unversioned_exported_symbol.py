# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""``unversioned_exported_symbol``: flag only exports that carry no version.

Bug class ``evidence.distinct_encoded_states_collapsed_to_one_value``: an
exported symbol bound to a versioned library's ``VER_FLG_BASE`` definition
(index 1, ``objdump -T`` prints ``Base``) and one carrying no version at all
(no ``.gnu.version``, or ``VER_NDX_LOCAL``) both left ``ElfSymbol.version``
empty, so the check flagged every base-API function of a GNU-versioned
library (zlib's ``deflate``/``inflate``...). ``ElfSymbol.version_binding``
(schema v58) records which one it is.

Three layers:

* the check over hand-built snapshots, one per binding state, including the
  ``unknown`` a pre-v58 snapshot loads as (never flagged, never "clean");
* the storage round trip, and how a document without the field decodes;
* real ELF objects built by gcc with GNU ld, gold and lld and version
  scripts (``integration``), checked through the ``compare`` CLI against
  ``objdump -T``'s own version column as the oracle -- an independent reader
  of the same ``.gnu.version``/``.gnu.version_d`` tables.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from abicheck.buildsource.cross_source_checks import (
    CHECK_UNVERSIONED_EXPORTED_SYMBOL,
    PROVIDER_BINARY_EXPORTS,
    run_crosschecks,
)
from abicheck.checker_policy import API_BREAK_KINDS, ChangeKind
from abicheck.model import AbiSnapshot
from abicheck.model.elf_facts import ElfMetadata, ElfSymbol, ElfVersionBinding
from abicheck.serialization import snapshot_from_dict, snapshot_to_dict
from tests._abicheck_subprocess import abicheck_command

_B = ElfVersionBinding


def _snap(**kw) -> AbiSnapshot:
    kw.setdefault("library", "libfoo.so")
    kw.setdefault("version", "1.0")
    kw.setdefault("from_headers", True)
    return AbiSnapshot(**kw)


def _findings_of(result, kind: ChangeKind):
    return [c for c in result.findings if c.kind == kind]


def _coverage(result, check: str) -> dict:
    return next(r for r in result.coverage if r["layer"] == f"crosscheck:{check}")


def _velf(symbols, versions_defined=()) -> ElfMetadata:
    """``(name, version, visibility)`` triples; an empty version is a
    symbol with no version at all (``UNVERSIONED``)."""
    return ElfMetadata(
        symbols=[
            ElfSymbol(
                n,
                version=v,
                visibility=vis,
                version_binding=_B.NAMED if v else _B.UNVERSIONED,
            )
            for (n, v, vis) in symbols
        ],
        versions_defined=list(versions_defined),
    )


# --------------------------------------------------------------------------- #
# The check, one binding state at a time
# --------------------------------------------------------------------------- #


def test_unversioned_exported_symbol_flags_unversioned_under_scheme():
    snap = _snap(
        elf=_velf(
            [("_Z3apiv", "FOO_1.0", "default"), ("_Z6legacyv", "", "default")],
            versions_defined=["FOO_1.0"],
        )
    )
    res = run_crosschecks(snap)
    hits = _findings_of(res, ChangeKind.UNVERSIONED_EXPORTED_SYMBOL)
    assert [c.symbol for c in hits] == ["_Z6legacyv"]
    assert ChangeKind.UNVERSIONED_EXPORTED_SYMBOL not in API_BREAK_KINDS
    assert res.providers[CHECK_UNVERSIONED_EXPORTED_SYMBOL] == [PROVIDER_BINARY_EXPORTS]


def test_unversioned_exported_symbol_silent_without_scheme():
    snap = _snap(elf=_velf([("_Z3apiv", "", "default")], versions_defined=[]))
    res = run_crosschecks(snap)
    assert _findings_of(res, ChangeKind.UNVERSIONED_EXPORTED_SYMBOL) == []
    assert _coverage(res, CHECK_UNVERSIONED_EXPORTED_SYMBOL)["status"] == "present"


def test_unversioned_exported_symbol_silent_under_unattached_private_marker_only():
    """An unattached ``*PRIVATE*``-only version node is linker bookkeeping, not
    a real versioning scheme (``diff_versioning._is_unattached_private_version_node``'s
    own definition, reused here) -- an unversioned export must not be flagged
    purely because such a marker exists. Regression for the false positive
    ``checker.compare()``'s automatic cross-source stage surfaced against
    ``tests/test_sprint2_elf.py::test_marker_only_private_version_script_removed_emits_no_warning``'s
    exact fixture shape once the check started running on an ordinary compare.
    """
    snap = _snap(
        elf=_velf([("_Z3apiv", "", "default")], versions_defined=["LIBFOO_PRIVATE"])
    )
    res = run_crosschecks(snap)
    assert _findings_of(res, ChangeKind.UNVERSIONED_EXPORTED_SYMBOL) == []
    assert _coverage(res, CHECK_UNVERSIONED_EXPORTED_SYMBOL)["status"] == "present"


def test_unversioned_exported_symbol_still_flags_alongside_unattached_private_marker():
    """The unattached-marker exemption is scoped to the marker node itself --
    a real, attached scheme flags an unversioned export exactly as before even
    when an unattached private marker also happens to be present."""
    snap = _snap(
        elf=_velf(
            [
                ("_Z3apiv", "FOO_1.0", "default"),
                ("_Z6legacyv", "", "default"),
            ],
            versions_defined=["FOO_1.0", "LIBFOO_PRIVATE"],
        )
    )
    res = run_crosschecks(snap)
    hits = _findings_of(res, ChangeKind.UNVERSIONED_EXPORTED_SYMBOL)
    assert [c.symbol for c in hits] == ["_Z6legacyv"]


def test_unversioned_exported_symbol_skips_hidden_and_structors():
    snap = _snap(
        elf=_velf(
            [
                ("_Z3apiv", "FOO_1.0", "default"),
                ("_Z6hiddenv", "", "hidden"),  # not exported-visible
                ("_ZN6WidgetC1Ev", "", "default"),  # ctor artifact
            ],
            versions_defined=["FOO_1.0"],
        )
    )
    res = run_crosschecks(snap)
    assert _findings_of(res, ChangeKind.UNVERSIONED_EXPORTED_SYMBOL) == []


def test_unversioned_exported_symbol_skipped_on_non_elf():
    snap = _snap(elf=None)
    res = run_crosschecks(snap)
    assert _coverage(res, CHECK_UNVERSIONED_EXPORTED_SYMBOL)["status"] == "skipped"


@pytest.mark.parametrize(
    ("binding", "flagged", "status"),
    [
        (_B.UNVERSIONED, True, "present"),
        (_B.BASE, False, "present"),
        # A pre-v58 snapshot cannot tell base from unversioned: never a
        # finding, and never read as a clean, fully evaluated pass either.
        (_B.UNKNOWN, False, "partial"),
    ],
)
def test_only_an_unversioned_binding_is_flagged(binding, flagged, status):
    elf = ElfMetadata(
        symbols=[
            ElfSymbol("api", version="FOO_1.0", version_binding=_B.NAMED),
            ElfSymbol("legacy", version_binding=binding),
        ],
        versions_defined=["FOO_1.0"],
    )
    res = run_crosschecks(_snap(elf=elf))
    hits = _findings_of(res, ChangeKind.UNVERSIONED_EXPORTED_SYMBOL)
    assert [c.symbol for c in hits] == (["legacy"] if flagged else [])
    row = _coverage(res, CHECK_UNVERSIONED_EXPORTED_SYMBOL)
    assert row["status"] == status
    if status == "partial":
        assert "1 export(s)" in row["detail"]
        assert CHECK_UNVERSIONED_EXPORTED_SYMBOL not in res.providers


# --------------------------------------------------------------------------- #
# Storage: round trip and pre-v58 decoding
# --------------------------------------------------------------------------- #


def _round_trip(elf: ElfMetadata) -> tuple[dict, AbiSnapshot]:
    encoded = json.loads(json.dumps(snapshot_to_dict(_snap(elf=elf))))
    return encoded, snapshot_from_dict(encoded)


@pytest.mark.parametrize("binding", list(_B))
@pytest.mark.parametrize("version", ["", "FOO_1.0"])
def test_every_binding_round_trips(binding, version):
    _encoded, back = _round_trip(
        ElfMetadata(symbols=[ElfSymbol("f", version=version, version_binding=binding)])
    )
    got = back.elf.symbols[0].version_binding
    if binding is _B.UNKNOWN and version:
        # Only a resolved node ever wrote a version name, so a named
        # version with no recorded binding is NAMED, never left unknown.
        assert got is _B.NAMED
    else:
        assert got is binding


def test_binding_is_written_only_where_version_cannot_say_it():
    encoded, _back = _round_trip(
        ElfMetadata(
            symbols=[
                ElfSymbol("named", version="V1", version_binding=_B.NAMED),
                ElfSymbol("base", version_binding=_B.BASE),
                ElfSymbol("bare", version_binding=_B.UNVERSIONED),
                ElfSymbol("unknown"),
            ]
        )
    )
    written = {s["name"]: s.get("version_binding") for s in encoded["elf"]["symbols"]}
    assert written == {
        "named": None,
        "base": "base",
        "bare": "unversioned",
        "unknown": None,
    }


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ({"name": "f", "version": "V1"}, _B.NAMED),
        ({"name": "f", "version": ""}, _B.UNKNOWN),
        ({"name": "f"}, _B.UNKNOWN),
        ({"name": "f", "version_binding": "from-the-future"}, _B.UNKNOWN),
    ],
)
def test_a_document_without_a_binding_never_guesses_base_or_unversioned(raw, expected):
    encoded = json.loads(json.dumps(snapshot_to_dict(_snap(elf=ElfMetadata()))))
    encoded["schema_version"] = 56
    encoded["elf"]["symbols"] = [raw]
    assert snapshot_from_dict(encoded).elf.symbols[0].version_binding is expected


# --------------------------------------------------------------------------- #
# Real ELF objects: gcc + GNU ld / gold / lld + version scripts
# --------------------------------------------------------------------------- #

_SOURCE = "int base_fn(void){return 1;}\nint named_fn(void){return 2;}\nint other_fn(void){return 3;}\n"
_FUNCS = ("base_fn", "named_fn", "other_fn")


def _require_tools(*tools: str) -> None:
    if sys.platform != "linux":
        pytest.skip("GNU symbol versioning is ELF-only")
    missing = [t for t in tools if shutil.which(t) is None]
    if missing:
        pytest.skip(f"missing tool(s): {missing}")


def _build(tmp: Path, name: str, script: str | None, linker: str = "bfd") -> Path:
    """Build ``lib<name>.so``; a configured toolchain that fails is a failure.
    ``importer`` libraries also need a versioned symbol of the C library."""
    src = tmp / "a.c"
    calls = 'int puts(const char *);\nint log_fn(void){return puts("");}\n'
    src.write_text(_SOURCE + (calls if name.startswith("importer") else ""))
    out = tmp / f"lib{name}.so"
    cmd = ["gcc", "-shared", "-fPIC", str(src), "-o", str(out)]
    cmd += [f"-fuse-ld={linker}", f"-Wl,-soname,lib{name}.so.1"]
    if script is not None:
        (tmp / f"{name}.map").write_text(script)
        cmd.append(f"-Wl,--version-script={tmp / f'{name}.map'}")
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    assert proc.returncode == 0, f"{cmd}\n{proc.stderr}"
    return out


def _bind_to_local(lib: Path, symbol: str) -> None:
    """Rewrite *symbol*'s ``.gnu.version`` entry to ``VER_NDX_LOCAL`` (0): an
    export that carries no version, not even the base -- the one encoding of
    "unversioned" a versioned library can hold, which no linker here emits."""
    from elftools.elf.elffile import ELFFile

    with open(lib, "r+b") as fh:
        elf = ELFFile(fh)
        versym = elf.get_section_by_name(".gnu.version")
        dynsym = elf.get_section_by_name(".dynsym")
        (index,) = [i for i, s in enumerate(dynsym.iter_symbols()) if s.name == symbol]
        fh.seek(versym["sh_offset"] + 2 * index)
        fh.write(b"\x00\x00")


def _objdump_bindings(lib: Path) -> dict[str, ElfVersionBinding]:
    """The oracle: ``objdump -T``'s version column for each of ``_FUNCS`` --
    ``Base`` for the base definition, empty for no version, else a name.
    An unversioned library has no version column at all, unless it imports a
    versioned symbol: objdump then prints ``Base`` for every index-1 export,
    although the library states no version definition it could be bound to."""
    out = subprocess.run(
        ["objdump", "-T", str(lib)], capture_output=True, text=True, check=True
    ).stdout
    has_versions = "Base" in out or bool(re.search(r"\sV\d\s", out))
    defines_versions = "Version definitions:" in (
        subprocess.run(
            ["objdump", "-p", str(lib)], capture_output=True, text=True, check=True
        ).stdout
    )
    found: dict[str, ElfVersionBinding] = {}
    for line in out.splitlines():
        fields = line.split()
        if not fields or fields[-1] not in _FUNCS:
            continue
        # `<addr> g DF .text <size> [version] <name>`
        tail = fields[fields.index(".text") + 2 : -1]
        version = tail[0] if tail else ""
        if not has_versions or not version or not defines_versions:
            found[fields[-1]] = _B.UNVERSIONED
        elif version == "Base":
            found[fields[-1]] = _B.BASE
        else:
            found[fields[-1]] = _B.NAMED
    assert set(found) == set(_FUNCS), out
    return found


def _audit(lib: Path) -> list[str]:
    """``unversioned_exported_symbol`` findings of ``compare LIB LIB``."""
    proc = subprocess.run(
        abicheck_command("compare", str(lib), str(lib)) + ["-o", "json=-"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    report = json.loads(proc.stdout)
    return sorted(
        c["symbol"]
        for c in report["changes"]
        if c["kind"] == "unversioned_exported_symbol"
    )


def _dumped_bindings(lib: Path) -> dict[str, ElfVersionBinding]:
    from abicheck.elf_metadata import parse_elf_metadata

    meta = parse_elf_metadata(lib)
    return {s.name: s.version_binding for s in meta.symbols if s.name in _FUNCS}


_CASES = [
    # (name, version script, linker, symbol rewritten to VER_NDX_LOCAL)
    ("baseonly", "V1 { };\n", "bfd", None),
    ("mixed", "V1 { global: named_fn; };\n", "bfd", None),
    ("mixedgold", "V1 { global: named_fn; };\n", "gold", None),
    ("mixedlld", "V1 { global: named_fn; };\n", "lld", None),
    ("unversionedinside", "V1 { global: named_fn; };\n", "bfd", "other_fn"),
    ("nolocal", "V1 { global: named_fn; };\n", "gold", "base_fn"),
    ("unversionedlib", None, "bfd", None),
    ("importer", None, "bfd", None),
    ("importergold", None, "gold", None),
    ("importerlld", None, "lld", None),
    ("importermixed", "V1 { global: named_fn; };\n", "bfd", None),
]


@pytest.mark.integration
@pytest.mark.parametrize(("name", "script", "linker", "to_local"), _CASES)
def test_real_elf_findings_match_the_objdump_oracle(
    tmp_path: Path, name: str, script: str | None, linker: str, to_local: str | None
) -> None:
    _require_tools("gcc", "objdump", {"bfd": "ld.bfd"}.get(linker, f"ld.{linker}"))
    lib = _build(tmp_path, name, script, linker)
    if to_local is not None:
        _bind_to_local(lib, to_local)
    oracle = _objdump_bindings(lib)

    # The extractor records exactly what objdump reads.
    assert _dumped_bindings(lib) == oracle
    # The check flags exactly the exports with no version in a library that
    # defines a scheme: never a base-bound one, never in an unversioned library.
    expected = (
        sorted(n for n, b in oracle.items() if b is _B.UNVERSIONED)
        if script is not None
        else []
    )
    assert _audit(lib) == expected
    # Every case states a real distinction, not a vacuous pass.
    if name in ("baseonly", "mixed", "mixedgold", "mixedlld"):
        assert _B.BASE in oracle.values() and expected == []
    if to_local is not None:
        assert expected == [to_local]


@pytest.mark.integration
def test_a_stored_dump_keeps_the_binding(tmp_path: Path) -> None:
    """A v58 snapshot dumped from a real library compares exactly like the
    live library: the binding survives ``dump`` → JSON → ``compare``."""
    _require_tools("gcc", "objdump")
    lib = _build(tmp_path, "stored", "V1 { global: named_fn; };\n")
    _bind_to_local(lib, "other_fn")
    snap = tmp_path / "stored.abi.json"
    proc = subprocess.run(
        abicheck_command("dump", str(lib), "-o", str(snap)),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert _audit(snap) == _audit(lib) == ["other_fn"]


# --------------------------------------------------------------------------- #
# The extractor's correlation, one ``.gnu.version`` state at a time
# --------------------------------------------------------------------------- #


def _sym(name: str, *, undefined: bool = False):
    from types import SimpleNamespace

    return SimpleNamespace(
        name=name,
        entry=SimpleNamespace(
            st_shndx="SHN_UNDEF" if undefined else 12,
            st_info=SimpleNamespace(bind="STB_GLOBAL"),
            st_other=SimpleNamespace(visibility="STV_DEFAULT"),
        ),
    )


class _Table:
    """A ``.dynsym`` stand-in: ``iter_symbols`` and nothing else."""

    def __init__(self, *syms) -> None:
        self._syms = list(syms)

    def iter_symbols(self):
        return iter(self._syms)


def _meta(exports: tuple[str, ...], imports: tuple[str, ...] = ()) -> ElfMetadata:
    from abicheck.model.elf_facts import ElfImport

    return ElfMetadata(
        symbols=[ElfSymbol(n) for n in exports],
        imports=[ElfImport(n) for n in imports],
    )


def test_each_versym_index_maps_to_its_binding():
    from abicheck.extract.elf_symbol_versions import apply_versions_to_symbols

    table = _Table(
        _sym("", undefined=True),  # the null entry: neither import nor export
        _sym("local0"),
        _sym("base1"),
        _sym("named2"),
        _sym("dangling9"),
        _sym("puts", undefined=True),
        _sym("hidden3"),
    )
    entries = [(0, False), (0, False), (1, False), (2, False), (9, False)]
    entries += [(4, False), (3, True)]
    index = {
        1: ("", "libx.so.1", True),
        2: ("", "V1", True),
        3: ("", "V2", True),
        4: ("libc.so.6", "GLIBC_2.2.5", False),
    }
    meta = _meta(("local0", "base1", "named2", "dangling9", "hidden3"), ("puts",))
    apply_versions_to_symbols(table, entries, index, meta)

    got = {s.name: (s.version_binding, s.version, s.is_default) for s in meta.symbols}
    assert got == {
        "local0": (_B.UNVERSIONED, "", True),
        "base1": (_B.BASE, "", True),  # the base node is a binding, never a name
        "named2": (_B.NAMED, "V1", True),
        "dangling9": (_B.UNKNOWN, "", True),  # never guessed
        "hidden3": (_B.NAMED, "V2", False),
    }
    (imp,) = meta.imports
    assert (imp.version, imp.version_soname) == ("GLIBC_2.2.5", "libc.so.6")


def test_index_one_without_a_base_definition_is_unversioned():
    from abicheck.extract.elf_symbol_versions import apply_versions_to_symbols

    meta = _meta(("f",))
    apply_versions_to_symbols(_Table(_sym("f")), [(1, False)], {}, meta)
    assert meta.symbols[0].version_binding is _B.UNVERSIONED


class _Versym:
    """A ``.gnu.version`` stand-in read through the per-entry path."""

    def __init__(self, raws, *, fail_count: bool = False, fail_at: int = -1):
        self.raws = raws
        self.fail_count = fail_count
        self.fail_at = fail_at

    def num_symbols(self) -> int:
        if self.fail_count:
            raise ValueError("bad sh_size")
        return len(self.raws)

    def get_symbol(self, i: int):
        from types import SimpleNamespace

        if i == self.fail_at:
            raise ValueError("truncated")
        return SimpleNamespace(entry={"ndx": self.raws[i]})


def test_per_entry_read_decodes_named_and_hidden_values():
    from abicheck.extract.elf_symbol_versions import parse_ver_entries

    raws = ["VER_NDX_LOCAL", "VER_NDX_GLOBAL", 2, 0x8003]
    assert parse_ver_entries(_Versym(raws), 4, Path("x.so")) == [
        (0, False),
        (1, False),
        (2, False),
        (3, True),
    ]
    assert parse_ver_entries(_Versym(raws, fail_at=2), 4, Path("x.so")) is None


@pytest.mark.parametrize(
    "versym",
    [
        _Versym([1], fail_count=True),  # the entry count itself is unreadable
        _Versym([1], fail_at=0),  # an entry is unreadable
    ],
)
def test_an_unreadable_version_table_leaves_every_binding_unknown(versym):
    from abicheck.extract.elf_symbol_versions import correlate_symbol_versions

    meta = _meta(("f",))
    correlate_symbol_versions(versym, _Table(_sym("f")), meta, {}, Path("x.so"))
    assert meta.symbols[0].version_binding is _B.UNKNOWN


def test_no_version_table_means_unversioned_and_no_dynsym_means_unknown():
    from abicheck.extract.elf_symbol_versions import correlate_symbol_versions

    meta = _meta(("f",))
    correlate_symbol_versions(None, _Table(_sym("f")), meta, {}, Path("x.so"))
    assert meta.symbols[0].version_binding is _B.UNVERSIONED

    meta = _meta(("f",))
    correlate_symbol_versions(_Versym([1]), None, meta, {}, Path("x.so"))
    assert meta.symbols[0].version_binding is _B.UNKNOWN

    meta = _meta(("f",))
    correlate_symbol_versions(
        _Versym([1]), _Table(_sym("f")), meta, {1: ("", "x", True)}, Path("x.so")
    )
    assert meta.symbols[0].version_binding is _B.BASE


def test_compaction_ignores_a_symbol_that_is_not_an_object():
    from abicheck.storage.snapshot_record_compaction import _compact_elf_symbols

    doc = {"elf": {"symbols": ["junk", {"name": "f", "version_binding": "unknown"}]}}
    _compact_elf_symbols(doc)
    assert doc["elf"]["symbols"] == ["junk", {"name": "f"}]
