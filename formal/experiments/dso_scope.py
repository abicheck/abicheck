# SPDX-License-Identifier: Apache-2.0
"""Check glibc directory selection and interposition for one versioned import.

python -m formal.experiments.dso_scope --out /workspace/Scope-Proof/images

After building AbiLean.DsoScope, add --check-lean to run DsoScopeInspect.lean
on the same files, search order and global scope for every native case.

Each compiler builds one frozen client and five providers with dso_replacement.
Only the client subprocess receives the library path and optional preloads.
The directory prefix chooses the file subject to the TAG_1.0 requirement.
The ordered preload scope may then satisfy read_tag@TAG_1.0 independently.
Receipts keep the selected file, binding destination, exit and raw trace.
The experiment checks these exact layouts and this host's glibc. It does
not disable default loader search paths or infer arbitrary deployment scopes.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from formal.experiments import dso_replacement as dso


@dataclass(frozen=True)
class Case:
    name: str
    paths: tuple[str, ...]
    preloads: tuple[str, ...]
    selected: str
    winner: str | None
    outcome: int | str


# Filename search stops at the first libtag.so.1. A version or symbol
# failure does not cause another directory to be searched for that DSO.
SEARCH = (
    Case("searchOld", ("old", "changed"), (), "old", "old", 7),
    Case("searchChanged", ("changed", "old"), (), "changed", "changed", 11),
    Case("skipDecoy", ("empty", "decoy", "old"), (), "old", "old", 7),
    Case(
        "noVersionFallback",
        ("wrongVersion", "old"),
        (),
        "wrongVersion",
        None,
        "version",
    ),
    Case("noSymbolFallback", ("missing", "old"), (), "missing", None, "symbol"),
)
# An earlier export may rescue a missing symbol but cannot discharge a
# version obligation on another object. Reverse two valid candidates to
# isolate order from changes in the executable, objects or selected file.
GLOBAL = (
    Case("preempt", ("old",), ("altChanged",), "old", "altChanged", 11),
    Case(
        "admissionFirst",
        ("wrongVersion",),
        ("altChanged",),
        "wrongVersion",
        None,
        "version",
    ),
    Case("rescue", ("missing",), ("altChanged",), "missing", "altChanged", 11),
    Case("skipVersion", ("changed",), ("altWrongVersion",), "changed", "changed", 11),
    Case("skipName", ("changed",), ("altMissing",), "changed", "changed", 11),
    Case(
        "altFirst", ("missing",), ("altChanged", "auxOld"), "missing", "altChanged", 11
    ),
    Case("auxFirst", ("missing",), ("auxOld", "altChanged"), "missing", "auxOld", 7),
    Case(
        "skipBoth",
        ("changed",),
        ("altWrongVersion", "auxMissing"),
        "changed",
        "changed",
        11,
    ),
)
ALIASES = {
    "altChanged": ("changed", "libalt.so.1"),
    "altWrongVersion": ("wrongVersion", "libalt.so.1"),
    "altMissing": ("missing", "libalt.so.1"),
    "auxMissing": ("missing", "libaux.so.1"),
    "auxOld": ("old", "libaux.so.1"),
}


def renamed(raw: bytes, soname: str) -> bytes:
    """Change just the three letters 'tag' in the dynamic string table."""
    if raw.index(dso.SONAME.encode() + b"\0") != 249 or len(soname) != len(dso.SONAME):
        raise ValueError("unexpected dynamic string table")
    data = raw[:249] + soname.encode() + raw[260:]
    if data[:252] != raw[:252] or data[255:] != raw[255:]:
        raise ValueError("edit outside SONAME")
    return data


def fixtures(root: Path, compiler: str, std: str) -> dict[str, Path]:
    files = dso.collect(root, compiler, std)
    lean = Path(dso.__file__).parents[1] / "lean/AbiLean/DsoImages.lean"
    if dso.export(files) != lean.read_text(encoding="utf-8"):
        raise ValueError("compiled bytes differ from the Lean fixtures")
    paths = {key: root / key / dso.SONAME for key in files}
    paths["client"] = root / "client"
    for name, (source, soname) in ALIASES.items():
        lib = root / name / soname
        lib.parent.mkdir(exist_ok=True)
        paths[name] = lib
        files[name] = renamed(files[source], soname)
        lib.write_bytes(files[name])
    (root / "empty").mkdir(exist_ok=True)
    (root / "decoy").mkdir(exist_ok=True)
    paths["decoy"] = root / "decoy" / "libalt.so.1"
    files["decoy"] = files["altChanged"]
    paths["decoy"].write_bytes(files["decoy"])
    if any((root / "empty").iterdir()) or set(paths["decoy"].parent.iterdir()) != {
        paths["decoy"]
    }:
        raise ValueError("expected an empty directory and one differently named decoy")
    if any(paths[key].read_bytes() != data for key, data in files.items()):
        raise ValueError("stored images differ from generated images")
    return paths


def replay(root: Path, paths: dict[str, Path], case: Case) -> dict[str, object]:
    client = paths["client"]
    selected = paths[case.selected]
    env = {
        "LC_ALL": "C",
        "LD_LIBRARY_PATH": ":".join(str(root / d) for d in case.paths),
        "LD_DEBUG": "files,versions,bindings",
    }
    if case.preloads:
        env["LD_PRELOAD"] = ":".join(str(paths[k]) for k in case.preloads)
    run = subprocess.run(
        [client], env=env, check=False, text=True, capture_output=True, timeout=5
    )
    log = root / "traces" / f"{case.name}.log"
    log.write_text(run.stderr, encoding="utf-8")
    lines = [re.sub(r"^\s*\d+:\s*", "", s) for s in run.stderr.splitlines()]
    # An ignored preload can mimic a successful skip. Require an actual
    # link map for every named preload, in order, before the dependency.
    maps = [
        match[1]
        for line in lines
        if (match := re.fullmatch(r"file=(.+) \[0\];\s+generating link map", line))
    ]
    if maps != [*(str(paths[k]) for k in case.preloads), dso.SONAME]:
        raise ValueError(f"unexpected link maps in {log}: {maps}")
    checks = [s for s in lines if "checking for version `TAG_1.0'" in s]
    bindings = [
        s
        for s in lines
        if s.startswith(f"binding file {client} [0] to ") and "`read_tag'" in s
    ]
    evidence = f"checking for version `TAG_1.0' in file {selected} [0] required by file {client} [0]"
    if checks != [evidence] or "cannot be preloaded" in run.stderr:
        raise ValueError(f"unexpected version check or preload failure in {log}")
    if case.winner:
        expected = f"binding file {client} [0] to {paths[case.winner]} [0]: normal symbol `read_tag' [TAG_1.0]"
        success = bindings == [expected] and run.returncode == case.outcome
    else:
        expected = (
            f"{selected}: error: version lookup error: version `TAG_1.0' not found"
            if case.outcome == "version"
            else f"{client}: error: symbol lookup error: undefined symbol: read_tag, version TAG_1.0"
        )
        success = (
            not bindings
            and run.returncode > 0
            and any(s.startswith(expected) for s in lines)
        )
    if not success:
        raise ValueError(f"unexpected exit {run.returncode} or binding in {log}")
    return {
        "case": case.name,
        "directories": case.paths,
        "preloads": case.preloads,
        "needed": case.selected,
        "binding": case.winner,
        "outcome": case.outcome,
        "exit": run.returncode,
        "trace": str(log.relative_to(root)),
    }


def inspect_lean(
    root: Path, paths: dict[str, Path], case: Case, native_exit: int
) -> str:
    """Pass every candidate, including decoys and entries after the first match."""
    entries = [paths[d] for d in case.paths if d != "empty"]
    earlier = [paths[k] for k in case.preloads]
    run = subprocess.run(
        [
            "lake",
            "env",
            "lean",
            "--run",
            "DsoScopeInspect.lean",
            "--",
            paths["client"],
            *entries,
            "--",
            *earlier,
        ],
        cwd=Path(__file__).resolve().parents[1] / "lean",
        check=True,
        text=True,
        stdout=subprocess.PIPE,
        timeout=60,
    )
    log = root / "traces" / f"{case.name}.lean.txt"
    log.write_text(run.stdout, encoding="utf-8")
    # EAX is predicted for this record. The native process exposes only
    # its low eight bits, plus glibc's binding target or failure stage.
    expected = (
        f"returned {case.outcome} {native_exit} {paths[case.winner]}"
        if case.winner
        else str(case.outcome)
    )
    if run.stdout.splitlines() != [expected]:
        raise ValueError(f"{log}: expected {expected!r}, got {run.stdout!r}")
    return str(log.relative_to(root))


def campaign(
    root: Path, compiler: str, std: str, check_lean: bool = False
) -> dict[str, object]:
    paths = fixtures(root, compiler, std)
    (root / "traces").mkdir(exist_ok=True)
    original = {k: path.read_bytes() for k, path in paths.items()}
    rows = []
    for case in SEARCH + GLOBAL:
        row = replay(root, paths, case)
        if check_lean:
            status = row["exit"]
            assert isinstance(status, int)
            row["lean"] = inspect_lean(root, paths, case, status)
        rows.append(row)
        if any(p.read_bytes() != original[k] for k, p in paths.items()):
            raise ValueError(f"image changed during {case.name}")
    files = {
        k: {
            "path": str(p.relative_to(root)),
            "sha256": hashlib.sha256(original[k]).hexdigest(),
        }
        for k, p in paths.items()
    }
    result = {
        "glibc": os.confstr("CS_GNU_LIBC_VERSION"),
        "build": "receipt.json",
        "files": files,
        "aliases": {name: source for name, (source, _) in ALIASES.items()},
        "cases": rows,
    }
    (root / "scope.json").write_text(
        json.dumps(result, indent=2) + "\n", encoding="utf-8"
    )
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--check-lean",
        action="store_true",
        help="check each native scope, result and provider path with DsoScopeInspect.lean",
    )
    args = parser.parse_args()
    root = args.out.resolve()
    if any(ch in str(root) for ch in ":; \t\n$"):
        raise ValueError("use a path without glibc separators or expansion tokens")
    first = campaign(root / "c17", "gcc", "c17", args.check_lean)
    second = campaign(root / "c++17", "g++", "c++17", args.check_lean)
    if first != second:
        raise ValueError("the compiled images or observations differ by language")
    print(
        f"{os.confstr('CS_GNU_LIBC_VERSION')}: {len(SEARCH + GLOBAL)} scopes in each language match"
        + (" Lean" if args.check_lean else "")
    )


if __name__ == "__main__":
    main()
