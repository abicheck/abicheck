# SPDX-License-Identifier: Apache-2.0
"""Opt-in, default-policy recheck of a named C record on Linux x86-64."""

from __future__ import annotations

import hashlib
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from abicheck.dumper import dump
from abicheck.dwarf_metadata import parse_dwarf_metadata
from abicheck.header_only_dump import build_header_only_snapshot
from abicheck.model.snapshot import AbiSnapshot
from abicheck.policy.assurance_scope import Obligation, conclude, field_scope
from abicheck.policy.offset_verifier import LayoutEvidence, OffsetClaim, verify_offsets
from abicheck.workflows.compare_policy import compare_snapshots
from abicheck.workflows.snapshot_factory import finish_ownership


@dataclass(frozen=True)
class Inputs:
    library: Path
    header: Path


class EvidenceGap(ValueError):
    """The requested claim cannot be established with this producer."""


def _identity(inputs: Inputs) -> dict[str, str]:
    def digest(path: Path) -> str:
        with path.open("rb") as file:
            return hashlib.file_digest(file, "sha256").hexdigest()

    return {
        "elf_sha256": digest(inputs.library),
        "header_sha256": digest(inputs.header),
    }


def _acquire_record_evidence(
    inputs: Inputs, record: str, side: str
) -> tuple[AbiSnapshot, LayoutEvidence, LayoutEvidence, dict[str, Any]]:
    header = inputs.header.resolve()
    before = _identity(inputs)
    snap = dump(
        inputs.library,
        [header],
        version=side,
        compiler="gcc",
        lang="c",
        header_backend="castxml",
    )
    snap = finish_ownership(snap, None, [header], [])
    elf = snap.elf
    if not elf or elf.machine != "EM_X86_64" or elf.elf_class != 64:
        raise EvidenceGap("unsupported ELF profile")
    # Parsing just the public header prevents DWARF backfill from confirming itself.
    ast = build_header_only_snapshot(
        library_hint=None,
        version=side,
        headers=[header],
        extra_includes=[],
        dump_manifest=None,
        backend="castxml",
        compile=None,
        lang="c",
        lang_explicit=True,
        public_headers=[header],
        public_header_dirs=[],
    )
    ast = finish_ownership(ast, None, [header], [])
    records = [r for r in ast.declarations.types if r.name == record]
    if len(records) != 1 or records[0].kind != "struct" or records[0].is_opaque:
        raise EvidenceGap("missing, ambiguous or incomplete public struct")
    rec = records[0]
    if (
        not rec.source_location
        or Path(rec.source_location.rsplit(":", 1)[0]).resolve() != header
    ):
        raise EvidenceGap("definition outside the selected public header")
    exported = {
        s.name
        for s in elf.symbols
        if s.sym_type.value == "func"
        and s.visibility in {"default", "protected"}
        and s.binding.value in {"global", "weak"}
        and s.is_default
        and not s.origin_lib
    }
    pointer = re.compile(rf"(?:const\s+)?(?:struct\s+)?{re.escape(record)}\s*\*")
    roots = sorted(
        {
            f.name
            for f in ast.declarations.functions
            if f.name in exported
            and any(
                pointer.fullmatch(t)
                for t in [f.return_type, *(p.type for p in f.params)]
            )
        }
    )
    if not roots:
        raise EvidenceGap("no exported pointer API for this record")
    dwarf = parse_dwarf_metadata(inputs.library)
    layout = dwarf.structs.get(record)
    if not layout or layout.is_union or record in dwarf.struct_odr_conflicts:
        raise EvidenceGap("missing or ambiguous DWARF definition")
    if _identity(inputs) != before:
        raise EvidenceGap("inputs changed during extraction")
    if any(f.is_bitfield for f in rec.fields) or any(m.bit_size for m in layout.fields):
        raise EvidenceGap("bitfields are outside the plain-record model")
    if (
        rec.size_bits is None
        or any(f.offset_bits is None for f in rec.fields)
        or any(f.byte_offset is None or f.byte_size is None for f in layout.fields)
    ):
        raise EvidenceGap("incomplete layout")
    end = 0
    for member in layout.fields:
        start, width = member.byte_offset, member.byte_size
        if (
            start is None
            or width is None
            or width <= 0
            or start < end
            or start + width > layout.byte_size
        ):
            raise EvidenceGap("non-disjoint or out-of-bounds member")
        end = start + width
    profile = f"{elf.machine}/{elf.elf_class}/{elf.osabi}/{elf.e_flags}"
    declared = LayoutEvidence(
        record, profile, True, tuple((f.name, f.offset_bits) for f in rec.fields)
    )
    measured = LayoutEvidence(
        record,
        profile,
        True,
        tuple(
            (m.name, None if m.byte_offset is None else m.byte_offset * 8)
            for m in layout.fields
        ),
    )
    return (
        snap,
        declared,
        measured,
        {
            **before,
            "target": profile,
            "roots": roots,
            "header_size_bits": rec.size_bits,
            "dwarf_size_bits": layout.byte_size * 8,
            "header_fields": declared.fields,
            "dwarf_fields": measured.fields,
            "types": {f.name: f.type for f in rec.fields},
            "producer": "castxml + ELF/DWARF",
        },
    )


def check_record(old: Inputs, new: Inputs, record: str) -> dict[str, Any]:
    """Recompute facts and compare with the same workflow used by compare."""
    result: dict[str, Any] = {
        "schema": 1,
        "record": record,
        "scope": "old public field starts, bits",
        "trust": field_scope(record, (), ()),
        "assumptions": [
            "stable C field names",
            "provided header corresponds to the supplied ELF",
            "same build context for transitive includes",
            "target uses the SysV LP64 data model",
        ],
    }
    try:
        left, a, x, first = _acquire_record_evidence(old, record, "old")
        result["trust"] = field_scope(record, (a.target,), ())
        right, b, y, second = _acquire_record_evidence(new, record, "new")
    except EvidenceGap as exc:
        return {**result, "assurance": "unknown", "reason": str(exc)}
    result.update(
        old=first, new=second, trust=field_scope(record, (a.target, b.target), ())
    )
    if a.target != b.target or not set(first["roots"]).intersection(second["roots"]):
        return {
            **result,
            "assurance": "unknown",
            "reason": "different profiles or no shared export",
        }
    if any(s["header_size_bits"] != s["dwarf_size_bits"] for s in (first, second)):
        return {**result, "assurance": "conflict", "reason": "record size mismatch"}
    diff = compare_snapshots(left, right)
    claims = tuple(
        OffsetClaim(
            c.symbol,
            c.field_name or "",
            c.old_value or "",
            c.new_value or "",
            c.compatibility_decision.value if c.compatibility_decision else "",
        )
        for c in diff.changes
        if c.symbol == record and c.kind.name == "TYPE_FIELD_OFFSET_CHANGED"
    )
    check = verify_offsets(a, b, x, y, claims)
    result.update(
        check=asdict(check),
        claims=[asdict(c) for c in claims],
        release_verdict=diff.verdict.value,
    )
    if check.status not in {"verified", "no_offset_change"}:
        return {
            **result,
            "assurance": "conflict" if check.status == "rejected" else "unknown",
        }
    after = dict(b.fields)
    obligations = tuple(
        Obligation(
            name,
            "verified" if name in after else "unknown",
            after[name] == bits if name in after else None,
        )
        for name, bits in a.fields
    )
    return {
        **result,
        "trust": field_scope(record, (a.target, b.target), obligations),
        "obligations": [asdict(o) for o in obligations],
        "assurance": conclude(frozenset(dict(a.fields)), obligations),
    }
