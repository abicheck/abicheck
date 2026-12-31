# SPDX-License-Identifier: Apache-2.0
"""Join the SysV boundary model to native witnesses and measured evidence minima."""

from __future__ import annotations

import argparse
import csv
import json
import re
from collections import Counter
from itertools import product
from pathlib import Path
from typing import Any, TextIO

from abiforge.model.operation_inventory import PROBES, STEPS
from abiforge.run.sysv_catalog import (
    ADDITIONAL_RULES,
    catalog_counts,
    pair_screen,
    proof_counts,
    return_combinations,
    side_profiles,
)

ROOT = Path(__file__).resolve().parents[2]
RESEARCH = ROOT / "research/standard-space"
FIXTURES = ROOT / "formal/fixtures"
_LEVEL = {
    "elf": 0,
    "debug_companion": 0,
    "DWARF": 1,
    "full_debug_companion": 1,
    "headers": 2,
    "build": 3,
    "build_info": 3,
    "sources": 4,
    "graph": 5,
}
_COLUMNS = (
    "class",
    "operation",
    "slot",
    "checker_coverage",
    "condition_levels",
    "verdict_scope",
    "native_fixture_floor",
    "minimal_profiles",
    "external_fact",
    "evidence",
)


def _read_rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def _unique(rows: list[dict[str, str]], field: str) -> dict[str, dict[str, str]]:
    keyed = {row[field]: row for row in rows}
    if len(rows) != len(keyed):
        raise ValueError(f"duplicate {field}")
    return keyed


def _rule_links(slots: dict[str, str], witnesses: set[str]) -> list[dict[str, str]]:
    rows = _read_rows(RESEARCH / "sysv-boundary-rules.csv")
    indexed = _unique(rows, "rule")
    owners = {rule: step for step, item in STEPS.items() for rule in item.rules}
    owners.update(ADDITIONAL_RULES)
    if indexed.keys() != owners.keys():
        raise ValueError("unmatched P0 rule in the operation crosswalk")
    for row in rows:
        if slots.get(row["slot"]) != owners[row["rule"]]:
            raise ValueError(
                f"{row['rule']}: rule and observation belong to different operations"
            )
        if row["representative"] not in witnesses:
            raise ValueError(f"{row['rule']}: unknown witness {row['representative']}")
    return rows


def _profile_levels(profiles: list[list[str]]) -> str:
    return " | ".join(
        f"L{level}"
        for level in sorted(
            {
                max((_LEVEL[axis.split(".")[-1]] for axis in prof), default=0)
                for prof in profiles
            }
        )
    )


def _legacy_evidence(row: dict[str, Any], context_level: str) -> dict[str, Any]:
    status = row["status"]
    if status == "external_context_demonstrated":
        if not context_level:
            raise ValueError("context class has no measured finding level")
        return {
            "checker_coverage": "conditional",
            "condition_levels": context_level,
            "verdict_scope": "condition-level artifacts + external fact",
            "native_fixture_floor": row["native_inventory_floor"],
            "minimal_profiles": "",
            "external_fact": row["contextual_fact"],
            "evidence": row["receipt"],
        }

    minima = {
        key.removeprefix("minimum_"): value
        for key, value in row.items()
        if key.startswith("minimum_")
    }
    profiles = [
        profile
        for key, values in minima.items()
        for profile in (
            values
            if not key.endswith("_by_subcase")
            else [p for group in values.values() for p in group]
        )
    ]
    if status == "elf_only_sufficient" and not profiles:
        profiles = [[]]
        minima = {"side_specific_profiles": profiles}
    if (
        status not in {"elf_only_sufficient", "artifact_matrix_measured"}
        or not profiles
    ):
        raise ValueError(f"missing measured minimum for {row}")
    levels = _profile_levels(profiles)
    return {
        "checker_coverage": "artifact-diagnostic",
        "condition_levels": levels,
        "verdict_scope": "measured fixture profile",
        "native_fixture_floor": row["native_inventory_floor"],
        "minimal_profiles": json.dumps(minima, sort_keys=True, separators=(",", ":")),
        "external_fact": "",
        "evidence": row.get("receipt", "two-build-evidence.json"),
    }


def audit() -> list[dict[str, str]]:
    with (FIXTURES / "sysv_boundary_slots.csv").open(encoding="utf-8") as stream:
        pairs = list(csv.reader(stream))
    slots = dict(pairs)
    if len(slots) != len(pairs) or set(slots.values()) != set(STEPS):
        raise ValueError(
            "Lean boundary slots disagree with the ABI operation inventory"
        )

    legacy = json.loads(
        (RESEARCH / "two-build-evidence.json").read_text(encoding="utf-8")
    )
    links = _unique(_read_rows(RESEARCH / "sysv-boundary-crosswalk.csv"), "class")
    extra = _unique(_read_rows(RESEARCH / "sysv-boundary-additions.csv"), "class")
    with (FIXTURES / "c_abi_evidence_floor.csv").open(encoding="utf-8") as stream:
        floors = dict(csv.reader(stream))
    if links.keys() != legacy["classes"].keys() or links.keys() != floors.keys():
        raise ValueError("unmatched class in the 186-row crosswalk")
    if extra.keys() & links.keys():
        raise ValueError("supplemental witness duplicates an existing class")
    if {row["slot"] for row in (*links.values(), *extra.values())} != slots.keys():
        raise ValueError("boundary slot without an assigned witness or unknown slot")
    _rule_links(slots, links.keys() | extra.keys())

    # The previous replay publishes the measured L0/L4/L4+L5 finding depths here.
    levels = dict(
        re.findall(
            r"^\| `([\w-]+)` \| (L[0-5](?:\+L[0-5])?) \|",
            (RESEARCH / "contextual-automatic-audit.md").read_text(encoding="utf-8"),
            re.M,
        )
    )
    if levels.keys() != legacy["external_context_traces"].keys():
        raise ValueError("context case missing its observed finding level")
    result = []
    for name, link in links.items():
        slot = link["slot"]
        evidence = _legacy_evidence(legacy["classes"][name], levels.get(name, ""))
        if floors[name] != evidence["native_fixture_floor"]:
            raise ValueError(f"{name}: native receipt and Lean fixture floor disagree")
        result.append(
            {"class": name, "operation": slots[slot], "slot": slot, **evidence}
        )
    for name, row in extra.items():
        slot = row["slot"]
        if (
            not row["minimal_profiles"]
            or _profile_levels(json.loads(row["minimal_profiles"]))
            != row["condition_level"]
        ):
            raise ValueError(f"{name}: missing or inconsistent evidence profiles")
        if bool(row["external_fact"]) != (row["checker_coverage"] == "conditional"):
            raise ValueError(f"{name}: inconsistent deployment condition")
        result.append(
            {
                "class": name,
                "operation": slots[slot],
                "slot": slot,
                "checker_coverage": row["checker_coverage"],
                "condition_levels": row["condition_level"],
                "verdict_scope": row["verdict_evidence"],
                "native_fixture_floor": "fresh-native-probe",
                "minimal_profiles": row["minimal_profiles"],
                "external_fact": row["external_fact"],
                "evidence": f"tests/test_sysv_boundary_witnesses.py::{row['witness']}",
            }
        )
    return result


def write_table(stream: TextIO, rows: list[dict[str, str]]) -> None:
    writer = csv.DictWriter(stream, fieldnames=_COLUMNS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)


def l2_blockers(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    measured = {
        row["class"]: row
        for row in rows
        if row["checker_coverage"] == "artifact-diagnostic"
        and row["condition_levels"] in {"L3", "L4"}
    }
    blockers = _unique(_read_rows(RESEARCH / "sysv-l2-blockers.csv"), "class")
    if blockers.keys() != measured.keys():
        raise ValueError(f"L2 blocker audit drift: {blockers.keys() ^ measured.keys()}")
    if any(not row["missing_observation"] for row in blockers.values()):
        raise ValueError("L2 blocker audit contains an empty observation")
    fields = ("class", "condition_levels", "minimal_profiles", "evidence")
    return [
        {
            **{key: row[key] for key in fields},
            "missing_observation": blockers[name]["missing_observation"],
        }
        for name, row in measured.items()
    ]


def _interaction_links(
    rules: dict[str, int],
) -> list[tuple[tuple[str, ...], list[str]]]:
    inventory = ROOT / "docs/contribute/plans/abiforge-abi-inventory.md"
    edges = re.findall(
        r"^\| ([A-Z]+\d+) \| ([A-Z]+\d+) \|",
        inventory.read_text(encoding="utf-8"),
        re.M,
    )
    campaigns: dict[tuple[str, ...], list[str]] = {}
    for name, (_, labels) in PROBES.items():
        for label in labels.split():
            if "×" not in label:
                continue
            parts = tuple(label.split("×"))
            if not set(parts) <= rules.keys() or len(parts) != len(set(parts)):
                raise ValueError(f"invalid composed campaign {label}")
            campaigns.setdefault(parts, []).append(name)
    if len(edges) != 12 or len(edges) != len(set(edges)):
        raise ValueError("initial interaction inventory changed")
    if not set(edges) <= campaigns.keys():
        raise ValueError("initial interaction lacks a composed campaign")
    return sorted(campaigns.items())


def trait_matrix() -> list[dict[str, str]]:
    """One fixed receive(Input) ABI transition, all evidence subsets."""
    rows = []
    for ld, lh, rd, rh in product((False, True), repeat=4):
        route = "missing"
        if ld and rd:
            route = "debug"
        elif (ld or lh) and (rd or rh):
            route = "declaration"
        rows.append(
            {
                "old.DWARF": str(int(ld)),
                "old.headers": str(int(lh)),
                "new.DWARF": str(int(rd)),
                "new.headers": str(int(rh)),
                "route": route,
            }
        )
    return rows


def _trait_proofs() -> list[str]:
    # Each example checks a concrete evidence row. The model's reduction
    # theorem covers arbitrary prefix state, slot index and symbol spelling.
    checks = []
    for sample in trait_matrix():
        ld, lh, rd, rh = (
            "true" if sample[k] == "1" else "false"
            for k in ("old.DWARF", "old.headers", "new.DWARF", "new.headers")
        )
        checks.append(
            f"example : AbiLean.SysvCxxInvisibleCall.TraitPair.route ⟨{ld}, {lh}⟩ ⟨{rd}, {rh}⟩ = .{sample['route']} := by decide"
        )
    return checks


def saved_gprs() -> list[dict[str, str]]:
    registers = ("RBX", "RBP", "R12", "R13", "R14", "R15")
    return [
        {
            "writes": str(mask),
            "saved": "0",
            "violations": ", ".join(
                r for i, r in enumerate(registers) if mask >> i & 1
            ),
        }
        for mask in range(64)
    ]


def obligations(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    """Separate a sample's receipt from closure of the whole rule family."""
    witnesses = _unique(rows, "class")
    rules = _unique(_read_rows(RESEARCH / "sysv-boundary-rules.csv"), "rule")
    supplemental = _unique(_read_rows(RESEARCH / "sysv-family-diagnostics.csv"), "rule")
    archived = json.loads(
        (RESEARCH / "two-build-evidence.json").read_text(encoding="utf-8")
    )["classes"]
    inventory = (ROOT / "docs/contribute/plans/abiforge-abi-inventory.md").read_text(
        encoding="utf-8"
    )
    anchors = {
        rule: anchor.replace(";", ",")
        for rule, anchor in re.findall(
            r"^\| ([A-Z]\d+) \| [^|]+ \| [^|]+ \| ([^|]+) \|$", inventory, re.M
        )
    }
    if anchors.keys() | ADDITIONAL_RULES.keys() != rules.keys():
        raise ValueError("missing specification anchors")
    anchors = {key: rule["anchor"] for key, rule in rules.items()}
    interactions = {}
    for key, rule in rules.items():
        other = rule["feeds"]
        if other not in rules or other == key or not all(rule.values()):
            raise ValueError(f"incomplete normative mapping for {key}")
        interactions[f"{key}×{other}"] = rule["interaction"]
    additional = {
        "L4×H2": "track empty-type conflicts at reused tail offsets",
        "R2×C1×C3": "replay changed traits and exact text for all stack phases",
        "H3×V4×V2": "resolve construction-phase receiver adjustment through the selected VTT entry",
        "S2×S4×D2×R4": "trace versioned TLS initialization through scope changes and retry",
    }
    extra_codes = {
        "I1": "elf_class_changed",
        "B2": "exported_object_alias_changed",
        **{f"P{i}": "sysv_return_state_violated" for i in range(1, 7)},
        "L1": "var_type_changed",
        "A4": "type_size_changed",
        "D1": "symbol_size_changed",
        "V4": "vtt_entry_target_changed",
        "R3": "array_cookie_changed",
        "S3": "needed_added",
        "D4": "glibcxx_dual_abi_changed",
    }
    campaigns: dict[str, list[str]] = {}
    for command, labels in PROBES.values():
        for label in labels.split():
            if "×" in label:
                campaigns.setdefault(label, []).append(command)
    result = []
    for label in [
        *rules,
        *sorted(campaigns.keys() | additional.keys() | interactions.keys()),
    ]:
        parts = label.split("×")
        name = rules[label]["representative"] if label in rules else ""
        witness = witnesses.get(name, {})
        sample = archived.get(name, {})
        diagnostic = (
            sample.get("diagnostic")
            or sample.get("diagnostics")
            or extra_codes.get(label)
        )
        native = witness.get("evidence") or " | ".join(campaigns.get(label, []))
        if label in rules and not diagnostic:
            entry = supplemental.pop(label)
            path, _, node = entry["evidence"].partition("::")
            if not node or not (ROOT / path).is_file() or not entry["diagnostic"]:
                raise ValueError(f"{label}: incomplete diagnostic evidence")
            diagnostic = entry["diagnostic"]
            native = " | ".join(filter(None, (native, entry["evidence"])))
        result.append(
            {
                "rule": label,
                "kind": "family" if label in rules else "interaction",
                "anchors": " + ".join(dict.fromkeys(anchors[part] for part in parts)),
                "effect": interactions.get(label)
                or " × ".join(rules[part]["scope"] for part in parts),
                "slots": "+".join(rules[part]["slot"] for part in parts),
                "theorem": "slot_complete",
                "native": native or "pending",
                "diagnostic": diagnostic
                if isinstance(diagnostic, str)
                else json.dumps(diagnostic)
                if diagnostic
                else "unknown",
                "profiles_old_new": witness.get("minimal_profiles") or "unknown",
                "model": "mapped",
                "generator": "open",
                "checker": "open",
                "remaining": additional.get(label)
                or witness.get("external_fact")
                or (
                    "prove joint transition and replay paired minima"
                    if len(parts) > 1
                    else "derive all cases for " + rules[label]["scope"]
                ),
            }
        )
    if supplemental:
        raise ValueError(f"stale family diagnostics: {sorted(supplemental)}")
    result.append(
        {
            "rule": "AMD64 §3.2.1 PUSH×XOR×POP",
            "anchors": "AMD64 psABI §3.2.1",
            "effect": "caller resumes with clobbered GPRs",
            "slots": "savedRegisters",
            "theorem": "SavedGpr.regression + complete + exactDiagnostic + needBoth",
            "native": witnesses["callee-saved-gpr-combinations"]["evidence"],
            "diagnostic": "sysv_return_state_violated",
            "profiles_old_new": '[["old.elf","new.elf"]]',
            "model": "proved",
            "generator": "proved",
            "checker": "tested",
            "remaining": "machine-code refinement outside the abstract push/clear/restore semantics",
        }
    )
    result.append(
        {
            "rule": "R2×C1 receive(Input)",
            "anchors": anchors["R2"],
            "effect": "two eightbytes become one invisible pointer",
            "slots": "argument",
            "theorem": "SysvCxxInvisibleCall.TraitPair.visible + reduction + requires_both",
            "native": "tests/test_sysv_cxx_invisible_call.py::test_sysv_cxx_invisible_call_replay",
            "diagnostic": "value_abi_trait_changed",
            "profiles_old_new": json.dumps(
                {
                    "DWARF text": [["old.DWARF", "new.DWARF"]],
                    "declaration text": [
                        ["old.headers", "new.DWARF"],
                        ["old.DWARF", "new.headers"],
                        ["old.headers", "new.headers"],
                    ],
                },
                separators=(",", ":"),
            ),
            "model": "proved",
            "generator": "proved",
            "checker": "tested",
            "remaining": "prove extraction of the parameter identity and call trait from compiler output",
        }
    )
    result.append(
        {
            "rule": "S2×S4×D2×R4 local V1 alias split",
            "anchors": "ELF gABI symbol table, GNU dlvsym and dlmopen, AMD64 psABI §10.3",
            "effect": "first-use TLS write stops reaching the second name",
            "slots": "version+bindingIdentity+tlsAddress+aliasIdentity+guard",
            "theorem": "VersionedTls.first_use + isolated + retry + reduction + needBoth",
            "native": witnesses["versioned-tls-alias-first-use"]["evidence"],
            "diagnostic": "exported_object_alias_changed",
            "profiles_old_new": '[["old.elf","new.elf"]]',
            "model": "proved",
            "generator": "proved",
            "checker": "tested",
            "remaining": "loader refinement with interposition and competing definitions",
        }
    )
    result.append(
        {
            "rule": "H3×V4×V2 V-in-L-in-D",
            "anchors": "Itanium §2.5–2.6 and §3.2",
            "effect": "construction receiver changes with constant return value",
            "slots": "constructionTable+adjustment",
            "theorem": "SysvCxxVttDispatch.receiver_break + entryReport_exact + stripped_insufficient",
            "native": "tests/test_sysv_vtt_virtual_thunk.py::test_vtt_virtual_thunk_receiver",
            "diagnostic": "vtt_entry_target_changed",
            "profiles_old_new": '[["old.namedELF","new.namedELF"]]',
            "model": "proved",
            "generator": "proved",
            "checker": "tested",
            "remaining": "derive the receiver path from arbitrary table groups and linker relocations",
        }
    )
    result.append(
        {
            "rule": "L4×H2 shared Tag in Layout",
            "anchors": "Itanium §2.4, AMD64 psABI §3.1",
            "effect": "same-type empty subobject displaces the carrier and tail",
            "slots": "address+extent",
            "theorem": "SysvCxxMixedBases.placement_exact + exact_report + minimum_reports + shape_insufficient",
            "native": "tests/test_sysv_cxx_mixed_bases.py::test_sysv_cxx_mixed_bases_native",
            "diagnostic": "base_class_offset_changed + type_field_offset_changed + base_class_position_changed + optional tail_padding_reuse_changed",
            "profiles_old_new": '{"offsets":[["old.DWARF","new.DWARF"]],"with data size":[["old.headers","new.headers"]]}',
            "model": "proved",
            "generator": "proved",
            "checker": "tested",
            "remaining": "generalize identity conflicts beyond two bases with a common empty ancestor",
        }
    )
    result.append(
        {
            "rule": "AMD64 §3.2.1 GPR×RSP×MXCSR×x87×DF",
            "anchors": "AMD64 psABI §3.2.1 and §3.2.2",
            "effect": "simultaneous return-state violations after a balanced leaf",
            "slots": "savedRegisters+stack+controlState",
            "theorem": "JointReturn.bound + exactMask + reduction + minimum_masks + needBoth",
            "native": witnesses["callee-saved-gpr-combinations"]["evidence"],
            "diagnostic": "sysv_return_state_violated",
            "profiles_old_new": '[["old.elf","new.elf"]]',
            "model": "proved",
            "generator": "proved",
            "checker": "tested",
            "remaining": "prove instruction decoding and physical state refinement for balanced leaves",
        }
    )
    matched = next(row for row in result if row["rule"] == "R2×C1 receive(Input)")
    result.append(
        {
            **matched,
            "kind": "fragment",
            "rule": "R2×C1 mixed scalar prefix and long double",
            "anchors": anchors["R2"],
            "effect": "spill rollback or register pressure changes the invisible pointer source",
            "theorem": "SysvCxxInvisibleCall.TraitPair.prefixed_report + pressure_coverage + requires_both",
            "remaining": "verify extraction and cover non-scalar prefix producers and trailing aligned aggregates",
        }
    )
    result.append(
        {
            "rule": "AMD64 §3.2.1 old losses × retained, repaired and newly lost components",
            "anchors": "AMD64 psABI §3.2.1 and §3.2.2",
            "effect": "a caller compensating for known losses can depend on another preserved component",
            "slots": "savedRegisters+stack+controlState",
            "theorem": "JointReturn.exists_caller + regression_iff + verdict + table_covers + minimum_reports + evidence_injective",
            "native": witnesses["partial-return-regression"]["evidence"]
            + " + test_saved_register_matrix",
            "diagnostic": "sysv_return_state_violated",
            "profiles_old_new": '[["old.elf","new.elf"]]',
            "model": "proved",
            "generator": "proved",
            "checker": "tested",
            "remaining": "prove extraction into eleven components and distinguish changes within a previously lost component",
        }
    )
    result.append(
        {
            "rule": "AMD64 §3.2.1 register PXOR × EMMS × other return effects",
            "anchors": "AMD64 psABI §3.2.1, Intel SDM PXOR and EMMS",
            "effect": "MMX use without a final EMMS leaves all x87 tags valid at return",
            "slots": "controlState+savedRegisters",
            "theorem": "JointReturn.last_write + exactMask + verdict + table_covers",
            "native": witnesses["callee-saved-gpr-combinations"]["evidence"],
            "diagnostic": "sysv_return_state_violated",
            "profiles_old_new": '[["old.elf","new.elf"]]',
            "model": "proved",
            "generator": "proved",
            "checker": "tested",
            "remaining": "prove the tag transition from instruction semantics and cover other MMX opcodes and call sites",
        }
    )
    for row in result:
        row.setdefault("kind", "fragment")
    return result


def summary(rows: list[dict[str, str]]) -> dict[str, Any]:
    """Count recorded observations. A conditional level never certifies a verdict."""
    ledger = obligations(rows)
    levels: Counter[str] = Counter()
    conditional: Counter[str] = Counter()
    for row in rows:
        if row["checker_coverage"] == "conditional":
            conditional[row["condition_levels"]] += 1
        else:
            levels[row["condition_levels"].split(" | ")[0]] += 1
    added = sum(row["native_fixture_floor"] == "fresh-native-probe" for row in rows)
    return {
        "inventory_classes": len(rows) - added,
        "supplemental_witnesses": added,
        "witnesses": len(rows),
        "slots": len({r["slot"] for r in rows}),
        "operations": len({r["operation"] for r in rows}),
        "lowest_listed_level": {f"L{i}": levels[f"L{i}"] for i in range(6)},
        "condition_only": dict(sorted(conditional.items())),
        "candidate_classes_by_scope": catalog_counts(
            _read_rows(RESEARCH / "sysv-change-classes.csv"),
            rows,
            {r["rule"] for r in ledger if r["kind"] == "family"},
        ),
        "proofs_by_kind": proof_counts(ledger),
        "distinct_family_pairs": dict(
            Counter(r["status"] for r in pair_screen(ledger))
        ),
    }


def write_records(stream: TextIO, records: list[dict[str, str]]) -> None:
    writer = csv.DictWriter(stream, fieldnames=list(records[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(records)


def lean_checks(rows: list[dict[str, str]]) -> str:
    def pairs(items: list[dict[str, str]]) -> str:
        return ",\n".join(f"  ({json.dumps(r['class'])}, .{r['slot']})" for r in items)

    original = [r for r in rows if r["native_fixture_floor"] != "fresh-native-probe"]
    added = [r for r in rows if r["native_fixture_floor"] == "fresh-native-probe"]
    rules = _read_rows(RESEARCH / "sysv-boundary-rules.csv")
    rule_pairs = pairs([{"class": r["rule"], "slot": r["slot"]} for r in rules])
    rule_indices = {row["rule"]: index for index, row in enumerate(rules)}
    edges = dict(_interaction_links(rule_indices))
    for item in obligations(rows):
        if item["kind"] == "interaction":
            edges.setdefault(tuple(item["rule"].split("×")), [])
    interactions = []
    for parts, names in edges.items():
        refs = ", ".join(
            f"({json.dumps(rule)}, {rule_indices[rule]})" for rule in parts
        )
        interactions.append(f"  ([{refs}], {json.dumps(names)})")
    interaction_rows = ",\n".join(interactions)
    high_floors = ",\n".join(
        f"  ({json.dumps(row['class'])}, {row['condition_levels'][1]})"
        for row in l2_blockers(rows)
    )
    indices = {row["class"]: index for index, row in enumerate(rows)}
    rule_witnesses = ",\n".join(
        f"  ({json.dumps(row['rule'])}, {indices[row['representative']]}, "
        f"{json.dumps(row['representative'])})"
        for row in rules
    )
    from abiforge.checkers.sysv_return_witness import return_state_mask

    # Independent effect descriptions for the five executed assembly mutations.
    machine_cases = {
        "callee-saved-rbx": ("31 db c3", "overwritesRBX := true"),
        "stack-restoration": ("c2 08 00", "extraStackPop := 8"),
        "mxcsr-control-state": (
            "48 83 ec 08 0f ae 1c 24 66 81 34 24 00 20 0f ae 14 24 48 83 c4 08 c3",
            "mxcsrXor := 0x2000",
        ),
        "x87-control-state": (
            "48 83 ec 08 d9 3c 24 66 81 34 24 00 04 d9 2c 24 48 83 c4 08 c3",
            "x87Xor := 0x400",
        ),
        "direction-flag-on-return": ("fd c3", "directionFlag := true"),
    }
    machine_proofs = _trait_proofs()
    for name, (code, effect) in machine_cases.items():
        row = rows[indices[name]]
        if (row["condition_levels"], row["checker_coverage"]) != ("L0", "binary"):
            raise ValueError(f"incorrect return-state evidence floor: {name}")
        mask = return_state_mask(bytes.fromhex(code))
        if mask is None:
            raise ValueError(f"unrecognized return-state witness: {name}")
        machine_proofs.extend(
            (
                f"-- {name}",
                f"example : returnMask {{ {effect} }} = {mask} := by decide",
                f"example : returnRegression (some 0) (some {mask}) = true := by decide",
            )
        )
    # Compose independently described instruction effects. RET is emitted last
    # because any subsequent instructions would be unreachable.
    fragments = [bytes.fromhex(code) for code, _ in machine_cases.values()]
    for key in range(32):
        sequence = b"".join(
            fragments[bit][:-1] for bit in (0, 2, 3, 4) if key & (1 << bit)
        ) + (fragments[1] if key & 2 else b"\xc3")
        decoded = return_state_mask(sequence)
        if decoded != key:
            raise ValueError(f"return representative {key}: decoder reported {decoded}")
        machine_proofs.append(
            f"example : returnMask (returnRepresentative ⟨{key}, by decide⟩) = {decoded} := by decide"
        )
    for sample in saved_gprs():
        key = int(sample["writes"])
        expected = json.dumps(sample["violations"])
        machine_proofs.append(
            f"example : SavedGpr.labels {key} = {expected} := by decide"
        )
    return_checks = "\n".join(machine_proofs)
    return f"""import AbiLean.SysvBoundary
import AbiLean.CAbiEvidenceFloor
import AbiLean.SysvCxxInvisibleCall

open AbiLean.SysvBoundary
set_option maxRecDepth 4096

def original : List (String × Slot) := [
{pairs(original)}]
def added : List (String × Slot) := [
{pairs(added)}]
def allWitnesses := original ++ added
def specificationRules : List (String × Slot) := [
{rule_pairs}]
def ruleWitnesses : List (String × Nat × String) := [
{rule_witnesses}]
def registeredInteractions : List (List (String × Nat) × List String) := [
{interaction_rows}]
def composedCampaigns := registeredInteractions.filter (fun r => !r.2.isEmpty)
def measuredAboveL2 : List (String × Nat) := [
{high_floors}]

private theorem originalNames :
    original.map Prod.fst = AbiLean.CAbiEvidenceFloor.inventory.map Prod.fst := rfl

private theorem addedNamesAreFresh :
    (added.map Prod.fst).all (fun n => !(original.map Prod.fst).contains n) = true := by decide

example : (allWitnesses.map Prod.fst).Nodup := by
  rw [allWitnesses, List.map_append]
  change List.Pairwise (· ≠ ·) (original.map Prod.fst ++ added.map Prod.fst)
  apply List.pairwise_append.mpr
  refine ⟨?_, by decide, ?_⟩
  · rw [originalNames]
    exact AbiLean.CAbiEvidenceFloor.inventory_has_unique_names
  · intro a ha b hb equal
    have fresh := List.all_eq_true.mp addedNamesAreFresh b hb
    rw [← equal, List.contains_iff_mem.mpr ha] at fresh
    contradiction

example : slots.all (fun s => allWitnesses.any (fun row => decide (row.2 = s))) = true := by decide
example : specificationRules.length = 52 := by decide
example : slots.all (fun s => specificationRules.any (fun r => decide (r.2 = s))) = true := by decide
example : (specificationRules.map Prod.fst).Nodup := by decide
example : ruleWitnesses.map Prod.fst = specificationRules.map Prod.fst := rfl
example : ruleWitnesses.all (fun (_, index, name) =>
  allWitnesses[index]?.map Prod.fst == some name) = true := by decide
example : composedCampaigns.length = 21 := by decide
example : registeredInteractions.length = 62 := by decide
example : (registeredInteractions.map Prod.fst).Nodup := by decide
example : registeredInteractions.all (fun (parts, campaigns) =>
  2 ≤ parts.length && decide (parts.map Prod.fst).Nodup &&
  campaigns.all (fun name => !name.isEmpty) &&
  parts.all (fun (name, index) =>
    specificationRules[index]?.map Prod.fst == some name)) = true := by decide
example : (measuredAboveL2.map Prod.fst).Nodup := by decide
example : (measuredAboveL2.filter (fun row => row.2 == 3)).length = 23 := by decide
example : (measuredAboveL2.filter (fun row => row.2 == 4)).length = 15 := by decide
example : measuredAboveL2.length = 38 := by decide
{return_checks}
"""


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    output = parser.add_mutually_exclusive_group()
    output.add_argument("--lean", action="store_true")
    output.add_argument("--l2-blockers", action="store_true")
    output.add_argument("--obligations", action="store_true")
    output.add_argument("--summary", action="store_true")
    output.add_argument("--traits", action="store_true")
    output.add_argument("--gpr", action="store_true")
    output.add_argument("--pairs", action="store_true")
    output.add_argument("--sides", action="store_true")
    output.add_argument("--return-combinations", action="store_true")
    args = parser.parse_args()
    rows = audit()
    if args.lean:
        print(lean_checks(rows))
    elif args.summary:
        print(json.dumps(summary(rows), indent=2))
    elif args.l2_blockers:
        print(json.dumps(l2_blockers(rows), indent=2))
    else:
        import sys

        if args.obligations:
            write_records(sys.stdout, obligations(rows))
        elif args.return_combinations:
            write_records(sys.stdout, return_combinations())
        elif args.sides:
            write_records(sys.stdout, side_profiles(rows, _LEVEL))
        elif args.pairs:
            write_records(sys.stdout, pair_screen(obligations(rows)))
        elif args.traits:
            write_records(sys.stdout, trait_matrix())
        elif args.gpr:
            write_records(sys.stdout, saved_gprs())
        else:
            write_table(sys.stdout, rows)


if __name__ == "__main__":
    main()
