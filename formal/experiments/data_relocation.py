# SPDX-License-Identifier: Apache-2.0
"""Observe a versioned GOT data access across three GNU ld shared objects.

python -B -m formal.experiments.data_relocation --out /tmp/data --compiler gcc

The original needed_graph client is fixed. A second fixed probe exposes
both full register values. Only the data owner changes between cases.
For two valid RELA controls the on-disk pointer and the explicit addend
disagree. Malformed negative controls are temporary data for Lean alone.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import shutil
import struct
import subprocess
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from elftools.elf.elffile import ELFFile

from . import needed_graph as graph, needed_windows, relay_graph

LEFT, RIGHT, SHARED = (graph.SONAME[k] for k in ("left", "right", "shared"))
READER = """
struct Pair { unsigned first; unsigned second; };
extern unsigned *slot;
unsigned read_a(const struct Pair *p) { return *slot; }
"""
FAILURES = {
    "missingDependency": ("dependency", ("left", "shared")),
    "missingSymbol": ("symbol", ("left", "slot")),
    "wrongVersion": ("version", ("left", "shared")),
}


@dataclass(frozen=True)
class Case:
    name: str
    words: tuple[int, int] = (7, 11)
    index: int = 0
    initial: int | None = None
    symbol: str = "slot"
    version: str = "TAG_1.0"


CASES = (
    Case("baseline"),
    Case("changedPointer", index=1),
    Case("initialOnly", initial=1),
    Case("addendOnly", index=1, initial=0),
    Case("changedPointee", (13, 11)),
    Case("unusedCell", (7, 19)),
    Case("collision", (263, 11)),
    Case("highWord", (0xFEDCBA07, 11)),
    Case("sameValue", (7, 7), index=1),
    Case("byteTwo", (7 + 2**16, 11)),
    Case("byteThree", (7 + 2**24, 11)),
    Case("missingDependency"),
    Case("missingSymbol", symbol="other"),
    Case("wrongVersion", version="TAG_2.0"),
)


def build(root: Path, compiler: str, std: str) -> None:
    root.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as temp:
        frozen = Path(temp)
        needed_windows.build(frozen, compiler, std)
        for filename in ("client", "probe", "probe.s"):
            shutil.copy2(frozen / filename, root / filename)
    for version in ("TAG_1.0", "TAG_2.0"):
        (root / version).write_text(version + " { global: *; };\n", encoding="ascii")
    flags = [
        compiler,
        "-std=" + std,
        "-O2",
        "-fPIC",
        "-fno-ident",
        "-fcf-protection=none",
        "-fno-unwind-tables",
        "-fno-asynchronous-unwind-tables",
    ]
    cpp = std == "c++17"
    if cpp:
        flags.extend(["-fno-exceptions", "-fno-rtti"])

    def library(
        path: Path, source: str, version: str = "TAG_1.0", deps: tuple[Path, ...] = ()
    ) -> None:
        src = path.parent / (path.name.split(".")[0] + (".cpp" if cpp else ".c"))
        src.write_text(
            'extern "C" {\n' + source + "\n}\n" if cpp else source + "\n",
            encoding="ascii",
        )
        obj = src.with_suffix(".o")
        subprocess.run([*flags, "-c", src, "-o", obj], check=True)
        subprocess.run(
            [
                *graph.LINK,
                "-shared",
                "-soname",
                path.name,
                "--version-script",
                root / version,
                "-o",
                path,
                obj,
                *deps,
            ],
            check=True,
        )

    baseline = root / "baseline"
    for case in CASES:
        directory = root / case.name
        directory.mkdir(exist_ok=True)
        if case.name != "missingDependency":
            x, y = case.words
            source = f"static unsigned data[2] = {{{x}u, {y}u}};\nunsigned *{case.symbol} = &data[{case.index}];"
            path = directory / SHARED
            library(path, source, case.version)
            if case.initial is not None:
                # The RELA entry is untouched. Copy just the file word
                # from the compiler-built opposite pointer configuration.
                donor = (
                    root / ("changedPointer" if case.initial else "baseline") / SHARED
                )
                raw = path.read_bytes()
                other = donor.read_bytes()
                elf = ELFFile(io.BytesIO(raw))
                data_off = elf.get_section_by_name(".data")["sh_offset"] + 8
                addend_off = elf.get_section_by_name(".rela.dyn")["sh_offset"] + 16
                if {
                    i for i, (a, b) in enumerate(zip(raw, other, strict=True)) if a != b
                } != {data_off, addend_off}:
                    raise ValueError(
                        "compiler-built images differ outside the two pointer words"
                    )
                path.write_bytes(
                    raw[:data_off]
                    + other[data_off : data_off + 8]
                    + raw[data_off + 8 :]
                )
        if directory == baseline:
            library(directory / LEFT, READER, deps=(directory / SHARED,))
            library(
                directory / RIGHT,
                graph.READER.replace("FUNCTION", "read_b").replace("OFFSET", "4"),
            )
        else:
            for name in (LEFT, RIGHT):
                shutil.copy2(baseline / name, directory / name)


def facts(path: Path, case: Case) -> dict[str, Any]:
    """Check RELATIVE and GLOB_DAT against ELF rows, code and data bytes."""
    if path.name in ("client", "probe"):
        return relay_graph.facts(path)
    if path.name == RIGHT:
        return relay_graph.facts(path, graph.Dso("read_b", 4))
    reader = path.name == LEFT
    version = "TAG_1.0" if reader else case.version
    with path.open("rb") as stream:
        elf = ELFFile(stream)
        dyn = list(elf.get_section_by_name(".dynamic").iter_tags())
        tags = {t.entry.d_tag: t.entry.d_val for t in dyn}
        needed = [t.needed for t in dyn if t.entry.d_tag == "DT_NEEDED"]
        ver = elf.get_section_by_name(".gnu.version")
        defs = [
            (v["vd_ndx"], a.name)
            for v, aux in elf.get_section_by_name(".gnu.version_d").iter_versions()
            for a in aux
        ]
        [rela] = [
            s
            for s in elf.iter_sections()
            if s["sh_type"] in ("SHT_REL", "SHT_RELA", "SHT_RELR")
        ]
        [r] = rela.iter_relocations()
        symbols = {
            s.name: (i, s)
            for i, s in enumerate(elf.get_section_by_name(".dynsym").iter_symbols())
            if i
        }
        if (
            elf["e_type"] != "ET_DYN"
            or elf["e_machine"] != "EM_X86_64"
            or needed != ([SHARED] if reader else [])
            or [t.soname for t in dyn if t.entry.d_tag == "DT_SONAME"] != [path.name]
            or not tags["DT_FLAGS"] & 8
            or defs != [(1, path.name), (2, version)]
            or rela.name != ".rela.dyn"
            or tags["DT_RELA"] != rela["sh_addr"]
            or tags["DT_RELASZ"] != 24
            or tags["DT_RELAENT"] != 24
        ):
            raise ValueError(f"{path}: invalid DSO tags or versions")

        def symbol(name: str, kind: str, size: int, undefined: bool = False) -> Any:
            i, s = symbols[name]
            if (
                s["st_info"]["bind"],
                s["st_info"]["type"],
                s["st_other"]["visibility"],
                s["st_size"],
                s["st_shndx"] == "SHN_UNDEF",
                ver.get_symbol(i)["ndx"],
            ) != (
                "STB_GLOBAL",
                kind,
                "STV_DEFAULT",
                size,
                undefined,
                3 if undefined else 2,
            ):
                raise ValueError(f"{path}: unexpected symbol {name}")
            return s

        target, addend = r["r_offset"], r["r_addend"]
        info = dict(
            sha256=graph.identity(path),
            needed=needed,
            version=version,
            rela_target=target,
            addend=addend,
            slots={},
        )
        if reader:
            symbol("slot", "STT_OBJECT", 0, True)
            fn = symbol("read_a", "STT_FUNC", 13)
            requirements = [
                (v.name, a.name, a["vna_other"])
                for v, aux in elf.get_section_by_name(".gnu.version_r").iter_versions()
                for a in aux
            ]
            got = elf.get_section_by_name(".got")
            text = elf.get_section(fn["st_shndx"])
            code = text.data()
            pc = fn["st_value"]
            if (
                set(symbols) != {"slot", "read_a", version}
                or requirements != [(SHARED, version, 3)]
                or (r["r_info_type"], r["r_info_sym"], addend)
                != (6, symbols["slot"][0], 0)
                or target != got["sh_addr"] + 24
                or got.data()[24:] != bytes(8)
                or text["sh_addr"] != pc
                or code[:3] != bytes.fromhex("488b05")
                or code[7:] != bytes.fromhex("488b008b00c3")
                or pc + 7 + struct.unpack_from("<i", code, 3)[0] != target
            ):
                raise ValueError(f"{path}: unexpected GOT load or GLOB_DAT")
            return dict(
                info,
                symbol="read_a",
                value=pc,
                code=code.hex(),
                versions=requirements,
                slots={"slot": target},
                relocation="GLOB_DAT",
            )
        exported = symbol(case.symbol, "STT_OBJECT", 8)
        data = elf.get_section_by_name(".data")
        base = data["sh_addr"]
        x, y, initial = struct.unpack("<IIQ", data.data())
        index = case.index if case.initial is None else case.initial
        if (
            set(symbols) != {case.symbol, version}
            or (r["r_info_type"], r["r_info_sym"], tags["DT_RELACOUNT"]) != (8, 0, 1)
            or target != exported["st_value"]
            or target != base + 8
            or (x, y) != case.words
            or addend != base + 4 * case.index
            or initial != base + 4 * index
        ):
            raise ValueError(f"{path}: inconsistent RELATIVE or object layout")
        return dict(
            info,
            symbol=case.symbol,
            value=target,
            relocation="RELATIVE",
            initial=initial,
            words=[x, y],
            data=base,
            word=struct.unpack_from("<I", data.data(), addend - base)[0],
        )


def run(exe: Path, directory: Path) -> int:
    result = subprocess.run(
        [exe],
        env={
            "LC_ALL": "C",
            "LD_LIBRARY_PATH": str(directory),
            "LD_DEBUG": "files,versions,bindings,reloc",
        },
        capture_output=True,
        check=False,
        timeout=5,
    )
    if exe.name == "probe":
        (directory / "probe.bin").write_bytes(result.stdout)
    elif result.stdout:
        raise ValueError("unexpected client output")
    (directory / ("probe.log" if exe.name == "probe" else "loader.log")).write_bytes(
        result.stderr
    )
    return result.returncode


def trace(path: Path, case: Case, files: dict[str, Any]) -> dict[str, Any]:
    """Join LD_DEBUG symbol bindings with their requesting ELF slots."""
    lines = [
        re.sub(r"^\s*\d+:\s*", "", line)
        for line in path.read_text(encoding="utf-8").splitlines()
    ]
    exe = next(
        Path(m[1])
        for line in lines
        if (
            m := re.fullmatch(
                r"file=.+ \[0\];\s+needed by (.+/(?:client|probe)) \[0\]", line
            )
        )
    )
    if exe.name != ("client" if path.name == "loader.log" else "probe"):
        raise ValueError(f"{path}: wrong requesting executable")
    outcome, failure = FAILURES.get(case.name, ("returned", None))
    profile = relay_graph.Case(case.name, {}, outcome, failure)
    return relay_graph.loader_trace(exe, exe.parent / case.name, profile, files, lines)


def inventory(root: Path, case: Case) -> dict[str, Any]:
    directory = root / case.name
    names = [LEFT, RIGHT] if case.name == "missingDependency" else [LEFT, RIGHT, SHARED]
    if {p.name for p in directory.glob("*.so.1")} != set(names):
        raise ValueError(f"{directory}: unexpected DSO inventory")
    return {
        "client": facts(root / "client", case),
        **{n: facts(directory / n, case) for n in names},
    }


def observation(root: Path, case: Case, native: int, probe_exit: int) -> dict[str, Any]:
    files = inventory(root, case)
    probe = facts(root / "probe", case)
    directory = root / case.name
    events = trace(directory / "loader.log", case, files)
    if trace(directory / "probe.log", case, {**files, "client": probe}) != events:
        raise ValueError(f"{directory}: client and probe bound differently")
    raw = (directory / "probe.bin").read_bytes()
    if events["failure"]:
        stage, requester, key = events["failure"]
        if native <= 0 or probe_exit <= 0 or raw or events["patches"]:
            raise ValueError(f"{directory}: expected eager lookup failure")
        failed = key if stage == "dependency" else [requester, key, "TAG_1.0"]
        expected = dict(status=stage, failed=failed, values=[], exit=None)
    else:
        # The pointer word is overwritten by the RELATIVE relocation. No
        # loader binding line exists for this symbol-free relocation.
        owner = files[SHARED]
        values = list(struct.unpack("<II", raw))
        if (
            probe_exit
            or values != [owner["word"], 11]
            or native != (16 * values[0] + values[1]) % 256
            or [p[:3] for p in events["patches"]]
            != [
                [LEFT, "slot", SHARED],
                ["client", "read_a", LEFT],
                ["client", "read_b", RIGHT],
            ]
        ):
            raise ValueError(f"{directory}: unexpected values, exit or bindings")
        expected = dict(status="returned", failed=None, values=values, exit=native)
    return dict(
        case=case.name,
        files=files,
        probe=probe,
        native_exit=native,
        probe_exit=probe_exit,
        **events,
        expected=expected,
    )


def recheck(root: Path, case: Case) -> dict[str, Any]:
    """Rebuild the receipt from recorded native evidence, without executing inputs."""
    directory = root / case.name
    saved = json.loads((directory / "receipt.json").read_text(encoding="utf-8"))
    checked = observation(root, case, saved["native_exit"], saved["probe_exit"])
    if saved != json.loads(json.dumps(checked)):
        raise ValueError(f"{directory}: changed files or native receipt")
    return saved


def inspect(client: Path, directory: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            "lake",
            "env",
            "lean",
            "--run",
            "DataInspect.lean",
            "--",
            client,
            *(
                directory / name
                for name in (LEFT, RIGHT, SHARED)
                if (directory / name).exists()
            ),
        ],
        cwd=Path(__file__).resolve().parents[1] / "lean",
        env={k: v for k, v in os.environ.items() if not k.startswith("LD_")},
        capture_output=True,
        text=True,
        check=False,
        timeout=90,
    )


def controls(root: Path) -> None:
    """Only Lean reads the malformed files. Never launch the client here."""
    rows = []
    with TemporaryDirectory() as temp:
        data = Path(temp)
        for name in (LEFT, RIGHT, SHARED):
            (data / name).write_bytes((root / "baseline" / name).read_bytes())
            (data / name).chmod(0o600)
        for test, name, section, offset, delta in (
            ("glob_dat_type", LEFT, ".rela.dyn", 8, 1),
            ("load_from_wrong_slot", LEFT, ".text", 3, -8),
            ("second_load", LEFT, ".text", 8, 1),
            ("relative_type", SHARED, ".rela.dyn", 8, 1),
            ("relative_target", SHARED, ".rela.dyn", 0, -8),
            ("unmapped_addend", SHARED, ".rela.dyn", 16, 16),
        ):
            path = data / name
            source = path.read_bytes()
            raw = bytearray(source)
            block = ELFFile(io.BytesIO(source)).get_section_by_name(section)
            pos = block["sh_offset"] + offset
            raw[pos] += delta
            try:
                path.write_bytes(raw)
                result = inspect(root / "client", data)
            finally:
                path.write_bytes(source)
            if (
                result.returncode != 1
                or result.stdout
                or not result.stderr.startswith("unsupported")
            ):
                raise ValueError(f"{test}: expected unsupported, got {result}")
            rows.append(
                dict(
                    test=test,
                    file=name,
                    offset=pos,
                    before=source[pos],
                    after=raw[pos],
                    stderr=result.stderr.strip(),
                )
            )
    write_json(root / "controls.json", rows)


def write_json(path: Path, value: Any) -> None:
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


def campaign(
    root: Path, compiler: str, std: str, check_lean: bool
) -> list[dict[str, Any]]:
    build(root, compiler, std)
    rows = []
    for case in CASES:
        directory = root / case.name
        before = inventory(root, case)
        client, probe = root / "client", root / "probe"
        probe_before = facts(probe, case)
        row = observation(root, case, run(client, directory), run(probe, directory))
        if row["files"] != before or row["probe"] != probe_before:
            raise ValueError(f"{directory}: inputs changed during native replay")
        if rows and (
            row["probe"] != rows[0]["probe"]
            or any(
                row["files"][n] != rows[0]["files"][n] for n in ("client", LEFT, RIGHT)
            )
        ):
            raise ValueError(f"{directory}: the frozen client, probe or reader changed")
        write_json(directory / "receipt.json", row)
        write_json(directory / "expected.json", row["expected"])
        if check_lean:
            result = inspect(client, directory)
            if result.returncode or json.loads(result.stdout) != row["expected"]:
                raise ValueError(
                    f"{directory}: Lean disagrees with {row['expected']}: {result}"
                )
            (directory / "lean.json").write_text(result.stdout, encoding="utf-8")
        rows.append(row)
    if check_lean:
        controls(root)
    report = dict(
        standard=std,
        compiler=subprocess.check_output(
            [compiler, "--version"], text=True
        ).splitlines()[0],
        linker=subprocess.check_output(
            [graph.LINK[0], "--version"], text=True
        ).splitlines()[0],
        glibc=os.confstr("CS_GNU_LIBC_VERSION"),
        checked_lean=check_lean,
        cases=rows,
    )
    write_json(root / "receipt.json", report)
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--compiler", choices=("gcc", "clang"), default="gcc")
    parser.add_argument("--check-lean", action="store_true")
    args = parser.parse_args()
    root = args.out.resolve()
    if any(ch in str(root) for ch in ":;\n$"):
        raise ValueError("use a loader path without separators or expansion tokens")
    cpp = "clang++" if args.compiler == "clang" else "g++"
    c = campaign(root / "c17", args.compiler, "c17", args.check_lean)
    if c != campaign(root / "c++17", cpp, "c++17", args.check_lean):
        raise ValueError("C and C++ images or observations differ")
    print(
        f"All {len(c)} data relocations matched in C17 and C++17"
        + (" with Lean" if args.check_lean else "")
    )


if __name__ == "__main__":
    main()
