# SPDX-License-Identifier: Apache-2.0
"""Run a fixed ET_EXEC against small ordered graphs of versioned shared libraries.

python -m formal.experiments.needed_graph --out /tmp/needed/images

Use --compiler clang for clang/clang++ in place of gcc/g++. Both use ld.bfd.
Keep a separate output directory for each compiler. The client is frozen
within a run. Across runs its file hash can change even for identical
loadable bytes (GNU as 2.44 and Clang 19 used .text section alignments
of 1 and 4 respectively in the section table outside PT_LOAD).

Add --check-lean after building the imports of NeededInspect.lean. It
checks the requested order, all successful relocations and the exit or
failure stage using the same input bytes as the native run.

The four nodes are left, right, shared and leaf. Each DSO has one global
function, one version definition in addition to its SONAME base, and no
imports. Link-time stubs supply SONAMEs without requiring a topological
order. The client imports read_a from left and read_b from right at link
time. At run time the scope can supply those functions from other objects.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
from dataclasses import dataclass, replace
from pathlib import Path

from elftools.elf.elffile import ELFFile

NODES = ("left", "right", "shared", "leaf")
SONAME = {node: f"lib{node}.so.1" for node in NODES}
LINK = [
    "ld.bfd",
    "-m",
    "elf_x86_64",
    "-nostdlib",
    "-s",
    "--no-as-needed",
    "--hash-style=sysv",
    "--build-id=none",
    "-z",
    "now",
    "-z",
    "noseparate-code",
]
START = """
.text
.globl _start
.type _start, @function
_start:
    lea record(%rip), %rdi
    call read_a@PLT
    mov %eax, %r12d
    lea record(%rip), %rdi
    call read_b@PLT
    shl $4, %r12d
    add %r12d, %eax
    mov %eax, %edi
    mov $60, %eax
    syscall
.size _start, .-_start
.section .rodata
.balign 4
record: .long 7, 11
.section .note.GNU-stack,"",@progbits
"""
READER = """
struct Pair { unsigned first; unsigned second; };
#ifdef __cplusplus
extern "C"
#endif
unsigned FUNCTION(const struct Pair *p) {
    unsigned value;
    __builtin_memcpy(&value, (const unsigned char *)p + OFFSET, sizeof value);
    return value;
}
"""


@dataclass(frozen=True)
class Dso:
    function: str
    offset: int = 0
    needs: tuple[str, ...] = ()
    version: str = "TAG_1.0"


@dataclass(frozen=True)
class Case:
    name: str
    graph: dict[str, Dso]
    order: tuple[str, ...]
    winners: tuple[str, ...]
    outcome: int | str


# A depth-first walk would reach shared.read_a before right.read_a.
DIAMOND = {
    "left": Dso("anchor", needs=("shared",)),
    "right": Dso("read_a", needs=("shared", "leaf")),
    "shared": Dso("read_a", 4, ("leaf",)),
    "leaf": Dso("read_b", 4),
}
# Both grandchildren export read_a and are visible through both parents.
SIBLINGS = {
    "left": Dso("anchor", needs=("shared", "leaf")),
    "right": Dso("read_b", needs=("shared", "leaf")),
    "shared": Dso("read_a", 4),
    "leaf": Dso("read_a"),
}
CASES = (
    Case("diamond", DIAMOND, NODES, ("right", "leaf"), 123),
    Case(
        "cycle",
        dict(DIAMOND, leaf=replace(DIAMOND["leaf"], needs=("left",))),
        NODES,
        ("right", "leaf"),
        123,
    ),
    Case(
        "changed",
        dict(DIAMOND, right=replace(DIAMOND["right"], offset=4)),
        NODES,
        ("right", "leaf"),
        187,
    ),
    Case(
        "preempt",
        dict(DIAMOND, left=Dso("read_a", 4, ("shared",))),
        NODES,
        ("left", "leaf"),
        187,
    ),
    Case(
        "deep",
        dict(DIAMOND, right=replace(DIAMOND["right"], function="anchor")),
        NODES,
        ("shared", "leaf"),
        187,
    ),
    Case("forward", SIBLINGS, NODES, ("shared", "right"), 183),
    Case(
        "reverse",
        dict(SIBLINGS, left=Dso("anchor", needs=("leaf", "shared"))),
        ("left", "right", "leaf", "shared"),
        ("leaf", "right"),
        119,
    ),
    Case(
        "skipVersion",
        dict(SIBLINGS, shared=Dso("read_a", 4, version="TAG_2.0")),
        NODES,
        ("leaf", "right"),
        119,
    ),
    Case(
        "wrongVersion",
        dict(DIAMOND, right=replace(DIAMOND["right"], version="TAG_2.0")),
        NODES,
        (),
        "version",
    ),
    Case(
        "missingSymbol", dict(DIAMOND, leaf=Dso("anchor")), NODES, ("right",), "symbol"
    ),
    Case(
        "missingDependency",
        {k: DIAMOND[k] for k in NODES[:-1]},
        NODES[:-1],
        (),
        "dependency",
    ),
)


def build(root: Path, compiler: str, std: str) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    flags = [
        compiler,
        "-std=" + std,
        "-O2",
        "-nostdlib",
        "-fPIC",
        "-fno-ident",
        "-fno-asynchronous-unwind-tables",
        "-fno-unwind-tables",
        "-fcf-protection=none",
    ]
    if std == "c++17":
        flags += ["-fno-exceptions", "-fno-rtti"]
    for version in ("TAG_1.0", "TAG_2.0"):
        (root / version).write_text(
            version + " { global: read_a; read_b; anchor; local: *; };\n",
            encoding="ascii",
        )
    for name, off in (
        ("anchor", 0),
        ("read_a", 0),
        ("read_a", 4),
        ("read_b", 0),
        ("read_b", 4),
    ):
        ext = ".c" if std == "c17" else ".cpp"
        src = root / f"{name}{off}{ext}"
        src.write_text(
            READER.replace("FUNCTION", name).replace("OFFSET", str(off)),
            encoding="ascii",
        )
        subprocess.run([*flags, "-c", src, "-o", src.with_suffix(".o")], check=True)
    seeds = root / "link"
    seeds.mkdir(exist_ok=True)

    def link(directory: Path, node: str, spec: Dso) -> None:
        soname = SONAME[node]
        subprocess.run(
            [
                *LINK,
                "-shared",
                "-soname",
                soname,
                "--version-script",
                root / spec.version,
                "-o",
                directory / soname,
                root / f"{spec.function}{spec.offset}.o",
                *(seeds / SONAME[child] for child in spec.needs),
            ],
            check=True,
        )

    for node, symbol in zip(
        NODES, ("read_a", "read_b", "anchor", "anchor"), strict=True
    ):
        link(seeds, node, Dso(symbol))
    (root / "start.s").write_text(START, encoding="ascii")
    subprocess.run(
        [compiler, "-nostdlib", "-c", root / "start.s", "-o", root / "start.o"],
        check=True,
    )
    client = root / "client"
    subprocess.run(
        [
            *LINK,
            "-no-pie",
            "--dynamic-linker",
            "/lib64/ld-linux-x86-64.so.2",
            "-o",
            client,
            root / "start.o",
            seeds / SONAME["left"],
            seeds / SONAME["right"],
        ],
        check=True,
    )
    for case in CASES:
        directory = root / case.name
        directory.mkdir(exist_ok=True)
        for node, spec in case.graph.items():
            link(directory, node, spec)
    return client


def identity(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_elf(path: Path, spec: Dso | None) -> dict[str, object]:
    """Check the emitted edges and reader bytes independently of glibc."""
    with path.open("rb") as stream:
        elf = ELFFile(stream)
        tags = list(elf.get_section_by_name(".dynamic").iter_tags())
        if not any(t.entry.d_tag == "DT_FLAGS" and t.entry.d_val & 8 for t in tags):
            raise ValueError(f"{path}: missing DF_BIND_NOW")
        needed = [t.needed for t in tags if t.entry.d_tag == "DT_NEEDED"]
        expected = ("left", "right") if spec is None else spec.needs
        if needed != [SONAME[k] for k in expected]:
            raise ValueError(f"{path}: unexpected DT_NEEDED {needed}")
        symbols = list(elf.get_section_by_name(".dynsym").iter_symbols())[1:]
        versions = elf.get_section_by_name(".gnu.version")
        indices = [versions.get_symbol(i)["ndx"] for i in range(1, len(symbols) + 1)]
        functions = [s for s in symbols if s["st_info"]["type"] == "STT_FUNC"]
        if any(
            s["st_info"]["bind"] != "STB_GLOBAL"
            or s["st_other"]["visibility"] != "STV_DEFAULT"
            for s in functions
        ):
            raise ValueError(
                f"{path}: expected global functions with default visibility"
            )
        relocs = [
            section
            for section in elf.iter_sections()
            if section["sh_type"] in ("SHT_REL", "SHT_RELA", "SHT_RELR")
        ]
        if spec is None:
            if (
                elf["e_type"] != "ET_EXEC"
                or indices != [2, 3]
                or [s.name for s in functions] != ["read_a", "read_b"]
                or any(s["st_shndx"] != "SHN_UNDEF" for s in functions)
                or [s.name for s in relocs] != [".rela.plt"]
                or [
                    (r["r_info_sym"], r["r_info_type"], r["r_addend"])
                    for r in relocs[0].iter_relocations()
                ]
                != [(1, 7, 0), (2, 7, 0)]
            ):
                raise ValueError(f"{path}: expected two strong PLT imports")
            needs = [
                (v.name, a.name, a["vna_other"])
                for v, aux in elf.get_section_by_name(".gnu.version_r").iter_versions()
                for a in aux
            ]
            if needs != [
                (SONAME["right"], "TAG_1.0", 3),
                (SONAME["left"], "TAG_1.0", 2),
            ]:
                raise ValueError(f"{path}: unexpected version needs {needs}")
            return {"sha256": identity(path), "needed": needed, "versions": needs}
        defs = [
            (v["vd_ndx"], a.name)
            for v, aux in elf.get_section_by_name(".gnu.version_d").iter_versions()
            for a in aux
        ]
        if (
            elf["e_type"] != "ET_DYN"
            or indices != [2, 2]
            or relocs
            or any(s["st_shndx"] == "SHN_UNDEF" for s in symbols)
            or [t.soname for t in tags if t.entry.d_tag == "DT_SONAME"] != [path.name]
            or defs != [(1, path.name), (2, spec.version)]
            or [s.name for s in functions] != [spec.function]
        ):
            raise ValueError(f"{path}: unexpected exports, versions or relocations")
        symbol = functions[0]
        text = elf.get_section(symbol["st_shndx"])
        start = symbol["st_value"] - text["sh_addr"]
        code = text.data()[start : start + symbol["st_size"]].hex()
        if code != {0: "8b07c3", 4: "8b4704c3"}[spec.offset]:
            raise ValueError(f"{path}: unexpected reader {code}")
        return {
            "sha256": identity(path),
            "needed": needed,
            "symbol": symbol.name,
            "version": dict(defs)[indices[symbols.index(symbol)]],
            "value": symbol["st_value"],
            "code": code,
        }


def expected_lean(
    client: Path,
    files: dict[str, dict[str, object]],
    order: list[str],
    bindings: dict[str, str],
    outcome: int | str,
) -> dict[str, object]:
    """Join glibc's target with the import's r_offset and the export's st_value."""
    if isinstance(outcome, str):
        # No *complete* plan on failure. The native receipt retains any
        # earlier binding and makes no assumption about rollback.
        return {"order": order, "status": outcome, "patches": [], "exit": None}
    patches = []
    with client.open("rb") as stream:
        elf = ELFFile(stream)
        symbols = elf.get_section_by_name(".dynsym")
        indices = elf.get_section_by_name(".gnu.version")
        versions = {
            aux["vna_other"]: aux.name
            for _, entries in elf.get_section_by_name(".gnu.version_r").iter_versions()
            for aux in entries
        }
        for reloc in elf.get_section_by_name(".rela.plt").iter_relocations():
            i = reloc["r_info_sym"]
            name = symbols.get_symbol(i).name
            version = versions[indices.get_symbol(i)["ndx"]]
            winner = bindings[name]
            export = files[winner]
            if (name, version) != (export["symbol"], export["version"]):
                raise ValueError(f"{winner} does not define {name}@{version}")
            patches.append([name, winner, reloc["r_offset"], export["value"]])
    return {"order": order, "status": "returned", "patches": patches, "exit": outcome}


def inspect_lean(client: Path, directory: Path, expected: dict[str, object]) -> None:
    # Supply a catalogue in a different order from the observed traversal.
    entries = sorted(directory.glob("*.so.1"), reverse=True)
    run = subprocess.run(
        ["lake", "env", "lean", "--run", "NeededInspect.lean", "--", client, *entries],
        cwd=Path(__file__).resolve().parents[1] / "lean",
        text=True,
        stdout=subprocess.PIPE,
        check=True,
        timeout=90,
    )
    log = directory / "lean.json"
    log.write_text(run.stdout, encoding="utf-8")
    if json.loads(run.stdout) != expected:
        raise ValueError(f"{log}: expected {expected}, got {run.stdout}")


def _loader_requests(
    client: Path, log: Path, case: Case, lines: list[str]
) -> tuple[list[str], list[str], list[str]]:
    """Validate mappings, first requests (including a missing leaf) and versions."""
    directory = log.parent
    maps = [
        m[1]
        for line in lines
        if (m := re.fullmatch(r"file=(.+) \[0\];\s+generating link map", line))
    ]
    if maps != [SONAME[node] for node in case.order]:
        raise ValueError(f"{log}: unexpected link map order {maps}")
    # Compare the first requester of each name, including the missing
    # leaf. Later incoming edges and cycles must not create new mappings.
    parents = {"left": client, "right": client}
    for node in case.order:
        for child in case.graph[node].needs:
            parents.setdefault(child, directory / SONAME[node])
    requests = [
        (m[1], m[2])
        for line in lines
        if (m := re.fullmatch(r"file=(.+) \[0\];\s+needed by (.+) \[0\]", line))
    ]
    if requests != [(SONAME[node], str(parent)) for node, parent in parents.items()]:
        raise ValueError(f"{log}: unexpected object requests {requests}")
    checks = [line for line in lines if line.startswith("checking for version ")]
    required = () if case.outcome == "dependency" else ("right", "left")
    if checks != [
        f"checking for version `TAG_1.0' in file {directory / SONAME[node]} [0] required by file {client} [0]"
        for node in required
    ]:
        raise ValueError(f"{log}: unexpected version checks {checks}")
    return maps, [name for name, _ in requests], [SONAME[node] for node in required]


def _loader_bindings(
    client: Path, log: Path, case: Case, lines: list[str], exit_code: int
) -> dict[str, str]:
    directory = log.parent
    # One relocation has succeeded before read_b fails in missingSymbol.
    bindings = [
        line for line in lines if line.startswith(f"binding file {client} [0] to ")
    ]
    symbols = ("read_a", "read_b")[: len(case.winners)]
    observed = dict(zip(symbols, (SONAME[w] for w in case.winners), strict=True))
    if bindings != [
        f"binding file {client} [0] to {directory / filename} [0]: normal symbol `{name}' [TAG_1.0]"
        for name, filename in observed.items()
    ]:
        raise ValueError(f"{log}: unexpected bindings {bindings}")
    errors = {
        "dependency": f"{client}: error while loading shared libraries: {SONAME['leaf']}: cannot open shared object file: No such file or directory",
        "version": f"{directory / SONAME['right']}: error: version lookup error: version `TAG_1.0' not found",
        "symbol": f"{client}: error: symbol lookup error: undefined symbol: read_b, version TAG_1.0",
    }
    if isinstance(case.outcome, int):
        if exit_code != case.outcome or len(bindings) != 2:
            raise ValueError(f"{log}: unexpected exit {exit_code}")
    elif exit_code <= 0 or not any(
        line.startswith(errors[case.outcome]) for line in lines
    ):
        raise ValueError(f"{log}: expected loader failure {case.outcome}")
    return observed


def replay(client: Path, case: Case, check_lean: bool = False) -> dict[str, object]:
    directory = client.parent / case.name
    files = {
        SONAME[node]: check_elf(directory / SONAME[node], spec)
        for node, spec in case.graph.items()
    }
    if set(files) != {p.name for p in directory.glob("*.so.1")}:
        raise ValueError(f"{directory}: unexpected shared object")
    run = subprocess.run(
        [client],
        env={
            "LC_ALL": "C",
            "LD_LIBRARY_PATH": str(directory),
            "LD_DEBUG": "files,bindings,versions",
        },
        capture_output=True,
        text=True,
        timeout=5,
        check=False,
    )
    log = directory / "loader.log"
    log.write_text(run.stderr, encoding="utf-8")
    lines = [re.sub(r"^\s*\d+:\s*", "", line) for line in run.stderr.splitlines()]
    maps, order, versions = _loader_requests(client, log, case, lines)
    observed = _loader_bindings(client, log, case, lines, run.returncode)
    if check_lean:
        outcome = run.returncode if isinstance(case.outcome, int) else case.outcome
        inspect_lean(
            client, directory, expected_lean(client, files, order, observed, outcome)
        )
    for filename, info in files.items():
        if identity(directory / filename) != info["sha256"]:
            raise ValueError(f"{filename} changed during the replay")
    result = {
        "case": case.name,
        "files": files,
        "load_order": maps,
        "version_checks": versions,
        "bindings": observed,
        "outcome": case.outcome,
        "exit": run.returncode,
        "trace": log.name,
    }
    if check_lean:
        result["lean"] = "lean.json"
    (directory / "receipt.json").write_text(
        json.dumps(result, indent=2) + "\n", encoding="utf-8"
    )
    return result


def campaign(
    root: Path, compiler: str, std: str, check_lean: bool = False
) -> dict[str, object]:
    target = subprocess.check_output([compiler, "-dumpmachine"], text=True).strip()
    if not target.startswith("x86_64-") or "linux" not in target:
        raise ValueError(target)
    client = build(root, compiler, std)
    original = check_elf(client, None)
    rows = []
    for case in CASES:
        rows.append(replay(client, case, check_lean))
        if identity(client) != original["sha256"]:
            raise ValueError(f"{client} changed during {case.name}")
    result = {"client": original, "cases": rows}
    report = {
        "compiler": subprocess.check_output(
            [compiler, "--version"], text=True
        ).splitlines()[0],
        "linker": subprocess.check_output(
            [LINK[0], "--version"], text=True
        ).splitlines()[0],
        "glibc": os.confstr("CS_GNU_LIBC_VERSION"),
        "target": target,
        "standard": std,
        **result,
    }
    (root / "receipt.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    return result


def parse_options(description: str | None) -> tuple[Path, str, str, bool]:
    """Use the same loader path restrictions and driver pairs for both sweeps."""
    parser = argparse.ArgumentParser(
        description=description, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--compiler", choices=("gcc", "clang"), default="gcc")
    parser.add_argument(
        "--check-lean",
        action="store_true",
        help="compare each graph with NeededInspect.lean",
    )
    args = parser.parse_args()
    root = args.out.resolve()
    if any(ch in str(root) for ch in ":;\n$"):
        raise ValueError("use a loader path without separators or expansion tokens")
    cxx = "clang++" if args.compiler == "clang" else "g++"
    return root, args.compiler, cxx, args.check_lean


def main() -> None:
    root, cc, cxx, check_lean = parse_options(__doc__)
    c = campaign(root / "c17", cc, "c17", check_lean)
    cpp = campaign(root / "c++17", cxx, "c++17", check_lean)
    if c != cpp:
        raise ValueError("C and C++ images or observations differ")
    print(
        f"All {len(CASES)} graphs matched in C17 and C++17"
        + (" with Lean" if check_lean else "")
    )


if __name__ == "__main__":
    main()
