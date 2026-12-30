# SPDX-License-Identifier: Apache-2.0
"""An unverified virtual layout lowers assurance for distinct binaries."""

from __future__ import annotations

import pytest

from abicheck import checker
from abicheck.detectors import DetectorResult
from abicheck.model.change import LibraryMetadata
from abicheck.model.decline_category import DeclineCategory
from abicheck.model.elf_facts import ElfMetadata, ElfSymbol, SymbolType
from abicheck.policy.analysis_assurance import compute_analysis_assurance
from tests._analysis_assurance_support import header_pair


@pytest.mark.parametrize(
    ("same_binary", "use_file_metadata", "export_vtt", "expected"),
    [
        (False, False, True, "VTT entry targets remain unverified."),
        (False, True, False, "Local VTT compatibility remains unverified."),
        (True, False, True, None),
        (True, True, False, None),
    ],
)
def test_virtual_layout_declines_follow_binary_identity(
    same_binary: bool,
    use_file_metadata: bool,
    export_vtt: bool,
    expected: str | None,
) -> None:
    old, new = header_pair()
    old.binary_sha256 = "a" * 64
    new.binary_sha256 = ("a" if same_binary != use_file_metadata else "b") * 64
    if export_vtt:
        old.elf = ElfMetadata(symbols=[ElfSymbol("_ZTT1A", sym_type=SymbolType.OBJECT)])
    result = checker.compare(old, new)
    result.detector_results = [
        DetectorResult(
            "elf_layout",
            changes_count=0,
            declined_categories=frozenset({DeclineCategory.COVARIANT_RECEIVER}),
        ),
        DetectorResult(
            "elf_vtt_entries",
            changes_count=0,
            declined=(("_ZTT1A", "unresolved construction vtable"),),
        ),
    ]
    if use_file_metadata:
        result.old_metadata = LibraryMetadata("old.so", "a" * 64, 64)
        result.new_metadata = LibraryMetadata(
            "new.so", ("a" if same_binary else "b") * 64, 64
        )

    assurance = compute_analysis_assurance(result, old, new)
    layout_notes = tuple(
        note
        for note in assurance.notes
        if note.startswith(
            (
                "Covariant receiver compatibility",
                "VTT entry targets",
                "Local VTT compatibility",
            )
        )
    )
    if expected is None:
        assert layout_notes == ()
    else:
        assert tuple(note.split(".")[0] + "." for note in layout_notes) == (
            "Covariant receiver compatibility remains unverified.",
            expected,
        )
        assert assurance.status == "partial"
