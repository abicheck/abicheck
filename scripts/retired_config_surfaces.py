"""Retired config-key spellings (ADR-091 D7), kept apart from
`retired_surfaces.py`, whose file-size record is fixed.

`retired_surfaces.RETIRED_SURFACES` appends these so the docs sweep checks both.
"""

from __future__ import annotations

RETIRED_CONFIG_SURFACES: tuple[tuple[str, tuple[str, ...], frozenset[str]], ...] = (
    (
        "abicheck/storage/versioning.py (split by ADR-062 D2 into generation_ledger.py, storage_versions.py and reader_compatibility.py)",
        (
            "storage/versioning.py",
            "storage.versioning",
        ),
        frozenset(),
    ),
    (
        "ADR-091 R3/R13 config keys (acknowledgment: -> acknowledgments:, source.method -> sources.method)",
        ("source.method", "acknowledgment.file", "acknowledgment.breaks"),
        frozenset(
            {"start/upgrading-to-0.8.md", "AGENTS.md", "contribute/known-gaps.md"}
        ),
    ),
    (
        "ADR-091 R3 policy-document key (a --policy file's top-level acknowledgment: -> acknowledgments:, no alias)",
        ("acknowledgment:",),
        frozenset(
            {
                "start/upgrading-to-0.8.md",
                "AGENTS.md",
                "contribute/known-gaps.md",
                "contribute/adr/091-one-option-vocabulary.md",
            }
        ),
    ),
)
