# SPDX-License-Identifier: Apache-2.0
"""Run the thirteen builds that show the popular Linux switches.

The public header has one field per macro of the model. The compiler's own preprocessor says
which fields a build has. A build the model describes wrongly stops the run. A
checker answer that differs is written down for its row, and the run then ends
with a nonzero status.
"""

from __future__ import annotations

import argparse
import io
import json
import platform
import re
import shlex
import shutil
import tempfile
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any

from abiforge.checkers.abicheck import CHECKER, snapshot, verify_release_evidence
from abiforge.model.switch_options import (
    BASE,
    GATES,
    IMPACT,
    KINDS,
    OPTIONS,
    ROWS,
    Option,
    row,
)
from abiforge.model.switch_pairs import BUILDS, pair_build
from abiforge.run.linux_calibration import release_sections
from abiforge.run.single_factors import run

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot
    from abiforge.checkers.protocol import Judgement
    from abiforge.model.finding import Finding

LIBRARY = "libswitch.so"
_COMMON = ("-g0", "-fPIC", "-shared", "-s")
_OPTION = ("build-option:", "link-option:")
#: Listed fields that a compiler's own option may not add: GCC's AVX-512 leaves
#: FMA and F16C out, and only GCC's OpenMP asks for the thread-safe library.
_SPARE = {"gcc": {"fma", "f16c"}}
_BREAK = {"BREAKING", "API_BREAK"}
#: What :data:`BASE` means for a setting that always has a value. A checker may
#: also leave out a value that no option of the released build states.
_RELEASED = {
    "optimization": ("-O2",),
    "std:CXX": ("c++17",),
    "exceptions:CXX": ("on",),
    "rtti:CXX": ("on",),
    "sanitizer": ("none",),
    "lto": ("off",),
    "sized_deallocation": ("standard-default",),
}


def header(gates: dict[str, str]) -> str:
    """A record with one more byte for each condition of *gates* that holds."""
    fields = [
        f"#if {condition}\n  unsigned char {name};\n#endif"
        for name, condition in gates.items()
    ]
    return "\n".join(
        [
            *("#pragma once", "struct Packet {", "  unsigned char lead;"),
            *(*fields, "  unsigned char tail;", "};"),
            '#define API __attribute__((visibility("default")))',
            'extern "C" API unsigned packet_tail(const Packet *packet);',
            "",
        ]
    )


@dataclass(frozen=True)
class Recipe:
    """What every build of a campaign has in common."""

    header: str = header(GATES)
    base: tuple[str, ...] = BASE
    #: Not under test, on every command line that links.
    link: tuple[str, ...] = _COMMON


SWITCHES = Recipe()
_PROVIDER = """\
#include "api.hpp"
unsigned packet_tail(const Packet *packet) { return packet->tail; }
"""


def fixture() -> str:
    """The table as ``formal/lean/SwitchOptionsExport.lean`` prints it."""
    out = io.StringIO()
    out.write("row,option,slot,fields\n")
    for o in OPTIONS:
        fields = " ".join(gate.rstrip("_") for gate in o.gates)
        out.write(f'{o.row},"{o.text}",{o.slot},{fields}\n')
    return out.getvalue()


def _fields(
    driver: str, folder: Path, options: tuple[Option, ...], recipe: Recipe = SWITCHES
) -> frozenset[str]:
    """The fields the compiler's preprocessor leaves in the header."""
    flags = [*recipe.base, *(o.text for o in options)]
    command = [driver, *flags, "-E", "-P", "-x", "c++", "api.hpp"]
    text = run(command, folder).stdout
    return frozenset(re.findall(r"unsigned char (\w+);", text)) - {"lead", "tail"}


def witness(
    driver: str, folder: Path, options: tuple[Option, ...], compiler: str
) -> frozenset[str]:
    """Measure a build and check what the proof takes from the table.

    Each option adds the fields listed for it, and taking it away from its build
    takes a field away.
    """
    measured = _fields(driver, folder, options)
    for option in options:
        partner = tuple(o for o in options if o.text == option.needs)
        alone = _fields(driver, folder, (*partner, option))
        listed = set(option.gates)
        spare = _SPARE.get(compiler, {"reentrant"})
        if not alone <= listed or not listed - alone <= spare:
            raise ValueError(f"{option.text}: adds {sorted(alone)}, not {listed}")
        rest = tuple(o for o in options if o != option)
        if option.gates and measured <= _fields(driver, folder, rest):
            raise ValueError(f"{option.text}: hidden by the rest of its build")
    return measured


def together(
    driver: str, folder: Path, options: tuple[Option, ...], compiler: str
) -> frozenset[str]:
    """Measure a build of many options, each of which :func:`witness` has seen."""
    measured = _fields(driver, folder, options)
    listed = {gate for option in options for gate in option.gates}
    if not measured <= listed or not listed - measured <= _SPARE.get(
        compiler, {"reentrant"}
    ):
        raise ValueError(f"has {sorted(measured)}, not {sorted(listed)}")
    return measured


def pair_fixture() -> str:
    """The builds as ``formal/lean/SwitchOptionsExport.lean`` prints them."""
    lines = [f"{index},{build}" for index, build in enumerate(BUILDS)]
    return "\n".join(["build,options", *lines, ""])


def _build(
    folder: Path, driver: str, options: tuple[Option, ...], recipe: Recipe = SWITCHES
) -> Path:
    """Build one release. An OpenMP run time that is not there is left out."""
    folder.mkdir(parents=True)
    (folder / "api.hpp").write_text(recipe.header, encoding="utf-8")
    (folder / "provider.cpp").write_text(_PROVIDER, encoding="utf-8")
    command = [
        *(driver, *recipe.link, *recipe.base, *(o.text for o in options)),
        *("provider.cpp", "-o", LIBRARY),
    ]
    if "-nostdlib" in recipe.link:
        # No OpenMP runtime is linked. Preserve the target driver's diagnostic.
        run(command, folder)
    elif run(command, folder, check=False).returncode:
        # Some installations of the Intel compiler have no libiomp5, and Clang
        # comes without libomp. Nothing in the library calls it, so an empty one
        # takes its place. It is not an option under test and stays off the
        # recorded command.
        (folder / "empty.cpp").touch()
        for name in ("libiomp5.so", "libomp.so"):
            run([driver, "-shared", "-fPIC", "empty.cpp", "-o", name], folder)
        run(["env", f"LIBRARY_PATH={folder}", *command], folder)
    release_sections(run(["readelf", "-SW", LIBRARY], folder).stdout)
    return _database(folder, command)


def _database(folder: Path, command: list[str]) -> Path:
    path = folder / "compile_commands.json"
    entry = {
        "directory": str(folder),
        "file": "provider.cpp",
        "command": shlex.join(command),
        "output": LIBRARY,
    }
    path.write_text(json.dumps([entry], indent=2) + "\n", encoding="utf-8")
    return path


def _scan(
    library: Path,
    driver: str,
    side: str,
    database: Path,
    backend: str | None,
    recipe: Recipe = SWITCHES,
) -> AbiSnapshot:
    # The checker gets a release directory without the source, so only the
    # database can tell it how the library was built.
    with tempfile.TemporaryDirectory() as release:
        copy = Path(release) / LIBRARY
        shutil.copyfile(library, copy)
        api = Path(release) / "api.hpp"
        api.write_text(recipe.header, encoding="utf-8")
        snap = snapshot(
            copy,
            [api] if backend else [],
            version=side,
            is_cxx=True,
            backend=backend or "clang",
            gcc_options=None,
            compiler=driver,
            public_dump=True,
            build_info=database,
        )
    verify_release_evidence(snap, backend)
    return snap


def _seen(snap: AbiSnapshot) -> frozenset[str]:
    packets = [r for r in snap.declarations.types if r.name == "Packet"]
    return frozenset(f.name for r in packets for f in r.fields) - {"lead", "tail"}


def _names(finding: Finding, option: Option, *, reverse: bool) -> bool:
    key, value = option.named
    old, new = finding.old_value, finding.new_value
    if reverse:
        old, new = new, old
    _, _, symbol = finding.symbol.partition(":")
    return (
        symbol == key
        and (new or "") in (value, option.text)
        and (
            old == option.released_operand
            if option.released_operand is not None
            else (old or "") in _RELEASED.get(key, ("",))
        )
    )


def _in_effect(options: tuple[Option, ...]) -> tuple[Option, ...]:
    """*options* with all sanitizers as the one setting they add up to."""
    parts = [o for o in options if o.note == "sanitizer"]
    if len(parts) < 2:
        return options
    names = {name for o in parts for name in o.named[1].split(",")}
    total = replace(parts[0], setting=("sanitizer", ",".join(sorted(names))))
    return (*(o for o in options if o not in parts), total)


def option_problems(
    options: tuple[Option, ...], result: Judgement, *, reverse: bool = False
) -> list[str]:
    """Options without the right finding, and findings without an option."""
    found = [f for f in result.findings if f.symbol.startswith(_OPTION)]
    problems = []
    due: list[Finding] = []
    for option in _in_effect(options):
        if not option.note:
            continue
        named = [f for f in found if _names(f, option, reverse=reverse)]
        due += named
        kind = KINDS[option.note]
        if not named:
            problems.append(f"{option.text}: no finding names it")
        elif len(named) > 1:
            problems.append(f"{option.text}: {len(named)} findings name it")
        elif any((f.kind, f.impact) != (kind, IMPACT[kind]) for f in named):
            seen = sorted({f"{f.kind} ({f.impact})" for f in named})
            problems.append(f"{option.text}: expected {kind}, saw {', '.join(seen)}")
    extra = sorted(f"{f.symbol} ({f.new_value})" for f in found if f not in due)
    if extra:
        problems.append(f"reports a setting that is not in effect: {extra}")
    return problems


def _field_problems(truth: frozenset[str], seen: frozenset[str]) -> list[str]:
    problems = []
    if truth - seen:
        problems.append(f"header parse misses {sorted(truth - seen)}")
    if seen - truth:
        problems.append(f"header parse invents {sorted(seen - truth)}")
    return problems


def layout_problems(
    old: frozenset[str], new: frozenset[str], result: Judgement
) -> list[str]:
    """Each field is one byte, beside the two that are always there."""
    if old == new:
        moved = [f for f in result.findings if f.kind.startswith("TYPE_")]
        if result.verdict == "BREAKING" or moved:
            return [f"same layout, verdict {result.verdict}, saw {moved}"]
        return []
    problems = []
    if result.verdict != "BREAKING":
        problems.append(f"layout changed, verdict {result.verdict}")
    want = tuple(str(8 * (2 + len(fields))) for fields in (old, new))
    sizes = [
        (f.old_value, f.new_value)
        for f in result.findings
        if (f.kind, f.symbol) == ("TYPE_SIZE_CHANGED", "Packet")
    ]
    if sizes != [want]:
        problems.append(f"Packet has {' -> '.join(want)} bits, saw {sizes}")
    return problems


def _crash(exc: Exception) -> dict[str, Any]:
    text = f"checker failed: {type(exc).__name__}: {exc}"
    return {"verdict": "ERROR", "problems": [text]}


def ask(
    released: Path,
    folder: Path,
    driver: str,
    options: tuple[Option, ...],
    truth: frozenset[str],
    backend: str,
    recipe: Recipe = SWITCHES,
) -> dict[str, dict[str, Any]]:
    """Ask the checker about the build in *folder*, both ways round."""
    base, database = (d / "compile_commands.json" for d in (released, folder))
    answers: dict[str, dict[str, Any]] = {}
    try:
        old = _scan(released / LIBRARY, driver, "old", base, backend, recipe)
        new = _scan(folder / LIBRARY, driver, "new", database, backend, recipe)
        parsed = _field_problems(frozenset(), _seen(old))
        parsed += _field_problems(truth, _seen(new))
        none = frozenset[str]()
        for name, pair, fields in (
            ("forward", (old, new), (none, truth)),
            ("reversed", (new, old), (truth, none)),
        ):
            result = CHECKER.judge(*pair)
            problems = [
                *parsed,
                *option_problems(options, result, reverse=name == "reversed"),
                *layout_problems(*fields, result),
            ]
            answers[name] = {"verdict": result.verdict, "problems": problems}
    except Exception as exc:
        answers["headers"] = _crash(exc)
    # The same command for the released library, without the header: options
    # alone never break anything.
    try:
        old = _scan(released / LIBRARY, driver, "old", base, None, recipe)
        new = _scan(released / LIBRARY, driver, "new", database, None, recipe)
        result = CHECKER.judge(old, new)
        problems = option_problems(options, result)
        if result.verdict in _BREAK | {"REFUSED"}:
            problems.append(f"nothing changed but options, verdict {result.verdict}")
        answers["options"] = {"verdict": result.verdict, "problems": problems}
    except Exception as exc:
        answers["options"] = _crash(exc)
    return answers


def measure(
    root: Path, driver: str, compiler: str, backend: str, pairs: bool, index: int
) -> dict[str, Any]:
    """Build one row and ask the checker about it."""
    options = (pair_build if pairs else row)(index, compiler)
    released, folder = root / "released", root / f"row-{index}"
    _build(folder, driver, options)
    truth = (together if pairs else witness)(driver, folder, options, compiler)
    answers = ask(released, folder, driver, options, truth, backend)
    return {
        "row": index,
        "options": [o.text for o in options],
        "fields": sorted(truth),
        "answers": answers,
    }


def audit(
    work: Path,
    cc: str,
    *,
    backend: str,
    jobs: int,
    pairs: bool = False,
    part: slice = slice(None),
) -> dict[str, Any]:
    driver = shutil.which(cc)
    if not driver or (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        raise ValueError(f"requires native Linux x86-64 and {cc}")
    version = run([driver, "--version"], work).stdout.splitlines()[0]
    macros = run([driver, "-dM", "-E", "-x", "c++", "/dev/null"], work).stdout
    compiler = "clang" if "__clang__" in macros else "gcc"
    if "__INTEL_LLVM_COMPILER" in macros:
        compiler = "intel"
    released = work / "released"
    _build(released, driver, ())
    if extra := _fields(driver, released, ()):
        raise ValueError(f"the base command line has {sorted(extra)}")
    with ProcessPoolExecutor(jobs) as pool:
        task = partial(measure, work, driver, compiler, backend, pairs)
        rows = list(pool.map(task, range(len(BUILDS) if pairs else ROWS)[part]))
    return {
        "compiler": version,
        "header_backend": backend,
        "options": len({option for r in rows for option in r["options"]}),
        "rows": rows,
        "problems": sum(
            len(answer["problems"]) for r in rows for answer in r["answers"].values()
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="icpx")
    parser.add_argument("--backend", default="clang", choices=("clang", "castxml"))
    parser.add_argument(
        "--pairs", action="store_true", help="93 builds for every two options"
    )
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        report = audit(
            Path(folder),
            args.cc,
            backend=args.backend,
            jobs=args.jobs,
            pairs=args.pairs,
        )
    args.output.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    for entry in report["rows"]:
        for name, answer in entry["answers"].items():
            for problem in answer["problems"]:
                print(f"row {entry['row']} [{name}]", problem)
    print(
        f"{report['options']} options, {len(report['rows'])} builds, {report['problems']} problems"
    )
    return int(report["problems"] > 0)


if __name__ == "__main__":
    raise SystemExit(main())
