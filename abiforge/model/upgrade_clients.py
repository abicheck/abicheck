# SPDX-License-Identifier: Apache-2.0
"""Independent client outcomes, counted once per provider pair, not per finding."""

from __future__ import annotations

from collections import Counter
from typing import Any

# Frozen scope from the generic L2 checklist. Selection must not depend on
# the current checker verdict or on which generic calls happen to fail.
EXPECTED = {
    "c_core/func_param_type_change": "source-break",
    "c_core/func_return_type_change": "source-break",
    "c_core/typedef_retarget": "source-break",
    "c_elf/field_became_bitfield": "binary-break",
    "c_elf/func_became_variadic": "source-break",
    "c_elf/record_became_packed": "layout-only",
    "c_elf/tls_object_grew": "source-break",
    "c_elf/union_member_removed": "source-break",
    "c_elf/union_member_retyped": "source-break",
    "c_elf/var_alignment_raised": "layout-only",
    "cxx_more/class_visibility_hidden": "binary-break",
    "cxx_more/declared_function_export_became_c_namesake": "binary-break",
    "cxx_more/declared_function_lost_definition": "binary-break",
    "cxx_more/diamond_construction_tables_reordered": "layout-only",
    "cxx_more/explicit_instantiation_dropped": "binary-break",
    "cxx_more/exported_instantiation_default_changed": "binary-break",
    "cxx_more/extern_c_linkage_removed": "binary-break",
    "cxx_more/function_became_customization_object": "binary-break",
    "cxx_more/handle_typedef_retargeted": "source-break",
    "cxx_more/inline_namespace_version_bumped": "binary-break",
    "cxx_more/template_param_argument_changed": "source-break",
    "cxx_more/template_return_argument_changed": "source-break",
    "cxx_more/virtual_bases_reordered": "layout-only",
    "cxx_more/vtt_grew": "layout-only",
}

_ORDER = ("no-break", "layout-only", "source-break", "binary-break")


def coverage(experiments: dict[str, dict[str, Any]]) -> dict[str, dict[str, int]]:
    if missing := EXPECTED.keys() - experiments.keys():
        raise ValueError(f"missing client experiments: {sorted(missing)}")
    generic: Counter[str] = Counter()
    combined: Counter[str] = Counter()
    targeted: Counter[str] = Counter()
    for case, row in experiments.items():
        if "error" in row:
            generic["failed"] += 1
            combined["failed"] += 1
            if case in EXPECTED:
                targeted["failed"] += 1
            continue
        evidence = row["evidence"]
        extra = evidence.get("targeted_client")
        if case in EXPECTED:
            if not extra or extra["outcome"] != EXPECTED[case]:
                raise ValueError(f"incorrect client evidence for {case}")
            targeted[extra["outcome"]] += 1
        elif extra is not None or evidence.get("classification") == "non-observable":
            raise ValueError(f"review additional client scope for {case}")
        if "elf" in evidence:
            generic["elf-fact"] += 1
            combined["elf-fact"] += 1
            continue
        outcomes = [r["outcome"] for r in evidence["consumer"]]
        if evidence["layout_only"]:
            outcomes.append("layout-only")
        generic[max(outcomes, key=_ORDER.index)] += 1
        if extra:
            outcomes.append(extra["outcome"])
        # Only an exact rejection of a public use upgrades the earlier
        # observations. The other focused clients measure overload selection,
        # a detail-only use or an unused ELF version independently.
        if evidence.get("focused", {}).get("effect") == "source-break":
            outcomes.append("source-break")
        combined[max(outcomes, key=_ORDER.index)] += 1
    return dict(generic=dict(generic), targeted=dict(targeted), combined=dict(combined))
