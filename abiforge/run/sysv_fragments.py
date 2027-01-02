# SPDX-License-Identifier: Apache-2.0
"""Bounded experiments with independent native checks and model proofs."""

import json


def bounded_fragments(
    witnesses: dict[str, dict[str, str]],
    anchors: dict[str, str],
) -> list[dict[str, str]]:
    result = []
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
    result.append(
        {
            "rule": "P3×P6 normal return from a 96-byte mode-control leaf",
            "anchors": "AMD64 psABI §3.2.1, Intel SDM CLD, STD, EMMS, MOVQ and PXOR",
            "effect": "only the last operation on each coordinate determines the joint loss",
            "slots": "controlState",
            "theorem": "SysvModeBytes.observe_iff + project_exact + check_exact + raw_reduction + minimum_states + minimum_raw_reports",
            "native": witnesses["mode-byte-transitions"]["evidence"],
            "diagnostic": "sysv_return_state_violated",
            "profiles_old_new": '[["old.elf","new.elf"]]',
            "model": "proved",
            "generator": "proved",
            "checker": "tested",
            "remaining": "prove correspondence of the Python implementation and hardware to the byte semantics",
        }
    )
    result.append(
        {
            "rule": "L3×L1 C int bit-field sign at fixed width and position",
            "anchors": "AMD64 §3.1.2 bit-width and bit-plain, GCC -funsigned-bitfields",
            "effect": "an unchanged high payload bit changes the integer decoded by receive",
            "slots": "representation",
            "theorem": "SysvBitSign.widths_cover + object_break_iff + same_machine_transport + report_reduction + minimum_reports + evidence_iff",
            "native": "tests/test_sysv_bit_sign.py::test_bitfield_sign_two_builds + tests/test_sysv_bit_sign_native.py::test_sysv_bit_sign_native",
            "diagnostic": "type_field_type_changed",
            "profiles_old_new": '[["old.DWARF","new.DWARF"]]',
            "model": "proved",
            "generator": "proved",
            "checker": "tested",
            "remaining": "verify compilation to the effective sign and DWARF, reconcile the plain-field specification across producers",
        }
    )
    result.append(
        {
            "rule": "L1×C1 signed int and long in RDI",
            "anchors": "AMD64 §3.2.3 integer-excess-rdi",
            "effect": "an old integer argument can be decoded at a different signed width",
            "slots": "representation+argument",
            "theorem": "SysvIntegerExcess.all_words + same_transport + sign_extension_iff + verdict_execution_iff + verdict_exact + preserves + minimum + minimum_reports + evidence_iff",
            "native": "tests/test_sysv_integer_excess.py::test_integer_excess",
            "diagnostic": "func_params_changed",
            "profiles_old_new": '[["old.DWARF","new.DWARF"]]',
            "model": "proved",
            "generator": "proved",
            "checker": "tested",
            "remaining": "verify extraction and lowering, extend to stack slots, additional parameters and results",
        }
    )
    result.append(
        {
            "rule": "I1×L1×C1 final CET masks and signed RDI width",
            "anchors": "AMD64 §3.2.3 integer-excess-rdi and §13 GNU_PROPERTY_X86_FEATURE_1_AND",
            "effect": "CET note loss or gain is independent of a signed argument decoding mismatch",
            "slots": "image+representation+argument",
            "theorem": "SysvIntegerCet.all_bits + covered + preserves_joint + breaking_iff + minimum_joint + mask_evidence + SysvIntegerExcess.evidence_iff",
            "native": "tests/test_sysv_integer_excess.py::test_integer_excess_with_cet_delta",
            "diagnostic": "cet_protection_weakened or cet_protection_improved + optional func_params_changed",
            "profiles_old_new": '{"note":[["old.elf","new.elf"]],"joint":[["old.DWARF","new.DWARF"]]}',
            "model": "proved",
            "generator": "proved",
            "checker": "tested",
            "remaining": "verify final ELF note extraction and DWARF lowering, determine actual enforcement separately",
        }
    )
    result.append(
        {
            "rule": "L3×C1 unsigned allocation units after a byte array",
            "anchors": "AMD64 §3.1.2 bit-unit and §3.2.3 merge-fields",
            "effect": "a moved bit-field changes the word decoded from a by-value record",
            "slots": "representation+argument",
            "theorem": "ApiVariants.BitUnits.access_exact + SysvBitUnits.breaking_iff + preserves + covered + minimum + evidence",
            "native": "tests/test_sysv_bit_units.py::test_bit_unit_reports + test_mixed_unit_reports + test_erasing_either_unit_layout",
            "diagnostic": "field_bitfield_changed + type_field_offset_changed",
            "profiles_old_new": '[["old.DWARF","new.DWARF"],["old.headers","new.DWARF"],["old.DWARF","new.headers"]]',
            "model": "proved",
            "generator": "proved",
            "checker": "tested",
            "remaining": "prove extraction and calling sequence refinement, extend mixed evidence beyond direct named parameters",
        }
    )
    result.append(
        {
            "rule": "S1 COMDAT static member × strong reference",
            "anchors": anchors["S1"] + ", gABI GRP_COMDAT, Itanium §5.2.6",
            "effect": "loss of the last emitted copy with a sibling specialization present",
            "slots": "name",
            "theorem": "SysvComdat.emission + witness + preserves + minimum + need_both",
            "native": "tests/test_sysv_instantiation.py::test_comdat_reports",
            "diagnostic": "instantiation_missing_from_binary",
            "profiles_old_new": '[["old.elf","new.elf"]]',
            "model": "proved",
            "generator": "proved",
            "checker": "tested",
            "remaining": "prove ELF extraction and linker refinement, allow alternate providers and versioned definitions",
        }
    )
    result.append(
        {
            "rule": "H1 direct base order × pointer result",
            "anchors": anchors["H1"] + ", [class.derived]",
            "effect": "a client reads an old base offset through a shared pointer result despite equal complete sizes",
            "slots": "address",
            "theorem": "SysvBaseOrder.covers + same_size + witness + reader + preserves + minimum + need_both",
            "native": "tests/test_sysv_base_order.py::test_base_order + test_base_order_headers",
            "diagnostic": "base_class_offset_changed + base_class_position_changed",
            "profiles_old_new": '[["old.DWARF","new.DWARF"],["old.headers","new.DWARF"],["old.DWARF","new.headers"],["old.headers","new.headers"]]',
            "model": "proved",
            "generator": "proved",
            "checker": "tested",
            "remaining": "verify extraction, support indirect and virtual bases and prove separate mixed evidence warnings",
        }
    )
    for row in result:
        row.setdefault("kind", "fragment")
    return result
