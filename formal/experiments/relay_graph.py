# SPDX-License-Identifier: Apache-2.0
"""Run the needed_graph client with versioned DSO-to-DSO tail calls.

python -m formal.experiments.relay_graph --out /tmp/relay --compiler gcc
Use --check-lean after building RelayInspect.lean's imports. Separate
output directories keep GCC and Clang receipts independent.

Each executable stays fixed. Readers load one word. A relay instead jumps
to a PLT entry in its own object, preserving the caller's return address.
LD_DEBUG reports the loader's actual relocation order. A timeout for a
mutual tail call is a bounded observation, not a proof of nontermination.
"""

from __future__ import annotations

import argparse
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

from . import needed_graph as graph
from .needed_graph import SONAME, Dso

FORWARD = """
struct Pair { unsigned first; unsigned second; };
#ifdef __cplusplus
extern "C" {
#endif
extern unsigned CALLEE(const struct Pair *);
unsigned FUNCTION(const struct Pair *p) { return CALLEE(p); }
#ifdef __cplusplus
}
#endif
"""


@dataclass(frozen=True)
class Relay:
    function: str
    callee: str
    owner: str

    @property
    def needs(self) -> tuple[str]:
        return (self.owner,)


@dataclass(frozen=True)
class Case:
    name: str
    graph: dict[str, Dso | Relay]
    outcome: int | str
    failure: tuple[str, str] | None = None


BASIC = {
    "left": Relay("read_a", "inner_a", "shared"),
    "right": Relay("read_b", "inner_b", "leaf"),
    "shared": Dso("inner_a"),
    "leaf": Dso("inner_b", 4),
}
CHAIN = {
    "left": BASIC["left"],
    "right": Dso("read_b", 4),
    "shared": Relay("inner_a", "inner_b", "leaf"),
    "leaf": Dso("inner_b"),
}
UNUSED = {
    "left": Dso("read_a", needs=("shared",)),
    "right": Dso("read_b", 4),
    "shared": Relay("anchor", "inner_b", "leaf"),
    "leaf": Dso("inner_b"),
}
CASES = (
    Case("basic", BASIC, 123),
    Case("changed", dict(BASIC, shared=Dso("inner_a", 4)), 187),
    Case("chain", CHAIN, 123),
    Case(
        "missingSymbol",
        dict(BASIC, shared=Dso("anchor")),
        "symbol",
        ("left", "inner_a"),
    ),
    Case(
        "wrongVersion",
        dict(BASIC, leaf=Dso("inner_b", 4, version="TAG_2.0")),
        "version",
        ("right", "leaf"),
    ),
    Case(
        "missingDependency",
        {k: v for k, v in CHAIN.items() if k != "leaf"},
        "dependency",
        ("shared", "leaf"),
    ),
    Case("unused", UNUSED, 123),
    Case(
        "unusedFailure",
        dict(UNUSED, leaf=Dso("other")),
        "symbol",
        ("shared", "inner_b"),
    ),
    Case("unusedCycle", dict(UNUSED, leaf=Relay("inner_b", "anchor", "shared")), 123),
    Case("interpose", dict(BASIC, left=UNUSED["left"], shared=Dso("inner_b")), 119),
    Case(
        "cycleFirst",
        {
            "left": BASIC["left"],
            "right": Dso("read_b", 4),
            "shared": Relay("inner_a", "read_a", "left"),
        },
        "timeout",
    ),
    *(
        Case(
            "cycleSecond" + (str(off) if off else ""),
            {
                "left": Dso("read_a", off),
                "right": Relay("read_b", "inner_b", "shared"),
                "shared": Relay("inner_b", "read_b", "right"),
            },
            "timeout",
        )
        for off in range(5)
    ),
)


def build(root: Path, compiler: str, std: str) -> Path:
    root.mkdir(parents=True, exist_ok=True)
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
    if std == "c++17":
        flags += ["-fno-exceptions", "-fno-rtti"]
    for version in ("TAG_1.0", "TAG_2.0"):
        (root / version).write_text(version + " { global: *; };\n", encoding="ascii")
    objects: dict[str, Path] = {}

    def compile_one(spec: Dso | Relay) -> Path:
        if isinstance(spec, Relay):
            body = FORWARD.replace("CALLEE", spec.callee)
            suffix = spec.callee
        else:
            body = graph.READER.replace("OFFSET", str(spec.offset))
            suffix = str(spec.offset)
        key = f"{spec.function}_{suffix}"
        if key not in objects:
            source = root / (key + (".c" if std == "c17" else ".cpp"))
            source.write_text(body.replace("FUNCTION", spec.function), encoding="ascii")
            objects[key] = source.with_suffix(".o")
            subprocess.run([*flags, "-c", source, "-o", objects[key]], check=True)
        return objects[key]

    def link(path: Path, spec: Dso | Relay, deps: list[Path]) -> None:
        version = spec.version if isinstance(spec, Dso) else "TAG_1.0"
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
                compile_one(spec),
                *deps,
            ],
            check=True,
        )

    client = root / "client"
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        shutil.copy2(graph.build(work, compiler, std), client)
        # Link against a versioned stub even when the runtime edge closes
        # a cycle or the corresponding file or symbol will be absent.
        for case in CASES:
            directory = root / case.name
            directory.mkdir(exist_ok=True)
            for node, spec in case.graph.items():
                deps = [work / "link" / SONAME[child] for child in spec.needs]
                if isinstance(spec, Relay):
                    link(deps[0], Dso(spec.callee), [])
                link(directory / SONAME[node], spec, deps)
    return client


def facts(path: Path, spec: Relay | Dso | None = None) -> dict[str, Any]:
    """Decode the imports, GOT offsets and reader or tail-call instruction."""
    with path.open("rb") as stream:
        elf = ELFFile(stream)
        symbols = elf.get_section_by_name(".dynsym")
        relocations = [
            r
            for s in elf.iter_sections()
            if s["sh_type"] in ("SHT_REL", "SHT_RELA", "SHT_RELR")
            for r in s.iter_relocations()
        ]
        slots = {
            symbols.get_symbol(r["r_info_sym"]).name: r["r_offset"] for r in relocations
        }
        if spec is None:
            record = elf.get_section_by_name(".rodata").data()
            if record != struct.pack("<II", 7, 11):
                raise ValueError("unexpected client record")
            return dict(graph.check_elf(path, None), slots=slots, record=record.hex())
        tags = list(elf.get_section_by_name(".dynamic").iter_tags())
        needed = [t.needed for t in tags if t.entry.d_tag == "DT_NEEDED"]
        vers = elf.get_section_by_name(".gnu.version")
        defs = [
            (v["vd_ndx"], a.name)
            for v, aux in elf.get_section_by_name(".gnu.version_d").iter_versions()
            for a in aux
        ]
        version = spec.version if isinstance(spec, Dso) else "TAG_1.0"
        funcs = {
            s.name: (i, s)
            for i, s in enumerate(symbols.iter_symbols())
            if s["st_info"]["type"] == "STT_FUNC"
        }
        exported, sym = funcs[spec.function]
        if (
            elf["e_type"] != "ET_DYN"
            or needed != [SONAME[n] for n in spec.needs]
            or [t.soname for t in tags if t.entry.d_tag == "DT_SONAME"] != [path.name]
            or not any(t.entry.d_tag == "DT_FLAGS" and t.entry.d_val & 8 for t in tags)
            or defs != [(1, path.name), (2, version)]
            or vers.get_symbol(exported)["ndx"] != 2
            or any(
                s["st_info"]["bind"] != "STB_GLOBAL"
                or s["st_other"]["visibility"] != "STV_DEFAULT"
                for _, s in funcs.values()
            )
        ):
            raise ValueError(f"{path}: unexpected dynamic tags or symbols")
        section = elf.get_section(sym["st_shndx"])
        value = sym["st_value"]
        start = value - section["sh_addr"]
        code = section.data()[start : start + sym["st_size"]]
        info = dict(
            sha256=graph.identity(path),
            needed=needed,
            symbol=spec.function,
            version=version,
            value=value,
            code=code.hex(),
            slots=slots,
        )
        verneed = elf.get_section_by_name(".gnu.version_r")
        if isinstance(spec, Dso):
            expected = (
                bytes([0x8B, 0x47, spec.offset, 0xC3])
                if spec.offset
                else bytes.fromhex("8b07c3")
            )
            if code != expected or len(funcs) != 1 or relocations or verneed:
                raise ValueError(f"{path}: unexpected reader")
            return dict(info, offset=spec.offset)
        imported, callee = funcs[spec.callee]
        [rel] = relocations
        needs = [
            (v.name, a.name, a["vna_other"])
            for v, aux in verneed.iter_versions()
            for a in aux
        ]
        if (
            len(funcs) != 2
            or callee["st_shndx"] != "SHN_UNDEF"
            or vers.get_symbol(imported)["ndx"] != 3
            or needs != [(SONAME[spec.owner], "TAG_1.0", 3)]
            or (rel["r_info_type"], rel["r_info_sym"], rel["r_addend"])
            != (7, imported, 0)
            or len(code) != 5
            or code[0] != 0xE9
        ):
            raise ValueError(f"{path}: expected a versioned JMP_SLOT and tail jump")
        plt = elf.get_section_by_name(".plt")
        entry = value + 5 + struct.unpack_from("<i", code, 1)[0]
        if (
            entry != plt["sh_addr"] + 16
            or plt.data()[16:18] != b"\xff\x25"
            or entry + 6 + struct.unpack_from("<i", plt.data(), 18)[0]
            != slots[spec.callee]
        ):
            raise ValueError(f"{path}: PLT jump does not reach the correct GOT word")
        return dict(info, callee=spec.callee, plt=entry, versions=needs)


def execute(client: Path, directory: Path, case: Case) -> tuple[list[str], int | None]:
    """Bound suspected loops without treating a slow loader as a confirmed cycle."""
    try:
        run = subprocess.run(
            [client],
            env={
                "LC_ALL": "C",
                "LD_LIBRARY_PATH": str(directory),
                "LD_DEBUG": "files,versions,bindings,reloc",
            },
            capture_output=True,
            timeout=0.25 if case.outcome == "timeout" else 5,
            check=False,
        )
        stderr, code = run.stderr, run.returncode
    except subprocess.TimeoutExpired as exc:
        if case.outcome != "timeout":
            raise
        stderr, code = exc.stderr or b"", None
    (directory / "loader.log").write_bytes(stderr)
    if (case.failure and (code is None or code <= 0)) or (
        not case.failure
        and code != (None if case.outcome == "timeout" else case.outcome)
    ):
        raise ValueError(f"{directory}: unexpected native result {code}")
    return [
        re.sub(r"^\s*\d+:\s*", "", line) for line in stderr.decode().splitlines()
    ], code


def _loader_error(
    line: str, paths: dict[str, str], requests: list[tuple[str, str]]
) -> tuple[str, str, str] | None:
    if m := re.match(
        r".+: error while loading shared libraries: ([^:]+): cannot open shared object file",
        line,
    ):
        return "dependency", requests[-1][1], m[1]
    if m := re.match(
        r"(.+): error: version lookup error: version `TAG_1.0' not found \(required by (.+?\.so\.1)\)",
        line,
    ):
        return "version", paths[m[2]], paths[m[1]]
    if m := re.match(
        r"(.+): error: symbol lookup error: undefined symbol: (.+), version TAG_1.0",
        line,
    ):
        return "symbol", paths[m[1]], m[2]
    return None


def _check_requests(
    directory: Path,
    case: Case,
    files: dict[str, dict[str, Any]],
    maps: list[str],
    requests: list[tuple[str, str]],
    checks: list[tuple[str, str]],
) -> None:
    parents = {name: "client" for name in files["client"]["needed"]}
    for name in maps:
        for child in files[name]["needed"]:
            parents.setdefault(child, name)
    needed = [
        (name, dep)
        for name in ["client", *maps]
        for dep, _, _ in files[name].get("versions", [])
    ]
    if (
        requests != list(parents.items())
        or maps != [name for name in parents if name in files]
        or checks != ([] if case.outcome == "dependency" else needed)
    ):
        raise ValueError(f"{directory}: unexpected mapping or version requests")


def _check_relocations(
    directory: Path,
    case: Case,
    files: dict[str, dict[str, Any]],
    processing: list[str],
    patches: list[list[Any]],
    failures: list[tuple[str, str, str]],
) -> None:
    expected = []
    if case.failure:
        owner, key = case.failure
        expected = [(case.outcome, SONAME[owner], SONAME.get(key, key))]
    if failures != expected:
        raise ValueError(f"{directory}: unexpected loader failures {failures}")
    # Preserve the observed order, even for a partial plan on symbol failure.
    imports = [(name, sym) for name in processing for sym in files[name]["slots"]]
    if case.outcome == "symbol" and imports.pop() != failures[0][1:]:
        raise ValueError(f"{directory}: failure not at the next import")
    if imports != [(p[0], p[1]) for p in patches] or (
        not failures
        and (sorted(processing) != sorted(files) or processing[-1] != "client")
    ):
        raise ValueError(f"{directory}: incomplete binding trace")


def loader_trace(
    client: Path,
    directory: Path,
    case: Case,
    files: dict[str, dict[str, Any]],
    lines: list[str],
) -> dict[str, Any]:
    paths = {str(directory / name): name for name in files}
    paths[str(client)] = "client"
    maps, requests, checks, processing, patches = [], [], [], [], []
    failures = []
    for line in lines:
        if m := re.fullmatch(r"file=(.+) \[0\];\s+generating link map", line):
            maps.append(m[1])
        elif m := re.fullmatch(r"file=(.+) \[0\];\s+needed by (.+) \[0\]", line):
            requests.append((m[1], paths[m[2]]))
        elif m := re.fullmatch(
            r"checking for version `TAG_1.0' in file (.+) \[0\] required by file (.+) \[0\]",
            line,
        ):
            checks.append((paths[m[2]], paths[m[1]]))
        elif line.startswith("relocation processing: "):
            processing.append(paths[line.removeprefix("relocation processing: ")])
        elif m := re.fullmatch(
            r"binding file (/.+) \[0\] to (.+) \[0\]: normal symbol `(.+)' \[TAG_1.0\]",
            line,
        ):
            requester, provider, symbol = paths[m[1]], paths[m[2]], m[3]
            target = files[provider]
            if requester != processing[-1] or (target["symbol"], target["version"]) != (
                symbol,
                "TAG_1.0",
            ):
                raise ValueError(f"{directory}: unexpected binding {line}")
            patches.append(
                [
                    requester,
                    symbol,
                    provider,
                    files[requester]["slots"][symbol],
                    target["value"],
                ]
            )
        elif failure := _loader_error(line, paths, requests):
            failures.append(failure)
    _check_requests(directory, case, files, maps, requests, checks)
    _check_relocations(directory, case, files, processing, patches, failures)
    return dict(
        requests=requests,
        load_order=maps,
        version_checks=checks,
        relocation_order=processing,
        patches=patches,
        failure=failures[0] if failures else None,
    )


def expected_lean(
    files: dict[str, dict[str, Any]], trace: dict[str, Any], native: int | None
) -> dict[str, Any]:
    """Follow actual bindings and checked leaf bytes, independently of Lean."""
    patches = trace["patches"]
    if trace["failure"]:
        status, requester, key = trace["failure"]
        failed = key if status == "dependency" else [requester, key, "TAG_1.0"]
        return dict(status=status, failed=failed, patches=patches, values=[], exit=None)
    resolved = {(owner, symbol): target for owner, symbol, target, _, _ in patches}
    record = bytes.fromhex(files["client"]["record"])
    values = []
    for name, cycle in (("read_a", "cycleFirst"), ("read_b", "cycleSecond")):
        node = resolved["client", name]
        seen = set()
        while "callee" in files[node]:
            if node in seen:
                if native is not None:
                    raise ValueError("cycle in bindings but process exited")
                return dict(
                    status=cycle, failed=None, patches=patches, values=values, exit=None
                )
            seen.add(node)
            node = resolved[node, files[node]["callee"]]
        values.append(struct.unpack_from("<I", record, files[node]["offset"])[0])
    if native != ((values[0] << 4) + values[1]) & 255:
        raise ValueError(f"observed exit {native} inconsistent with {values}")
    return dict(
        status="returned", failed=None, patches=patches, values=values, exit=native
    )


def replay(client: Path, case: Case, check_lean: bool) -> dict[str, Any]:
    directory = client.parent / case.name
    files = {
        SONAME[n]: facts(directory / SONAME[n], spec) for n, spec in case.graph.items()
    }
    if set(files) != {p.name for p in directory.glob("*.so.1")}:
        raise ValueError(f"{directory}: unexpected DSO")
    files["client"] = facts(client)
    lines, native = execute(client, directory, case)
    trace = loader_trace(client, directory, case, files, lines)
    expected = expected_lean(files, trace, native)
    # The observed prefix constrains the relocation schedule. Append any
    # existing, unprocessed libraries in map order after a loader failure.
    order = list(
        dict.fromkeys(
            n for n in trace["relocation_order"] + trace["load_order"] if n != "client"
        )
    )
    (directory / "expected.json").write_text(
        json.dumps(expected, indent=2) + "\n", encoding="utf-8"
    )
    if check_lean:
        run = subprocess.run(
            [
                "lake",
                "env",
                "lean",
                "--run",
                "RelayInspect.lean",
                "--",
                client,
                *(directory / n for n in order),
            ],
            cwd=Path(__file__).resolve().parents[1] / "lean",
            text=True,
            stdout=subprocess.PIPE,
            check=True,
            timeout=90,
        )
        (directory / "lean.json").write_text(run.stdout, encoding="utf-8")
        if json.loads(run.stdout) != expected:
            raise ValueError(f"{directory}: expected {expected}, got {run.stdout}")
    for name, info in files.items():
        if (
            graph.identity(client if name == "client" else directory / name)
            != info["sha256"]
        ):
            raise ValueError(f"{name} changed during replay")
    receipt = dict(
        case=case.name,
        files=files,
        native_exit=native,
        timed_out=native is None,
        **trace,
        lean_order=order,
        expected=expected,
        checked_lean=check_lean,
    )
    (directory / "receipt.json").write_text(
        json.dumps(receipt, indent=2) + "\n", encoding="utf-8"
    )
    return receipt


def campaign(
    root: Path, compiler: str, std: str, check_lean: bool
) -> list[dict[str, Any]]:
    client = build(root, compiler, std)
    original = graph.identity(client)
    rows = [replay(client, c, check_lean) for c in CASES]
    if any(row["files"]["client"]["sha256"] != original for row in rows):
        raise ValueError("client changed between runs")
    report = dict(
        standard=std,
        compiler=subprocess.check_output(
            [compiler, "--version"], text=True
        ).splitlines()[0],
        linker=subprocess.check_output(
            [graph.LINK[0], "--version"], text=True
        ).splitlines()[0],
        glibc=os.confstr("CS_GNU_LIBC_VERSION"),
        cases=rows,
    )
    (root / "receipt.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--compiler", choices=("gcc", "clang"), default="gcc")
    parser.add_argument(
        "--check-lean",
        action="store_true",
        help="compare every graph with RelayInspect.lean",
    )
    args = parser.parse_args()
    root = args.out.resolve()
    if any(ch in str(root) for ch in ":;\n$"):
        raise ValueError("use a loader path without separators or expansion tokens")
    cpp = "clang++" if args.compiler == "clang" else "g++"
    c = campaign(root / "c17", args.compiler, "c17", args.check_lean)
    if c != campaign(root / "c++17", cpp, "c++17", args.check_lean):
        raise ValueError("C and C++ images or observations differ")
    print(
        f"All {len(c)} relay graphs matched in C17 and C++17"
        + (" with Lean" if args.check_lean else "")
    )


if __name__ == "__main__":
    main()
