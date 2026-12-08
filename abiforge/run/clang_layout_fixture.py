"""Compile independent layout, SysV call, and frozen-client observations."""

from __future__ import annotations

import hashlib
import os
import subprocess
from pathlib import Path
from typing import Any

from elftools.elf.elffile import ELFFile

from abiforge.model.clang_layout_options import SUPPRESS_UNUSED, Profile
from abiforge.run.compiler_option_interactions import dynamic_symbols
from abiforge.run.l2_representatives import call_signature
from abiforge.run.single_factors import run

LIBRARY = "libclang_layout.so"
HEADER = """\
#include <stddef.h>
struct CallPacket { unsigned char tag; unsigned int word; };
struct WidePacket { unsigned char tag; long double value; unsigned char tail; };
enum TinyKind { TinyZero, TinyHigh = 255 };
struct WidthPacket { unsigned char tag; enum TinyKind kind; wchar_t letter; unsigned char tail; };
#pragma pack(push, 2)
struct PragmaTwo { unsigned char tag; unsigned int word; };
#pragma pack(push, 1)
struct PragmaOne { unsigned char tag; unsigned int word; };
#pragma pack(pop)
struct PragmaRestored { unsigned char tag; unsigned int word; };
#pragma pack(pop)
struct PragmaDefault { unsigned char tag; unsigned int word; };
#ifdef __cplusplus
extern "C" {
#endif
struct CallPacket packet_echo(struct CallPacket value);
enum TinyKind enum_echo(enum TinyKind value);
wchar_t wchar_echo(wchar_t value);
unsigned int layout_metric(unsigned int index);
unsigned int layout_read(const unsigned char *bytes);
unsigned int wide_tag(const struct WidePacket *wide);
unsigned int width_tag(const struct WidthPacket *wide);
unsigned int pragma_tags(const struct PragmaTwo *a, const struct PragmaOne *b,
                         const struct PragmaRestored *c, const struct PragmaDefault *d);
#ifdef __cplusplus
}
#endif
"""

_FIELDS = {
    "CallPacket": ("tag", "word"),
    "WidePacket": ("tag", "value", "tail"),
    "WidthPacket": ("tag", "kind", "letter", "tail"),
    "PragmaTwo": ("tag", "word"),
    "PragmaOne": ("tag", "word"),
    "PragmaRestored": ("tag", "word"),
    "PragmaDefault": ("tag", "word"),
}
_RUNTIME_EXPORTS = {"layout_metric", "layout_read"}
_EXPORTS = _RUNTIME_EXPORTS | {
    "enum_echo",
    "packet_echo",
    "pragma_tags",
    "wchar_echo",
    "wide_tag",
    "width_tag",
}
_CLIENT_BYTES = (
    13,
    23,
    41,
    59,
    71,
    89,
    97,
    103,
    107,
    109,
    113,
    127,
    131,
    137,
    139,
    149,
    151,
)


def write_sources(work: Path) -> None:
    work.mkdir(parents=True, exist_ok=False)
    (work / "api.h").write_text(HEADER, encoding="utf-8")
    metrics: list[str] = []
    for name, fields in _FIELDS.items():
        metrics.extend((f"sizeof(struct {name})", f"__alignof__(struct {name})"))
        metrics.extend(f"offsetof(struct {name}, {field})" for field in fields)
    metrics.extend(
        ("sizeof(enum TinyKind)", "sizeof(wchar_t)", "(unsigned int)(wchar_t)0x12345u")
    )
    values = ",\n        ".join(metrics)
    (work / "provider.c").write_text(
        '#include "api.h"\n'
        "struct CallPacket packet_echo(struct CallPacket value) { return value; }\n"
        "enum TinyKind enum_echo(enum TinyKind value) { return value; }\n"
        "wchar_t wchar_echo(wchar_t value) { return value; }\n"
        "unsigned int wide_tag(const struct WidePacket *wide) { return wide->tag; }\n"
        "unsigned int width_tag(const struct WidthPacket *width) { return width->tag; }\n"
        "unsigned int pragma_tags(const struct PragmaTwo *a, const struct PragmaOne *b,\n"
        "                         const struct PragmaRestored *c, const struct PragmaDefault *d) {\n"
        "    return a->tag + b->tag + c->tag + d->tag;\n"
        "}\n"
        "unsigned int layout_metric(unsigned int index) {\n"
        f"    static const unsigned int values[] = {{\n        {values}\n    }};\n"
        "    return index < sizeof(values) / sizeof(values[0]) ? values[index] : 0;\n"
        "}\n"
        "unsigned int layout_read(const unsigned char *bytes) {\n"
        "    return bytes[offsetof(struct WidthPacket, letter)];\n"
        "}\n",
        encoding="utf-8",
    )
    # Calls through the original ABI's unaffected signatures. The provider
    # reads the old bytes at its own offset, without casting an old object to
    # the new type or making a call through an incompatible by-value signature.
    client_bytes = ", ".join(map(str, _CLIENT_BYTES))
    (work / "client.c").write_text(
        '#include "api.h"\n#include <stdio.h>\n'
        "int main(void) {\n"
        f"    static const unsigned char bytes[] = {{{client_bytes}}};\n"
        f'    for (unsigned i = 0; i < {len(metrics)}; ++i) printf("%u ", layout_metric(i));\n'
        '    printf("%u\\n", layout_read(bytes));\n'
        "    return 0;\n"
        "}\n",
        encoding="utf-8",
    )


def _compiler_flags(profile: Profile) -> list[str]:
    return [
        "-m64",
        "-x",
        profile.language,
        *profile.flags,
        "-fPIC",
        "-fno-color-diagnostics",
    ]


def compile_provider(
    driver: str, work: Path, obj: Path, profile: Profile
) -> tuple[int, list[str]]:
    compiled = run(
        [
            driver,
            *_compiler_flags(profile),
            "-gdwarf-5",
            "-fdebug-compilation-dir=/abiforge/clang-layout",
            "-c",
            "provider.c",
            "-o",
            obj,
        ],
        work,
        check=False,
    )
    lines = compiled.stderr.splitlines()
    has_unclaimed_switch = any(
        "[-Wunused-command-line-argument]" in line
        or "[-Werror,-Wunused-command-line-argument]" in line
        for line in lines
    )
    expects_unused = (
        profile.unused_packing_spelling and SUPPRESS_UNUSED not in profile.options
    )
    if (
        compiled.returncode != int(profile.refuses)
        or obj.is_file() == profile.refuses
        or compiled.stdout
        or has_unclaimed_switch != expects_unused
        or any(
            "unused during compilation" not in line
            and "invalid integral value" not in line
            for line in lines
        )
    ):
        raise ValueError(f"{profile.name}: unexpected compiler result {compiled}")
    return compiled.returncode, lines


def link_provider(driver: str, obj: Path) -> tuple[Path, Path]:
    library = obj.with_name(LIBRARY)
    run(
        [
            driver,
            "-shared",
            "-Wl,--build-id=none",
            f"-Wl,-soname,{LIBRARY}",
            "-Wl,-z,defs",
            obj,
            "-o",
            library,
        ],
        obj.parent,
    )
    if set(dynamic_symbols(library, "--defined-only")) != _EXPORTS:
        raise ValueError(f"{library}: unexpected exported symbols")
    stripped = obj.parent / "stripped" / LIBRARY
    stripped.parent.mkdir()
    run(["strip", "--strip-debug", "-o", stripped, library], obj.parent)
    with stripped.open("rb") as stream:
        if ELFFile(stream).has_dwarf_info(strict=True):
            raise ValueError(f"{stripped}: L2 input still contains DWARF")
    if dynamic_symbols(library, "--defined-only") != dynamic_symbols(
        stripped, "--defined-only"
    ):
        raise ValueError(f"{stripped}: stripping changed the exports")
    return library, stripped


def freeze_client(driver: str, work: Path, baseline: Path) -> Path:
    client = work / "client"
    run(
        [driver, "-std=c11", "-O2", "client.c", baseline, "-Wl,-z,now", "-o", client],
        work,
    )
    if not _RUNTIME_EXPORTS <= dynamic_symbols(client, "--undefined-only").keys():
        raise ValueError("the frozen client does not import the layout probes")
    return client


def observe_client(client: Path, library: Path, profile: Profile) -> list[int]:
    result = subprocess.run(
        [client],
        env={**os.environ, "LD_LIBRARY_PATH": str(library.parent), "LC_ALL": "C"},
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    layouts = profile.layouts()
    expected = [value for record in layouts.values() for value in record]
    expected.extend(
        (
            profile.enum_width,
            profile.wchar_width,
            0x2345 if profile.wchar_width == 2 else 0x12345,
            _CLIENT_BYTES[layouts["WidthPacket"][4]],
        )
    )
    observed = [int(value) for value in result.stdout.split()]
    if result.stderr or observed != expected:
        raise ValueError(f"{profile.name}: client {observed!r}, expected {expected!r}")
    return observed


def observe_calls(driver: str, work: Path, profile: Profile) -> dict[str, Any]:
    ir = run(
        [
            driver,
            *_compiler_flags(profile),
            "-S",
            "-emit-llvm",
            "provider.c",
            "-o",
            "-",
        ],
        work,
    ).stdout
    packed = profile.layouts()["CallPacket"][3] < 4
    enum = f"i{profile.enum_width * 8}"
    wchar = f"i{profile.wchar_width * 8}"
    expected = {
        "packet_echo": ("void", ["ptr", "ptr"], True)
        if packed
        else ("i64", ["i64"], False),
        "enum_echo": (enum, [enum], False),
        "wchar_echo": (wchar, [wchar], False),
    }
    signatures = {}
    for name, signature in expected.items():
        ret, params, sret = call_signature(ir, name)
        definition = next(
            line
            for line in ir.splitlines()
            if line.startswith("define ") and f"@{name}(" in line
        )
        byval = "byval(%struct.CallPacket)" in definition
        zero_extensions = definition.count(" zeroext ")
        sign_extensions = definition.count(" signext ")
        expected_zero = 2 if signature[0] in {"i8", "i16"} else 0
        expected_sign = (
            2
            if name == "wchar_echo" and profile.language == "c++" and wchar == "i32"
            else 0
        )
        if (
            (ret, params, sret) != signature
            or byval != (packed and name == "packet_echo")
            or zero_extensions != expected_zero
            or sign_extensions != expected_sign
        ):
            raise ValueError(f"{profile.name}: unexpected ABI signature {definition}")
        signatures[name] = {
            "return": ret,
            "parameters": params,
            "sret": sret,
            "byval": byval,
            "zero_extensions": zero_extensions,
            "sign_extensions": sign_extensions,
        }
    return signatures


def fingerprint(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def observe_dwarf(path: Path, profile: Profile, kind: str) -> dict[str, Any]:
    layouts = profile.layouts()
    expected = {
        name: {"size": shape[0], "offsets": list(shape[2:])}
        for name, shape in layouts.items()
    }
    observed = {}
    with path.open("rb") as stream:
        elf = ELFFile(stream)
        if (elf.elfclass, elf["e_machine"], elf["e_type"]) != (64, "EM_X86_64", kind):
            raise ValueError(f"{path}: unexpected ELF artifact identity")
        for unit in elf.get_dwarf_info().iter_CUs():
            for die in unit.iter_DIEs():
                attr = die.attributes.get("DW_AT_name")
                if die.tag != "DW_TAG_structure_type" or attr is None:
                    continue
                name = attr.value.decode()
                if name not in _FIELDS or "DW_AT_byte_size" not in die.attributes:
                    continue
                members = {
                    member.attributes["DW_AT_name"].value.decode(): member.attributes[
                        "DW_AT_data_member_location"
                    ].value
                    for member in die.iter_children()
                    if member.tag == "DW_TAG_member"
                }
                observed[name] = {
                    "size": die.attributes["DW_AT_byte_size"].value,
                    "offsets": [members[field] for field in _FIELDS[name]],
                }
    if observed != expected:
        raise ValueError(
            f"{profile.name}: unexpected DWARF layout in {path}: {observed}"
        )
    return observed
