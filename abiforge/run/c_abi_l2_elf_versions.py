# SPDX-License-Identifier: Apache-2.0
"""Native Linux ELF witnesses for retained dependency imports."""

from __future__ import annotations

import os
import re
import shutil
import struct
import subprocess
from pathlib import Path


def remove_elf_section_table(binary: Path) -> None:
    image = bytearray(binary.read_bytes())
    if image[:6] != b"\x7fELF\x02\x01":
        raise ValueError(f"{binary}: expected little-endian ELF64")
    # The ELF64 loader uses program headers. Clear e_shoff, e_shentsize,
    # e_shnum and e_shstrndx without moving any of the program data.
    struct.pack_into("<Q", image, 40, 0)
    struct.pack_into("<HHH", image, 58, 0, 0, 0)
    binary.write_bytes(image)


def weak_version_witness(binary: Path) -> dict[str, object]:
    symbols = subprocess.check_output(
        ["readelf", "-sDW", binary], text=True, env={**os.environ, "LC_ALL": "C"}
    )
    symbol = re.search(r"^.*\bWEAK\s+DEFAULT\s+UND\s+bias@BIAS_1\b.*$", symbols, re.M)
    if symbol is None:
        raise ValueError(f"{binary}: expected weak bias@BIAS_1 in the loader view")
    image = binary.read_bytes()
    if struct.unpack_from("<Q", image, 40)[0] != 0:
        raise ValueError(f"{binary}: section table was retained")
    return {"weak_import": symbol[0].strip(), "sectionless_intermediate": True}


def build_dependency_version(
    folder: Path,
    variant: str,
    cc: str,
    *,
    weak_sectionless: bool,
    unversioned: bool = False,
    interpose: bool = False,
    weak_unversioned: bool = False,
) -> str:
    (folder / "api.h").write_text("int entry(void);\n")
    breaks = variant in {"break", "alias_break"}
    alias = variant in {"alias_control", "alias_break"}
    if unversioned:
        body = "int bias(void) { return 17; }\n" if interpose or not breaks else ""
        if variant != "old":
            body += "int replacement(void) { return 29; }\n"
        versions = ""
    elif variant == "symbol_break":
        body = "int anchor(void) { return 37; }\nint bias(void) { return 29; }\n"
        versions = (
            "BIAS_1 { global: anchor; };\nBIAS_2 { global: bias; local: *; } BIAS_1;\n"
        )
    elif variant in {"control", "alias_control"}:
        body = (
            "int bias_v1(void) { return 17; }\n"
            "int bias_v2(void) { return 29; }\n"
            '__asm__(".symver bias_v1,bias@BIAS_1");\n'
            '__asm__(".symver bias_v2,bias@@BIAS_2");\n'
        )
        versions = "BIAS_1 {};\nBIAS_2 { global: bias; local: *; } BIAS_1;\n"
    else:
        body = "int bias(void) { return 17; }\n"
        name = "BIAS_2" if breaks else "BIAS_1"
        versions = f"{name} {{ global: bias; local: *; }};\n"
    (folder / "bias.c").write_text(body)
    (folder / "bias.map").write_text(versions)
    provider = "provider-file.so" if alias else "libbias.so"
    soname = "libreplacement.so" if alias else "libbias.so"
    provider_flags = [f"-Wl,-soname,{soname}"]
    if not unversioned and variant != "unversioned":
        provider_flags.append("-Wl,--version-script=bias.map")
    build = [cc, "-shared", "-fPIC", "-s"]
    subprocess.run(
        [*build, "bias.c", *provider_flags, "-o", provider], cwd=folder, check=True
    )
    if interpose:
        shadow = "int marker(void) { return 9; }\n"
        if breaks:
            shadow += "int bias(void) { return 29; }\n"
        elif variant == "control":
            shadow += "int extra(void) { return 37; }\n"
        (folder / "shadow.c").write_text(shadow)
        subprocess.run(
            [*build, "shadow.c", "-Wl,-soname,libshadow.so", "-o", "libshadow.so"],
            cwd=folder,
            check=True,
        )
    if alias:
        link = folder / "libbias.so"
        link.unlink(missing_ok=True)
        link.symlink_to(provider)
    if variant == "old":
        weak = weak_sectionless or weak_unversioned
        binding = " __attribute__((weak))" if weak else ""
        call = f"bias ? bias() : {29 if weak_unversioned else 99}" if weak else "bias()"
        (folder / "codec.c").write_text(
            f"int bias(void){binding};\nint codec(void) {{ return {call}; }}\n"
        )
        (folder / "bridge.c").write_text(
            '#include "api.h"\nint codec(void);\nint entry(void) { return codec(); }\n'
        )
        codec_links = (
            ["-Wl,--no-as-needed", "-lbias", "-Wl,--as-needed"] if weak else ["-lbias"]
        )
        if interpose:
            codec_links = [
                "-Wl,--no-as-needed",
                "-lshadow",
                "-Wl,--as-needed",
                *codec_links,
            ]
        for source, library, dependency in (
            ("codec.c", "libcodec.so", codec_links),
            ("bridge.c", "libbridge.so", ["-lcodec"]),
        ):
            subprocess.run(
                [
                    *build,
                    source,
                    "-L.",
                    *dependency,
                    "-Wl,-rpath,$ORIGIN",
                    "-o",
                    library,
                ],
                cwd=folder,
                check=True,
            )
    else:
        for library in ("libbridge.so", "libcodec.so"):
            shutil.copyfile(folder.parent / "old" / library, folder / library)
    return "int main(void) { return entry(); }\n"
