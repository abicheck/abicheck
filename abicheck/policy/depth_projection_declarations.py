# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""The binary-level view of a header-derived function/variable declaration.

:mod:`abicheck.policy.depth_projection` projects a header-built snapshot to
``--depth binary``. A binary-only dump of the same library, when it has no
debug-info subprogram for a symbol, synthesizes that declaration from the
export table alone (``extract.export_symbol_identity.itanium_export_function``):
the symbol name as both ``name`` and ``mangled``, ``return_type="?"``,
``Visibility.ELF_ONLY``, and nothing else. Every other attribute — static,
const/volatile/ref qualifiers, virtuality and vtable slot, access, deprecation,
calling convention, ``inline``/``noexcept``/``explicit``, defaults — is header
evidence the binary view never saw.

The projection used to blank only ``return_type``/``params`` and keep the
rest, so a header-only fact still reached the detectors at ``--depth binary``
(``func_static_changed``, ``func_cv_changed``, ``func_ref_qual_changed``,
``func_deprecated_added``, ``method_access_changed``,
``calling_convention_changed``, …) — findings a binary-only dump of the same
library never produces (bug class
``evidence.depth_projection_diverges_from_shallow_dump``). Building the
projected declaration from an allowlist of binary-level facts, instead of
subtracting a denylist of header facts, keeps a header attribute added to
the model later from leaking the same way.
"""

from __future__ import annotations

from collections.abc import Set as AbstractSet
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from ..compare.debug_layout_view import debug_layout_declarations, debug_layout_view
from ..compare.edge_query import export_table_covered
from ..compare.public_surface import should_filter_transitive_runtime_symbols
from ..elf_symbol_filter import (
    FUNCTION_SYMBOL_TYPES,
    VARIABLE_SYMBOL_TYPES,
    exported_symbol_names,
    is_abi_relevant_elf_symbol,
)
from ..model import ElfVisibility, Function, Param, Variable, Visibility
from ..model.entities import RecordType
from ..model.export_index import build_raw_export_index
from ..model.fact import Fact
from ..model.owner_recovery import is_mangled_identity
from ..model.resolved_type import (
    RETURN_SLOT,
    VARIABLE_SLOT,
    parameter_slot,
    slot_key,
)
from ..model.surface_facts import (
    headers_discarded_surface_facts,
    is_export_confirmed_absent,
)

if TYPE_CHECKING:
    from ..model import AbiSnapshot
    from ..model.dwarf_facts import DwarfFunctionSignature, DwarfVariableSignature
    from ..model.elf_facts import ElfSymbol

__all__ = [
    "binary_level_declarations",
    "binary_level_function",
    "binary_level_variable",
    "dwarf_slot_types",
    "export_only_declarations",
    "pair_layout_scope",
]

_DISCARDED_REASON = "header evidence discarded by evidence-depth projection"


def _discarded_surface_facts() -> dict[str, Any]:
    # `dict[str, Any]` like `export_table_surface_facts`, so it can be spread
    # into a constructor whose other keyword arguments have other types.
    return dict(headers_discarded_surface_facts(reason=_DISCARDED_REASON))


def _export_mangled_name(sym: str) -> str | None:
    """The mangled spelling a binary-only dump offers the identity builder:
    the symbol itself when it carries a C++ mangling, else ``None`` (the
    extern-"C" branch) -- the rule ``extract.export_symbol_identity``
    applies to an export-table entry."""
    return sym if is_mangled_identity(sym) else None


def binary_level_function(func: Function) -> Function:
    """*func* reduced to the facts a binary-only dump records for an export.

    Kept: the symbol (as both ``name`` and ``mangled``, the spelling a
    binary-only dump reports), the platform symbol-table facts (ELF
    visibility/binding) and the export fact. ``is_extern_c`` is re-derived
    from the symbol, as for an export-table entry. The header ``entity_id``
    is dropped, not carried: it is built from the declaration's scope and
    source spelling, which is header evidence, and an identity is built only
    by a producer that sees the declaration (``model/identity.py``), so the
    projection does not build another. The two header-derived surface facts
    read unknown with the projection named as the reason, never a confirmed
    negative.
    """
    return Function(
        name=func.mangled,
        mangled=func.mangled,
        return_type="?",
        visibility=Visibility.ELF_ONLY,
        is_extern_c=_export_mangled_name(func.mangled) is None,
        elf_visibility=func.elf_visibility,
        elf_binding=func.elf_binding,
        binary_exported_fact=func.binary_exported_fact,
        **_discarded_surface_facts(),
    )


def binary_level_variable(var: Variable) -> Variable:
    """The :func:`binary_level_function` counterpart for a variable."""
    return Variable(
        name=var.mangled,
        mangled=var.mangled,
        type="?",
        visibility=Visibility.ELF_ONLY,
        elf_visibility=var.elf_visibility,
        elf_binding=var.elf_binding,
        binary_exported_fact=var.binary_exported_fact,
        **_discarded_surface_facts(),
    )


def binary_level_declarations(
    snap: AbiSnapshot, functions: list[Function], variables: list[Variable]
) -> tuple[list[Function], list[Variable]]:
    """*functions*/*variables* each reduced to its binary-level view.

    On PE the target section determines whether an exported variable remains data.
    """
    known = {f.mangled for f in functions} | {v.mangled for v in variables}
    projected = [binary_level_function(f) for f in functions]
    if not snap.from_headers:
        # A binary-derived side keeps its debug declaration's purity, so a
        # mixed pair reads the same whichever side is the header-derived one.
        for orig, proj in zip(functions, projected, strict=True):
            if orig.is_pure_virtual:
                proj.is_virtual = True
                proj.is_pure_virtual = True
    projected_functions = binary_purity_functions(snap, projected)
    index = build_raw_export_index(snap)
    if index is not None and index.platform == "pe":
        data = {e.name or f"ordinal:{e.ordinal}" for e in index.entries if e.is_data}
        projected_functions.extend(
            binary_level_function(_as_function(v))
            for v in variables
            if v.mangled not in data
        )
        variables = [v for v in variables if v.mangled in data]
    extra_functions, extra_variables = export_only_declarations(snap, known)
    projected_functions.extend(extra_functions)
    signatures = _dwarf_function_signatures(snap)
    for function in projected_functions:
        if (signature := signatures.get(function.mangled)) is not None:
            _apply_dwarf_function_signature(function, signature)
    variable_signatures = _dwarf_variable_signatures(snap)
    return projected_functions, [
        _with_dwarf_variable_signature(variable, variable_signatures[variable.mangled])
        if variable.mangled in variable_signatures
        else variable
        for variable in [*map(binary_level_variable, variables), *extra_variables]
    ]


def _dwarf_function_signatures(snap: AbiSnapshot) -> dict[str, DwarfFunctionSignature]:
    dwarf = snap.declarations.debug_layout
    return (dwarf.function_signatures or {}) if dwarf is not None else {}


def _dwarf_variable_signatures(snap: AbiSnapshot) -> dict[str, DwarfVariableSignature]:
    dwarf = snap.declarations.debug_layout
    return (dwarf.variable_signatures or {}) if dwarf is not None else {}


def dwarf_slot_types(snap: AbiSnapshot) -> dict[str, str] | None:
    """The resolved type of each slot the kept DWARF signatures describe."""
    found: dict[str, str | None] = {}
    for symbol, function in _dwarf_function_signatures(snap).items():
        found[slot_key(RETURN_SLOT, symbol)] = function.resolved_return_type
        for i, parameter in enumerate(function.params):
            found[slot_key(parameter_slot(i), symbol)] = parameter.resolved_type
    for symbol, variable in _dwarf_variable_signatures(snap).items():
        found[slot_key(VARIABLE_SLOT, symbol)] = variable.resolved_type
    return {key: text for key, text in found.items() if text is not None} or None


def _with_dwarf_variable_signature(
    variable: Variable, signature: DwarfVariableSignature
) -> Variable:
    return Variable(
        name=signature.name,
        mangled=variable.mangled,
        type=signature.type_name,
        is_const=signature.is_const,
        alignment_bits_fact=signature.alignment_bits_fact,
        type_abi_fact=signature.type_abi_fact,
        elf_binding=variable.elf_binding,
        elf_visibility=variable.elf_visibility,
        binary_exported_fact=variable.binary_exported_fact,
        **_discarded_surface_facts(),
    )


def _apply_dwarf_function_signature(
    function: Function, signature: DwarfFunctionSignature
) -> None:
    """Overlay debug types while preserving the export-only declaration scope."""
    function.name = signature.name
    function.return_type = signature.return_type
    function.return_pointer_depth = signature.return_pointer_depth
    function.return_type_abi_fact = signature.return_type_abi_fact
    function.params = [
        Param(
            p.name,
            p.type_name,
            pointer_depth=p.pointer_depth,
            type_abi_fact=p.type_abi_fact,
        )
        for p in signature.params
    ]
    function.is_variadic = signature.is_variadic
    function.is_virtual = signature.is_virtual or function.is_virtual


def align_projected_dwarf_signatures(
    left: AbiSnapshot, right: AbiSnapshot, *, enabled: bool
) -> tuple[AbiSnapshot, AbiSnapshot]:
    """Use matching DWARF signatures for shared exports at binary depth."""
    if enabled and (left.elf_only_mode or right.elf_only_mode):
        shared_signatures = (
            _dwarf_function_signatures(left).keys()
            & _dwarf_function_signatures(right).keys()
        )
        for snap, peer in ((left, right), (right, left)):
            functions_missing = (
                _dwarf_function_signatures(snap).keys()
                - _dwarf_function_signatures(peer).keys()
            )
            variables_missing = (
                _dwarf_variable_signatures(snap).keys()
                - _dwarf_variable_signatures(peer).keys()
            )
            if functions_missing:
                functions_missing.intersection_update(
                    function.mangled for function in peer.declarations.functions
                )
            if variables_missing:
                variables_missing.intersection_update(
                    variable.mangled for variable in peer.declarations.variables
                )
            if shared_signatures or functions_missing:
                projected_functions = []
                for function in snap.declarations.functions:
                    if function.mangled in functions_missing:
                        function = binary_level_function(function)
                    elif (
                        function.visibility is Visibility.ELF_ONLY
                        and function.mangled in shared_signatures
                    ):
                        # This is a typed declaration on both sides, so the
                        # ordinary signature detectors can compare it.
                        function.visibility = Visibility.PUBLIC
                    projected_functions.append(function)
                snap.declarations.functions = projected_functions
            if functions_missing:
                binary_purity_functions(snap, snap.declarations.functions)
            if variables_missing:
                snap.declarations.variables = [
                    binary_level_variable(variable)
                    if variable.mangled in variables_missing
                    else variable
                    for variable in snap.declarations.variables
                ]
            if shared_signatures or functions_missing or variables_missing:
                snap.invalidate_indexes()
    return left, right


def _as_function(var: Variable) -> Function:
    return Function(
        name=var.mangled,
        mangled=var.mangled,
        return_type="?",
        binary_exported_fact=var.binary_exported_fact,
    )


def declared_functions_kept(snap: AbiSnapshot) -> list[Function]:
    """The header functions a binary view keeps: those not confirmed absent
    from the export table, and a vtable-proven pure virtual, which has no
    symbol but whose debug declaration a binary-only dump keeps."""
    pure = exported_or_pure_claimed(snap, frozenset())
    binary = not snap.from_headers
    return [
        f
        for f in snap.declarations.functions
        if not is_export_confirmed_absent(f)
        or f.mangled in pure
        # A binary-derived side's own pure declaration is binary evidence too.
        or (binary and f.is_pure_virtual)
    ]


def exported_or_pure_claimed(snap: AbiSnapshot, exported: AbstractSet[str]) -> set[str]:
    """*exported* plus every virtual the emitted vtable proves pure.

    A pure virtual has no symbol, so it is not an export, but a binary-only
    dump keeps its debug declaration (``DW_AT_declaration``, pure). The
    projection keeps the same declaration when the vtable proves it, so the
    removal of a now-pure virtual reads as the same change.
    """
    claims: dict[str, bool] = (snap.binary_purity or {}).get("functions", {})
    pure = {m for m, is_pure in claims.items() if is_pure}
    if not snap.from_headers:
        # A binary-derived side's pure declarations are binary evidence already.
        pure |= {f.mangled for f in snap.declarations.functions if f.is_pure_virtual}
    return {*exported, *pure}


def binary_purity_functions(
    snap: AbiSnapshot, functions: list[Function]
) -> list[Function]:
    """*functions* (binary-level, from :func:`binary_level_declarations`)
    with the purity the emitted vtable slots prove
    (``AbiSnapshot.binary_purity``) set on the virtual ones.

    A claim sets ``is_virtual`` and ``is_pure_virtual`` on a fresh object; a
    virtual with no claim keeps the binary-level default (not pure), and the
    header's own attribute is never copied (the reason a header dump's
    purity was dropped before this evidence was kept).
    """
    purity = snap.binary_purity or {}
    claims: dict[str, bool] = purity.get("functions", {})
    for func in functions:
        claim = claims.get(func.mangled)
        if claim is not None:
            func.is_virtual = True
            func.is_pure_virtual = claim
    return functions


def binary_purity_layout(
    snap: AbiSnapshot,
) -> tuple[list[RecordType], list[Any]]:
    """The debug-layout types and enums of a header-derived projection, with
    the abstractness the emitted vtables prove merged in
    (:func:`with_binary_purity_records`)."""
    types, enums = debug_layout_declarations(snap)
    return with_binary_purity_records(snap, types), enums


def with_binary_purity_records(
    snap: AbiSnapshot, types: list[RecordType]
) -> list[RecordType]:
    """*types* with each record the emitted vtables prove abstract or not
    (``AbiSnapshot.binary_purity``) carrying that claim as ``is_abstract``.

    A binary-only dump reads these classes from debug info; a header-built
    projection may carry no record for one, so a minimal record is added.
    A record is copied, never edited, since *types* can share objects with
    the original snapshot. A class with no claim keeps what *types* says:
    absent is not "instantiable".
    """
    claims: dict[str, bool] = (snap.binary_purity or {}).get("records", {})
    if not claims:
        return types
    out: list[RecordType] = []
    seen: set[str] = set()
    for record in types:
        key = record.qualified_name or record.name
        claim = claims.get(key)
        seen.add(key)
        if claim is None:
            out.append(record)
        else:
            out.append(
                replace(
                    record,
                    is_abstract=claim,
                    is_abstract_fact=Fact.present(claim),
                )
            )
    for name in sorted(claims.keys() - seen):
        out.append(
            RecordType(
                name=name,
                kind="class",
                is_abstract=claims[name],
                is_abstract_fact=Fact.present(claims[name]),
            )
        )
    return out


def export_only_declarations(
    snap: AbiSnapshot, declared: set[str]
) -> tuple[list[Function], list[Variable]]:
    """An export-only record for every ABI-relevant export not in *declared*.

    The projection switches a header-derived snapshot into ``elf_only_mode``,
    which tells every detector that the function/variable maps *are* the
    export table -- the ``undeclared_exports`` detector stands down on that
    promise, since a headerless dump already lists every export there. The
    header model declares only what the headers name, so without this the
    exports no header declares (a C++ class's vtable and typeinfo, implicit
    special members, an undeclared helper) dropped out of the projected
    comparison altogether: losing one was BREAKING in a binary-only dump and
    in the unprojected header comparison, and nothing at ``--depth binary``.

    The export set is the one the binary-only dumper builds for the format:

    * ELF -- the set the ``undeclared_exports`` detector reads (ABI-relevant
      dynamic exports, C++ runtime symbols filtered unless *snap* is the
      runtime); a ``notype`` export is listed as a function only.
    * Mach-O -- the ABI-relevant exports, split into functions and variables
      by section (``MachoExport.is_data``), as ``dumper``'s export-only path.
    * PE -- exports split by target section, an ordinal-only one under its
      ``ordinal:N`` placeholder, as ``dumper``'s export-only path.

    Empty when the export table was never read: an unread table is not an
    empty one.
    """
    index = build_raw_export_index(snap)
    if index is None or not export_table_covered(snap, index.platform):
        return [], []
    if index.platform == "elf" and snap.elf is not None:
        filter_transitive = should_filter_transitive_runtime_symbols(snap)
        func_names = exported_symbol_names(
            snap.elf,
            FUNCTION_SYMBOL_TYPES,
            abi_relevant_only=True,
            filter_transitive_runtime_symbols=filter_transitive,
        )
        var_names = (
            exported_symbol_names(
                snap.elf,
                VARIABLE_SYMBOL_TYPES,
                abi_relevant_only=True,
                filter_transitive_runtime_symbols=filter_transitive,
            )
            - func_names
        )
    elif index.platform == "macho":
        relevant = [
            e for e in index.entries if e.name and is_abi_relevant_elf_symbol(e.name)
        ]
        func_names = {e.name for e in relevant if not e.is_data}
        var_names = {e.name for e in relevant if e.is_data}
    else:
        func_names = {e.name or f"ordinal:{e.ordinal}" for e in index.entries}
        var_names = {
            e.name or f"ordinal:{e.ordinal}" for e in index.entries if e.is_data
        }
        func_names -= var_names
    functions: list[Function] = []
    for sym in sorted(func_names - declared):
        elf_sym = _elf_symbol(snap, sym)
        functions.append(
            Function(
                name=sym,
                mangled=sym,
                return_type="?",
                visibility=Visibility.ELF_ONLY,
                is_extern_c=_export_mangled_name(sym) is None,
                elf_visibility=_elf_visibility(elf_sym),
                elf_binding=elf_sym.binding if elf_sym is not None else None,
                binary_exported_fact=Fact.present(True),
                **_discarded_surface_facts(),
            )
        )
    variables: list[Variable] = []
    for sym in sorted(var_names - declared):
        elf_sym = _elf_symbol(snap, sym)
        variables.append(
            Variable(
                name=sym,
                mangled=sym,
                type="?",
                visibility=Visibility.ELF_ONLY,
                elf_visibility=_elf_visibility(elf_sym),
                elf_binding=elf_sym.binding if elf_sym is not None else None,
                binary_exported_fact=Fact.present(True),
                **_discarded_surface_facts(),
            )
        )
    return functions, variables


def _elf_symbol(snap: AbiSnapshot, sym: str) -> ElfSymbol | None:
    return snap.elf.unambiguous_symbol(sym) if snap.elf is not None else None


def _elf_visibility(elf_sym: ElfSymbol | None) -> ElfVisibility | None:
    """The symbol's ELF visibility in the model's vocabulary (the same
    spelling map ``extract.elf_symbol_classify`` applies)."""
    if elf_sym is None:
        return None
    value = getattr(elf_sym.visibility, "value", elf_sym.visibility)
    try:
        return ElfVisibility(str(value))
    except ValueError:
        return None


def pair_layout_scope(
    struct_scope: frozenset[str] | None,
    enum_scope: frozenset[str] | None,
    old: AbiSnapshot,
    new: AbiSnapshot,
) -> tuple[frozenset[str], frozenset[str]]:
    """The debug record and enum layouts a projected pair compares: those
    present on both sides, within *struct_scope*/*enum_scope* (the names the
    headers name) narrowed to the types the header surface made public.

    The projection rebuilds a layout-only record for every name kept here
    (``compare.debug_layout_view.debug_layout_declarations``), so the set
    decides which types the type detectors judge at ``--depth binary``:

    * **Both sides only.** Debug info lists the types the compiled code
      uses, not the types a library declares, so a layout one side lacks is
      not evidence the type was removed or added (a header type the new
      code stopped using vanishes from its debug info). Rebuilding it read
      as ``type_removed`` -- a removal no header run reports.
    * **Public only.** The headers name every type they mention, toolchain
      internals included (``__mbstate_t``, ``std::shared_ptr<...>``); the
      header and binary-only comparisons scope those out by reachability
      from the public functions, which the projected export-only functions
      no longer carry. The public-type closure is computed from the
      *original* header snapshots. Skipped when either side's surface has
      no typed roots to walk from: an unknown never hides a type.

    Narrowing only, never widening: a scope of ``None`` (no header names a
    type of that kind) keeps every layout present on both sides.
    """
    old_view, new_view = debug_layout_view(old), debug_layout_view(new)
    records = frozenset(old_view.records.keys() & new_view.records.keys())
    enums = frozenset(old_view.enums.keys() & new_view.enums.keys())
    if struct_scope is not None:
        records &= struct_scope
    if enum_scope is not None:
        enums &= enum_scope
    if struct_scope is None and enum_scope is None:
        return records, enums
    from .public_surface_closure import resolve_public_surface

    surfaces = (resolve_public_surface(old), resolve_public_surface(new))
    if not all(s.resolvable and s.has_typed_roots for s in surfaces):
        return records, enums
    public = surfaces[0].public_types | surfaces[1].public_types
    return (
        records if struct_scope is None else records & public,
        enums if enum_scope is None else enums & public,
    )
