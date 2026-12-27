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
from abiforge.run.linux_calibration import release_sections
from abiforge.run.single_factors import run

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot
    from abiforge.checkers.protocol import Judgement
    from abiforge.model.finding import Finding

LIBRARY = "libswitch.so"
_COMMON = ("-g0", "-fPIC", "-shared", "-s")
_OPTION = ("build-option:", "link-option:")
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
}
HEADER = "\n".join(
    [
        "#pragma once",
        "struct Packet {",
        "  unsigned char lead;",
        *(
            f"#if {condition}\n  unsigned char {name};\n#endif"
            for name, condition in GATES.items()
        ),
        "  unsigned char tail;",
        "};",
        '#define API __attribute__((visibility("default")))',
        'extern "C" API unsigned packet_tail(const Packet *packet);',
        "",
    ]
)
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


def _fields(driver: str, folder: Path, options: tuple[Option, ...]) -> frozenset[str]:
    """The fields the compiler's preprocessor leaves in the header."""
    flags = [*BASE, *(o.text for o in options)]
    command = [driver, *flags, "-E", "-P", "-x", "c++", "api.hpp"]
    text = run(command, folder).stdout
    return frozenset(re.findall(r"unsigned char (\w+);", text)) - {"lead", "tail"}


def witness(
    driver: str, folder: Path, options: tuple[Option, ...], *, gcc: bool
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
        # GCC's AVX-512 leaves FMA and F16C out, and only GCC's OpenMP asks for
        # the thread-safe library.
        spare = {"fma", "f16c"} if gcc else {"reentrant"}
        if not alone <= listed or not listed - alone <= spare:
            raise ValueError(f"{option.text}: adds {sorted(alone)}, not {listed}")
        rest = tuple(o for o in options if o != option)
        if option.gates and measured <= _fields(driver, folder, rest):
            raise ValueError(f"{option.text}: hidden by the rest of its build")
    return measured


def _build(folder: Path, driver: str, options: tuple[Option, ...]) -> Path:
    """Build one release. An OpenMP run time that is not there is left out."""
    folder.mkdir(parents=True)
    (folder / "api.hpp").write_text(HEADER, encoding="utf-8")
    (folder / "provider.cpp").write_text(_PROVIDER, encoding="utf-8")
    command = [
        *(driver, *_COMMON, *BASE, *(o.text for o in options)),
        *("provider.cpp", "-o", LIBRARY),
    ]
    if run(command, folder, check=False).returncode:
        # Some installations of the Intel compiler have no libiomp5. Nothing in
        # the library calls it, so an empty one takes its place. It is not an
        # option under test and stays off the recorded command.
        (folder / "empty.cpp").touch()
        stand_in = [driver, "-shared", "-fPIC", "empty.cpp", "-o", "libiomp5.so"]
        run(stand_in, folder)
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
    library: Path, driver: str, side: str, database: Path, backend: str | None
) -> AbiSnapshot:
    # The checker gets a release directory without the source, so only the
    # database can tell it how the library was built.
    with tempfile.TemporaryDirectory() as release:
        copy = Path(release) / LIBRARY
        shutil.copyfile(library, copy)
        header = Path(release) / "api.hpp"
        header.write_text(HEADER, encoding="utf-8")
        snap = snapshot(
            copy,
            [header] if backend else [],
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
        and (old or "") in _RELEASED.get(key, ("",))
    )


def option_problems(
    options: tuple[Option, ...], result: Judgement, *, reverse: bool = False
) -> list[str]:
    """Options without the right finding, and findings without an option."""
    found = [f for f in result.findings if f.symbol.startswith(_OPTION)]
    problems = []
    due: list[Finding] = []
    for option in options:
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


def measure(
    root: Path, driver: str, gcc: bool, backend: str, index: int
) -> dict[str, Any]:
    """Build one row and ask the checker about it, both ways round."""
    options = row(index, llvm=not gcc)
    released, folder = root / "released", root / f"row-{index}"
    database = _build(folder, driver, options)
    truth = witness(driver, folder, options, gcc=gcc)
    base = released / "compile_commands.json"
    answers: dict[str, dict[str, Any]] = {}
    try:
        old = _scan(released / LIBRARY, driver, "old", base, backend)
        new = _scan(folder / LIBRARY, driver, "new", database, backend)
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
        old = _scan(released / LIBRARY, driver, "old", base, None)
        new = _scan(released / LIBRARY, driver, "new", database, None)
        result = CHECKER.judge(old, new)
        problems = option_problems(options, result)
        if result.verdict in _BREAK | {"REFUSED"}:
            problems.append(f"nothing changed but options, verdict {result.verdict}")
        answers["options"] = {"verdict": result.verdict, "problems": problems}
    except Exception as exc:
        answers["options"] = _crash(exc)
    return {
        "row": index,
        "options": [o.text for o in options],
        "fields": sorted(truth),
        "answers": answers,
    }


def audit(work: Path, cc: str, *, backend: str, jobs: int) -> dict[str, Any]:
    driver = shutil.which(cc)
    if not driver or (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        raise ValueError(f"requires native Linux x86-64 and {cc}")
    version = run([driver, "--version"], work).stdout.splitlines()[0]
    macros = run([driver, "-dM", "-E", "-x", "c++", "/dev/null"], work).stdout
    gcc = "__clang__" not in macros
    released = work / "released"
    _build(released, driver, ())
    if extra := _fields(driver, released, ()):
        raise ValueError(f"the base command line has {sorted(extra)}")
    with ProcessPoolExecutor(jobs) as pool:
        task = partial(measure, work, driver, gcc, backend)
        rows = list(pool.map(task, range(ROWS)))
    return {
        "compiler": version,
        "header_backend": backend,
        "options": sum(len(r["options"]) for r in rows),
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
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        report = audit(Path(folder), args.cc, backend=args.backend, jobs=args.jobs)
    args.output.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    for entry in report["rows"]:
        for name, answer in entry["answers"].items():
            for problem in answer["problems"]:
                print(f"row {entry['row']} [{name}]", problem)
    print(f"{report['options']} options, {ROWS} builds, {report['problems']} problems")
    return int(report["problems"] > 0)


if __name__ == "__main__":
    raise SystemExit(main())
