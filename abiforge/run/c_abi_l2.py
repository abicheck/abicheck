# SPDX-License-Identifier: Apache-2.0
"""Generate stripped ELF libraries and replay their C ABI with a frozen C client."""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from abiforge.checkers import warm_cli
from abiforge.checkers.abicheck_readers import (
    c_abi_profile,
    dependency_witness,
    report_has_l2_header_evidence,
)
from abiforge.model.c_abi_l2_inventory import OBLIGATIONS
from abiforge.run.c_abi_l2_bitfields import (
    MS_BITFIELD_OPTIONS,
    build_ms_bitfields,
    ms_bitfield_client,
    ms_bitfield_findings,
    verify_ms_bitfield_reports,
)
from abiforge.run.c_abi_l2_elf_aliases import build_object_alias
from abiforge.run.c_abi_l2_elf_versions import (
    build_default_version,
    build_dependency_version,
    build_version_interposition,
    remove_elf_section_table,
    version_binding_witness,
    weak_version_witness,
)
from abiforge.run.c_abi_l2_fortran import (
    build_fortran,
    build_fortran_complex_argument,
    build_fortran_descriptor,
)
from abiforge.run.c_abi_l2_ifunc import build_ifunc_storage
from abiforge.run.c_abi_l2_native import (
    NATIVE_COMPATIBLE,
    NATIVE_EQUIVALENT,
    NATIVE_FINDINGS,
    NATIVE_RISK,
    build_native,
    compiler_options,
    language_standard,
)
from abiforge.run.c_abi_l2_needed_aliases import (
    build_needed_aliases,
    check_needed_alias_bindings,
)
from abiforge.run.c_abi_l2_packed_vectors import OPTIONS as PACKED_VECTOR_OPTIONS
from abiforge.run.c_abi_l2_policy import (
    SIGNATURE_FINDINGS,
    build_preserved,
    verify_preserved,
)
from abiforge.run.c_abi_l2_probe import compiler_witness
from abiforge.run.c_abi_l2_providers import INTERPOSERS, build_go_packet, build_shadow
from abiforge.run.c_abi_l2_recursive import build_recursive_headers
from abiforge.run.c_abi_l2_rust import build_rust, build_rust_aggregate
from abiforge.run.c_abi_l2_tls import build_tls_case

_TLS_FAMILIES = frozenset(
    {
        "tls_model",
        "tls_desc",
        "tls_symbol_kind",
        "tls_object_alignment",
        "tls_typedef_alignment",
        "tls_typedef_respell",
    }
)
_VERSION_INTERPOSITION = {
    "dependency_version_interpose": (
        "control",
        "plain_shadow",
        "exact_shadow",
        "rescued",
        "break",
    ),
    "dependency_weak_version_interpose": (
        "control",
        "exact_shadow",
        "symbol_break",
        "break",
    ),
}
_WEAK_VERSION_FAMILIES = frozenset(
    {"dependency_weak_version", "dependency_weak_version_interpose"}
)
_VERSION_FAMILIES = {
    "dependency_version",
    *_WEAK_VERSION_FAMILIES,
    *_VERSION_INTERPOSITION,
}
_SHADOW_VARIANTS = frozenset({"plain_shadow", "exact_shadow", "rescued"})


FAMILIES = {
    "callback_object": ("control", "explicit_default", "convention"),
    "tls_model": ("control", "break"),
    "tls_desc": ("descriptor",),
    "tls_symbol_kind": ("control", "break"),
    "tls_object_alignment": ("control", "break"),
    "tls_typedef_alignment": ("control", "break"),
    "tls_typedef_respell": ("control", "break"),
    "symbol_version_default": ("control", "retained", "break"),
    "object_storage_alias": ("control", "break"),
    "weak_object_storage_alias": ("control", "break"),
    "versioned_object_storage_alias": ("control", "break"),
    "tls_storage_alias": ("control", "break"),
    "versioned_weak_tls_alias": ("control", "break"),
    "go_packet": ("control", "break"),
    "preserved_signature_edits": ("control", "break"),
    **dict.fromkeys(INTERPOSERS, ("control", "break")),
    "ifunc_to_object": ("control", "break"),
    "object_to_ifunc": ("control", "break"),
    "bit_field": ("control", "field_order"),
    "ms_bitfield_profiles": tuple(MS_BITFIELD_OPTIONS),
    "recursive_public_headers": ("private_layout", "field_order"),
    "dependency_record": ("private_layout", "field_order"),
    "dependency_shared_aliases": ("control", "break"),
    "dependency_weak_alias_interposition": ("control", "shadow"),
    "dependency_version": (
        "control",
        "unversioned",
        "symbol_break",
        "break",
        "alias_control",
        "alias_break",
    ),
    "dependency_weak_version": ("control", "break"),
    **_VERSION_INTERPOSITION,
    "dependency_unversioned": ("control", "break"),
    "dependency_weak_unversioned": ("control", "break"),
    "dependency_interpose": ("control", "break"),
    "dependency_needed": ("control", "break"),
    "go_bridge": ("private_layout", "argument_width"),
    "fortran_bridge": ("private_layout", "field_order"),
    "fortran_descriptor": ("control", "break"),
    "fortran_complex_argument": ("control", "break"),
    "rust_bridge": ("private_layout", "field_order"),
    "rust_aggregate_argument": ("control", "break"),
    **dict.fromkeys(NATIVE_FINDINGS, ("control", "break")),
    **NATIVE_EQUIVALENT,
    "pack_enum_options": ("control", "pack_only", "enum_only", "break"),
}
_GCC_FAMILIES = frozenset(
    {
        "gcc_vector_target_option",
        "gcc_atomic_aggregate_8",
        "gcc_atomic_odd_extents",
        "gcc_decimal32",
        "gcc_decimal64",
        "gcc_decimal128",
        "gcc_long_double_real_format",
        "gcc_long_double_complex_format",
        "gcc_long_double_array_format",
        "gcc_bitfield_signedness",
        "gcc_default_call_abi",
        "gcc_explicit_sysv_call_abi",
    }
)


def frontend_families(frontend: str) -> tuple[str, ...]:
    """Families supported by the named compiler acquisition path."""
    return tuple(
        family
        for family in FAMILIES
        if (family in _GCC_FAMILIES) == (frontend == "gcc")
    )


_C_LINKAGE = """#ifdef __cplusplus
extern "C" {
#endif
%s
#ifdef __cplusplus
}
#endif
"""

_CALLBACK_CLIENT = "int main(void) { return hook(17); }\n"
_DEP_CLIENT = """int main(void) {
    struct Packet packet = {.left = 17, .right = 29};
    return read_left(&packet);
}
"""
_GO_CLIENT = "int main(void) { return bridge_value(-1); }\n"

_EXPECTED = {
    ("callback_object", "convention"): {("var_type_changed", "hook")},
    ("bit_field", "field_order"): {("type_field_offset_changed", "Packet")},
    ("recursive_public_headers", "field_order"): {
        ("type_field_offset_changed", "Edge")
    },
    ("dependency_shared_aliases", "break"): {("imported_symbol_unprovided", "west")},
    ("dependency_weak_alias_interposition", "shadow"): {
        ("runtime_symbol_provider_changed", "west")
    },
    ("dependency_record", "field_order"): {("type_field_offset_changed", "Packet")},
    ("dependency_version", "break"): {("imported_symbol_unprovided", "bias")},
    ("dependency_version", "symbol_break"): {("imported_symbol_unprovided", "bias")},
    ("dependency_version", "alias_break"): {("imported_symbol_unprovided", "bias")},
    ("dependency_weak_version", "break"): {("imported_symbol_unprovided", "bias")},
    **{
        (family, variant): {("runtime_symbol_provider_changed", "bias")}
        for family, variants in _VERSION_INTERPOSITION.items()
        for variant in variants
        if variant in _SHADOW_VARIANTS
    },
    **{
        (family, "break"): {("imported_symbol_unprovided", "bias")}
        for family in _VERSION_INTERPOSITION
    },
    ("dependency_weak_version_interpose", "symbol_break"): {
        ("runtime_weak_resolution_changed", "bias")
    },
    ("dependency_unversioned", "break"): {("imported_symbol_unprovided", "bias")},
    ("dependency_weak_unversioned", "break"): {
        ("runtime_weak_resolution_changed", "bias")
    },
    ("dependency_interpose", "break"): {("runtime_symbol_provider_changed", "bias")},
    ("dependency_needed", "break"): {("runtime_needed_unresolved", "libbias.so")},
    ("go_bridge", "argument_width"): {("func_params_changed", "bridge_value")},
    ("fortran_bridge", "field_order"): {("type_field_offset_changed", "packet")},
    ("fortran_descriptor", "break"): {("func_params_changed", "entry")},
    ("fortran_complex_argument", "break"): {("func_params_changed", "entry")},
    ("rust_bridge", "field_order"): {("type_field_offset_changed", "Packet")},
    ("rust_aggregate_argument", "break"): {("type_field_type_changed", "Packet")},
    ("tls_model", "break"): {("static_tls_introduced", "DF_STATIC_TLS")},
    ("tls_desc", "descriptor"): {("imported_symbol_removed", "__tls_get_addr")},
    ("tls_symbol_kind", "break"): {("symbol_type_changed", "payload")},
    ("tls_object_alignment", "break"): {("var_alignment_changed", "payload")},
    ("tls_typedef_alignment", "break"): {("var_alignment_changed", "payload")},
    ("tls_typedef_respell", "break"): {("var_alignment_changed", "payload")},
    ("symbol_version_default", "retained"): {("symbol_version_alias_changed", "entry")},
    ("symbol_version_default", "break"): {("symbol_moved_version_node", "entry")},
    ("object_storage_alias", "break"): {("exported_object_alias_changed", "mirror")},
    ("weak_object_storage_alias", "break"): {
        ("exported_object_alias_changed", "mirror")
    },
    ("ifunc_to_object", "break"): {("symbol_type_changed", "entry")},
    ("object_to_ifunc", "break"): {("symbol_type_changed", "entry")},
    ("preserved_signature_edits", "break"): SIGNATURE_FINDINGS,
    ("go_packet", "break"): {("type_field_offset_changed", "Packet")},
    ("versioned_weak_tls_alias", "break"): {
        ("exported_object_alias_changed", "mirror@ALIAS_1")
    },
    **{
        (name, "break"): {("runtime_symbol_provider_changed", "bias")}
        for name in INTERPOSERS
    },
    ("tls_storage_alias", "break"): {("exported_object_alias_changed", "mirror")},
    ("versioned_object_storage_alias", "break"): {
        ("exported_object_alias_changed", "mirror@ALIAS_1")
    },
    **{(family, "break"): {finding} for family, finding in NATIVE_FINDINGS.items()},
    **{
        (family, "break"): {
            ("func_params_changed", "entry"),
            ("type_field_type_changed", "Packet"),
            ("var_type_changed", "payload"),
        }
        for family in ("c23_typeof_callback_paths", "c23_typeof_array_paths")
    },
    ("complex_array_callback_packet", "break"): {
        ("type_field_type_changed", "Packet"),
        ("var_type_changed", "handlers"),
    },
    ("nested_vector_alignment", "break"): {
        ("var_alignment_changed", "payload"),
        ("var_alignment_changed", "item"),
    },
    ("variadic_promoted_callback", "break"): {
        ("func_params_changed", "entry"),
        ("func_params_changed", "handle"),
    },
    ("long_double_pointer_format", "break"): {
        ("long_double_abi_changed", "entry"),
        ("long_double_abi_changed", "get_pointer"),
        ("type_field_type_changed", "Packet"),
        ("var_type_changed", "exported"),
        ("var_type_changed", "rows"),
    },
    ("complex_long_double_nested_format", "break"): {
        ("var_type_changed", "payload"),
        ("var_type_changed", "callback"),
    },
    **{
        (family, "break"): {
            ("long_double_abi_changed", "entry"),
            ("var_type_changed", "payload"),
        }
        for family in ("gcc_long_double_real_format", "gcc_long_double_complex_format")
    },
    ("packed_sysv_vector_prefix", "break"): {
        ("type_field_offset_changed", "Packet"),
        ("calling_convention_changed", "entry"),
    },
    ("pack_enum_options", "pack_only"): {("type_field_offset_changed", "Packet")},
    ("pack_enum_options", "enum_only"): {("enum_underlying_size_changed", "Mode")},
    ("pack_enum_options", "break"): {
        ("type_field_offset_changed", "Packet"),
        ("enum_underlying_size_changed", "Mode"),
    },
}


def case_expectation(family: str, variant: str) -> tuple[str, set[tuple[str, str]]]:
    if family == "ms_bitfield_profiles":
        findings = ms_bitfield_findings(compiler_options(family, variant))
        return ("BREAKING" if findings else "NO_CHANGE"), findings
    required = _EXPECTED.get((family, variant), set())
    if not required:
        return "NO_CHANGE", required
    if (
        family in _VERSION_INTERPOSITION and variant != "break"
    ) or family == "dependency_weak_alias_interposition":
        return "COMPATIBLE_WITH_RISK", required
    if (family, variant) == ("symbol_version_default", "retained"):
        return "COMPATIBLE_WITH_RISK", required
    if (
        family in NATIVE_RISK
        or family in INTERPOSERS
        or family
        in {
            "dependency_interpose",
            "dependency_weak_unversioned",
            "dependency_needed",
            "tls_model",
        }
    ):
        return "COMPATIBLE_WITH_RISK", required
    if family in {"preserved_signature_edits", "trailing_parameter_call_preserved"}:
        return "API_BREAK", required
    if family in NATIVE_COMPATIBLE or family == "tls_desc":
        return "COMPATIBLE", required
    return "BREAKING", required


def _cli(
    *args: str | Path, expected: int = 0, expected_report: Path | None = None
) -> None:
    result = subprocess.run(
        warm_cli.command(*args),
        text=True,
        capture_output=True,
        check=False,
    )
    missing_report = expected_report is not None and not expected_report.is_file()
    if result.returncode != expected or missing_report:
        detail = (
            f"; fresh report missing at {expected_report}" if missing_report else ""
        )
        raise ValueError(
            f"{args[0]} returned {result.returncode}, expected {expected}{detail}\n"
            f"{result.stdout}\n{result.stderr}"
        )


def _build_callback(folder: Path, variant: str, cc: str) -> str:
    attr = {
        "explicit_default": "__attribute__((sysv_abi)) ",
        "convention": "__attribute__((ms_abi)) ",
    }.get(variant, "")
    decl = f"int ({attr}*hook)(int)"
    (folder / "api.h").write_text(f"extern {decl};\n", encoding="utf-8")
    body = "value + 0" if variant == "control" else "value"
    (folder / "api.c").write_text(
        '#include "api.h"\n'
        f"static {attr}int invoke(int value) {{ return {body}; }}\n"
        f"{decl} = invoke;\n",
        encoding="utf-8",
    )
    subprocess.run(
        [cc, "-shared", "-fPIC", "-s", "api.c", "-o", "libbridge.so"],
        cwd=folder,
        check=True,
    )
    return _CALLBACK_CLIENT


def _build_bit_field(folder: Path, variant: str, cc: str) -> str:
    fields = ("right", "left") if variant == "field_order" else ("left", "right")
    members = " ".join(f"unsigned int {field} : 8;" for field in fields)
    (folder / "api.h").write_text(
        f"struct Packet {{ {members} }};\nint read_left(const struct Packet *);\n",
        encoding="utf-8",
    )
    body = "0 + packet->left" if variant == "control" else "packet->left"
    (folder / "api.c").write_text(
        '#include "api.h"\n'
        '_Static_assert(sizeof(struct Packet) == 4, "unchanged aggregate size");\n'
        f"int read_left(const struct Packet *packet) {{ return {body}; }}\n",
        encoding="utf-8",
    )
    subprocess.run(
        [
            cc,
            "-std=c11",
            "-shared",
            "-fPIC",
            "-s",
            "api.c",
            "-o",
            "libbridge.so",
        ],
        cwd=folder,
        check=True,
    )
    return _DEP_CLIENT


def _build_dependency(folder: Path, variant: str, cxx: str) -> str:
    (folder / "dependency").mkdir(exist_ok=True)
    fields = (
        "int right; int left;" if variant == "field_order" else "int left; int right;"
    )
    (folder / "dependency" / "packet.h").write_text(
        f"#pragma once\nstruct Packet {{ {fields} }};\n", encoding="utf-8"
    )
    (folder / "dependency" / "codec.h").write_text(
        '#include "packet.h"\n'
        + _C_LINKAGE % "int codec_read(const struct Packet *packet);\n",
        encoding="utf-8",
    )
    (folder / "dependency" / "bias.h").write_text(
        _C_LINKAGE % "int bias(void);\n", encoding="utf-8"
    )
    (folder / "api.h").write_text(
        '#include "dependency/packet.h"\n'
        + _C_LINKAGE % "int read_left(const struct Packet *packet);",
        encoding="utf-8",
    )
    private_field = "long extra;" if variant == "private_layout" else ""
    (folder / "codec.cpp").write_text(
        '#include "dependency/codec.h"\n'
        '#include "dependency/bias.h"\n'
        f"namespace {{ struct State {{ int bias; {private_field} }}; }}\n"
        '__attribute__((visibility("default"))) '
        "int codec_read(const struct Packet *packet) {\n"
        "    State state{bias()}; return packet->left + state.bias;\n}\n",
        encoding="utf-8",
    )
    (folder / "bias.cpp").write_text(
        '#include "dependency/bias.h"\n'
        '__attribute__((visibility("default"))) int bias(void) { return 0; }\n',
        encoding="utf-8",
    )
    (folder / "bridge.cpp").write_text(
        '#include "api.h"\n'
        '#include "dependency/codec.h"\n'
        '__attribute__((visibility("default"))) '
        "int read_left(const struct Packet *packet) { return codec_read(packet); }\n",
        encoding="utf-8",
    )
    build = [cxx, "-shared", "-fPIC", "-fvisibility=hidden", "-s"]
    rpath = "-Wl,-rpath,$ORIGIN"
    for source, output, flags in (
        ("bias.cpp", "libbias.so", []),
        ("codec.cpp", "libcodec.so", ["-L.", "-lbias", rpath]),
        ("bridge.cpp", "libbridge.so", ["-L.", "-lcodec", rpath]),
    ):
        subprocess.run([*build, source, *flags, "-o", output], cwd=folder, check=True)
    return _DEP_CLIENT


def _build_go(folder: Path, variant: str, cc: str, go: str) -> str:
    c_type = "long long" if variant == "argument_width" else "int"
    go_type = "C.longlong" if variant == "argument_width" else "C.int"
    (folder / "api.h").write_text(
        f"int bridge_value({c_type} value);\n", encoding="utf-8"
    )
    extra = "count uint64" if variant == "private_layout" else ""
    (folder / "bridge.go").write_text(
        "package main\n"
        "// #cgo LDFLAGS: -Wl,--version-script=${SRCDIR}/exports.map\n"
        'import "C"\n'
        f"type state struct {{ marker C.int; {extra} }}\n"
        "//export bridge_value\n"
        f"func bridge_value(value {go_type}) C.int {{\n"
        "    item := state{marker: 17}\n"
        "    if value != -1 { return 29 }; return item.marker\n}\n"
        "func main() {}\n",
        encoding="utf-8",
    )
    export_map = folder / "exports.map"
    export_map.write_text("{ global: bridge_value; local: *; };\n", encoding="utf-8")
    subprocess.run(
        [
            go,
            "build",
            "-buildmode=c-shared",
            "-ldflags=-s -w",
            "-o",
            "libbridge.so",
            "bridge.go",
        ],
        env={
            **os.environ,
            "CGO_ENABLED": "1",
            "CGO_LDFLAGS_ALLOW": r"-Wl,--version-script=.*",
            "GOCACHE": os.environ.get("GOCACHE")
            or str(folder.parent.parent / "go-cache"),
        },
        cwd=folder,
        check=True,
    )
    # The compiler rejects a facade declaration that disagrees with cgo's export.
    (folder / "verify.c").write_text(
        '#include "libbridge.h"\n#include "api.h"\n', encoding="utf-8"
    )
    subprocess.run([cc, "-fsyntax-only", "verify.c"], cwd=folder, check=True)
    return _GO_CLIENT


def _callback_convention(folder: Path, cc: str, source: str, call: bool) -> bool:
    ir = subprocess.check_output(
        [cc, "-S", "-emit-llvm", source, "-o", "-"], cwd=folder, text=True
    )
    pattern = (
        r"^\s*%\w+ = call (.*)i32 %\w+\(" if call else r"^define (.*)i32 @invoke\("
    )
    entry = re.search(pattern, ir, re.MULTILINE)
    if entry is None:
        raise ValueError(
            f"no callback {'call' if call else 'definition'} in {source} IR"
        )
    return "win64cc" in entry[1].split()


def _operand_args(folder: Path, family: str, prefix: str = "") -> list[str | Path]:
    extra = {
        "dependency_record": ("dependency/packet.h",),
        "recursive_public_headers": ("node.h", "edge.h"),
        "go_packet": ("packet.h",),
    }.get(family, ())
    return [
        arg for name in ("api.h", *extra) for arg in ("-H", f"{prefix}{folder / name}")
    ]


def _check_dependency(snapshot: Path) -> dict[str, object]:
    info = dependency_witness(snapshot)
    root = snapshot.parent
    links = [("libbridge.so", "libcodec.so"), ("libcodec.so", "libbias.so")]
    paths = {
        (str(root / consumer), str(root / provider)) for consumer, provider in links
    }
    if info is None or not paths <= info.edges or info.resolved_imports != len(links):
        raise ValueError(
            f"{snapshot}: codec dependency or its imported symbol did not resolve"
        )
    if info.unresolved or info.missing_symbols:
        raise ValueError(f"{snapshot}: unresolved dependency or import")
    return {
        "edges": links,
        "resolved_imports": len(links),
    }


def _check_dependency_version(
    snapshot: Path, family: str, variant: str
) -> list[dict[str, str]]:
    info = dependency_witness(snapshot)
    if info is None or info.unresolved or info.version_imports is None:
        raise ValueError(f"{snapshot}: expected a fully resolved dependency graph")
    imports = [
        row
        for row in info.version_imports
        if row["consumer"] == "libcodec.so" and row["symbol"] == "bias"
    ]
    named_missing = variant in {"break", "alias_break"}
    symbol_missing = named_missing or variant == "symbol_break"
    if family in _VERSION_INTERPOSITION and variant == "break":
        # The shadow still exports the exact symbol, but glibc fails its
        # separate version-node check before it attempts relocation binding.
        symbol_missing = False
    expected = (
        []
        if variant == "unversioned"
        else [
            {
                "consumer": "libcodec.so",
                "provider": "libbias.so",
                "symbol": "bias",
                "version": "BIAS_1",
                "status": "missing" if named_missing else "provided",
                "symbol_status": "missing" if symbol_missing else "provided",
                "binding": "weak" if family in _WEAK_VERSION_FAMILIES else "strong",
                **(
                    {
                        "resolved_provider": "libshadow.so"
                        if variant in _SHADOW_VARIANTS
                        else "libbias.so"
                    }
                    if not named_missing and not symbol_missing
                    else {}
                ),
            }
        ]
    )
    if imports != expected:
        raise ValueError(f"{snapshot}: unexpected transitive version check {imports}")
    return imports


def _check_report(
    report: Path,
    verdict: str,
    required: set[tuple[str, str]],
    comparison_args: list[str | Path],
) -> set[tuple[str, str]]:
    _cli(
        "compare",
        *comparison_args,
        "-o",
        f"json={report}",
        expected={"BREAKING": 4, "API_BREAK": 2}.get(verdict, 0),
    )
    data = json.loads(report.read_text(encoding="utf-8"))
    changes = {(row["kind"], row["symbol"]) for row in data["changes"]}
    if data["verdict"] != verdict or required - changes or (not required and changes):
        raise ValueError(f"{report}: {data['verdict']}, {sorted(changes)}")
    if not report_has_l2_header_evidence(data):
        raise ValueError(f"{report}: expected L2 headers and no L1 debug info")
    return changes


def _check_dependency_members(
    folder: Path, baseline: Path, config: list[str], record_changed: bool
) -> dict[str, list[tuple[str, str]]]:
    """Compare the public headers and ELF of each provider as its own L2 operand."""
    checked = {}
    for member in ("codec", "bias"):
        binary = f"lib{member}.so"
        headers = [Path("dependency") / f"{member}.h"]
        if member == "codec":
            headers.append(Path("dependency/packet.h"))
        dump_headers = [arg for header in headers for arg in ("-H", folder / header)]
        snapshot = folder / f"{member}-snapshot.json"
        _cli("dump", folder / binary, *dump_headers, *config, "-o", snapshot)
        if folder == baseline:
            continue
        required = (
            {("type_field_offset_changed", "Packet")}
            if member == "codec" and record_changed
            else set()
        )
        verdict = "BREAKING" if required else "NO_CHANGE"
        stored = _check_report(
            folder / f"{member}-report.json",
            verdict,
            required,
            [baseline / snapshot.name, snapshot],
        )
        live_headers = [
            arg
            for side, root in (("old", baseline), ("new", folder))
            for header in headers
            for arg in ("-H", f"{side}={root / header}")
        ]
        live = _check_report(
            folder / f"{member}-report-live.json",
            verdict,
            required,
            [
                baseline / binary,
                folder / binary,
                *live_headers,
                *config,
            ],
        )
        if live != stored:
            raise ValueError(f"{member}: live and stored dependency findings differ")
        checked[binary] = sorted(live)
    return checked


def _build_case(
    folder: Path, family: str, variant: str, cc: str, cxx: str, go: str
) -> tuple[str, dict[str, str]]:
    if family == "ms_bitfield_profiles":
        return build_ms_bitfields(folder, cc, compiler_options(family, variant)), {}
    if family in NATIVE_FINDINGS or family in NATIVE_EQUIVALENT:
        probe = build_native(folder, family, variant, cc)
        return probe.client, compiler_witness(
            folder,
            cc,
            language_standard(family),
            compiler_options(family, variant),
            probe,
        )
    if family in INTERPOSERS:
        return build_shadow(folder, variant, cc, INTERPOSERS[family])
    if family == "preserved_signature_edits":
        return build_preserved(folder, variant, cc)
    if family == "go_packet":
        return build_go_packet(folder, variant, cc, go)
    if family == "versioned_weak_tls_alias":
        return build_object_alias(
            folder, variant, cc, weak=True, versioned=True, tls=True
        )
    if family in _TLS_FAMILIES:
        return build_tls_case(folder, family, variant, cc)
    if family in {"ifunc_to_object", "object_to_ifunc"}:
        return build_ifunc_storage(folder, family, variant, cc)
    if family == "symbol_version_default":
        return build_default_version(folder, variant, cc)
    if family in {
        "object_storage_alias",
        "weak_object_storage_alias",
        "versioned_object_storage_alias",
        "tls_storage_alias",
    }:
        return build_object_alias(
            folder,
            variant,
            cc,
            weak=family == "weak_object_storage_alias",
            versioned=family == "versioned_object_storage_alias",
            tls=family == "tls_storage_alias",
        )
    if family == "callback_object":
        return _build_callback(folder, variant, cc), {}
    if family == "bit_field":
        return _build_bit_field(folder, variant, cc), {}
    if family == "recursive_public_headers":
        return build_recursive_headers(folder, variant, cc), {}
    if family == "dependency_record":
        return _build_dependency(folder, variant, cxx), {}
    if family in {"dependency_shared_aliases", "dependency_weak_alias_interposition"}:
        return build_needed_aliases(
            folder,
            variant,
            cc,
            weak_interposition=family == "dependency_weak_alias_interposition",
        )
    if family in _VERSION_INTERPOSITION:
        return build_version_interposition(
            folder, variant, cc, weak=family in _WEAK_VERSION_FAMILIES
        ), {}
    if family in _VERSION_FAMILIES:
        return build_dependency_version(
            folder, variant, cc, weak_sectionless=family == "dependency_weak_version"
        ), {}
    if family == "dependency_needed":
        client = build_dependency_version(
            folder, variant, cc, weak_sectionless=False, unversioned=True
        )
        if variant == "break":
            (folder / "libbias.so").unlink()
        return client, {}
    if family in {
        "dependency_unversioned",
        "dependency_weak_unversioned",
        "dependency_interpose",
    }:
        return build_dependency_version(
            folder,
            variant,
            cc,
            weak_sectionless=False,
            unversioned=True,
            interpose=family == "dependency_interpose",
            weak_unversioned=family == "dependency_weak_unversioned",
        ), {}
    if family == "fortran_bridge":
        return build_fortran(folder, variant, cc), {}
    if family == "fortran_descriptor":
        return build_fortran_descriptor(folder, variant, cc)
    if family == "fortran_complex_argument":
        return build_fortran_complex_argument(folder, variant)
    if family == "rust_bridge":
        return build_rust(folder, variant), {}
    if family == "rust_aggregate_argument":
        return build_rust_aggregate(folder, variant)
    return _build_go(folder, variant, cc, go), {}


def _client_witness(
    exe: Path, folder: Path, family: str, variant: str, verdict: str
) -> dict[str, object]:
    # A mismatched indirect call is undefined. Only the IR is its oracle.
    if variant == "convention":
        return {}
    if family == "ms_bitfield_profiles":
        return ms_bitfield_client(exe, folder, compiler_options(family, variant))
    env = {**os.environ, "LD_LIBRARY_PATH": str(folder)}
    if (
        family in _VERSION_INTERPOSITION
        or family == "dependency_weak_alias_interposition"
    ):
        env.update(LD_DEBUG="bindings", LD_BIND_NOW="1", LC_ALL="C")
    if family == "symbol_version_default":
        env.update(LD_BIND_NOW="1", LC_ALL="C")
    if family in _TLS_FAMILIES:
        env["GLIBC_TUNABLES"] = "glibc.rtld.optional_static_tls=0"
    result = subprocess.run(
        [exe],
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    witness: dict[str, object] = {"client_exit": result.returncode}
    if family in _VERSION_INTERPOSITION:
        provider = (
            None
            if variant in {"break", "symbol_break"}
            else "libshadow.so"
            if variant in _SHADOW_VARIANTS
            else "libbias.so"
        )
        witness["loader_binding"] = version_binding_witness(result.stderr, provider)
    if family == "dependency_weak_alias_interposition":
        provider_path = folder / (
            "libselector.so" if variant == "shadow" else "libwest.so"
        )
        witness["loader_binding"] = version_binding_witness(
            result.stderr, provider_path, symbol="west", version="WEST_1"
        )

    layout_exits = {
        ("transparent_union", "break"): 17,
        ("trailing_parameter_call_preserved", "break"): 17,
        ("preserved_signature_edits", "break"): 17,
        ("symbol_version_default", "retained"): 30,
        ("pack_enum_options", "enum_only"): 30,
        ("pack_enum_options", "break"): 31,
    }
    changed = verdict in {"BREAKING", "COMPATIBLE_WITH_RISK"}
    expected = layout_exits.get((family, variant), 29 if changed else 17)
    loader_failures = {
        **dict.fromkeys(_VERSION_FAMILIES, (1, "version `BIAS_1' not found")),
        "dependency_unversioned": (127, "undefined symbol: bias"),
        "dependency_shared_aliases": (1, "version `WEST_1' not found"),
        "dependency_needed": (127, "libbias.so: cannot open shared object file"),
        "symbol_version": (1, "WITNESS_1"),
        "symbol_version_default": (127, "undefined symbol: entry, version WITNESS_1"),
        "visibility": (127, "undefined symbol: entry"),
        "tls_model": (29, "cannot allocate memory in static TLS block"),
    }
    failure = None
    if variant in {"break", "alias_break"}:
        failure = loader_failures.get(family)
    elif (family, variant) == ("dependency_version", "symbol_break"):
        failure = (127, "undefined symbol: bias, version BIAS_1")
    if failure is not None:
        expected, message = failure
        if message not in result.stderr:
            raise ValueError(f"{folder}: expected loader failure: {result.stderr}")
        witness["loader_error"] = result.stderr.strip()
    if family == "dependency_version" and variant == "unversioned":
        if "no version information available" not in result.stderr:
            raise ValueError(f"{folder}: expected unversioned provider warning")
        witness["loader_warning"] = result.stderr.strip()
    if result.returncode != expected:
        raise ValueError(
            f"{folder}: frozen C client returned {result.returncode}, expected {expected}"
        )
    return witness


def _header_options(options: tuple[str, ...]) -> list[str]:
    return ["--set", f"compile.options={json.dumps(options)}"] if options else []


def _capture_case(
    folder: Path, family: str, config: list[str], deps: list[str]
) -> Path:
    snapshot = folder / "snapshot.json"
    options = compiler_options(family, folder.name)
    _cli(
        "dump",
        folder / "libbridge.so",
        *_operand_args(folder, family),
        *config,
        *_header_options(options),
        *deps,
        "-o",
        snapshot,
    )
    captured = c_abi_profile(snapshot)
    target = captured.target.split("-")
    if (
        captured.machine != "EM_X86_64"
        or captured.elf_class != 64
        or target[0] != "x86_64"
        or "linux" not in target
        or captured.pointer_width != "64"
        or captured.endianness != "little"
    ):
        raise ValueError(
            f"{snapshot}: ELF and headers must establish the Linux x86-64 LP64 profile"
        )
    recorded_options = iter(captured.options)
    if not all(option in recorded_options for option in options):
        raise ValueError(f"{snapshot}: header parse did not retain {options}")
    return snapshot


def _check_live_options(
    folder: Path,
    baseline: Path,
    family: str,
    snapshot: Path,
    config: list[str],
    verdict: str,
    required: set[tuple[str, str]],
    stored: set[tuple[str, str]],
) -> None:
    # The CLI's compile context applies to the invocation. Use each binary
    # once as the live side without applying its flags to the other side.
    for side, operand, other in (
        ("old", baseline, snapshot),
        ("new", folder, baseline / "snapshot.json"),
    ):
        live_binary = operand / "libbridge.so"
        pair = [live_binary, other] if side == "old" else [other, live_binary]
        live = _check_report(
            folder / f"report-live-{side}.json",
            verdict,
            required,
            [
                *pair,
                *_operand_args(operand, family, f"{side}="),
                *config,
                *_header_options(compiler_options(family, operand.name)),
            ],
        )
        if live != stored:
            raise ValueError(f"{folder}: live {side} and stored findings differ")


def _compare_case(
    snapshot: Path,
    baseline: Path,
    family: str,
    config: list[str],
    deps: list[str],
    verdict: str,
    required: set[tuple[str, str]],
) -> list[tuple[str, str]]:
    folder = snapshot.parent
    stored = _check_report(
        folder / "report.json",
        verdict,
        required,
        [baseline / "snapshot.json", snapshot],
    )
    options = compiler_options(family, folder.name)
    if options != compiler_options(family, "old"):
        _check_live_options(
            folder, baseline, family, snapshot, config, verdict, required, stored
        )
        return sorted(stored)
    live = _check_report(
        folder / "report-live.json",
        verdict,
        required,
        [
            baseline / "libbridge.so",
            folder / "libbridge.so",
            *_operand_args(baseline, family, "old="),
            *_operand_args(folder, family, "new="),
            *config,
            *_header_options(options),
            *deps,
        ],
    )
    if live != stored:
        raise ValueError(f"{folder}: live and stored findings differ")
    if family == "vector" and {"handle_type_changed", "declaration_renamed"} & {
        kind for kind, _ in live
    }:
        raise ValueError(f"{folder}: a vector size is not a declaration or handle")
    return sorted(live)


def _replay_with_unchanged_bridge(
    exe: Path, baseline: Path, providers: Path, variant: str, verdict: str
) -> dict[str, object]:
    """Replace only the private DSOs while the facade and client stay frozen."""
    with tempfile.TemporaryDirectory(
        prefix="provider-replacement-", dir=providers
    ) as work:
        runtime = Path(work)
        shutil.copyfile(baseline / "libbridge.so", runtime / "libbridge.so")
        for name in ("libcodec.so", "libbias.so"):
            shutil.copyfile(providers / name, runtime / name)
        return _client_witness(exe, runtime, "dependency_record", variant, verdict)


def _option_witness(folder: Path, baseline: Path, family: str) -> dict[str, object]:
    options = compiler_options(family, folder.name)
    if not options:
        return {}
    if (
        options != compiler_options(family, baseline.name)
        and (folder / "api.h").read_bytes() != (baseline / "api.h").read_bytes()
    ):
        raise ValueError(
            f"{folder}: a compiler-option witness must retain the original header"
        )
    return {"compiler_options": options}


def _run_family(
    out: Path, frontend: str, family: str, cc: str, cxx: str, go: str
) -> dict[str, object]:
    standard = language_standard(family)
    config = [
        "--set",
        f"compile.frontend={frontend}",
        "--set",
        "compile.lang=c",
        "--set",
        f"compile.std={standard}",
    ]
    if family in _GCC_FAMILIES:
        cc = "gcc"
    if family in PACKED_VECTOR_OPTIONS or family.startswith(
        ("avx_vector_", "avx512_vector_")
    ):
        config.extend(["--set", f"compile.compiler={shutil.which(cc) or cc}"])
    exe = out / family / "client"
    baseline = exe.parent / "old"
    deps = (
        ["--follow-deps"]
        if family
        in {
            "dependency_record",
            "dependency_unversioned",
            "dependency_weak_unversioned",
            "dependency_interpose",
            "dependency_needed",
            "dependency_shared_aliases",
            "dependency_weak_alias_interposition",
        }
        or family in _VERSION_FAMILIES
        or family in INTERPOSERS
        else []
    )
    rows: dict[str, object] = {}
    for variant in ("old", *FAMILIES[family]):
        folder = exe.parent / variant
        folder.mkdir(parents=True, exist_ok=True)
        client, lowering = _build_case(folder, family, variant, cc, cxx, go)
        if variant == "old":
            (folder / "client.c").write_text(
                '#include "api.h"\n' + client, encoding="utf-8"
            )
            libraries = (
                ["-pthread", "-ldl"] if family in _TLS_FAMILIES else ["-L.", "-lbridge"]
            )
            if family in {
                "symbol_version_default",
                "ifunc_to_object",
                "object_to_ifunc",
                "object_storage_alias",
                "weak_object_storage_alias",
                "versioned_object_storage_alias",
            }:
                libraries.append("-ldl")
            if family in INTERPOSERS:
                libraries.append("-ldl")
            if family in {"tls_storage_alias", "versioned_weak_tls_alias"}:
                libraries.extend(("-pthread", "-ldl"))
            subprocess.run(
                [cc, f"-std={standard}", "client.c", *libraries, "-o", exe],
                cwd=folder,
                check=True,
            )
            if family in _WEAK_VERSION_FAMILIES:
                # Only the runtime fixture drops section headers. GNU ld
                # needs them while linking the frozen client.
                remove_elf_section_table(folder / "libcodec.so")
        verdict, required = case_expectation(family, variant)
        witness: dict[str, object] = {"language_standard": standard}
        witness.update(lowering)
        witness.update(_option_witness(folder, baseline, family))
        if family == "callback_object":
            provider_cc = _callback_convention(folder, cc, "api.c", call=False)
            if _callback_convention(
                baseline, cc, "client.c", call=True
            ) or provider_cc != bool(required):
                raise ValueError(f"{folder}: unexpected LLVM calling convention")
            witness["client_convention"] = "sysv"
            witness["provider_convention"] = "win64" if provider_cc else "sysv"
        witness.update(_client_witness(exe, folder, family, variant, verdict))
        snapshot = _capture_case(folder, family, config, deps)
        if family in {
            "dependency_shared_aliases",
            "dependency_weak_alias_interposition",
        }:
            witness["version_imports"] = check_needed_alias_bindings(
                snapshot,
                variant,
                weak_interposition=family == "dependency_weak_alias_interposition",
            )
        if family in _VERSION_FAMILIES:
            witness["version_imports"] = _check_dependency_version(
                snapshot, family, variant
            )
        if family in _WEAK_VERSION_FAMILIES:
            witness.update(weak_version_witness(folder / "libcodec.so"))
        if family == "dependency_record":
            witness["dependency"] = _check_dependency(snapshot)
            witness["dependency_members"] = _check_dependency_members(
                folder, baseline, config, record_changed=variant == "field_order"
            )
            if variant != "old":
                witness["frozen_bridge"] = _replay_with_unchanged_bridge(
                    exe, baseline, folder, variant, verdict
                )
        if variant != "old":
            witness["verdict"] = verdict
            witness["findings"] = _compare_case(
                snapshot, baseline, family, config, deps, verdict, required
            )
            if family == "preserved_signature_edits" and variant == "break":
                witness["signature_verdicts"] = verify_preserved(folder, witness)
            if family == "ms_bitfield_profiles":
                verify_ms_bitfield_reports(folder, compiler_options(family, variant))
        rows[f"{family}/{variant}"] = witness
    return rows


def native_glibc_version() -> str | None:
    if (sys.platform, platform.machine(), sys.maxsize) != (
        "linux",
        "x86_64",
        2**63 - 1,
    ):
        return None
    try:
        libc = os.confstr("CS_GNU_LIBC_VERSION")
    except (OSError, ValueError):
        return None
    return libc if libc and libc.startswith("glibc ") else None


def run(
    out: Path,
    frontend: str,
    families: tuple[str, ...] | None = None,
    *,
    cc: str = "clang",
    cxx: str = "c++",
    go: str = "go",
) -> dict[str, object]:
    """Check compiler/runtime witnesses, L2 findings, and the public exit code."""
    libc = native_glibc_version()
    if libc is None:
        raise ValueError("the witnesses require native glibc Linux x86-64 LP64")
    supported = frontend_families(frontend)
    if families is None:
        families = supported
    if unsupported := set(families) - set(supported):
        raise ValueError(f"{frontend} does not support families: {sorted(unsupported)}")
    out = out.resolve()
    receipt_path = out / "receipt.json"
    receipt_path.unlink(missing_ok=True)
    rows: dict[str, object] = {}
    for family in families:
        rows.update(_run_family(out, frontend, family, cc, cxx, go))
    receipt: dict[str, object] = {
        "frontend": frontend,
        "target": "linux-x86_64",
        "abi": "sysv-amd64-lp64",
        "libc": libc,
        "inventory": {
            "tested_families": sorted(set(families)),
            "untested_families": sorted(set(supported) - set(families)),
            "open_obligations": {
                key: list(obligation.pending)
                for key, obligation in OBLIGATIONS.items()
                if obligation.pending
            },
        },
        "cases": rows,
    }
    receipt_path.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    return receipt


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument(
        "--frontend", choices=("castxml", "clang", "gcc"), required=True
    )
    parser.add_argument("--family", choices=tuple(FAMILIES), action="append")
    parser.add_argument("--cc", default="clang")
    parser.add_argument("--cxx", default="c++")
    parser.add_argument("--go", default="go")
    args = parser.parse_args()
    run(
        args.out,
        args.frontend,
        tuple(args.family) if args.family else None,
        cc=args.cc,
        cxx=args.cxx,
        go=args.go,
    )


if __name__ == "__main__":
    main()
