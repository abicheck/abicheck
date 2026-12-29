# SPDX-License-Identifier: Apache-2.0
"""Conditional SysV Linux findings grounded in two builds' parsed ELF facts."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass

from abicheck.model.elf_facts import (
    ElfImport,
    ElfMetadata,
    ElfSymbol,
    SymbolBinding,
    SymbolType,
)
from abiforge.model.sysv_contextual import ConditionalFinding, observation

Build = Mapping[str, ElfMetadata]


def _returned_name(identity: str, version: str) -> str:
    return f"{identity}@{version}" if version else identity


@dataclass(frozen=True)
class _Export:
    component: str
    name: str
    version: str
    kind: SymbolType


def _exports(build: Build) -> dict[_Export, ElfSymbol]:
    return {
        _Export(component, row.name, row.version, row.sym_type): row
        for component, elf in build.items()
        for rows in elf.symbol_aliases.values()
        if len({(row.version, row.sym_type) for row in rows}) == len(rows)
        for row in rows
    }


def _is_guard(name: str) -> bool:
    return name.startswith("_ZGV")


def _guard_runtime(elf: ElfMetadata) -> bool:
    imports = {row.name for row in elf.imports}
    return {"__cxa_guard_acquire", "__cxa_guard_release"} <= imports


def _is_versioned_import(row: ElfImport, export: _Export) -> bool:
    return (row.name, row.version) == (export.name, export.version)


def _local_vtt(old: Build, new: Build) -> Iterator[ConditionalFinding]:
    for component in old:
        before, after = old[component], new[component]
        if before.vtt_entries is None or after.vtt_entries is None:
            continue
        public = before.symbol_aliases.keys() | after.symbol_aliases.keys()
        for vtt in sorted(
            before.vtt_entries.keys() & after.vtt_entries.keys() - public
        ):
            left, right = before.vtt_entries[vtt], after.vtt_entries[vtt]
            if len(left) != len(right):
                continue
            for index, (a, b) in enumerate(zip(left, right, strict=True)):
                if a is None or b is None or a == b:
                    continue
                yield observation(
                    "cxx-local-nested-vtt-routes",
                    component,
                    f"{vtt}[{index}]",
                    f"{a.table} + {a.offset}",
                    f"{b.table} + {b.offset}",
                    "Construction or destruction uses this VTT address point and "
                    "observes dispatch or layout through it.",
                    "Which construction or destruction route the caller exercises.",
                )


def _unique_retention(
    export: _Export,
    after: ElfSymbol | None,
) -> ConditionalFinding:
    return observation(
        "template-static-gnu-unique-lookup-retention",
        export.component,
        export.name,
        SymbolBinding.UNIQUE,
        after.binding if after else "not exported",
        "The glibc loader resolves the GNU_UNIQUE definition before the last "
        "ordinary loader reference is closed, and the replacement otherwise permits unloading.",
        "Whether lookup touches this definition before dlclose and whether "
        "there is an independent reason to retain the DSO.",
    )


def _unique(
    before: dict[_Export, ElfSymbol],
    after: dict[_Export, ElfSymbol],
) -> Iterator[ConditionalFinding]:
    for export, previous in before.items():
        current = after.get(export)
        if previous.binding != SymbolBinding.UNIQUE or (
            current and current.binding == SymbolBinding.UNIQUE
        ):
            continue
        yield _unique_retention(export, current)
        peers = [
            row.component
            for row, sym in after.items()
            if row.component != export.component
            and (row.name, row.version, row.kind)
            == (export.name, export.version, export.kind)
            and sym.binding == SymbolBinding.UNIQUE
        ]
        if peers:
            yield observation(
                "static-guard-namespace-sharing"
                if _is_guard(export.name)
                else "template-static-namespace-sharing",
                export.component,
                export.name,
                SymbolBinding.UNIQUE,
                current.binding if current else "not exported",
                "Both copies participate in the same glibc link namespace and "
                "lookup reaches the altered definition.",
                f"Whether the compared DSO shares a link namespace with {', '.join(sorted(peers))} "
                "and which definition lookup selects.",
            )
        if (
            not _is_guard(export.name)
            or not current
            or current.binding != SymbolBinding.WEAK
        ):
            continue
        choices = {
            sym.binding
            for row, sym in after.items()
            if (row.name, row.version, row.kind)
            == (export.name, export.version, export.kind)
        }
        if not any(
            row.component != export.component and row.name == export.name
            for row in after
        ):
            continue
        yield observation(
            "mixed-static-guard-load-scope"
            if SymbolBinding.UNIQUE in choices
            else "weak-static-guard-load-scope",
            export.component,
            export.name,
            SymbolBinding.UNIQUE,
            SymbolBinding.WEAK,
            "The loader can bind the affected weak guard reference to a different "
            "storage location under its actual symbol lookup scope.",
            "Whether a matching guard is visible from each DSO at relocation time "
            "and what loads first.",
        )


def _definition_loss(
    old: Build,
    new: Build,
    export: _Export,
) -> Iterator[ConditionalFinding]:
    left, right = old[export.component], new[export.component]
    symbol = _returned_name(export.name, export.version)
    borrowers = (
        [
            (component, row)
            for component, elf in new.items()
            for row in elf.imports
            if row.version_soname == left.soname and _is_versioned_import(row, export)
        ]
        if left.soname
        else []
    )
    missing_admission_version = bool(right.versions_defined) and (
        export.version not in right.versions_defined
    )
    if missing_admission_version:
        if any(
            (left.soname, export.version) in new[dependent].strong_version_needs
            for dependent, _ in borrowers
        ):
            yield observation(
                "static-guard-unversioned-needed-fallback",
                export.component,
                symbol,
                f"version node {export.version} defined by {left.soname}",
                "version node absent",
                "A loaded dependent declares a strong need for the removed version node.",
                f"Whether the loaded dependent requires {export.version} from {left.soname}.",
            )
    for dependent, imp in borrowers:
        borrower = new[dependent]
        if not (
            _guard_runtime(borrower)
            or borrower.soname
            and any(
                borrower.soname in elf.needed and _guard_runtime(elf)
                for elf in new.values()
            )
        ):
            continue
        strong = (left.soname, export.version) in borrower.strong_version_needs
        if strong and missing_admission_version:
            continue
        transitively_needed = bool(
            borrower.soname
            and any(borrower.soname in elf.needed for elf in new.values())
        )
        class_id = (
            "static-guard-weak-import-with-version-need"
            if imp.binding == SymbolBinding.WEAK
            else "static-guard-transitive-version-needs-only-provider"
            if transitively_needed
            else "static-guard-needed-version-symbol-resolution"
        )
        yield observation(
            class_id,
            export.component,
            symbol,
            "versioned definition provided",
            "versioned definition missing",
            f"{dependent} resolves the reference without another eligible definition "
            "in its lookup scope.",
            f"Whether a DSO exporting {symbol} is visible to {dependent} when the reference resolves.",
        )


def _new_competitors(
    new: Build,
    export: _Export,
    before: dict[_Export, ElfSymbol],
    lazy: Mapping[str, set[str]],
) -> Iterator[ConditionalFinding]:
    symbol = _returned_name(export.name, export.version)
    for role, elf in new.items():
        for imported in elf.imports:
            if (
                role == export.component
                or elf.bind_now
                or export.name not in lazy[role]
                or not _guard_runtime(elf)
                or not _is_versioned_import(imported, export)
            ):
                continue
            if (
                imported.version_soname
                and imported.version_soname == new[export.component].soname
            ):
                continue
            if not any(
                row != export
                and (row.name, row.version) == (export.name, export.version)
                for row in before
            ):
                continue
            yield observation(
                "static-guard-versioned-late-plt-preemption"
                if export.version
                else "static-guard-late-plt-initializer-preemption",
                export.component,
                symbol,
                "no competing definition",
                "competing definition exported",
                f"{role} first binds the reference lazily after the new definition becomes "
                "visible ahead of the original one.",
                "The global lookup order and whether the first binding happened "
                "before or after the competing DSO entered scope.",
            )
            if export.version and any(
                row.name == "__cxa_guard_abort" for row in elf.imports
            ):
                yield observation(
                    "static-guard-concurrent-versioned-plt-retry",
                    export.component,
                    symbol,
                    "no competing definition",
                    "competing definition exported",
                    f"An initializer in {role} aborts with a waiting call. The guarded "
                    "retry uses the changed versioned PLT reference after the competing "
                    "provider becomes visible, before that reference is bound.",
                    "Whether initialization aborts with a waiter and whether eager "
                    "binding or the retry first resolves this reference.",
                )


def _guard_preemption(
    export: _Export,
    before: dict[_Export, ElfSymbol],
    after: dict[_Export, ElfSymbol],
    build: Build,
) -> Iterator[ConditionalFinding]:
    if not (
        _is_guard(export.name)
        and export.kind == SymbolType.OBJECT
        and after[export].binding == SymbolBinding.GLOBAL
        and after[export].visibility == "default"
    ):
        return
    peers = [
        row.component
        for row, sym in before.items()
        if row.name == export.name
        and row.component != export.component
        and sym.binding == SymbolBinding.WEAK
        and _guard_runtime(build[row.component])
    ]
    if len(peers) < 2:
        return
    storage = "_Z" + export.name[4:]
    defines_storage = any(
        row.component == export.component and row.name == storage for row in after
    )
    yield observation(
        "static-guard-late-third-provider-preemption"
        if defines_storage
        else "static-guard-third-provider-preemption",
        export.component,
        export.name,
        "no exported third guard",
        "strong third guard exported"
        + (
            " with its corresponding storage"
            if defines_storage
            else " without matching storage"
        ),
        "The added guard is global before at least one of the weak guard "
        "references is relocated and takes precedence in its lookup scope.",
        f"When the third DSO entered global scope relative to {', '.join(sorted(peers))}.",
    )


def _unversioned_need(old: Build, new: Build) -> Iterator[ConditionalFinding]:
    for role, before in old.items():
        after = new[role]
        if (
            before.versions_defined
            or not after.versions_defined
            or not before.soname
            or before.soname != after.soname
        ):
            continue
        applicable = {
            (row.name, row.version)
            for elf in new.values()
            if _guard_runtime(elf)
            for row in elf.imports
            if row.version_soname == before.soname
            and (before.soname, row.version) in elf.strong_version_needs
            and row.version not in after.versions_defined
            and any(
                not symbol.version for symbol in before.symbol_aliases.get(row.name, [])
            )
        }
        if not applicable:
            stable_unversioned = {
                row.name
                for row in before.symbols
                if not row.version and row.sym_type == SymbolType.FUNC
            } & {
                row.name
                for row in after.symbols
                if not row.version and row.sym_type == SymbolType.FUNC
            }
            if stable_unversioned:
                yield observation(
                    "static-guard-unversioned-needed-fallback",
                    role,
                    before.soname,
                    "provider has no named version definitions",
                    "provider defines " + ", ".join(sorted(after.versions_defined)),
                    "A loaded dependent declares a strong version need on this provider "
                    "for a version missing from the replacement.",
                    "Which strong version requirements the loaded dependents carry for this SONAME.",
                )
        for name, version in sorted(applicable):
            yield observation(
                "static-guard-unversioned-needed-fallback",
                role,
                _returned_name(name, version),
                "unversioned provider satisfies the fallback",
                f"versioned provider does not define {version}",
                "A loaded DSO declares a strong need for the absent version.",
                f"Whether the DSO actually being loaded has a strong {version} need "
                f"on {before.soname}.",
            )


def _tls_visibility(old: Build, new: Build) -> Iterator[ConditionalFinding]:
    for component, before in old.items():
        after = new[component]
        if before.is_symbolic == after.is_symbolic:
            continue
        old_tls = {row.name for row in before.symbols if row.sym_type == SymbolType.TLS}
        for row in after.symbols:
            if (
                row.sym_type != SymbolType.TLS
                or row.name not in old_tls
                or row.visibility != "default"
            ):
                continue
            if not any(
                peer != component
                and any(
                    sym.name == row.name
                    and sym.version == row.version
                    and sym.sym_type == SymbolType.TLS
                    and sym.visibility == "default"
                    for sym in sibling.symbols
                )
                for peer, sibling in new.items()
            ):
                continue
            yield observation(
                "elf-tls-dlmopen-namespace-isolation",
                component,
                row.name,
                f"DT_SYMBOLIC={before.is_symbolic}",
                f"DT_SYMBOLIC={after.is_symbolic}",
                "A competing TLS definition is visible and wins lookup under only one policy.",
                "Whether the two providers occupy the same glibc link namespace "
                "and which definition is visible in the lookup scope.",
            )
            yield observation(
                "elf-tls-dlopen-scope-and-promotion",
                component,
                row.name,
                f"DT_SYMBOLIC={before.is_symbolic}",
                f"DT_SYMBOLIC={after.is_symbolic}",
                "The competing TLS definition becomes global before the affected "
                "reference is relocated.",
                "Whether RTLD_GLOBAL loading or RTLD_NOLOAD promotion happened "
                "before the second DSO was relocated.",
            )


def _tls_initializer_loss(
    before: dict[_Export, ElfSymbol],
    after: dict[_Export, ElfSymbol],
) -> Iterator[ConditionalFinding]:
    for export in before.keys() & after.keys():
        if export.kind != SymbolType.TLS:
            continue
        name = export.name
        hook = "_ZTH" + (name[2:] if name.startswith("_Z") else f"{len(name)}{name}")
        if not any(
            row.component == export.component
            and row.name == hook
            and sym.is_default
            and row.kind == SymbolType.FUNC
            for row, sym in before.items()
        ):
            continue
        if any(row.component == export.component and row.name == hook for row in after):
            continue
        yield observation(
            "tls-initializer-weak-first-access",
            export.component,
            name,
            f"default weak-call target {hook} exported",
            f"{hook} absent",
            "A weak external TLS access reaches the object before any other path "
            "has initialized it on that thread.",
            "Which path first initializes or reads the object on each thread.",
        )


def elf_contextual_findings(
    old: Build,
    new: Build,
    lazy: Mapping[str, set[str]],
) -> Iterator[ConditionalFinding]:
    """Return scoped conditions, never an unconditional compatibility verdict."""
    yield from _local_vtt(old, new)
    before, after = _exports(old), _exports(new)
    yield from _unique(before, after)
    for export in before.keys() - after.keys():
        if export.version and export.kind == SymbolType.FUNC:
            yield from _definition_loss(old, new, export)
    for export in after.keys() - before.keys():
        if export.kind == SymbolType.FUNC:
            yield from _new_competitors(new, export, before, lazy)
        else:
            yield from _guard_preemption(export, before, after, new)
    yield from _unversioned_need(old, new)
    yield from _tls_visibility(old, new)
    yield from _tls_initializer_loss(before, after)
