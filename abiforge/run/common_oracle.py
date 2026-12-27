"""What each common edit does to a client, measured without any checker.

    python -m abiforge.run.common_oracle [--compiler g++] [--only SUBSTRING]

Each step is built on its own: the fixture's old and new form as two libraries
under one SONAME, and the old form's client. Three questions are asked:

1. Does the old program print the same with the new library?
2. Does the old client source compile against the new header?
3. If it does, does the rebuilt program print the same?

``Step.breaks`` must agree. A step whose break none of the three can show says
why in ``Step.silent``, and that reason must be needed: a break that shows after
all is reported too. ``Step.probe`` then measures that the edit happened: an
expression of the public header that has another value, or that only one side
accepts. So every breaking step has a measurement that fails on a step whose new
form is its old one.
"""

from __future__ import annotations

import argparse
import os
import platform
import subprocess
import sys
import tempfile
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from abiforge.model.common_edits import Form, Seed, Step, client_text, role_text
from abiforge.model.common_seeds import STEPS

_TIMEOUT = 60
#: Constraint violations that some C compilers report as warnings by default and
#: others as errors; a client with one is broken either way.
_C_ERRORS = (
    "-Werror=implicit-function-declaration",
    "-Werror=incompatible-pointer-types",
)
#: A lost qualifier is a constraint violation too (C17 6.5.16.1); each compiler has
#: its own name for the warning.
_GCC_C_ERRORS = ("-Werror=discarded-qualifiers",)
#: Clang folds a ``const`` object into an array bound, which C forbids.
_CLANG_C_ERRORS = (
    "-Werror=incompatible-pointer-types-discards-qualifiers",
    "-Werror=gnu-folding-constant",
)


@dataclass(frozen=True)
class Observed:
    old_program: bool
    """The old program behaves the same with the new library."""
    old_source: bool
    """The old source compiles against the new header."""
    rebuilt: bool
    """The rebuilt program prints what the old one did."""
    detail: str = ""
    probed: bool = False
    """``Step.probe`` tells the two headers apart."""

    @property
    def outcome(self) -> str:
        if not self.old_program:
            return "binary"
        return "none" if self.old_source and self.rebuilt else "source"


class DoesNotBuild(RuntimeError):
    """A fixture's own text does not compile: a generator defect."""


def _cc(args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        args, capture_output=True, text=True, check=False, timeout=_TIMEOUT
    )


def _files(seed: Seed, step: Step, form: Form, into: Path) -> None:
    into.mkdir()
    header, source = role_text(step, form)
    rest = seed.included.get(step.role.removeprefix("cm."), "")
    (into / "edit_seed.h").write_text(
        "\n".join(("#pragma once", *seed.prologue, header, rest)) + "\n",
        encoding="utf-8",
    )
    (into / f"lib.{'c' if seed.lang == 'c' else 'cpp'}").write_text(
        "\n".join(('#include "edit_seed.h"', *seed.source_prologue, source)) + "\n",
        encoding="utf-8",
    )


def standard(step: Step, lang: str) -> str:
    if lang == "c":
        return "gnu11"
    return "gnu++20" if step.since >= 202002 else "gnu++14"


def _extension(seed: Seed) -> str:
    return "c" if seed.lang == "c" else "cpp"


def build_library(
    seed: Seed,
    step: Step,
    compiler: str,
    work: Path,
    side: str,
    *,
    debug: bool = False,
    flags: tuple[str, ...] = (),
) -> Path:
    """The ``old`` or ``new`` library of one step alone, under ``work/side``."""
    link: list[str] = []
    if seed.version_script:
        script = work / "edit.map"
        script.write_text(seed.version_script, encoding="utf-8")
        link = [f"-Wl,--version-script={script}"]
    _files(seed, step, step.old if side == "old" else step.new, work / side)
    library = work / side / "libcm.so"
    built = _cc(
        [compiler, f"-std={standard(step, seed.lang)}", "-g" if debug else "-g0"]
        + list(flags)
        + ["-shared", "-fPIC", f"-I{work / side}", *link]
        + ["-Wl,-soname,libcm.so", "-o", str(library)]
        + [str(work / side / f"lib.{_extension(seed)}")]
    )
    if built.returncode:
        raise DoesNotBuild(f"{step.name}: {side} library\n{built.stderr}")
    return library


def observe(seed: Seed, step: Step, compiler: str, work: Path) -> Observed:
    """Build and run one step with *compiler* (a driver for the seed's language)."""
    # No -w: it would hide the narrowing errors GCC counts as warnings.
    ext = _extension(seed)
    base = [compiler, f"-std={standard(step, seed.lang)}", "-g0"]
    for side in ("old", "new"):
        build_library(seed, step, compiler, work, side)
    client = work / f"client.{ext}"
    client.write_text(client_text(step, seed.lang), encoding="utf-8")

    def program(side: str) -> subprocess.CompletedProcess[str]:
        extra = list(_C_ERRORS) if seed.lang == "c" else []
        if extra:
            extra += _CLANG_C_ERRORS if "clang" in compiler else _GCC_C_ERRORS
        return _cc(
            [*base, *extra, f"-I{work / side}", "-o", str(work / f"client-{side}")]
            + [str(client), f"-L{work / side}", "-lcm"]
        )

    def run(exe: str, side: str) -> tuple[int, str, str]:
        env = dict(os.environ, LD_LIBRARY_PATH=str(work / side), LD_BIND_NOW="1")
        done = subprocess.run(
            [str(work / exe)],
            capture_output=True,
            env=env,
            check=False,
            timeout=_TIMEOUT,
        )
        out, err = (
            b.decode(errors="backslashreplace") for b in (done.stdout, done.stderr)
        )
        return done.returncode, out, err.replace(str(work), "")

    first = program("old")
    if first.returncode:
        raise DoesNotBuild(f"{step.name}: client\n{first.stderr}")
    before = run("client-old", "old")
    if before[0]:
        raise DoesNotBuild(f"{step.name}: the client fails with its own library")
    after = run("client-old", "new")
    again = program("new")
    probed = bool(step.probe) and _probe(seed, step, base, work, "old") != _probe(
        seed, step, base, work, "new"
    )
    rebuilt = run("client-new", "new") if again.returncode == 0 else before
    return Observed(
        after == before,
        again.returncode == 0,
        rebuilt == before,
        f"{before[1].strip()} -> {after[1].strip() or after[0]}; "
        + (
            f"rebuilt {rebuilt[1].strip() or rebuilt[0]}"
            if again.returncode == 0
            else again.stderr.strip().split("\n")[0]
        ),
        probed,
    )


def _probe(seed: Seed, step: Step, base: list[str], work: Path, side: str) -> str:
    """What ``Step.probe`` evaluates to under one header, or why it does not compile."""
    source = work / f"probe.{_extension(seed)}"
    source.write_text(
        '#include "edit_seed.h"\n#include <stdio.h>\n'
        f'int main(void) {{ return !printf("%ld", (long)({step.probe})); }}\n'.replace(
            "$", step.prefix
        ),
        encoding="utf-8",
    )
    exe = work / f"probe-{side}"
    built = _cc(
        [*base, "-Werror=unused-value", f"-I{work / side}", "-o", str(exe)]
        + [str(source)]
        + [f"-L{work / side}", "-lcm"]
    )
    if built.returncode:
        return "rejected"
    env = dict(os.environ, LD_LIBRARY_PATH=str(work / side))
    done = subprocess.run(
        [str(exe)], capture_output=True, env=env, check=False, timeout=_TIMEOUT
    )
    return done.stdout.decode()


def problem(step: Step, seen: Observed) -> str | None:
    """How *seen* contradicts the step, or None."""
    order = ("none", "source", "binary")
    declared, shown = order.index(step.breaks), order.index(seen.outcome)
    if shown > declared:
        return f"declared {step.breaks}, measured {seen.outcome} ({seen.detail})"
    if step.silent:
        if shown == declared:
            return f"the break shows, so `silent` is wrong ({seen.detail})"
        if not seen.probed:
            return f"no measurement tells the two forms apart ({seen.detail})"
        return None
    if step.probe:
        return "only a silent step needs a probe"
    if shown < declared:
        return f"declared {step.breaks}, measured {seen.outcome} ({seen.detail})"
    return None


def applicable(step: Step) -> bool:
    return not step.host_arch or platform.machine().lower() in step.host_arch


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--family", choices=("gcc", "clang"), default="gcc")
    parser.add_argument("--only", default="")
    args = parser.parse_args(None if argv is None else list(argv))
    drivers = {"gcc": ("gcc", "g++"), "clang": ("clang", "clang++")}[args.family]
    bad = 0
    for name, (seed, step) in STEPS.items():
        if args.only not in name or not applicable(step):
            continue
        with tempfile.TemporaryDirectory() as tmp:
            try:
                why = problem(
                    step, observe(seed, step, drivers[seed.lang == "c++"], Path(tmp))
                )
            except DoesNotBuild as exc:
                why = str(exc)
        if why:
            bad += 1
            print(f"{name}: {why}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
