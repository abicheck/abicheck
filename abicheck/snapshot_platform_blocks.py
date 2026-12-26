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

"""``<block>_from_dict`` decoders for ``serialization.py``'s optional
platform/language sub-blocks (ELF/PE/Mach-O metadata, DWARF, SYCL, kABI,
NumPy C-API, Python extension/API surface).

Split out into a sibling leaf module once ``serialization.py`` grew past
its ``architecture/debt.yaml`` no-growth adoption baseline: each of these
functions is fully self-contained (only lazy imports of the owning
platform/language module, no dependency on ``serialization.py``'s own
module-level state) — mechanical extraction, unchanged function bodies.

Classified ``storage`` in ``architecture/modules.yaml`` (ADR-061 gap E,
closure package 5): every dataclass built here (``ElfMetadata``,
``PeMetadata``, ``DwarfMetadata``, ...) is now imported from its canonical
``model/*_facts.py`` home rather than the flat, `extract`-classified parser
module (``elf_metadata.py``, ``pe_metadata.py``, ``dwarf_metadata.py``,
...) that re-exports it — closing the `storage -> extract` edge
`architecture/debt.yaml`'s ``abicheck/serialization.py`` entry used to
record for this same set of call sites. This module stays a flat root file
(registered in `storage`'s ``legacy_paths``, not physically moved under
``storage/``), the same partial-migration shape ``snapshot_io.py`` and
several other `storage`-classified legacy files already use.
"""

from __future__ import annotations

from typing import Any


def elf_symbol_binding(sym: dict[str, Any]) -> Any:
    """An encoded ``ElfSymbol``'s ``version_binding`` (schema v58).

    Absent means *named* when ``version`` is set -- a version name was only
    ever written for a resolved node -- and *unknown* otherwise: a pre-v58
    snapshot recorded nothing that tells a base-bound symbol from an
    unversioned one, so neither is guessed.
    """
    from .model.elf_facts import ElfVersionBinding

    raw = sym.get("version_binding")
    if raw is None:
        return (
            ElfVersionBinding.NAMED if sym.get("version") else ElfVersionBinding.UNKNOWN
        )
    try:
        return ElfVersionBinding(raw)
    except ValueError:
        return ElfVersionBinding.UNKNOWN


def elf_from_dict(elf: dict[str, Any], schema_version: int) -> Any:
    from dataclasses import replace

    from .model.elf_facts import (
        ElfImport,
        ElfMetadata,
        ElfSymbol,
        SymbolBinding,
        SymbolType,
    )
    from .storage.fact_codec import decode_fact

    # ADR-063 Phase 5 (seventh batch): the schema_version ElfMetadata's own
    # three case-(b) *_fact siblings started being persisted at.
    _min_schema = 37
    dynamic_flags_fact = decode_fact(
        elf.get("dynamic_flags_fact"), schema_version, min_schema_version=_min_schema
    )
    if dynamic_flags_fact is not None and dynamic_flags_fact.value is not None:
        # JSON has no frozenset -- reconstruct it, matching the legacy
        # dynamic_flags field's own frozenset(...) reconstruction below,
        # since Fact[frozenset[str] | None] is the declared value type.
        dynamic_flags_fact = replace(
            dynamic_flags_fact, value=frozenset(dynamic_flags_fact.value)
        )

    syms = [
        ElfSymbol(
            name=s["name"],
            binding=SymbolBinding(s.get("binding") or "unknown"),
            sym_type=SymbolType(s.get("sym_type", "func")),
            size=s.get("size", 0),
            version=s.get("version", ""),
            is_default=s.get("is_default", True),
            visibility=s.get("visibility", "default"),
            value_alignment=s.get("value_alignment", 0),
            code_hash=s.get("code_hash", ""),
            version_binding=elf_symbol_binding(s),
            origin_lib=s.get("origin_lib"),
        )
        for s in elf.get("symbols", [])
    ]
    imports = [
        ElfImport(
            name=i["name"],
            binding=SymbolBinding(i.get("binding", "global")),
            sym_type=SymbolType(i.get("sym_type", "notype")),
            version=i.get("version", ""),
            is_default=i.get("is_default", True),
            version_soname=i.get("version_soname", ""),
        )
        for i in elf.get("imports", [])
    ]
    return ElfMetadata(
        soname=elf.get("soname", ""),
        needed=elf.get("needed", []),
        rpath=elf.get("rpath", ""),
        runpath=elf.get("runpath", ""),
        versions_defined=elf.get("versions_defined", []),
        versions_required=elf.get("versions_required", {}),
        symbols=syms,
        imports=imports,
        interpreter=elf.get("interpreter", ""),
        has_executable_stack=elf.get("has_executable_stack", False),
        relro=elf.get("relro", "none"),
        bind_now=elf.get("bind_now", False),
        is_pie=elf.get("is_pie", False),
        has_stack_canary=elf.get("has_stack_canary", False),
        has_fortify_source=elf.get("has_fortify_source", False),
        has_writable_executable_segment=elf.get(
            "has_writable_executable_segment", False
        ),
        is_symbolic=elf.get("is_symbolic", False),
        has_textrel=elf.get("has_textrel", False),
        pointer_size=elf.get("pointer_size", 8),
        machine=elf.get("machine", ""),
        # Legacy snapshots (written before elf_class existed) carry no class
        # field; derive it from pointer_size (4→32, 8→64) rather than hard-coding
        # 64, so a saved 32-bit baseline does not false-positive elf_class_changed.
        elf_class=elf.get("elf_class", 32 if elf.get("pointer_size", 8) == 4 else 64),
        osabi=elf.get("osabi", ""),
        e_flags=elf.get("e_flags", 0),
        abi_flags=frozenset(elf.get("abi_flags", [])),
        has_static_tls=elf.get("has_static_tls", False),
        has_tls_symbols=elf.get("has_tls_symbols", False),
        gnu_properties=frozenset(elf.get("gnu_properties", [])),
        has_dt_relr=elf.get("has_dt_relr", False),
        hash_styles=frozenset(elf.get("hash_styles", [])),
        ei_data=elf.get("ei_data", ""),
        min_kernel_version=elf.get("min_kernel_version", ""),
        # Tri-state loader-contract fields: absent key (legacy snapshot) must
        # stay None ("not captured"), not default to a comparable value.
        dynamic_flags=(
            frozenset(elf["dynamic_flags"])
            if elf.get("dynamic_flags") is not None
            else None
        ),
        has_init=elf.get("has_init"),
        has_fini=elf.get("has_fini"),
        dynamic_flags_fact=dynamic_flags_fact,
        has_init_fact=decode_fact(
            elf.get("has_init_fact"), schema_version, min_schema_version=_min_schema
        ),
        has_fini_fact=decode_fact(
            elf.get("has_fini_fact"), schema_version, min_schema_version=_min_schema
        ),
    )


def pe_from_dict(pe: dict[str, Any], schema_version: int) -> Any:
    from .model.pe_facts import PeExport, PeMetadata, PeSymbolType
    from .storage.fact_codec import decode_fact

    exports = [
        PeExport(
            name=x["name"],
            ordinal=x.get("ordinal", 0),
            sym_type=(
                PeSymbolType.DATA
                if x.get("is_data") is True
                and x.get("sym_type", "exported") == "exported"
                else PeSymbolType(x.get("sym_type", "exported"))
            ),
            forwarder=x.get("forwarder", ""),
            # Stored by the extractor when non-empty; absent means "" on a
            # current snapshot and "not stored" on an older one -- either way
            # PeMetadata decodes it once on construction.
            decoded_name=x.get("decoded_name"),
        )
        for x in pe.get("exports", [])
    ]
    return PeMetadata(
        machine=pe.get("machine", ""),
        characteristics=pe.get("characteristics", 0),
        dll_characteristics=pe.get("dll_characteristics", 0),
        exports=exports,
        imports=pe.get("imports", {}),
        # Tri-state: absent key (legacy snapshot) stays None ("not captured").
        delay_imports=pe.get("delay_imports"),
        file_version=pe.get("file_version", ""),
        product_version=pe.get("product_version", ""),
        subsystem_version=pe.get("subsystem_version", ""),
        # ADR-063 Phase 5 (seventh batch): the schema_version PeMetadata's
        # own delay_imports_fact sibling started being persisted at.
        delay_imports_fact=decode_fact(
            pe.get("delay_imports_fact"), schema_version, min_schema_version=37
        ),
    )


def macho_from_dict(macho: dict[str, Any], schema_version: int) -> Any:
    from .model.macho_facts import MachoExport, MachoMetadata, MachoSymbolType
    from .storage.fact_codec import decode_fact

    exports = [
        MachoExport(
            name=x["name"],
            sym_type=MachoSymbolType(x.get("sym_type", "exported")),
            is_weak=x.get("is_weak", False),
            is_data=x.get("is_data", False),
            size=x.get("size"),
            size_bound_by=x.get("size_bound_by"),
        )
        for x in macho.get("exports", [])
    ]
    return MachoMetadata(
        sizes_derived=macho.get("sizes_derived"),
        cpu_type=macho.get("cpu_type", ""),
        cpu_types=macho.get("cpu_types", []),
        filetype=macho.get("filetype", ""),
        flags=macho.get("flags", 0),
        install_name=macho.get("install_name", ""),
        dependent_libs=macho.get("dependent_libs", []),
        reexported_libs=macho.get("reexported_libs", []),
        # Tri-state: absent key (legacy snapshot) stays None ("not captured").
        weak_dependent_libs=macho.get("weak_dependent_libs"),
        # The schema_version weak_dependent_libs_fact started being persisted at.
        weak_dependent_libs_fact=decode_fact(
            macho.get("weak_dependent_libs_fact"), schema_version, min_schema_version=65
        ),
        exports=exports,
        imported_symbols=macho.get("imported_symbols", []),
        current_version=macho.get("current_version", ""),
        compat_version=macho.get("compat_version", ""),
        min_os_version=macho.get("min_os_version", ""),
        # Tri-state: absent key (legacy snapshot) stays None ("not captured").
        rpaths=macho.get("rpaths"),
        # ADR-063 Phase 5 (seventh batch): the schema_version MachoMetadata's
        # own rpaths_fact sibling started being persisted at.
        rpaths_fact=decode_fact(
            macho.get("rpaths_fact"), schema_version, min_schema_version=37
        ),
    )


def dwarf_from_dict(d: dict[str, Any]) -> Any:
    from .model.dwarf_facts import DwarfMetadata, EnumInfo, FieldInfo, StructLayout
    from .storage.dwarf_layout_facts import decode_dwarf_member_abi
    from .storage.fact_codec_dwarf_declarations import (
        decode_dwarf_function_signatures,
        decode_dwarf_variable_signatures,
    )

    def _struct(name: str, s: dict[str, Any]) -> StructLayout:
        return StructLayout(
            name=s.get("name", name),
            byte_size=s.get("byte_size", 0),
            alignment=s.get("alignment", 0),
            fields=[
                FieldInfo(
                    name=f.get("name", ""),
                    type_name=f.get("type_name", "unknown"),
                    qualified_type_name=qualified
                    if isinstance(qualified := f.get("qualified_type_name"), str)
                    else None,
                    # An absent key is unknown (None), never offset 0. Stored
                    # 0 still decodes as 0; abicheck always writes the key.
                    byte_offset=f.get("byte_offset"),
                    # An absent key is unknown (None). A stored 0 decodes as 0:
                    # a snapshot from before generation 58 has its unknown 0
                    # rewritten to None by storage/dwarf_field_size_migration.py
                    # before this decoder runs, so 0 here is always a real zero.
                    byte_size=f.get("byte_size"),
                    bit_offset=f.get("bit_offset", 0),
                    bit_size=f.get("bit_size", 0),
                    # Schema v69: a pre-v69 member decodes to an unset fact.
                    type_abi_fact=decode_dwarf_member_abi(f),
                )
                for f in s.get("fields", [])
            ],
            is_union=s.get("is_union", False),
            decl_file=s.get("decl_file"),
        )

    def _enum(name: str, e: dict[str, Any]) -> EnumInfo:
        return EnumInfo(
            name=e.get("name", name),
            underlying_byte_size=e.get("underlying_byte_size", 0),
            members=e.get("members", {}),
            decl_file=e.get("decl_file"),
        )

    return DwarfMetadata(
        structs={name: _struct(name, s) for name, s in d.get("structs", {}).items()},
        enums={name: _enum(name, e) for name, e in d.get("enums", {}).items()},
        base_types={k: int(v) for k, v in d.get("base_types", {}).items()},
        has_dwarf=d.get("has_dwarf", False),
        # Schema v51 (evidence-entity-model Phase 2). Absent on an older
        # snapshot, which therefore reads "not looked for", never "none".
        struct_odr_conflicts={
            name: [_struct(name, s) for s in variants]
            for name, variants in d.get("struct_odr_conflicts", {}).items()
        },
        enum_odr_conflicts={
            name: [_enum(name, e) for e in variants]
            for name, variants in d.get("enum_odr_conflicts", {}).items()
        },
        odr_conflicts_observed=bool(d.get("odr_conflicts_observed", False)),
        function_signatures=decode_dwarf_function_signatures(
            d.get("function_signatures")
        ),
        variable_signatures=decode_dwarf_variable_signatures(
            d.get("variable_signatures")
        ),
        signature_typedefs=_optional_str_map(d.get("signature_typedefs")),
    )


def _optional_str_map(value: Any) -> dict[str, str] | None:
    if not isinstance(value, dict):
        return None
    return {str(name): str(target) for name, target in value.items()}


def _advanced_extraction_from_dict(value: Any) -> Any:
    """``dwarf_advanced.extraction`` (schema v68, ADR-080). An absent key is
    ``unrecorded`` -- what every pre-v68 document reads as, and never
    ``completed``. A present value must name a status: a garbled one is refused
    rather than read as a parse that ran.
    """
    from .errors import SnapshotError
    from .model.dwarf_facts import AdvancedExtractionStatus

    if value is None:
        return AdvancedExtractionStatus.UNRECORDED
    try:
        return AdvancedExtractionStatus(value)
    except ValueError as exc:
        raise SnapshotError(
            f"snapshot document's dwarf_advanced.extraction {value!r} is not an "
            "advanced-DWARF extraction status"
        ) from exc


def dwarf_advanced_from_dict(d: dict[str, Any]) -> Any:
    from .model.dwarf_facts import AdvancedDwarfMetadata, ToolchainInfo

    tc = d.get("toolchain", {})
    toolchain = ToolchainInfo(
        producer_string=tc.get("producer_string", ""),
        compiler=tc.get("compiler", ""),
        version=tc.get("version", ""),
        abi_flags=set(tc.get("abi_flags", [])),
        vector_abi_flags=set(tc.get("vector_abi_flags", [])),
        wchar_flags=set(tc.get("wchar_flags", [])),
    )
    return AdvancedDwarfMetadata(
        has_dwarf=d.get("has_dwarf", False),
        target_arch=d.get("target_arch", ""),
        toolchain=toolchain,
        calling_conventions=d.get("calling_conventions", {}),
        value_abi_traits=d.get("value_abi_traits", {}),
        return_value_sizes=d.get("return_value_sizes", {}),
        return_memory_classified=set(d.get("return_memory_classified", [])),
        packed_structs=set(d.get("packed_structs", [])),
        all_struct_names=set(d.get("all_struct_names", [])),
        extraction=_advanced_extraction_from_dict(d.get("extraction")),
    )


def sycl_from_dict(d: dict[str, Any]) -> Any:
    from .model.sycl_facts import SyclMetadata, SyclPluginInfo

    plugins = [
        SyclPluginInfo(
            name=p.get("name", ""),
            library=p.get("library", ""),
            interface_type=p.get("interface_type", "pi"),
            pi_version=p.get("pi_version", ""),
            entry_points=p.get("entry_points", []),
            backend_type=p.get("backend_type", ""),
            min_driver_version=p.get("min_driver_version"),
        )
        for p in d.get("plugins", [])
    ]
    return SyclMetadata(
        implementation=d.get("implementation", ""),
        runtime_version=d.get("runtime_version", ""),
        pi_version=d.get("pi_version", ""),
        plugins=plugins,
        plugin_search_paths=d.get("plugin_search_paths", []),
        plugin_scan_errors=d.get("plugin_scan_errors", []),
    )


def kabi_from_dict(d: dict[str, Any]) -> Any:
    from .model.kabi_facts import KabiEntry, KabiMetadata

    entries = {
        sym: KabiEntry(
            crc=e.get("crc", ""),
            symbol=e.get("symbol", sym),
            module=e.get("module", ""),
            export_type=e.get("export_type", ""),
            namespace=e.get("namespace", ""),
        )
        for sym, e in (d.get("entries", {}) or {}).items()
    }
    return KabiMetadata(entries=entries)


def numpy_capi_from_dict(d: dict[str, Any]) -> Any:
    from .model.python_facts import NumPyCapiSurface

    return NumPyCapiSurface(
        consumes_array_api=d.get("consumes_array_api", False),
        consumes_ufunc_api=d.get("consumes_ufunc_api", False),
        capi_target_version=d.get("capi_target_version"),
    )


def python_ext_from_dict(d: dict[str, Any]) -> Any:
    from .model.python_facts import PythonExtMetadata

    declared = d.get("declared_abi3")
    # JSON has no tuples: a persisted (major, minor) floor round-trips as a list.
    declared_abi3 = (
        (int(declared[0]), int(declared[1]))
        if isinstance(declared, (list, tuple)) and len(declared) == 2
        else None
    )
    return PythonExtMetadata(
        module_name=d.get("module_name"),
        init_symbol=d.get("init_symbol"),
        python_major=d.get("python_major"),
        soabi_tag=d.get("soabi_tag"),
        limited_api=bool(d.get("limited_api", False)),
        declared_abi3=declared_abi3,
        free_threaded=bool(d.get("free_threaded", False)),
        cpython_imports=list(d.get("cpython_imports", [])),
        cpython_dlls=list(d.get("cpython_dlls", [])),
    )


def python_api_from_dict(d: dict[str, Any]) -> Any:
    from .model.python_facts import PyClass, PyFunction, PyParameter, PythonApiSurface

    def _param(p: dict[str, Any]) -> PyParameter:
        return PyParameter(
            name=p.get("name", ""),
            kind=p.get("kind", "positional_or_keyword"),
            has_default=bool(p.get("has_default", False)),
            annotation=p.get("annotation"),
        )

    def _func(fn: dict[str, Any]) -> PyFunction:
        return PyFunction(
            name=fn.get("name", ""),
            parameters=[_param(p) for p in fn.get("parameters", [])],
            return_annotation=fn.get("return_annotation"),
            is_async=bool(fn.get("is_async", False)),
            descriptor=fn.get("descriptor", "function"),
            overloads=[_func(v) for v in fn.get("overloads", [])],
        )

    functions = {name: _func(fn) for name, fn in (d.get("functions") or {}).items()}
    classes = {
        name: PyClass(
            name=c.get("name", name),
            methods={m: _func(fn) for m, fn in (c.get("methods") or {}).items()},
        )
        for name, c in (d.get("classes") or {}).items()
    }
    return PythonApiSurface(
        module_name=d.get("module_name"),
        source=d.get("source", "stub"),
        source_path=d.get("source_path"),
        functions=functions,
        classes=classes,
        parse_ok=bool(d.get("parse_ok", True)),
    )
