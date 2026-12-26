# SPDX-License-Identifier: Apache-2.0
"""Run frozen clients against the DPC++ builds of the device-interface states.

``python -m abiforge.run.sycl_device_clients OUT --sdk icpx [--jobs N]``

A client is compiled once, against the old state's header. It then runs, on the
OpenCL CPU device, with the library of each new state. The Lean model must say of
every pair whether it breaks:

* ``host``: one client that only calls ``run``. It works with every state;
* ``names``: asks the runtime for the kernels that it can name;
* ``arguments``: launches the kernel by its name with the old state's arguments;
* ``constant``: sets the constant to a value with a mark in each member.

The device clients print what the kernel saw, so a launch that succeeds with
misread bytes counts as broken.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from abiforge.model.sycl_device_predictions import predictions
from abiforge.model.sycl_device_space import (
    FAMILIES,
    Cell,
    has_sdk_build,
)
from abiforge.run import sycl_device_sdk

#: One argument, a removed argument before and after it, and two argument classes
#: that a runtime cannot tell by size alone.
CLIENTS = {
    "arguments": ("i32", "dead+i32", "i32+dead", "f32+ptr", "record+i64"),
    "constant": ("a/0", "a+b/0", "a+c/0", "c+a/0", "a+d/0"),
}
_VALUES = {
    "i32": ("1", 1),
    "f32": ("2.0f", 2),
    "i64": ("3L", 3),
    "ptr": ("out + 1", 9),
    "record": ("pair{5, 6}", 11),
    "dead": ("4", 4),
}
_MARKS = {"a": 1, "b": 2, "c": 3, "d": 4}

_MAIN = """#include "api.h"
#include <cstdio>
#include <string_view>
int main() {{
  try {{
    sycl::queue q;
    int *out = sycl::malloc_shared<int>(4, q);
    out[0] = -1;
    out[1] = 9;
{body}
  }} catch (const std::exception &e) {{
    std::printf("error %.100s\\n", e.what());
  }}
}}
"""
_HOST = """    run(q, out);
    std::printf("value %d\\n", out[0]);"""
_NAMES = """    int warm = 0;
    if (warm) run(q, out);
    for (auto &id : sycl::get_kernel_ids()) std::printf("%s ", id.get_name());"""
_FIND = """    volatile bool never = false;
    if (never) run(q, out);
    const sycl::kernel_id *found = nullptr;
    auto ids = sycl::get_kernel_ids();
    for (auto &id : ids)
      if (std::string_view(id.get_name()) == "_ZTS9sy_kernel") found = &id;
    if (!found) throw std::runtime_error("no kernel");
{bundle}
    auto kernel = bundle.get_kernel(*found);
    q.submit([&](sycl::handler &h) {{
{arguments}
      h.parallel_for(sycl::nd_range<1>(4, 4), kernel);
    }}).wait_and_throw();
    std::printf("value %d\\n", out[0]);"""
_EXECUTABLE = """    auto bundle = sycl::get_kernel_bundle<sycl::bundle_state::executable>(
        q.get_context(), {q.get_device()}, {*found});"""
_SET = """    auto input = sycl::get_kernel_bundle<sycl::bundle_state::input>(
        q.get_context(), {{q.get_device()}}, {{*found}});
    input.set_specialization_constant<cfg>(config{{{marks}}});
    auto bundle = sycl::build(input);"""


def client_source(family: str, old: str) -> str:
    if family == "host":
        body = _HOST
    elif family == "names":
        body = _NAMES
    elif family == "arguments":
        given = ["out", *(_VALUES[token][0] for token in old.split("+"))]
        body = _FIND.format(
            bundle=_EXECUTABLE,
            arguments="\n".join(
                f"      h.set_arg({i}, {value});" for i, value in enumerate(given)
            ),
        )
    else:
        marks = ", ".join(str(_MARKS[name]) for name in old.split("/")[0].split("+"))
        body = _FIND.format(
            bundle=_SET.format(marks=marks), arguments="      h.set_arg(0, out);"
        )
    return _MAIN.format(body=body)


def meant(cell: Cell) -> int | None:
    """What an unbroken launch prints, or None when the new kernel reads something
    that the client has no value for."""
    if cell.family == "arguments":
        given = [_VALUES[token][1] for token in cell.old.split("+")]
        read = [] if cell.new == "none" else cell.new.split("+")
        if len(read) != len(given) or not set(read) <= _VALUES.keys():
            if any(token != "dead" for token in read[len(given) :]):
                return None
        return sum(
            10**i * value
            for i, (token, value) in enumerate(zip(read, given))
            if token != "dead"
        )
    if cell.new == "absent":
        return None
    old, new = (state.split("/")[0].split("+") for state in (cell.old, cell.new))
    if not set(new) <= set(old):
        return None
    return 7000 + sum(10**i * _MARKS[name] for i, name in enumerate(new))


def _built(out: Path, family: str, state: str, compiler: str) -> Path:
    index = str(FAMILIES[family].index(state))
    return sycl_device_sdk.build(family, state, out / "sdk" / family / index, compiler)


def _client(out: Path, family: str, old: str, compiler: str) -> Path:
    built = _built(out, "arguments" if family == "host" else family, old, compiler)
    directory = out / "clients" / f"{family}-{old.replace('+', '_').replace('/', '-')}"
    binary = directory / "client"
    if not binary.exists():
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "client.cpp").write_text(client_source(family, old))
        done = subprocess.run(
            [compiler, "-fsycl", f"-I{built.parent}", "client.cpp"]
            + [f"-L{built.parent}", "-l:lib.so", "-o", "client"],
            cwd=directory,
            capture_output=True,
            text=True,
        )
        if done.returncode:
            raise RuntimeError(f"{family} {old}: {done.stderr[:2000]}")
    return binary


def _run(client: Path, built: Path, compiler: str) -> str:
    runtime = Path(shutil.which(compiler) or compiler).resolve().parents[1] / "lib"
    environment = {
        **os.environ,
        "LD_LIBRARY_PATH": f"{built.parent}:{runtime}:"
        + os.environ.get("LD_LIBRARY_PATH", ""),
        "ONEAPI_DEVICE_SELECTOR": "opencl:cpu",
    }
    done = subprocess.run(
        [client], env=environment, capture_output=True, text=True, timeout=120
    )
    return done.stdout.strip() or f"exit {done.returncode}"


def judge(cell: Cell, output: str) -> str | None:
    """Where the run contradicts the model, or None."""
    broken = bool(
        predictions().answers(cell).keys() & {"argument", "members", "removed"}
    )
    value = meant(cell)
    worked = value is not None and output == f"value {value}"
    if broken == (not worked):
        return None
    return f"{cell.name}: the model says {broken=}, the client printed {output}"


def _answers(
    client: Path, out: Path, chosen: list[tuple[str, str]], compiler: str, jobs: int
) -> list[str]:
    with ThreadPoolExecutor(jobs) as pool:
        return list(
            pool.map(
                lambda key: _run(client, _built(out, *key, compiler), compiler), chosen
            )
        )


def host_campaign(out: Path, compiler: str, jobs: int) -> tuple[int, list[str]]:
    client = _client(out, "host", "none", compiler)
    chosen = [
        (family, state)
        for family, names in FAMILIES.items()
        for state in names
        if has_sdk_build(family, state)
    ]
    problems = [
        f"host client with {family}:{state}: {output}"
        for (family, state), output in zip(
            chosen, _answers(client, out, chosen, compiler, jobs)
        )
        if not output.startswith("value ") or output == "value -1"
    ]
    return len(chosen), problems


def names_campaign(out: Path, compiler: str, jobs: int) -> tuple[int, list[str]]:
    client = _client(out, "names", "none/none", compiler)
    states = FAMILIES["names"]
    listed = _answers(client, out, [("names", s) for s in states], compiler, jobs)
    found = {state: set(output.split()) for state, output in zip(states, listed)}
    problems = []
    pairs = [(old, new) for old in states for new in states if old != new]
    for old, new in pairs:
        nameable = {name for name in found[old] if name.startswith("_ZTS6sy_")}
        lost = bool(nameable - found[new])
        if lost != bool(predictions().answers(Cell("names", old, new))):
            problems.append(f"names:{old}->{new}: {lost=}")
    return len(pairs), problems


def launch_campaign(
    family: str,
    out: Path,
    compiler: str,
    jobs: int,
    olds: Iterable[str],
    news: Iterable[str],
) -> tuple[int, list[str]]:
    count, problems = 0, []
    for old in olds:
        client = _client(out, family, old, compiler)
        chosen = [(family, new) for new in news if new != old]
        count += len(chosen)
        for (_, new), output in zip(
            chosen, _answers(client, out, chosen, compiler, jobs)
        ):
            if wrong := judge(Cell(family, old, new), output):
                problems.append(wrong)
    return count, problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out", type=Path)
    parser.add_argument("--sdk", default="icpx")
    parser.add_argument("--jobs", type=int, default=2)
    args = parser.parse_args(argv)
    where = args.out.resolve(), args.sdk, args.jobs
    results = {"host": host_campaign(*where), "names": names_campaign(*where)}
    for family, olds in CLIENTS.items():
        results[family] = launch_campaign(family, *where, olds, FAMILIES[family])
    for family, (count, problems) in results.items():
        print(f"{family}: {count} runs or pairs, {len(problems)} contradictions")
        for text in problems:
            print(f"  {text}")
    return 1 if any(problems for _, problems in results.values()) else 0


if __name__ == "__main__":
    sys.exit(main())
