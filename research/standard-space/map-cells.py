"""Run related Forge registry cells and report remaining map obligations."""

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import replace
from pathlib import Path

from abiforge.model.config import STANDARD_BY_NAME, default_config
from abiforge.model.linux_coverage_map import obligations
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
    "C3": "pressure_payload_reordered",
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
    "M3": "member_data_reordered",
    "M4": "member_virtual_slots_reordered",
    "R1": "destructor_became_nonvirtual",
    "R2": "by_value_struct_became_nontrivial",
    "R3": "array_element_stride_grew",
    "R4": "gnu_unique_static_added",
    "E1": "class_rtti_became_protected",
    "E2": "base_access_narrowed",
    "E3": "exception_base_became_private",
    "E4": "exception_base_became_private",
    "S1": "export_localized_header_kept",
    "S2": "symbol_moved_version_node",
    "S3": "needed_removed",
    "S4": "weak_became_global",
    "D1": "object_shrank",
    "D2": "object_became_tls",
    "D3": "glibc_floor_raised",
    "D4": "std_string_abi_flipped",
}


# Each entry names observations in a real campaign; these are bounded
# samples of a requirement, never a certificate for the entire family.
PROBES = {
    "layout": ("-m abiforge.run.linux_map_layout", "L1 L2 A2 A3 D1 A2×D1"),
    "layout_cpp17": (
        "-m abiforge.run.linux_map_layout --cc g++ --std c++17",
        "L1 L2 A2 A3 D1 A2×D1",
    ),
    "placement": ("packed_pressure.py", "C1 C3 C1×C3"),
    "members": ("member-pointers/checker.py", "L2 V1 M3 M4 H4 H4×M4"),
    "construction": ("followup/cpp/map_checker.py", "H3 V4 E1 E2 E3 E4 H3×V4 H3×E2"),
    "destruction": ("array-delete/checker.py", "R1 R3 A2 R3×A2"),
    "binding": ("versioned-template/checker.py", "M1 M2 S1 S2 M1×S1 M2×S2"),
    "guard": ("shared-guard/checker.py", "R4 S4"),
    "tls": ("tls/checker.py", "D2"),
    "covariant": ("covariant/checker.py", "H1 V3 V3×C2"),
    "nested": ("nested/checker.py", "L4 A1 A4"),
    "runtime": ("runtime-floor/checker.py", "S3 D3"),
    "subobjects": ("subobjects/checker.py", "H1 H2 V2 H1×V2 H3×V2 V2×R1"),
    "dual_string": ("dual-string/checker.py", "D4 D4×M1"),
    "binding_rtti": ("rtti-binding/checker.py", "E1×S4"),
    "variadic": ("varargs/checker.py", "C4 L1×C4"),
    "field_transport": ("field-transport/checker.py", "L2×C1"),
    "transport": ("-m formal.experiments.linux_l2_contracts", "C1 C2 R2 R2×C1"),
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--backend", choices=("castxml", "clang"), default="castxml")
    parser.add_argument(
        "--silent-inventory",
        action="store_true",
        help="also replay operator/seed pairs in the 80-candidate frozen-client inventory",
    )
    args = parser.parse_args()
    rows = {
        key: {"operation": operation, "control": control, "cells": []}
        for key, (operation, control) in obligations().items()
    }
    assigned = {label for _, labels in PROBES.values() for label in labels.split()}
    # Keep obligations visible when this runner lacks a matching measurement.
    gaps = {
        "L3": "Placement probe uses ordinary fields. Measure bit-field reads.",
        "L3×C1": "Measure transport with a bit-field crossing an allocation unit.",
        "L3×C1×C3": "Repeat the bit-field transport measurement under register pressure.",
        "R4×S4": "Separate frozen-client replay in shared-runtime/replay.sh.",
        "D2×S4": "Separate frozen-client replay in shared-runtime/replay.sh.",
    }
    for label, reason in gaps.items():
        rows[label]["probe_gap"] = reason
    assigned.update(gaps)
    if assigned != rows.keys():
        raise ValueError(f"map/probe mismatch: {assigned ^ rows.keys()}")
    registry = list(matrix())
    selected = set(RELATED.values())
    if args.silent_inventory:
        inventory = (
            Path(__file__).resolve().parents[1]
            / "onedal-coverage/frozen-client-witness-inventory.md"
        )
        selected.update(re.findall(r"^- `([a-z0-9_]+)`$", inventory.read_text(), re.M))
    missing = selected - {op.name for op, _ in registry}
    if missing or RELATED.keys() - rows.keys():
        raise ValueError(
            f"map/registry drift: {missing}, {RELATED.keys() - rows.keys()}"
        )
    toolchain = label_toolchain("gcc")
    results = {}
    probes = {}
    with tempfile.TemporaryDirectory() as temp:
        here = Path(__file__).resolve().parent
        for name, (entry, labels) in PROBES.items():
            receipt = Path(temp) / f"{name}.json"
            command = entry.split() if entry.startswith("-m ") else [str(here / entry)]
            subprocess.run(
                [sys.executable, *command, str(receipt), "--backend", args.backend],
                cwd=here.parents[1],
                env={**os.environ, "PYTHONPATH": str(here.parents[1])},
                check=True,
            )
            probes[name] = json.loads(receipt.read_text())
            for label in labels.split():
                rows[label].setdefault("probes", []).append(name)
            if isinstance(probes[name], dict) and "coverage" in probes[name]:
                for label in probes[name]["coverage"]["map_obligations"]:
                    if label not in labels.split():
                        raise ValueError(f"{name} claims unassigned obligation {label}")
                    rows[label].setdefault("exhaustive_projections", []).append(name)
        ctx = CellContext.at(Path(temp))
        for op, seed in registry:
            if op.name not in selected:
                continue
            config = replace(
                default_config(seed.lang, toolchain),
                stripped=True,
                header_backend=args.backend,
            )
            if seed.lang == "c" and op.requires(config):
                newer = replace(config, std=STANDARD_BY_NAME["c23"])
                if not op.requires(newer):
                    config = newer
            cell = run_cell(op, seed, config, ctx)
            key = f"{op.name}/{seed.name}"
            results[key] = dict(
                config=config.build_id,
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
            dict(
                map=rows,
                probes=probes,
                cells=results,
                backend=args.backend,
                producer=toolchain.id,
            ),
            indent=2,
        )
        + "\n"
    )


if __name__ == "__main__":
    main()
