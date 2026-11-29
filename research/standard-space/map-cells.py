"""Run related Forge registry cells and report remaining map obligations."""

import argparse
import json
import re
import tempfile
from dataclasses import replace
from pathlib import Path

from abiforge.model.config import default_config
from abiforge.operators import matrix
from abiforge.run.cells import CellContext, run_cell
from abiforge.run.harness import label_toolchain

# Related generator edits only. A tested edit need not distinguish every
# required observation. In particular two separate edits never prove a joint case.
RELATED = {
    "L1": "enum_underlying_narrow",
    "L2": "struct_swap_fields",
    "L3": "bitfield_width_crosses_unit",
    "L4": "union_member_raises_alignment",
    "A1": "public_record_grew",
    "A2": "union_array_stride_grows",
    "A3": "field_inserted_at_head",
    "A4": "array_grown_into_padding",
    "C1": "by_value_struct_became_nontrivial",
    "C2": "returned_struct_grew_past_registers",
    "C4": "func_became_variadic",
    "H1": "bases_reordered",
    "H2": "nonpod_field_added_in_tail_padding",
    "H3": "virtual_bases_reordered",
    "H4": "base_added_nonvirtual",
    "V1": "virtual_reorder",
    "V2": "secondary_base_became_polymorphic",
    "V3": "override_return_became_covariant",
    "V4": "diamond_construction_tables_reordered",
    "M1": "abi_tag_added",
    "M2": "inline_namespace_version_bumped",
    "R1": "destructor_became_nonvirtual",
    "R2": "by_value_struct_became_nontrivial",
    "R4": "gnu_unique_static_added",
    "E1": "class_rtti_became_protected",
    "E2": "base_access_narrowed",
    "S1": "export_localized_header_kept",
    "S2": "symbol_moved_version_node",
    "S3": "needed_removed",
    "S4": "weak_became_global",
    "D1": "object_shrank",
    "D2": "object_became_tls",
    "D3": "glibc_floor_raised",
    "D4": "std_string_abi_flipped",
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--backend", choices=("castxml", "clang"), default="castxml")
    args = parser.parse_args()
    source = Path(__file__).with_name("coverage-map.md").read_text()
    rows = {
        key: {"operation": operation, "control": control, "cells": []}
        for key, operation, control in re.findall(
            r"^\| ([A-Z][1-4](?:×[A-Z][1-4])*) \| (.*?) \| (.*?) \|$", source, re.M
        )
    }
    rows["L3×C1×C3"] = {"operation": "three-factor challenge", "cells": []}
    registry = list(matrix())
    missing = set(RELATED.values()) - {op.name for op, _ in registry}
    if missing or RELATED.keys() - rows.keys():
        raise ValueError(
            f"map/registry drift: {missing}, {RELATED.keys() - rows.keys()}"
        )
    toolchain = label_toolchain("gcc")
    results = {}
    with tempfile.TemporaryDirectory() as temp:
        ctx = CellContext.at(Path(temp))
        for op, seed in registry:
            if op.name not in RELATED.values():
                continue
            config = replace(
                default_config(seed.lang, toolchain),
                stripped=True,
                header_backend=args.backend,
            )
            cell = run_cell(op, seed, config, ctx)
            key = f"{op.name}/{seed.name}"
            results[key] = dict(
                status=cell.status,
                reason=cell.reason,
                verdict=cell.verdict,
                classification=cell.cls,
                pairs=cell.pair_rows(),
                findings=sorted({(f.kind, f.symbol) for f in cell.findings}),
            )
            for row, edit in RELATED.items():
                if edit == op.name:
                    rows[row]["cells"].append(key)
    args.output.write_text(
        json.dumps(
            dict(map=rows, cells=results, backend=args.backend, producer=toolchain.id),
            indent=2,
        )
        + "\n"
    )


if __name__ == "__main__":
    main()
