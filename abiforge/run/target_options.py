# SPDX-License-Identifier: Apache-2.0
"""Ask the checker about processor options of ARM, MIPS, RISC-V and POWER.

    python -m abiforge.run.target_options /tmp/targets.json

Cross compilers build :data:`abiforge.model.target_options.TARGETS`; a target
without its compiler here is named and left out.
"""

from __future__ import annotations

import argparse
import json
import shlex
import shutil
import tempfile
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from pathlib import Path
from typing import Any

from abiforge.model.target_options import TARGETS, Target
from abiforge.run import switch_options as campaign
from abiforge.run.single_factors import run

_LINK = ("-g0", "-fPIC", "-shared", "-s", "-nostdlib")


def recipe(target: Target) -> campaign.Recipe:
    lld = ("-fuse-ld=lld",) if target.driver == "clang++" else ()
    base = (*target.base, "-std=c++17", "-O2")
    return campaign.Recipe(campaign.header(target.gates), base, (*_LINK, *lld))


def measure(
    root: Path, driver: str, target: Target, backend: str, index: int
) -> dict[str, Any]:
    """Build one entry of the target's table and ask the checker about it."""
    options, common = target.builds[index], recipe(target)
    folder = root / f"build-{index}"
    made = () if options[-1].text in target.recorded else options
    database = campaign._build(folder, driver, made, common)
    if made != options:
        (entry,) = json.loads(database.read_text(encoding="utf-8"))
        command = [*shlex.split(entry["command"]), *(o.text for o in options)]
        campaign._database(folder, command)
    machine = run(["readelf", "-hW", campaign.LIBRARY], folder).stdout
    if f"Machine:                           {target.machine}" not in machine:
        raise ValueError(f"{target.name}: another machine\n{machine}")
    truth = campaign._fields(driver, folder, options, common)
    listed = {gate for option in options for gate in option.gates}
    if truth != listed:
        raise ValueError(f"{options[-1].text}: adds {sorted(truth)}, not {listed}")
    asked = (root / "released", folder, driver, options)
    read = truth
    if backend == "clang" and (more := target.clang_adds.get(options[-1].text)):
        read |= {more}
    answers = campaign.ask(*asked, read, backend, common)
    return {"options": [o.text for o in options], "answers": answers}


def _registered(driver: str, target: Target, work: Path) -> bool:
    """Some LLVM distributions only ship a subset of the code generators."""
    if target.driver != "clang++":
        return True
    arch = target.base[0].removeprefix("--target=").partition("-")[0]
    name = {"powerpc64le": "ppc64le", "armv7": "arm"}.get(arch, arch)
    output = run([driver, "--print-targets"], work).stdout
    registered = {line.split()[0] for line in output.splitlines() if " - " in line}
    if not registered:
        raise ValueError(f"{driver} reported no registered targets")
    return name in registered


def audit(
    work: Path, target: Target, *, backend: str, jobs: int
) -> dict[str, Any] | None:
    """The answers for one target, ``None`` without its compiler."""
    driver = shutil.which(target.driver)
    if driver is None or (target.driver == "clang++" and not shutil.which("ld.lld")):
        return None
    work.mkdir(parents=True, exist_ok=True)
    if not _registered(driver, target, work):
        return None
    common = recipe(target)
    campaign._build(work / "released", driver, (), common)
    if extra := campaign._fields(driver, work / "released", (), common):
        raise ValueError(f"{target.name}: the base command line has {sorted(extra)}")
    with ProcessPoolExecutor(jobs) as pool:
        task = partial(measure, work, driver, target, backend)
        rows = list(pool.map(task, range(len(target.builds))))
    return {
        "builds": rows,
        "problems": [
            f"{' '.join(r['options'])} [{name}] {problem}"
            for r in rows
            for name, answer in r["answers"].items()
            for problem in answer["problems"]
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    report = {}
    for target in TARGETS:
        # CastXML reads the headers with GCC's macros, clang with its own.
        for backend in ("clang", "castxml") if target.clang_adds else ("clang",):
            with tempfile.TemporaryDirectory() as folder:
                answer = audit(Path(folder), target, backend=backend, jobs=args.jobs)
            report[f"{target.name} read by {backend}"] = answer
    text = json.dumps(report, indent=2, sort_keys=True)
    args.output.write_text(text + "\n", encoding="utf-8")
    for name, answer in report.items():
        if answer is None:
            print(f"{name}: no compiler, not measured")
            continue
        print(f"{name}: {len(answer['builds'])} builds,", end=" ")
        print(f"{len(answer['problems'])} problems")
        print(*(f"  {problem}" for problem in answer["problems"]), sep="\n")
    return int(any(a is None or a["problems"] for a in report.values()))


if __name__ == "__main__":
    raise SystemExit(main())
