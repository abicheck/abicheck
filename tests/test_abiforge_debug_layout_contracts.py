"""The DWARF observation and its public header finding describe the same edit."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from abicheck.checker import compare
from abicheck.compare.type_layout_diff import diff_struct_layouts
from abicheck.dwarf_metadata import parse_dwarf_metadata
from abiforge.checkers.abicheck import snapshot
from abiforge.model.debug_layout_contracts import CASES, DebugLayoutContract


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="DWARF5 in ELF")
@pytest.mark.parametrize("case", CASES, ids=lambda case: case.name)
def test_debug_and_header_layout_contract(
    tmp_path: Path, case: DebugLayoutContract
) -> None:
    if not shutil.which("gcc") or not shutil.which("castxml"):
        pytest.skip("requires GCC and CastXML")
    debug = []
    snapshots = []
    for version, members in (("old", case.old), ("new", case.new)):
        root = tmp_path / version
        root.mkdir()
        header = root / "api.h"
        header.write_text(
            f"struct Packet {{ {members} }};\nextern struct Packet packet;\n"
        )
        library = root / "libpacket.so"
        subprocess.run(
            [
                "gcc",
                "-std=c17",
                "-gdwarf-5",
                "-shared",
                "-fPIC",
                "-x",
                "c",
                "-",
                "-o",
                library,
            ],
            input='#include "api.h"\nstruct Packet packet;\n',
            cwd=root,
            text=True,
            check=True,
        )
        debug.append(parse_dwarf_metadata(library))
        snapshots.append(
            snapshot(
                library,
                [header],
                version=version,
                is_cxx=False,
                backend="castxml",
                gcc_options="-std=c17",
            )
        )
    raw = {(c.kind.name, c.symbol) for c in diff_struct_layouts(*debug)}
    reported = {
        (
            c.kind.name,
            f"{c.symbol}::{c.field_name}"
            if c.field_name and "::" not in c.symbol
            else c.symbol,
        )
        for c in compare(snapshots[0], snapshots[1]).changes
    }
    assert (case.dwarf_kind, case.entity) in raw
    assert (case.header_kind, case.entity) in reported
    assert (case.dwarf_kind, case.entity) not in reported


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="stripped ELF and DWARF5")
@pytest.mark.parametrize("case", CASES, ids=lambda case: case.name)
@pytest.mark.parametrize("backend", ["castxml", "clang"])
def test_stripped_header_facts_agree_with_separate_layout_oracle(
    tmp_path: Path, case: DebugLayoutContract, backend: str
) -> None:
    """Cross-check independent builds. Only the stripped DSO reaches the checker."""
    from abiforge.checkers.abicheck import CHECKER, verify_release_evidence

    if not all(shutil.which(tool) for tool in ("gcc", backend)):
        pytest.skip(f"requires GCC and {backend}")

    layouts = []
    release = []
    for version, members in (
        ("old", case.old),
        ("new", case.new),
        ("control", case.old),
    ):
        root = tmp_path / version
        root.mkdir()
        header = root / "api.h"
        header.write_text(
            f"struct Packet {{ {members} }};\nextern struct Packet packet;\n"
        )
        source = '#include "api.h"\nstruct Packet packet;\n'
        if version == "control":
            source += (
                "__attribute__((used)) static int private_check(void) { return 7; }\n"
            )
        build = ["gcc", "-std=c17", "-O2", "-fPIC", "-shared", "-x", "c", "-"]
        if version != "control":
            oracle = root / "oracle.so"
            subprocess.run(
                [*build, "-gdwarf-5", "-o", oracle],
                cwd=root,
                text=True,
                input=source,
                timeout=30,
                check=True,
            )
            layouts.append(parse_dwarf_metadata(oracle))
        library = root / "libpacket.so"
        subprocess.run(
            [*build, "-g0", "-s", "-o", library],
            cwd=root,
            text=True,
            input=source,
            timeout=30,
            check=True,
        )
        snap = snapshot(
            library,
            [header],
            version=version,
            is_cxx=False,
            backend=backend,
            gcc_options="-std=c17",
            public_dump=True,
        )
        verify_release_evidence(snap, backend)
        release.append(snap)

    assert (tmp_path / "old/libpacket.so").read_bytes() != (
        tmp_path / "control/libpacket.so"
    ).read_bytes()
    old, new, control = release
    assert CHECKER.judge(old, control).verdict == "NO_CHANGE"
    change = CHECKER.judge(old, new)
    assert change.verdict == "BREAKING"
    assert all(f.kind != case.dwarf_kind for f in change.findings)

    # The debug detector uses bytes and qualified member names. The header
    # detector uses bits and stores the field separately. A removed field has
    # no old type value in the header finding, so compare its identity only.
    def values(
        old_value: str | None, new_value: str | None, *, debug: bool
    ) -> tuple[str, ...]:
        if case.name == "member_withdrawn":
            return ()
        assert old_value is not None and new_value is not None
        if debug and case.name in {
            "record_stride",
            "record_alignment",
            "member_offset",
        }:
            return str(8 * int(old_value)), str(8 * int(new_value))
        return old_value, new_value

    expected = sorted(
        (c.symbol, values(c.old_value, c.new_value, debug=True))
        for c in diff_struct_layouts(*layouts)
        if c.kind.name == case.dwarf_kind
    )
    assert case.entity in {entity for entity, _ in expected}
    actual = sorted(
        (
            f"{f.symbol}::{f.field_name}" if f.field_name else f.symbol,
            values(f.old_value, f.new_value, debug=False),
        )
        for f in change.findings
        if f.kind == case.header_kind and f.impact == "BREAKING"
    )
    assert actual == expected
