# SPDX-License-Identifier: Apache-2.0
"""Declaration evidence to attach to a header-only function withdrawal."""

from __future__ import annotations

from typing import TypedDict

from ..demangle import demangle
from ..model.change_catalog.registry import Verdict
from ..model.declarations import Function
from ..model.export_entity_name import entity_name_components
from ..model.type_label import qualified_spelling


class HeaderRemovalQualification(TypedDict, total=False):
    effective_verdict: Verdict
    modulation_rule: str
    modulation_reason: str


def unverified_legacy_header_occurrence(fn: Function) -> bool:
    # Older Clang snapshots could assign a file through the enclosing
    # FunctionTemplateDecl to a location-free reference to a specialization.
    # The reference carries a function type but no ParmVarDecl children.
    eid = fn.entity_id
    declaration = fn.declared_in_headers_fact
    return bool(
        eid is not None
        and eid.extra[:1] == ("sig",)
        and "tmpl" in eid.extra
        and fn.mangled == eid.leaf_name
        and not fn.params
        and declaration is not None
        and declaration.producer == "clang"
        and fn.source_header
        and fn.source_location == fn.source_header
    )


def header_removal_evidence(
    fn: Function,
) -> tuple[str, str | None, HeaderRemovalQualification]:
    """Readable old signature, location, and any qualification on the finding."""
    eid = fn.entity_id
    name = (qualified_spelling(eid) if eid else None) or fn.name
    location = fn.source_location or fn.source_header
    if unverified_legacy_header_occurrence(fn):
        return (
            f"{name} (old parameter list unverified)",
            location,
            {
                "effective_verdict": Verdict.COMPATIBLE_WITH_RISK,
                "modulation_rule": "inline_function_removed.unverified_old_overload",
                "modulation_reason": (
                    "The old Clang snapshot records a template occurrence without "
                    "a linker name, parameter declarations, or a declaration line. "
                    "It cannot establish the removed overload's signature."
                ),
            },
        )
    if rendered := demangle(fn.mangled):
        return rendered, location, {}
    if "::" not in name and (entity := entity_name_components(fn.mangled)):
        name = "::".join(entity.components)
    params = [p.type for p in fn.params]
    if fn.is_variadic:
        params.append("...")
    qualifiers = "".join(
        f" {item}"
        for item in (
            "const" if fn.is_const else "",
            "volatile" if fn.is_volatile else "",
            fn.ref_qualifier,
        )
        if item
    )
    signature = f"{name}({', '.join(params)}){qualifiers}"
    if fn.return_type:
        signature = f"{fn.return_type} {signature}"
    return signature, location, {}
