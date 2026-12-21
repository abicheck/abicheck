# SPDX-License-Identifier: Apache-2.0
"""Targeted C++ uses absent from the generic cxx_more consumer."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Import:
    symbol: str
    # A zero exit proves the old program actually uses the entry.
    check: str
    replacement: str | None = None


IMPORTS = {
    "class_visibility_hidden": Import(
        "_ZTI3KTV",
        "const std::type_info* volatile p = &typeid(KTV); return !p->name()[0];",
    ),
    "declared_function_export_became_c_namesake": Import(
        "_Z8kdl_gonei", "return kdl_gone(7) != 8;", "kdl_gone"
    ),
    "declared_function_lost_definition": Import(
        "_Z8kdl_gonei", "return kdl_gone(7) != 8;"
    ),
    "explicit_instantiation_dropped": Import(
        "_Z6ktwiceIdET_S0_", "return ktwice<double>(1.5) != 3.0;"
    ),
    "exported_instantiation_default_changed": Import(
        "_Z4kdtaIiiET0_T_", "return kdta<int>(9) != 9;", "_Z4kdtaIilET0_T_"
    ),
    "extern_c_linkage_removed": Import("cfun", "return cfun(4) != 12;", "_Z4cfuni"),
    "function_became_customization_object": Import(
        "_ZN2kc7kc_swapEi", "return kc::kc_swap(5) != -5;", "_ZN2kc7kc_swapE"
    ),
    "inline_namespace_version_bumped": Import(
        "_ZN2kv2v14kv_fEi", "return kv::kv_f(8) != 8;", "_ZN2kv2v24kv_fEi"
    ),
}


@dataclass(frozen=True)
class Source:
    use: str
    control: str
    replacement: str


# The same linker name survives. A client that pins the C++ type fails
# to rebuild, even where a client using type deduction can still rebuild.
SOURCES = {
    "handle_typedef_retargeted": Source(
        "KHC* client() { return kh_new(); }",
        "auto client() { return kh_new(); }",
        "void* (*check)() = kh_new;",
    ),
    "template_param_argument_changed": Source(
        "int client() { return kpb_take(KPb<int>{7}); }",
        "int client() { return kpb_take({7}); }",
        "int (*check)(KPb<long>) = kpb_take;",
    ),
    "template_return_argument_changed": Source(
        "KBx<int> client() { return kbx_get(); }",
        "auto client() { return kbx_get(); }",
        "KBx<long> (*check)() = kbx_get;",
    ),
}


@dataclass(frozen=True)
class Layout:
    record: str
    # A subobject offset from the complete object or its total extent.
    quantities: tuple[str, str]
    old: tuple[int, int]
    new: tuple[int, int]


# x86-64 Itanium ABI, bytes. The additional virtual base in VB2 increases
# its extent, while the first virtual VA stays at its original offset.
LAYOUTS = {
    "diamond_construction_tables_reordered": Layout(
        "KVDiamond", ("KVLeft", "KVRight"), (0, 8), (8, 0)
    ),
    "virtual_bases_reordered": Layout("KVD", ("KVA", "KVB"), (12, 16), (16, 12)),
    "vtt_grew": Layout("VB2", ("sizeof", "VA"), (32, 16), (48, 16)),
}
