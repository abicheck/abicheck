# SPDX-License-Identifier: Apache-2.0
"""Replay two versioned pointer loads from one shared data owner on Linux x86-64.

python -B -m formal.experiments.alias_reads --out /tmp/alias --compiler gcc
python -B -m formal.experiments.alias_reads --edges --out /tmp/edges --compiler gcc

The frozen executable and register probe use normal mappings. A separate
RTLD_NOW probe changes permissions after binding. It writes the first word
before attempting the second call, so a fault can preserve that observation.
Unaligned reads here are properties of the emitted x86 instructions.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import signal
import struct
import subprocess
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from elftools.elf.elffile import ELFFile

from . import data_relocation as data, needed_graph as graph, page_access as page
from .data_relocation import LEFT, RIGHT, SHARED
from .page_access import BOUNDARY, MODES, SLOT

START = BOUNDARY - 4
SYMBOLS = ("slot", "peer")


@dataclass(frozen=True)
class Case:
    name: str
    offsets: tuple[int, int] = (0, 0)
    words: tuple[int, ...] = (7, 11, 0)
    symbols: tuple[str, str] = SYMBOLS
    version: str = "TAG_1.0"

    @property
    def addends(self) -> tuple[int, int]:
        return START + self.offsets[0], START + self.offsets[1]

    @property
    def bss(self) -> bool:
        return len(self.words) == 1


CASES = (
    Case("equal"),
    Case("aliased", words=(13, 11, 0)),
    Case("disjoint", (0, 4)),
    Case("masked", (0, 4), (23, 11, 0)),
    Case("same", (0, 4), (7, 7, 0)),
    Case("bothLast", (4, 8), (0, 7, 11)),
    Case("overlap", (0, 2)),
    Case("overlapEdit", (0, 2), (65543, 11, 0)),
    Case("bssFirst", (2, 4), (0x44352607,)),
    Case("bssSecond", (0, 2), (0x44352607,)),
    Case("reverse", (4, 0), (11, 7, 0)),
    Case("missingDependency"),
    Case("wrongVersion", version="TAG_2.0"),
    Case("missingSlot", symbols=("gone", "peer")),
    Case("missingPeer", symbols=("slot", "lost")),
    Case("missingBoth", symbols=("gone", "lost")),
)

# Supplement the aligned and two-byte crossings with both odd indices.
EDGES = (
    Case("first1", (3, 4)),
    Case("first3", (1, 4)),
    Case("second1", (0, 3)),
    Case("second3", (0, 1)),
)

# Reuse the signal handler and its four-word report. The new header carries
# both function addresses, followed by zero, one or two completed results.
PROBE = (
    page.PROBE.split("int main(")[0]
    + r"""
int main(int argc, char **argv) {
    if (argc != 4 || sysconf(_SC_PAGESIZE) != 4096) return 91;
    void *left = dlopen("libleft.so.1", RTLD_NOW);
    void *right = dlopen("libright.so.1", RTLD_NOW);
    if (!left || !right) return 92;
    reader a = (reader)dlvsym(left, "read_a", "TAG_1.0");
    reader b = (reader)dlvsym(right, "read_b", "TAG_1.0");
    void *slots[] = {dlvsym(left, "slot", "TAG_1.0"), dlvsym(right, "peer", "TAG_1.0")};
    Dl_info owner;
    if (!a || !b || !slots[0] || !slots[1] || !dladdr(slots[0], &owner)) return 93;
    uintptr_t base = (uintptr_t)owner.dli_fbase;
    for (int i=0; i<2; ++i) {
        uintptr_t pointer;
        memcpy(&pointer, slots[i], sizeof pointer);
        if ((uintptr_t)slots[i] != base + 8192 + 8*i ||
            pointer != base + strtoul(argv[2+i], 0, 10)) return 94;
    }
    struct sigaction action = {0};
    action.sa_sigaction = fault;
    action.sa_flags = SA_SIGINFO;
    sigemptyset(&action.sa_mask);
    if (sigaction(SIGSEGV, &action, 0)) return 95;
    uint64_t bases[] = {base, (uintptr_t)a, (uintptr_t)b};
    if (write(1, bases, sizeof bases) != sizeof bases) return 96;
    const char *mode = argv[1];
    void *page = (void *)(base + (strstr(mode, "Slot") ? 8192 : 12288));
    if (!strncmp(mode, "protect", 7) && mprotect(page, 4096, PROT_NONE)) return 97;
    if (!strncmp(mode, "unmap", 5) && munmap(page, 4096)) return 98;
    const struct Pair p = {7, 11};
    uint32_t x = a(&p);
    if (write(1, &x, 4) != 4) _exit(99);
    uint32_t y = b(&p);
    if (write(1, &y, 4) != 4) _exit(100);
    _exit(0);
}
"""
)


def assembly(case: Case) -> str:
    lines = [".data", ".p2align 3", ".Lstart:"]
    for name, addr in zip(case.symbols, case.addends, strict=True):
        lines.extend(
            [
                f".globl {name}",
                f".type {name},@object",
                f".size {name},8",
                f"{name}:",
                f"    .quad .Lstart+{addr - SLOT}",
            ]
        )
    lines.append(f"    .zero {START - SLOT - 16}")
    lines.append("    .long " + ",".join(map(str, case.words)))
    if case.bss:
        lines.append(".bss")
    lines.extend(
        [
            f"    .zero {16384 - START - 4 * len(case.words)}",
            '.section .note.GNU-stack,"",@progbits',
        ]
    )
    return "\n".join(lines) + "\n"


def build(root: Path, compiler: str, std: str, cases: tuple[Case, ...]) -> None:
    cpp = std == "c++17"
    with TemporaryDirectory() as temp:
        src = Path(temp)
        data.build(src, compiler, std)
        for name in ("client", "probe", "TAG_1.0", "TAG_2.0"):
            shutil.copy2(src / name, root / name)
        right = root / ("right.cpp" if cpp else "right.c")
        body = data.READER.replace("read_a", "read_b").replace("slot", "peer")
        right.write_text(
            'extern "C" {\n' + body + "}\n" if cpp else body, encoding="ascii"
        )
        flags = ["-fno-exceptions", "-fno-rtti"] if cpp else []
        subprocess.run(
            [
                compiler,
                "-std=" + std,
                "-O2",
                "-fPIC",
                "-fno-ident",
                "-fcf-protection=none",
                "-fno-unwind-tables",
                "-fno-asynchronous-unwind-tables",
                *flags,
                "-c",
                right,
                "-o",
                src / "right.o",
            ],
            check=True,
        )
        for case in cases:
            directory = root / case.name
            directory.mkdir()
            if case.name != "missingDependency":
                source = directory / "owner.s"
                source.write_text(assembly(case), encoding="ascii")
                obj = src / "owner.o"
                subprocess.run([compiler, "-c", source, "-o", obj], check=True)
                subprocess.run(
                    [
                        *graph.LINK,
                        "-shared",
                        "-soname",
                        SHARED,
                        "--version-script",
                        root / case.version,
                        "-o",
                        directory / SHARED,
                        obj,
                    ],
                    check=True,
                )
            if case == cases[0]:
                subprocess.run(
                    [
                        *graph.LINK,
                        "-shared",
                        "-soname",
                        RIGHT,
                        "--version-script",
                        root / "TAG_1.0",
                        "-o",
                        src / RIGHT,
                        src / "right.o",
                        directory / SHARED,
                    ],
                    check=True,
                )
            shutil.copy2(src / "baseline" / LEFT, directory / LEFT)
            shutil.copy2(src / RIGHT, directory / RIGHT)
    helper = root / "pair.c"
    helper.write_text(PROBE, encoding="ascii")
    cc = {"g++": "gcc", "clang++": "clang"}.get(compiler, compiler)
    subprocess.run(
        [cc, "-std=c17", "-O2", helper, "-o", root / "pair", "-ldl"], check=True
    )


def owner(path: Path, case: Case) -> dict[str, Any]:
    with path.open("rb") as stream:
        elf = ELFFile(stream)
        ro, rw = elf.iter_segments(type="PT_LOAD")
        dynsym = elf.get_section_by_name(".dynsym")
        versions = elf.get_section_by_name(".gnu.version")
        objects = {
            s.name: (s["st_value"], s["st_size"], versions.get_symbol(i)["ndx"])
            for i, s in enumerate(dynsym.iter_symbols())
            if s["st_shndx"] == 9 and s["st_info"]["type"] == "STT_OBJECT"
        }
        defs = [
            (v["vd_ndx"], a.name)
            for v, aux in elf.get_section_by_name(".gnu.version_d").iter_versions()
            for a in aux
        ]
        rela = [
            (r["r_offset"], r["r_info"], r["r_addend"])
            for r in elf.get_section_by_name(".rela.dyn").iter_relocations()
        ]
        targets = [SLOT, SLOT + 8]
        if (
            ro["p_flags"] != 4
            or rw["p_flags"] != 6
            or rw["p_vaddr"] != 0x1EC0
            or rw["p_offset"] != 0xEC0
            or rw["p_filesz"] != (0x1140 if case.bss else 0x2140)
            or rw["p_memsz"] != 0x2140
            or defs != [(1, SHARED), (2, case.version)]
            or objects
            != {s: (p, 8, 2) for s, p in zip(case.symbols, targets, strict=True)}
            or rela != [(p, 8, a) for p, a in zip(targets, case.addends, strict=True)]
        ):
            raise ValueError(
                f"{path}: inconsistent owner symbols, mappings or RELATIVE pair"
            )
        memory = rw.data() + bytes(rw["p_memsz"] - rw["p_filesz"])
        data_bytes = memory[START - rw["p_vaddr"] :]
        if data_bytes != b"".join(struct.pack("<I", x) for x in case.words).ljust(
            len(data_bytes), b"\0"
        ):
            raise ValueError(f"{path}: unexpected data or zero fill")
        values = [
            struct.unpack_from("<I", data_bytes, offset)[0] for offset in case.offsets
        ]
    return dict(
        sha256=graph.identity(path),
        objects=objects,
        version=case.version,
        rela=rela,
        values=values,
        bss=case.bss,
    )


def second_reader(path: Path, left: dict[str, Any]) -> dict[str, Any]:
    with path.open("rb") as stream:
        elf = ELFFile(stream)
        symbols = elf.get_section_by_name(".dynsym")
        [fn] = symbols.get_symbol_by_name("read_b")
        [r] = elf.get_section_by_name(".rela.dyn").iter_relocations()
        tags = list(elf.get_section_by_name(".dynamic").iter_tags())
        needs = [
            (v.name, a.name)
            for v, aux in elf.get_section_by_name(".gnu.version_r").iter_versions()
            for a in aux
        ]
        code = elf.get_section_by_name(".text").data()
        if (
            [t.needed for t in tags if t.entry.d_tag == "DT_NEEDED"] != [SHARED]
            or [t.soname for t in tags if t.entry.d_tag == "DT_SONAME"] != [RIGHT]
            or needs != [(SHARED, "TAG_1.0")]
            or fn["st_size"] != 13
            or fn["st_value"] != left["value"]
            or code.hex() != left["code"]
            or symbols.get_symbol(r["r_info_sym"]).name != "peer"
            or (r["r_offset"], r["r_info_type"], r["r_addend"])
            != (left["rela_target"], 6, 0)
        ):
            raise ValueError(f"{path}: inconsistent second reader")
        return dict(
            sha256=graph.identity(path),
            symbol="read_b",
            value=fn["st_value"],
            code=code.hex(),
            relocation="GLOB_DAT",
            slots={"peer": r["r_offset"]},
        )


def run_mode(root: Path, case: Case, mode: str) -> dict[str, Any]:
    result = subprocess.run(
        [root / "pair", mode, *map(str, case.addends)],
        env={"LC_ALL": "C", "LD_LIBRARY_PATH": str(root / case.name)},
        capture_output=True,
        timeout=5,
        check=False,
    )
    buf = result.stdout
    if result.returncode == 0 and len(buf) == 32:
        return dict(values=list(struct.unpack_from("<II", buf, 24)))
    if result.returncode != 128 + signal.SIGSEGV or len(buf) not in (56, 60):
        raise ValueError(
            f"{case.name}/{mode}: signal probe failed ({result.returncode})"
        )
    base, a, b = struct.unpack_from("<3Q", buf)
    signum, code, addr, pc = struct.unpack_from("<4Q", buf, len(buf) - 32)
    if signum != signal.SIGSEGV or code not in (1, 2):
        raise ValueError(f"{case.name}/{mode}: unexpected signal {signum} code {code}")
    second = len(buf) == 60
    return dict(
        signal="SIGSEGV",
        si_code="SEGV_MAPERR" if code == 1 else "SEGV_ACCERR",
        si_addr=addr - base,
        rip=pc - (b if second else a),
        reader="b" if second else "a",
        **({"first": struct.unpack_from("<I", buf, 24)[0]} if second else {}),
    )


def trace(path: Path, case: Case) -> dict[str, Any]:
    """Verify both independent version checks and the eager binding prefix."""
    content = path.read_text(encoding="utf-8")
    exe = "client" if path.name == "loader.log" else "probe"
    request = re.search(r"needed by (.+) \[0\]", content)
    if request is None:
        raise ValueError(f"{path}: missing initial loader request")
    app = Path(request[1])
    if app.name != exe:
        raise ValueError(f"{path}: wrong client path")
    paths = {str(app): "client"}
    for name in (LEFT, RIGHT, SHARED):
        paths[str(app.parent / case.name / name)] = name
    loads = re.findall(r"file=(\S+) \[0\];\s+generating link map", content)
    checks, order, bindings = [], [], []
    for line in content.splitlines():
        if m := re.search(
            r"checking for version `TAG_1\.0' in file (.+) \[0\] required by file (.+) \[0\]",
            line,
        ):
            checks.append([paths[m[2]], paths[m[1]]])
        elif m := re.search(r"relocation processing: (.+)", line):
            order.append(paths[m[1]])
        elif m := re.search(
            r"binding file (/.+) \[0\] to (.+) \[0\]: normal symbol `(.+)' \[TAG_1\.0\]",
            line,
        ):
            if paths[m[1]] != order[-1]:
                raise ValueError(f"{path}: unexpected requester")
            bindings.append([paths[m[1]], m[3], paths[m[2]]])
    needed = [["client", RIGHT], ["client", LEFT], [LEFT, SHARED], [RIGHT, SHARED]]
    all_bindings = [
        [RIGHT, "peer", SHARED],
        [LEFT, "slot", SHARED],
        ["client", "read_a", LEFT],
        ["client", "read_b", RIGHT],
    ]
    failures = re.findall(
        r"error: symbol lookup error: undefined symbol: (\w+), version TAG_1\.0",
        content,
    )
    version_misses = re.findall(
        r"error: version lookup error: version `TAG_1\.0' not found \(required by (.+?)\)",
        content,
    )
    missing = re.findall(
        r"error while loading shared libraries: (\S+): cannot open shared object file",
        content,
    )
    expected = None
    bound, processed = 4, 4
    if case.name == "missingDependency":
        expected, bound, processed = "dependency", 0, 0
    elif case.version != "TAG_1.0":
        expected, bound, processed = "version", 0, 0
    elif "peer" not in case.symbols:
        expected, bound, processed = "missingPeer", 0, 2
    elif "slot" not in case.symbols:
        expected, bound, processed = "missingSlot", 1, 3
    if (
        missing != ([SHARED] if expected == "dependency" else [])
        or [paths[p] for p in version_misses]
        != ([LEFT, RIGHT] if expected == "version" else [])
        or failures
        != {"missingPeer": ["peer"], "missingSlot": ["slot"]}.get(expected, [])
        or loads != ([LEFT, RIGHT] if missing else [LEFT, RIGHT, SHARED])
        or checks != ([] if missing else needed)
        or order != [SHARED, RIGHT, LEFT, "client"][:processed]
        or bindings != all_bindings[:bound]
    ):
        raise ValueError(f"{path}: unexpected loader events or first failure")
    return dict(
        loads=loads,
        version_checks=checks,
        relocation_order=order,
        bindings=bindings,
        failure=expected,
    )


def outcomes(
    case: Case, modes: dict[str, Any], values: list[int], status: int
) -> dict[str, Any]:
    events = {}
    for mode in MODES:
        denied = None
        if mode.endswith("Slot"):
            denied = (0, 7, SLOT)
        elif mode.endswith("Data"):
            for i, start in enumerate(case.addends):
                if start + 4 > BOUNDARY:
                    denied = (i, 10, max(start, BOUNDARY))
                    break
        observed = modes[mode]
        if denied is None:
            if observed != {"values": values}:
                raise ValueError(f"{case.name}/{mode}: unexpected return {observed}")
            events[mode] = dict(status="returned", values=values, exit=status)
        else:
            index, pc, addr = denied
            protected = mode.startswith("protect")
            reader = "ab"[index]
            prior = {"first": values[0]} if index else {}
            if observed != dict(
                signal="SIGSEGV",
                si_code="SEGV_ACCERR" if protected else "SEGV_MAPERR",
                reader=reader,
                rip=pc,
                si_addr=addr,
                **prior,
            ):
                raise ValueError(f"{case.name}/{mode}: unexpected fault {observed}")
            events[mode] = dict(
                status="fault",
                reader=reader,
                pc=pc,
                offset=addr,
                index=0 if pc == 7 else addr - case.addends[index],
                reason="protected" if protected else "unmapped",
                **prior,
            )
    return events


def observation(root: Path, case: Case, native: int, probe_exit: int) -> dict[str, Any]:
    directory = root / case.name
    files = {"client": data.facts(root / "client", data.Case(case.name))}
    files[LEFT] = data.facts(directory / LEFT, data.Case(case.name))
    files[RIGHT] = second_reader(directory / RIGHT, files[LEFT])
    if case.name != "missingDependency":
        files[SHARED] = owner(directory / SHARED, case)
    if {p.name for p in directory.glob("*.so.1")} != set(files) - {"client"}:
        raise ValueError(f"{directory}: unexpected shared libraries")
    events = trace(directory / "loader.log", case)
    if trace(directory / "probe.log", case) != events:
        raise ValueError(f"{directory}: probe and executable bound differently")
    raw = (directory / "probe.bin").read_bytes()
    modes = json.loads((directory / "modes.json").read_text(encoding="utf-8"))
    if events["failure"]:
        # Eager errors precede policy selection. No denied page is installed.
        if raw or modes or native <= 0 or probe_exit != native:
            raise ValueError(f"{directory}: expected failure before either read")
        expected = {mode: {"status": events["failure"]} for mode in MODES}
    else:
        values = list(struct.unpack("<II", raw))
        if (
            probe_exit
            or values != files[SHARED]["values"]
            or native != (16 * values[0] + values[1]) % 256
        ):
            raise ValueError(f"{directory}: unexpected registers or exit")
        expected = outcomes(case, modes, values, native)
    return dict(
        case=case.name,
        files=files,
        probe=graph.identity(root / "probe"),
        helper=graph.identity(root / "pair"),
        native_exit=native,
        probe_exit=probe_exit,
        **events,
        modes=modes,
        expected=expected,
    )


def recheck(root: Path, case: Case) -> dict[str, Any]:
    """Revalidate stored evidence without executing inputs or reading Lean results."""
    path = root / case.name / "receipt.json"
    saved = json.loads(path.read_text(encoding="utf-8"))
    checked = observation(root, case, saved["native_exit"], saved["probe_exit"])
    if saved != json.loads(json.dumps(checked)):
        raise ValueError(f"{path}: changed native observations or files")
    return saved


def inspect(
    root: Path, directory: Path, *, predict: bool = False
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            "lake",
            "env",
            "lean",
            "--run",
            "AliasInspect.lean",
            "--",
            *(["--predict"] if predict else []),
            root / "client",
            directory / LEFT,
            directory / RIGHT,
            directory / SHARED if (directory / SHARED).exists() else "-",
        ],
        cwd=Path(__file__).resolve().parents[1] / "lean",
        env={k: v for k, v in os.environ.items() if not k.startswith("LD_")},
        capture_output=True,
        text=True,
        check=False,
        timeout=90,
    )


def campaign(
    root: Path, cc: str, std: str, check_lean: bool, cases: tuple[Case, ...]
) -> list[dict[str, Any]]:
    if any(ch in str(root) for ch in ":;\n$"):
        raise ValueError("use a temporary path without loader separators or tokens")
    build(root, cc, std, cases)
    rows = []
    for case in cases:
        directory = root / case.name
        if (directory / SHARED).exists():
            owner(directory / SHARED, case)
        native = data.run(root / "client", directory)
        probe_exit = data.run(root / "probe", directory)
        modes = {} if probe_exit else {m: run_mode(root, case, m) for m in MODES}
        data.write_json(directory / "modes.json", modes)
        row = observation(root, case, native, probe_exit)
        if rows and any(
            row["files"][n] != rows[0]["files"][n] for n in ("client", LEFT, RIGHT)
        ):
            raise ValueError(f"{directory}: frozen host changed")
        data.write_json(directory / "receipt.json", row)
        data.write_json(directory / "expected.json", row["expected"])
        if check_lean:
            result = inspect(root, directory)
            if result.returncode or json.loads(result.stdout) != row["expected"]:
                raise ValueError(
                    f"{case.name}: expected {row['expected']}, got {result}"
                )
            (directory / "lean.json").write_text(result.stdout, encoding="utf-8")
        rows.append(row)
    report = dict(
        standard=std,
        compiler=subprocess.check_output([cc, "--version"], text=True).splitlines()[0],
        linker=subprocess.check_output(
            [graph.LINK[0], "--version"], text=True
        ).splitlines()[0],
        glibc=os.confstr("CS_GNU_LIBC_VERSION"),
        checked_lean=check_lean,
        cases=rows,
    )
    data.write_json(root / "receipt.json", report)
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--compiler", choices=("gcc", "clang"), default="gcc")
    parser.add_argument("--check-lean", action="store_true")
    parser.add_argument(
        "--edges", action="store_true", help="run the four odd-index crossings only"
    )
    args = parser.parse_args()
    cases = EDGES if args.edges else CASES
    cpp = "clang++" if args.compiler == "clang" else "g++"
    results = {}
    for std, cc in (("c17", args.compiler), ("c++17", cpp)):
        with TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            results[std] = campaign(root, cc, std, args.check_lean, cases)
            shutil.copytree(root, args.out / std, dirs_exist_ok=True)
    if results["c17"] != results["c++17"]:
        raise ValueError("C and C++ images or observations differ")
    print(
        f"{len(cases)} alias fixtures × {len(MODES)} predictions per language (C17 and C++17)"
    )


if __name__ == "__main__":
    main()
