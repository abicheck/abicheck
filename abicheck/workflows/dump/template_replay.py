# SPDX-License-Identifier: Apache-2.0
"""Replay known C++ class and variable specializations against a public API.

Only the compiler can supply a contract. A previous snapshot, debug type,
demangled name or consumer contributes a request, never a replacement fact.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

from ..._compiler_options import split_gcc_options
from ...build_context import _extract_flags, load_compile_db
from ...compile_context import CompileContext
from ...errors import SnapshotError
from ...extract.extraction_limitations import (
    EXTRACTION_LIMITATIONS_KEY,
    add_snapshot_limitation,
)
from ...extract.headers.castxml.backend import castxml_dump
from ...extract.headers.castxml.context import CastxmlParserContext
from ...extract.headers.castxml.dumper import _CastxmlParser
from ...extract.headers.castxml.location import decl_is_public, qualified_name
from ...extract.headers.castxml.replay_facts import replay_facts
from ...extract.headers.castxml.template_instances import (
    exported_uses,
    function_hint,
    template_names,
)
from ...model import AbiSnapshot
from ...model.castxml_source_contract import AGGREGATE, REPLAY, STORAGE
from ...model.specialization_spelling import canonical_specialization_spelling


@dataclass(frozen=True)
class TemplateCoverage:
    """Concrete requests, compiler-confirmed subjects and unobserved requests."""

    requested: tuple[str, ...]
    confirmed: tuple[str, ...]
    unresolved: tuple[str, ...]
    failed_units: int


def snapshot_uses(snap: AbiSnapshot) -> set[str]:
    """Include public symbols and normalized DWARF/PDB records where available."""
    names = set()
    for key in snap.castxml_source_contracts or {}:
        if key.startswith((AGGREGATE, STORAGE, REPLAY)):
            names.update(template_names(key))
    symbols = set()
    for func in snap.declarations.functions:
        symbols.add(func.mangled)
        names.update(template_names(func.name))
        names.update(template_names(func.return_type))
        for param in func.params:
            names.update(template_names(param.type))
    for var in snap.declarations.variables:
        symbols.add(var.mangled)
        names.update(template_names(var.name))
        names.update(template_names(var.type))
    names.update(exported_uses(frozenset(symbols)))
    for record in snap.declarations.types:
        names.update(template_names(record.qualified_name or record.name))
    if snap.declarations.debug_layout:
        for spelling in snap.declarations.debug_layout.structs:
            names.update(template_names(spelling))
    return {
        name
        for name in names
        if "type-param-" not in name and "type-parameter-" not in name
    }


def _units(
    consumers: Iterable[Path], compile_db: Path | None, flags: tuple[str, ...]
) -> Iterator[tuple[Path, tuple[str, ...]]]:
    for path in consumers:
        yield path, flags
    if compile_db:
        for entry in load_compile_db(compile_db):
            if entry.file.suffix in {".c", ".s", ".S"}:
                continue
            context = _extract_flags(entry.arguments, entry.directory)
            yield entry.file, tuple(context.to_castxml_flags())


def replay_template_uses(
    snapshot: AbiSnapshot,
    headers: list[Path],
    *,
    previous: AbiSnapshot | None = None,
    consumers: Iterable[Path] = (),
    compile_db: Path | None = None,
    specializations: Iterable[str] = (),
    compiler: str = "c++",
    flags: tuple[str, ...] = (),
    includes: Iterable[Path] = (),
    context: CompileContext | None = None,
) -> TemplateCoverage:
    """Add verified observations in place, before saving the current snapshot.

    Use consumer sources against their original headers. Pass that enriched
    baseline as previous when dumping the candidate, even if the old client
    no longer compiles. Only use trusted build databases and source trees.
    """
    context = context or CompileContext()
    specializations = tuple(specializations)
    names = snapshot_uses(snapshot) | set(specializations)
    hints: set[str] = set()
    if previous is not None:
        names.update(snapshot_uses(previous))
        for key, raw in (previous.castxml_source_contracts or {}).items():
            if key.startswith(REPLAY) and (
                hint := function_hint(key[len(REPLAY) :], raw)
            ):
                hints.add(hint)
    failed = 0
    include_dirs = list(includes)
    for source, options in _units(consumers, compile_db, flags):
        try:
            unit = castxml_dump(
                [source],
                include_dirs,
                compiler=compiler,
                lang="c++",
                gcc_option_tokens=options,
                gcc_prefix=context.gcc_prefix,
                sysroot=context.sysroot,
                nostdinc=context.nostdinc,
            )
        except (SnapshotError, OSError):
            failed += 1
            continue
        unit_ctx = CastxmlParserContext(unit, set(), set())
        unit_ctx.id_map = {e.attrib["id"]: e for e in unit if "id" in e.attrib}
        for node in unit:
            if node.get("incomplete") and "<" in node.get("name", ""):
                names.update(template_names(qualified_name(unit_ctx, node)))
            if node.tag in {
                "Struct",
                "Class",
                "Union",
                "Variable",
                "Function",
                "Method",
            } and node.get("instantiation"):
                name = node.get("canonical_name", "")
                names.update(template_names(name))
                if node.tag == "Function" and (
                    hint := function_hint(name, replay_facts(unit_ctx, node))
                ):
                    hints.add(hint)
    if failed:
        add_snapshot_limitation(
            snapshot,
            f"CastXML could not read {failed} template use translation unit(s)",
        )
    root = castxml_dump(
        headers,
        include_dirs,
        compiler=compiler,
        lang="c++",
        gcc_option_tokens=flags,
        gcc_prefix=context.gcc_prefix,
        sysroot=context.sysroot,
        nostdinc=context.nostdinc,
        template_uses=tuple(sorted(names | hints)),
    )
    parser = _CastxmlParser(
        root, set(), set(), [str(h.resolve()) for h in headers], is_cxx=True
    )
    rows = parser.parse_castxml_source_contracts() or {}
    merged = dict(snapshot.castxml_source_contracts or {})
    confirmed = set()
    conflicts = False
    for key, value in rows.items():
        prefix, _, subject = key.partition(" ")
        if prefix + " " not in {AGGREGATE, STORAGE} or "<" not in subject:
            continue
        if key in merged and merged[key] != value:
            conflicts = True
            add_snapshot_limitation(
                snapshot, "Conflicting template observations across compile contexts"
            )
            continue
        merged[key] = value
        confirmed.add(subject)
    # Ignore unrelated dependency templates, but retain lost baseline subjects.
    scope = CastxmlParserContext(
        root, set(), set(), [str(h.resolve()) for h in headers]
    )
    scope.build_id_map()
    # The original XML and cache sidecars describe disjoint sets of uses.
    # Never admit other declarations from the supplementary translation unit.
    for node in root:
        if node.tag == "AbicheckTemplateInstance":
            subject = node.get("name", "")
            details = node.get("contracts")
            primary = scope.id_map.get(node.get("template", ""))
            if (
                details
                and primary is not None
                and primary.tag == "FunctionTemplate"
                and decl_is_public(scope, primary)
            ):
                confirmed.add(subject)
        elif node.tag in {
            "Struct",
            "Class",
            "Union",
            "Variable",
            "Function",
            "Method",
        } and node.get("instantiation"):
            subject = node.get("canonical_name", "")
            details = (
                replay_facts(scope, node)
                if subject in confirmed
                and decl_is_public(scope, node)
                and not node.get("incomplete")
                else None
            )
        else:
            continue
        if subject in confirmed and details:
            merged[REPLAY + subject] = details
    snapshot.castxml_source_contracts = merged or None
    owners = {
        qualified_name(scope, node)
        for node in root
        if node.tag in {"ClassTemplate", "VarTemplate", "FunctionTemplate"}
        and decl_is_public(scope, node)
    }
    requested = {name for name in names if name.split("<", 1)[0] in owners}
    if previous:
        requested.update(
            key.partition(" ")[2]
            for key in previous.castxml_source_contracts or {}
            if key.startswith((AGGREGATE, STORAGE, REPLAY)) and "<" in key
        )
    requested.update(specializations)
    identities = {canonical_specialization_spelling(name) for name in confirmed}
    missing = {
        name
        for name in requested
        if canonical_specialization_spelling(name) not in identities
    }
    if missing or root.find("AbicheckTemplateProbeGap") is not None:
        add_snapshot_limitation(
            snapshot, "CastXML could not replay all requested template specializations"
        )
    elif not failed and not conflicts and confirmed and snapshot.dump_provenance:
        # A successful second pass over this header set can recover the
        # initial speculative failure. Preserve all other assurance gaps.
        provenance = dict(snapshot.dump_provenance)
        limitations = provenance.get(EXTRACTION_LIMITATIONS_KEY)
        if isinstance(limitations, list):
            retained = [
                reason
                for reason in limitations
                if not (
                    isinstance(reason, str)
                    and reason.startswith("CastXML could not instantiate ")
                    and reason.endswith("nested defaults or thread storage")
                )
            ]
            if retained:
                provenance[EXTRACTION_LIMITATIONS_KEY] = retained
            else:
                provenance.pop(EXTRACTION_LIMITATIONS_KEY, None)
            snapshot.dump_provenance = provenance or None
    return TemplateCoverage(
        tuple(sorted(requested)),
        tuple(sorted(confirmed)),
        tuple(sorted(missing)),
        failed,
    )


def replay_dump_templates(
    snapshot: AbiSnapshot,
    headers: tuple[Path, ...],
    excluded: tuple[str, ...],
    includes: tuple[Path, ...],
    context: CompileContext | None,
    inputs: tuple[Path, ...],
    baseline: Path | None,
) -> TemplateCoverage:
    from ...extract.header_exclusions import (
        _expanded_header_inputs,
        apply_header_exclusions_to_inputs,
    )
    from ...serialization import load_snapshot

    databases = [path for path in inputs if path.name == "compile_commands.json"]
    if len(databases) > 1:
        raise SnapshotError("Choose a single compile_commands.json for template replay")
    ctx = context or CompileContext()
    paths = apply_header_exclusions_to_inputs(
        _expanded_header_inputs(headers), excluded
    )
    if not snapshot.from_headers or not paths:
        raise SnapshotError("Template replay requires a snapshot with parsed headers")
    return replay_template_uses(
        snapshot,
        paths,
        previous=load_snapshot(baseline) if baseline else None,
        consumers=[path for path in inputs if path not in databases],
        compile_db=databases[0] if databases else None,
        includes=includes,
        compiler=ctx.gcc_path or "c++",
        context=ctx,
        flags=(*split_gcc_options(ctx.gcc_options or ""), *ctx.gcc_option_tokens),
    )
