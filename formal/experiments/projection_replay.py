# SPDX-License-Identifier: Apache-2.0
"""Replay two small projections on Linux x86-64 with GCC and G++.

python -m formal.experiments.projection_replay --json replay.json --lean Replay.lean

The frozen consumer copies the provider's bytes into its own two-word record.
No access through an incompatible pointer or merged C++ definition is assumed.
The Lean examples check the measured read and the model of the client expression.
Compilation, ELF decoding, dynamic loading and the binding to the model are trusted.
"""

from __future__ import annotations

import argparse
import json
import os
import struct
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from elftools.elf.elffile import ELFFile

PREAMBLE = """
#include <stddef.h>
#include <stdio.h>
#include <string.h>
#ifdef __cplusplus
#define ABI extern "C"
#else
#define ABI extern
#endif
"""
PROVIDER = """
struct Storage { FIELDS };
static const struct Storage data = { VALUES };
ABI const void *get_record(size_t info[3]) {
    info[0] = sizeof data;
    info[1] = offsetof(struct Storage, tag);
    info[2] = offsetof(struct Storage, other);
    return &data;
}
"""
CLIENT = r"""
struct R { FIELDS };
ABI const void *get_record(size_t info[3]);
ABI __attribute__((noinline, noclone)) unsigned read_tag(const struct R *p) {
    return p->tag;
}
int main(void) {
    size_t info[3];
    const void *p = get_record(info);
    struct R copy;
    if (sizeof(long) != 8 || sizeof(void *) != 8 || sizeof(unsigned) != 4 ||
        sizeof copy != 8 || sizeof copy != info[0]) return 2;
    memcpy(&copy, p, sizeof copy);
    printf("%zu %zu %zu %zu %zu %u ", info[0], info[1], info[2],
           sizeof copy, offsetof(struct R, tag), read_tag(&copy));
    for (size_t i = 0; i < sizeof copy; ++i)
        printf("%02x", (unsigned)((const unsigned char *)p)[i]);
    return 0;
}
"""
OLD = "unsigned tag; unsigned other;"
NEW = "unsigned other; unsigned tag;"
PROVIDERS = {"old": (OLD, (7, 11)), "new": (NEW, (11, 7)), "control": (OLD, (7, 19))}


def read_code(executable: Path) -> list[int]:
    """Only the bytes of the out-of-line read in the linked client."""
    with executable.open("rb") as f:
        elf = ELFFile(f)
        symbols = elf.get_section_by_name(".symtab")
        (symbol,) = symbols.get_symbol_by_name("read_tag")
        section = elf.get_section(symbol["st_shndx"])
        start = symbol["st_value"] - section["sh_addr"]
        size = symbol["st_size"]
        code = section.data()[start : start + size]
        if symbol["st_info"]["type"] != "STT_FUNC" or not size or len(code) != size:
            raise ValueError(f"invalid read_tag in {executable}")
        return list(code)


def binary(
    root: Path, flags: list[str], examples: list[str]
) -> list[dict[str, object]]:
    for name, (fields, words) in PROVIDERS.items():
        directory = root / name
        directory.mkdir()
        provider = PROVIDER.replace("FIELDS", fields).replace(
            "VALUES", f"{words[0]}, {words[1]}"
        )
        subprocess.run(
            [*flags, "-shared", "-fPIC", "-o", directory / "librecord.so", "-"],
            input=PREAMBLE + provider,
            text=True,
            check=True,
        )
    rows = []
    for client, offset in (("old", 0), ("new", 4)):
        exe = root / client / "client"
        subprocess.run(
            [*flags, "-o", exe, "-", "-L", exe.parent, "-lrecord"],
            input=PREAMBLE + CLIENT.replace("FIELDS", PROVIDERS[client][0]),
            text=True,
            check=True,
        )
        code = read_code(exe)
        examples.append(f"private def {client}Code : Bytes := {code}")
        for name, (_, words) in PROVIDERS.items():
            observed = subprocess.check_output(
                [exe],
                env={"LD_LIBRARY_PATH": str(root / name)},
                text=True,
            ).split()
            size, tag, other, client_size, at, value = map(int, observed[:-1])
            raw = bytes.fromhex(observed[-1])
            actual = struct.unpack("<II", raw)
            if (
                (size, client_size, at) != (8, 8, offset)
                or (tag, other) != ((4, 0) if name == "new" else (0, 4))
                or actual != words
                or value != actual[at // 4]
            ):
                raise ValueError((client, name, observed))
            rows.append(
                dict(
                    client=client,
                    provider=name,
                    provider_size=size,
                    tag_offset=tag,
                    other_offset=other,
                    words=actual,
                    bytes=list(raw),
                    client_size=client_size,
                    client_offset=at,
                    code=code,
                    result=value,
                )
            )
            if client == "old":
                examples.append(f"private def {name}Mem : Bytes := {list(raw)}")
            examples.append(
                f"private theorem {client}_{name} : checkRead {client}Code "
                f"{name}Mem {at} {value} = true := by decide"
            )
    examples.extend(
        """
example : ∃ why ∈ catalog,
    Evidence oldCode newCode oldMem newMem (trace oldCode oldMem 0 7)
      (trace oldCode newMem 0 11) cfgOld cfgControl [cfgUse] why := by
  apply (break_iff_evidence (certified old_old).2.1 (certified old_new).2.1
    (certified new_new).2.1 (by simp only [List.mem_singleton, forall_eq]; decide)).mp
  exact Or.inl (by decide)
""".strip().splitlines()
    )
    return rows


CONFIG = "struct Config { struct Inner inner; int other; };"
INNER = "struct Inner { int n; };"
CFG = "static struct Config cfg = {{7}, 11};"
BASE = INNER + CONFIG + CFG
CASES = {
    "cfgOld": (BASE, "", 7),
    "cfgAbsent": (INNER + CONFIG, "", None),
    "cfgScalar": (INNER + CONFIG + "static int cfg = 7;", "", None),
    "cfgMissing": ("struct Inner { int absent; };" + CONFIG + CFG, "", None),
    "cfgAggregate": (
        "struct Block { int x; }; struct Inner { struct Block n; };"
        + CONFIG
        + "static struct Config cfg = {{{7}}, 11};",
        "",
        None,
    ),
    "cfgChanged": (BASE.replace("7", "8"), "", 8),
    "cfgControl": (BASE.replace("11", "19"), "", 7),
    "cfgShadow": (BASE, "struct Config cfg = {{8}, 11};", 8),
}


# Keep the client text fixed, including the block-scope include in the shadowing case.
SOURCE_CLIENT = """#include <stdio.h>
#include <projection_global.h>
int main(void) {
#include <projection_local.h>
#line 1 "client-use"
    int result = cfg.inner.n;
    printf("%d", result);
    return 0;
}
"""


def source(
    root: Path, flags: list[str], examples: list[str]
) -> list[dict[str, object]]:
    rows = []
    for name, (header, local, expected) in CASES.items():
        exe = root / name
        (root / "projection_global.h").write_text(header + "\n", encoding="utf-8")
        (root / "projection_local.h").write_text(local + "\n", encoding="utf-8")
        build = subprocess.run(
            [*flags, "-I", root, "-o", exe, "-"],
            input=SOURCE_CLIENT,
            text=True,
            stderr=subprocess.PIPE,
            env={**os.environ, "LC_ALL": "C"},
        )
        diagnostic = ""
        if build.returncode:
            diagnostic = next(
                (
                    s
                    for s in build.stderr.splitlines()
                    if s.startswith("client-use:1:") and "error:" in s
                ),
                "",
            )
            if build.returncode != 1 or not diagnostic:
                raise RuntimeError(build.stderr)
            value = None
        else:
            value = int(subprocess.check_output([exe], text=True))
        if value != expected:
            raise ValueError((name, expected, value, diagnostic))
        outcome = "rejects" if value is None else "accepts" if value == 7 else "differs"
        rows.append(
            dict(case=name, result=value, outcome=outcome, diagnostic=diagnostic)
        )
        result = "none" if value is None else f"some {value}"
        examples.extend(
            [
                f"example : read {name} cfgUse = {result} := by decide",
                f"example : verdict cfgOld {name} [cfgUse] = .{outcome} := by decide",
            ]
        )
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", required=True, type=Path)
    parser.add_argument("--lean", required=True, type=Path)
    args = parser.parse_args()
    examples = [
        "/- SPDX-License-Identifier: Apache-2.0 -/",
        "-- Generated by python -m formal.experiments.projection_replay",
        "import AbiLean.CompatibilityProjection",
        "open AbiLean.CompatibilityProjection",
        "open AbiLean.SysvAccessProjection",
        "open AbiLean.SourceProjection",
    ]
    replay = {}
    for compiler, lang, std in (("gcc", "c", "c17"), ("g++", "c++", "c++17")):
        target = subprocess.check_output([compiler, "-dumpmachine"], text=True).strip()
        if not target.startswith("x86_64-") or "linux" not in target:
            raise ValueError(target)
        flags = [compiler, "-std=" + std, "-O2", "-fcf-protection=none", "-x", lang]
        namespace = "ReplayC17" if lang == "c" else "ReplayCpp17"
        examples.append(f"\nnamespace {namespace}")
        with TemporaryDirectory() as tmp:
            replay[std] = {
                "target": target,
                "flags": flags,
                "compiler": subprocess.check_output(
                    [compiler, "--version"], text=True
                ).splitlines()[0],
                "abi": binary(Path(tmp), flags, examples),
                "api": source(Path(tmp), flags, examples),
            }
        examples.append(f"end {namespace}")
    args.json.write_text(json.dumps(replay, indent=2) + "\n", encoding="utf-8")
    args.lean.write_text("\n".join(examples) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
