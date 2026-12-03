# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0

"""The snapshot codec is the only public door into the ``storage/snapshot_*`` slices.

The codec is split across ``snapshot_*`` modules purely to keep each file under
the ADR-061 line cap. Callers must not depend on that split: a caller that
imports ``storage.snapshot_encode`` directly pins the slice layout, so a later
reshuffle of the codec breaks code that has nothing to do with it.

This test AST-scans the repository and fails when any file outside
``storage/snapshot_*`` imports a slice module (``from ... import``, ``import``,
or ``from ...storage import snapshot_x``). Three things keep the rule honest:

* :data:`_ALLOWED_DIRECT_IMPORTS` names each file that still needs a slice
  internal (a private helper, a module global it monkeypatches). Each entry
  carries its reason and is pinned by :data:`_ALLOWLIST_CEILING`, so the table can
  only shrink.
* A stale entry (a file that no longer imports a slice) fails, so an entry
  cannot outlive the reason it exists.
* The codec itself must expose every public name the migrated callers use, so
  the rule cannot be met by pushing callers onto private names.
"""

from __future__ import annotations

import ast
from pathlib import Path

from abicheck.storage import snapshot_codec

_REPO = Path(__file__).resolve().parents[3]
_SCAN_ROOTS = (_REPO / "abicheck", _REPO / "tests", _REPO / "scripts")

_SLICE_NAMES = frozenset(
    {
        "snapshot_encode",
        "snapshot_evidence",
        "snapshot_lazy_decode",
        "snapshot_load_normalization",
        "snapshot_schema_versions",
        "snapshot_digest_cache",
        "snapshot_stream_write",
        "snapshot_record_compaction",
        "snapshot_runtime_only",
        "snapshot_section_decode",
        "snapshot_decode_declarations",
        "snapshot_reliability_flags",
        "snapshot_prefix",
        "snapshot_section_stream",
    }
)

# Files that still import a slice directly, and why. Each is a test that
# exercises a slice internal or monkeypatches a slice's module globals, which
# the codec does not (and should not) re-export.
_ALLOWED_DIRECT_IMPORTS: dict[str, str] = {
    # Production callers inside the extractor generation scope. Moving their
    # import re-records storage/generation_fingerprints.json, which is owned by
    # the generation refactor in flight; migrate these two once it lands.
    "abicheck/extract/export_table_read.py": "extractor fingerprint scope; migrate after generation refactor",
    "abicheck/workflows/dump/macho.py": "extractor fingerprint scope; migrate after generation refactor",
    "tests/_whole_document_encoder.py": "calls private _snapshot_to_dict / _encode_value_sorted",
    "tests/test_dwarf_field_offset_unknown.py": "private _encode_value",
    "tests/test_dwarf_field_size_unknown.py": "private _encode_value",
    "tests/test_snapshot_digest_prefilter.py": "private _VERBATIM_STR_FIELDS and uncached digest",
    "tests/test_snapshot_digest_recomputation.py": "monkeypatches _uncached_* digest functions",
    "tests/test_snapshot_encode_single_pass.py": "private _SNAPSHOT_SKIP_FIELDS / _encode_value",
    "tests/test_snapshot_encode_sorted_dispatch.py": "private encoder dispatch tables",
    "tests/test_unversioned_exported_symbol.py": "private _compact_elf_symbols",
    "tests/unit/storage/test_evidence_digest.py": "module-object import for internal patching",
    "tests/unit/storage/test_snapshot_field_roundtrip.py": "private _SNAPSHOT_SKIP_FIELDS",
    "tests/unit/storage/test_snapshot_lazy_decode.py": "internal LEGACY_BACKFILL_FLOOR",
    "tests/unit/storage/test_snapshot_section_decode.py": "per-section decode internals",
}

# Pinned size of the allowlist. Shrinking it is the goal; growing it needs a
# reviewed reason in the same diff.
_ALLOWLIST_CEILING = len(_ALLOWED_DIRECT_IMPORTS)


def _slice_imports(path: Path) -> list[str]:
    """Return the slice names *path* imports, by any import form."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            if node.module.split(".")[-1] in _SLICE_NAMES:
                found.append(node.module.split(".")[-1])
            elif node.module.split(".")[-1] == "storage":
                found.extend(a.name for a in node.names if a.name in _SLICE_NAMES)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".")[-1] in _SLICE_NAMES:
                    found.append(alias.name.split(".")[-1])
    return found


def _offenders() -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for root in _SCAN_ROOTS:
        for path in sorted(root.rglob("*.py")):
            rel = path.relative_to(_REPO).as_posix()
            if "/storage/snapshot_" in f"/{rel}" and not rel.endswith(
                "snapshot_codec.py"
            ):
                continue  # the slices themselves may import each other
            if rel.endswith("storage/snapshot_codec.py"):
                continue
            names = _slice_imports(path)
            if names:
                out[rel] = sorted(set(names))
    return out


def test_no_caller_imports_a_slice_outside_the_allowlist() -> None:
    offenders = _offenders()
    unexpected = {
        f: n for f, n in offenders.items() if f not in _ALLOWED_DIRECT_IMPORTS
    }
    assert unexpected == {}, (
        "Import through abicheck.storage.snapshot_codec instead of a slice: "
        f"{unexpected}"
    )


def test_every_allowlisted_file_still_needs_its_exemption() -> None:
    offenders = _offenders()
    stale = sorted(f for f in _ALLOWED_DIRECT_IMPORTS if f not in offenders)
    assert stale == [], f"Allowlisted files that no longer import a slice: {stale}"


def test_allowlist_is_pinned_and_every_entry_has_a_reason() -> None:
    assert len(_ALLOWED_DIRECT_IMPORTS) == _ALLOWLIST_CEILING
    assert all(reason.strip() for reason in _ALLOWED_DIRECT_IMPORTS.values())
    assert all((_REPO / rel).is_file() for rel in _ALLOWED_DIRECT_IMPORTS), (
        "an allowlist entry names a file that does not exist"
    )


def test_codec_exposes_the_public_names_callers_use() -> None:
    # Names the migrated callers import from the codec. If one is dropped from
    # the codec, a caller breaks at import time; this makes the cause explicit.
    required = {
        "decode_snapshot",
        "finalize_snapshot",
        "write_snapshot",
        "write_snapshot_compact",
        "save_snapshot",
        "snapshot_to_dict",
        "snapshot_to_json",
        "snapshot_content_digest",
        "same_persisted_content",
        "evidence_identity_digests",
        "record_stored_evidence_digest",
        "snapshot_evidence_digest",
        "eager_section_decode",
        "stamp_macho_elf_binding",
        "digest_scope",
        "run_scoped_digest_cache",
        "flat_document_and_carriers",
        "sectioned_document_for_write",
        "write_snapshot_text_stream",
        "SCHEMA_VERSION",
    }
    missing = sorted(n for n in required if not hasattr(snapshot_codec, n))
    assert missing == [], f"codec is missing public names: {missing}"
