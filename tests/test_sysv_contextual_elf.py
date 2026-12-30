# SPDX-License-Identifier: Apache-2.0
"""Check conditional ELF rules and lookups with matched provider artifacts."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from shutil import which
from subprocess import run

import pytest

from abicheck.model.elf_facts import (
    ElfImport,
    ElfMetadata,
    ElfSymbol,
    SymbolBinding,
    SymbolType,
    VttEntryTarget,
)
from abiforge.checkers.sysv_contextual import compare_builds, probe_loads
from abiforge.checkers.sysv_contextual_elf import elf_contextual_findings
from abiforge.checkers.sysv_contextual_load import static_load_witnesses
from abiforge.model.sysv_contextual_scenarios import existential_verdict
from abiforge.run.c_abi_l2 import native_glibc_version

_GUARD = "_ZGVZ5cachevE5value"
_STORAGE = "_ZZ5cachevE5value"
_RUNTIME = [
    ElfImport("__cxa_guard_acquire"),
    ElfImport("__cxa_guard_release"),
    ElfImport("__cxa_guard_abort"),
]


def _checks(
    old: dict[str, ElfMetadata],
    new: dict[str, ElfMetadata],
    **lazy: set[str],
) -> set[str]:
    inputs = {name: lazy.get(name, set()) for name in old}
    rows = list(elf_contextual_findings(old, new, inputs))
    assert all(
        row.outcome == "conditional"
        and row.level == "L0"
        and row.old != row.new
        and row.break_condition
        and row.required_fact
        for row in rows
    )
    assert not list(elf_contextual_findings(old, old, inputs))
    return {row.check for row in rows}


def _object(name: str, binding: SymbolBinding = SymbolBinding.GLOBAL) -> ElfSymbol:
    return ElfSymbol(name, binding=binding, sym_type=SymbolType.OBJECT)


def test_local_vtt_requires_both_resolved_targets() -> None:
    old = ElfMetadata(vtt_entries={"_ZTT1D": (VttEntryTarget("_ZTC1D0_1L", 56),)})
    new = replace(old, vtt_entries={"_ZTT1D": (VttEntryTarget("_ZTV1V", 16),)})
    unknown = replace(new, vtt_entries={"_ZTT1D": (None,)})
    assert _checks({"pilot": old}, {"pilot": new}) == {"cxx-local-nested-vtt-routes"}
    assert _checks({"pilot": old}, {"pilot": unknown}) == set()


def test_gnu_unique_template_storage_requires_peer_for_namespace_claim() -> None:
    symbol = "_ZN6ObjectILi2EE5valueE"
    original = ElfMetadata(symbols=[_object(symbol, SymbolBinding.UNIQUE)])
    weak = ElfMetadata(symbols=[_object(symbol, SymbolBinding.WEAK)])
    assert _checks({"left": original}, {"left": weak}) == {
        "template-static-gnu-unique-lookup-retention",
    }
    assert _checks(
        {"left": original, "right": original}, {"left": weak, "right": original}
    ) == {
        "template-static-gnu-unique-lookup-retention",
        "template-static-namespace-sharing",
    }


@pytest.mark.parametrize(
    ("left", "right", "expected"),
    [
        (SymbolBinding.WEAK, SymbolBinding.WEAK, "weak-static-guard-load-scope"),
        (SymbolBinding.WEAK, SymbolBinding.UNIQUE, "mixed-static-guard-load-scope"),
        (None, SymbolBinding.UNIQUE, "static-guard-namespace-sharing"),
    ],
)
def test_guard_coalescing(
    left: SymbolBinding | None,
    right: SymbolBinding,
    expected: str,
) -> None:
    unique = ElfMetadata(
        symbols=[_object(_GUARD, SymbolBinding.UNIQUE)], imports=_RUNTIME
    )
    retained = replace(unique, symbols=[_object(_GUARD, right)])
    changed = replace(
        unique, symbols=[_object(_GUARD, left)] if left is not None else []
    )
    old = {"first": unique, "second": unique}
    new = {"first": changed, "second": retained}
    assert expected in _checks(old, new)


@pytest.mark.parametrize(
    ("with_storage", "check"),
    [
        (False, "static-guard-third-provider-preemption"),
        (True, "static-guard-late-third-provider-preemption"),
    ],
)
def test_added_third_guard_preempts_two_weak_references(
    with_storage: bool, check: str
) -> None:
    peer = ElfMetadata(symbols=[_object(_GUARD, SymbolBinding.WEAK)], imports=_RUNTIME)
    extra = [_object(_STORAGE)] if with_storage else []
    old = {"left": peer, "right": peer, "third": ElfMetadata()}
    new = old | {"third": ElfMetadata(symbols=[_object(_GUARD), *extra])}
    assert _checks(old, new) == {check}
    assert _checks(old, new | {"right": ElfMetadata()}) == set()


@pytest.mark.parametrize("version", ("", "SEED_1"))
def test_plt_competitor_requires_lazy_slot_and_existing_definition(
    version: str,
) -> None:
    imp = ElfImport(
        "seed", version=version, version_soname="fallback.so" if version else ""
    )
    fallback = ElfMetadata(
        soname="fallback.so", symbols=[ElfSymbol("seed", version=version)]
    )
    consumer = ElfMetadata(imports=[*_RUNTIME, imp])
    original = {"dependent": consumer, "fallback": fallback, "late": ElfMetadata()}
    changed = original | {
        "late": ElfMetadata(symbols=[ElfSymbol("seed", version=version)])
    }
    expected = {"static-guard-late-plt-initializer-preemption"}
    if version:
        expected = {
            "static-guard-versioned-late-plt-preemption",
            "static-guard-concurrent-versioned-plt-retry",
        }
    assert _checks(original, changed, dependent={"seed"}) == expected
    assert _checks(original, changed) == set()
    assert (
        _checks(
            original,
            changed | {"dependent": replace(consumer, bind_now=True)},
            dependent={"seed"},
        )
        == set()
    )
    assert (
        _checks(original | {"fallback": ElfMetadata()}, changed, dependent={"seed"})
        == set()
    )


def test_versioned_definitions_match_the_required_soname() -> None:
    version = "V1"
    fallback = ElfMetadata(
        soname="fallback.so",
        symbols=[ElfSymbol("seed", version=version)],
        versions_defined=[version],
    )
    consumer = ElfMetadata(
        imports=[
            *_RUNTIME,
            ElfImport("seed", version=version, version_soname="fallback.so"),
        ],
        strong_version_needs={("fallback.so", version)},
    )
    original = {"fallback": fallback, "dependent": consumer}
    hole = original | {"fallback": replace(fallback, symbols=[])}
    assert _checks(original, hole) == {"static-guard-needed-version-symbol-resolution"}
    assert not _checks(
        original | {"dependent": ElfMetadata()}, hole | {"dependent": ElfMetadata()}
    )
    wrong = replace(
        consumer,
        imports=[
            *_RUNTIME,
            ElfImport("seed", version=version, version_soname="unrelated.so"),
        ],
    )
    assert not _checks(original | {"dependent": wrong}, hole | {"dependent": wrong})


def test_weak_version_import_and_transitive_dependency() -> None:
    aux = ElfMetadata(
        soname="aux.so",
        symbols=[ElfSymbol("seed", version="V1")],
        versions_defined=["V1"],
    )
    borrower = ElfMetadata(
        soname="fallback.so",
        needed=["aux.so"],
        imports=[ElfImport("seed", version="V1", version_soname="aux.so")],
        strong_version_needs={("aux.so", "V1")},
    )
    caller = ElfMetadata(imports=_RUNTIME, needed=["fallback.so"])
    original = {"aux": aux, "fallback": borrower, "caller": caller}
    hole = original | {"aux": replace(aux, symbols=[])}
    assert _checks(original, hole) == {
        "static-guard-transitive-version-needs-only-provider"
    }

    weak = replace(
        borrower,
        imports=[*_RUNTIME, replace(borrower.imports[0], binding=SymbolBinding.WEAK)],
        strong_version_needs=set(),
    )
    original = original | {"fallback": weak}
    missing = original | {"aux": replace(aux, versions_defined=["V2"], symbols=[])}
    assert _checks(original, missing) == {"static-guard-weak-import-with-version-need"}


def test_loading_unversioned_fallback_and_tls_hook_loss() -> None:
    before = ElfMetadata(soname="fallback.so", symbols=[ElfSymbol("entry")])
    after = replace(before, versions_defined=["VERSION_2"])
    assert _checks({"fallback": before}, {"fallback": after}) == {
        "static-guard-unversioned-needed-fallback"
    }
    storage = ElfSymbol("x", sym_type=SymbolType.TLS)
    before = ElfMetadata(symbols=[storage, ElfSymbol("_ZTH1x")])
    after = replace(before, symbols=[storage])
    assert _checks({"pilot": before}, {"pilot": after}) == {
        "tls-initializer-weak-first-access"
    }
    assert not _checks({"pilot": before}, {"pilot": ElfMetadata()})


@pytest.mark.integration
@pytest.mark.skipif(
    not native_glibc_version() or which("gcc") is None,
    reason="requires native GCC on glibc x86-64",
)
def test_elf_tls_scope_cli_operands(tmp_path: Path) -> None:
    source = tmp_path / "tls.c"
    source.write_text(
        "__thread int shared_tls = 7; int *get_tls(void) { return &shared_tls; }\n"
    )
    left, right = tmp_path / "plain.so", tmp_path / "symbolic.so"
    for target, flags in ((left, []), (right, ["-Wl,-Bsymbolic"])):
        run(
            ["gcc", "-shared", "-fPIC", str(source), "-o", str(target), *flags],
            check=True,
            timeout=15,
        )
    assert {
        row.check
        for row in compare_builds({"peer": (left, left), "provider": (left, right)})
    } == {
        "elf-tls-dlopen-scope-and-promotion",
        "elf-tls-dlmopen-namespace-isolation",
    }
    assert not compare_builds({"provider": (left, right)})
    assert not compare_builds({"peer": (left, left), "provider": (left, left)})


def test_rejects_missing_elf(tmp_path: Path) -> None:
    file = tmp_path / "absent.so"
    with pytest.raises(ValueError, match="expected a shared library"):
        compare_builds({"provider": (file, file)})


@pytest.mark.integration
@pytest.mark.skipif(
    not native_glibc_version() or which("gcc") is None,
    reason="requires native GCC on glibc x86-64",
)
def test_automatic_startup_version_need_from_paired_executables(tmp_path: Path) -> None:
    import json
    import sys

    from abiforge.checkers.sysv_contextual import decide_builds

    old, new, link = (tmp_path / name for name in ("old", "new", "link"))
    provider = tmp_path / "provider.c"
    provider.write_text("int seed(void) { return 7; }\n")
    program = tmp_path / "program.c"
    program.write_text("extern int seed(void); int main(void) { return seed(); }\n")
    for directory, script in (
        (old, ""),
        (new, "V2 {};"),
        (link, "V1 { global: seed; };"),
    ):
        directory.mkdir()
        flags = []
        if script:
            versions = directory / "versions.map"
            versions.write_text(script)
            flags.append(f"-Wl,--version-script={versions}")
        run(
            [
                "gcc",
                "-shared",
                "-fPIC",
                str(provider),
                "-Wl,-soname,libpilot.so",
                *flags,
                "-o",
                str(directory / "libpilot.so"),
            ],
            check=True,
            timeout=30,
        )
    for directory in (old, new):
        run(
            [
                "gcc",
                str(program),
                f"-L{link}",
                "-lpilot",
                "-o",
                str(directory / "program"),
            ],
            check=True,
            timeout=30,
        )
    pair = (old / "libpilot.so", new / "libpilot.so")
    roots = {"program": (old / "program", new / "program")}
    _, verdicts = decide_builds({"provider": pair}, [], startup_roots=roots)
    rows = {
        row.scenario: row
        for row in verdicts
        if row.target[0] == "static-guard-unversioned-needed-fallback"
    }
    assert rows["unspecified"].outcome == "unknown"
    startup = rows["compared startup closure: program"]
    assert startup.outcome == "breaking"
    assert (
        "DT_VERNEED"
        in startup.facts["loaded_dependent_requires_missing_version"].source
    )
    result = run(
        [
            sys.executable,
            "-m",
            "abiforge.run.sysv_contextual_checks",
            "--auto",
            "--component",
            "provider",
            *map(str, pair),
            "--startup-root",
            "program",
            *map(str, roots["program"]),
        ],
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert {
        row["scenario"]: row["outcome"]
        for row in json.loads(result.stdout)["scenario_verdicts"]
    } == {"unspecified": "unknown", "compared startup closure: program": "breaking"}
    _, ambiguous = decide_builds(
        {"provider": pair, "also_provider": pair}, [], startup_roots=roots
    )
    assert all(row.outcome == "unknown" for row in ambiguous)


@pytest.mark.integration
@pytest.mark.skipif(
    not native_glibc_version() or which("gcc") is None,
    reason="requires native GCC on glibc x86-64",
)
@pytest.mark.parametrize(
    ("old_version", "new_version", "breaking"),
    [("V1", "V2", True), ("V0", "V2", False), ("V1", "", False)],
    ids=["removed-version", "already-missing", "unversioned-fallback"],
)
def test_automatic_version_need_from_paired_shared_libraries(
    tmp_path: Path, old_version: str, new_version: str, breaking: bool
) -> None:
    import os
    import sys

    from abiforge.checkers.sysv_contextual import decide_builds

    def library(directory: Path, name: str, source: str, *flags: str) -> Path:
        code, output = directory / f"{name}.c", directory / f"lib{name}.so"
        code.write_text(source)
        run(
            [
                "gcc",
                "-shared",
                "-fPIC",
                str(code),
                f"-Wl,-soname,{output.name}",
                *flags,
                "-o",
                str(output),
            ],
            check=True,
            timeout=30,
        )
        return output

    old, new, link = (tmp_path / name for name in ("old", "new", "link"))
    for directory, version in ((old, old_version), (new, new_version), (link, "V1")):
        directory.mkdir()
        flags = []
        if version:
            script = directory / "versions.map"
            script.write_text(f"{version} {{ global: seed; local: *; }};\n")
            flags.append(f"-Wl,--version-script={script}")
        library(directory, "pilot", "int seed(void) { return 7; }", *flags)
    for directory in (old, new):
        library(
            directory,
            "bridge",
            "extern int seed(void); int bridge(void) { return seed(); }",
            f"-L{link}",
            "-lpilot",
        )
        library(
            directory,
            "entry",
            "extern int bridge(void); int entry(void) { return bridge(); }",
            f"-L{directory}",
            "-lbridge",
        )
        result = run(
            [
                sys.executable,
                "-c",
                "import ctypes, os; "
                "libc = ctypes.CDLL(None); libc.dlopen.restype = ctypes.c_void_p; "
                "libc.dlerror.restype = ctypes.c_char_p; "
                "assert libc.dlopen(b'libentry.so', os.RTLD_LAZY), libc.dlerror()",
            ],
            env=os.environ | {"LD_LIBRARY_PATH": str(directory)},
            capture_output=True,
            text=True,
            timeout=30,
        )
        version = old_version if directory == old else new_version
        if version and version != "V1":
            assert result.returncode != 0 and "version `V1' not found" in result.stderr
        else:
            assert result.returncode == 0, result.stderr

    pairs = {
        role: (old / f"lib{role}.so", new / f"lib{role}.so")
        for role in ("pilot", "bridge", "entry")
    }
    findings, verdicts = decide_builds(pairs, [])
    load_witnesses = probe_loads(pairs, ["entry"], findings)
    assert existential_verdict(load_witnesses) == (
        "BREAKING" if breaking else "UNKNOWN"
    )
    static_witnesses = static_load_witnesses(pairs, ["entry"], findings)
    assert existential_verdict(static_witnesses) == (
        "BREAKING" if breaking else "UNKNOWN"
    )
    if not new_version:
        # glibc permits unversioned fallback when the DSO has no DT_VERDEF.
        assert all(
            row.check != "static-guard-unversioned-needed-fallback" for row in findings
        )
    load = {row.scenario: row for row in verdicts if row.outcome == "breaking"}
    expected = {"compared DSO load closure: bridge", "compared DSO load closure: entry"}
    assert load.keys() == (expected if breaking else set())
    for row in load.values():
        assert row.target == (
            "static-guard-unversioned-needed-fallback",
            "pilot",
            "seed@V1",
        )
        fact = row.facts["loaded_dependent_requires_missing_version"]
        assert (
            fact.value
            and "loaded role bridge" in fact.source
            and "DT_VERNEED" in fact.source
        )
    _, ambiguous = decide_builds(pairs | {"other": pairs["pilot"]}, [])
    assert all(row.outcome != "breaking" for row in ambiguous)
