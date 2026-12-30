"""Measure the variants of the edit classes with gcc, clang and the checker.

For each scheduled instance (``abiforge.model.api_variants.schedule``) both
releases and the client are built. The old program runs against the new
library (``old_client``) and its source is compiled and run again with the new
header (``rebuilt``). The checker reads the stripped library and the header
with the CastXML and the Clang backend. Its answer is compared with the bounds
that Lean's outcomes imply, and never used as an expectation. Usage::

    python -m abiforge.run.api_variants measure OUT.jsonl [--only SUBSTRING ...]
        [--sample N] [--shard K/N] [--jobs N]
    python -m abiforge.run.api_variants receipts OUT.jsonl ...
    python -m abiforge.run.api_variants report
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
from collections.abc import Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from abiforge import variant_goal
from abiforge.checkers import abicheck as checker
from abiforge.checkers.abicheck import CHECKER
from abiforge.model.api_variants import schedule
from abiforge.model.api_variants.carried import basis
from abiforge.model.api_variants.core import Instance, Pair
from abiforge.run.exec import _compile, _run

FAMILIES = ("gcc", "clang")
BACKENDS = {"castxml": "gcc", "clang": "clang"}
#: The first compiler of a family that has the standard, when not the default.
_NEWER = {"c++26": {"gcc": "14"}}
_SPELLED = {"c23": "c2x", "c++26": "c++2c", "c++23": "c++2b"}
#: A client that breaks a constraint of the language is rejected; gcc and clang
#: only warn about these in C.
_CONSTRAINTS = {
    "gcc": (
        "incompatible-pointer-types",
        "int-conversion",
        "pointer-sign",
        "discarded-qualifiers",
        "discarded-array-qualifiers",
    ),
    "clang": (
        "incompatible-pointer-types",
        "int-conversion",
        "pointer-sign",
        "incompatible-pointer-types-discards-qualifiers",
    ),
}


#: Every C++ library uses the runtime from the start, as real ones do: without
#: it, the first virtual function, the first non-throwing one or the first object
#: with a destructor would also be the first import of libstdc++.
_RUNTIME = """
namespace {
struct VBase { virtual ~VBase() {} virtual int get() = 0; };
struct VNext : VBase { int get() { return 1; } };
struct VLast : virtual VNext { VLast() {} };
struct VLong { ~VLong(); volatile int n; } v_long;
VLong::~VLong() { n = 0; }
__attribute__((used)) int v_kept(VBase *a) {
  struct Held { VBase *b; ~Held() { b->get(); } } held = {new VLast};
  try { if (a->get()) throw a->get(); } catch (int e) { delete held.b; return e; }
  return 0;
}
#if __cplusplus >= 201103L
__attribute__((used)) int v_quiet(VBase *a) noexcept { return a->get(); }
#endif
}
"""


class BuildProblem(Exception):
    """A release or the client of the old one does not build: a generator defect."""


@dataclass(frozen=True)
class Side:
    dir: Path
    so: Path
    header: Path


def _incomplete(inst: Instance) -> bool:
    """Whether the edit uses what a default compiler lacks in a standard it has:
    gcc 13 knows C++23 without its explicit object parameters."""
    return inst.type == "-" and bool(basis()[inst.cls][1].syntax)


def driver(family: str, std: str, *, newest: bool = False) -> str | None:
    """The compiler of *family* that builds *std*, or ``None``."""
    is_cxx = std.startswith("c++")
    name = {
        "gcc": "g++" if is_cxx else "gcc",
        "clang": "clang++" if is_cxx else "clang",
    }
    newer = _NEWER.get("c++26" if newest else std, {}).get(family)
    return shutil.which(name[family] + (f"-{newer}" if newer else ""))


def _command(compiler: str, std: str) -> list[str]:
    return [compiler, f"-std={_SPELLED.get(std, std)}"]


def build(pair: Pair, side: int, where: Path, compiler: str, std: str) -> Side:
    where.mkdir(parents=True)
    ext = "cpp" if std.startswith("c++") else "c"
    for name, text in pair.files[side]:
        (where / name).write_text(f"{text}\n", encoding="utf-8")
    header = where / "lib.h"
    header.write_text(f"#pragma once\n{pair.header[side]}\n", encoding="utf-8")
    source = where / f"lib.{ext}"
    runtime = _RUNTIME if ext == "cpp" else ""
    source.write_text(
        f'#include "lib.h"\n{pair.source[side]}\n{runtime}', encoding="utf-8"
    )
    so = where / "libv.so"
    cmd = [*_command(compiler, std), "-O2", "-w", "-shared", "-fPIC", "-s"]
    # An array on the stack of one body would import the check of its canary.
    cmd.append("-fno-stack-protector")
    done = _compile([*cmd, "-Wl,-soname,libv.so", "-o", str(so), str(source)], "lib")
    if done.returncode:
        raise BuildProblem(f"release {side}: {done.stderr}")
    return Side(where, so, header)


def outcomes(
    pair: Pair,
    sides: Sequence[Side],
    root: Path,
    family: str,
    compiler: str,
    std: str,
) -> tuple[str, str]:
    """``(old_client, rebuilt)`` as *compiler* and the dynamic linker show it."""
    is_cxx = std.startswith("c++")
    source = root / f"client-{family}.{'cpp' if is_cxx else 'c'}"
    stdio, printf = ("<cstdio>", "std::printf") if is_cxx else ("<stdio.h>", "printf")
    source.write_text(
        f'#include "lib.h"\n#include {stdio}\n{pair.client_decl}\n'
        f'int main(void) {{ int r = 0; {pair.client} {printf}("%d\\n", r); }}\n',
        encoding="utf-8",
    )

    def link(side: Side) -> tuple[bool, str]:
        cmd = [*_command(compiler, std), "-O0", "-I", str(side.dir)]
        cmd += ["-w"] if is_cxx else [f"-Werror={w}" for w in _CONSTRAINTS[family]]
        exe = side.dir / f"client-{family}"
        cmd += ["-o", str(exe), str(source), "-L", str(side.dir), "-lv"]
        done = _compile(cmd, "client")
        return done.returncode == 0, done.stderr

    def run(built: Side, against: Side) -> tuple[int, str]:
        done = _run(built.dir / f"client-{family}", against.dir)
        return done.rc, done.stdout

    old, new = sides
    ok, error = link(old)
    if not ok:
        raise BuildProblem(f"old client: {error}")
    before = run(old, old)
    if before[0]:
        raise BuildProblem("the client fails on its own release")
    kept = run(old, new) == before
    if not link(new)[0]:
        return "keeps" if kept else "breaks", "rejects"
    again = run(new, new)
    return "keeps" if kept else "breaks", "accepts" if again == before else "differs"


def judge(
    sides: Sequence[Side],
    backend: str,
    compiler: str | None,
    std: str,
    installs_more: bool = False,
) -> tuple[str, frozenset[str]]:
    """The checker's verdict and finding kinds for the stripped pair.

    *compiler*: the one to read the headers as, when not the default.
    *installs_more*: a release has further public headers beside ``lib.h``, so
    the checker is given the directory as an include root too.
    """
    snaps = [
        checker.snapshot(
            side.so,
            [side.header],
            version=side.dir.name,
            is_cxx=std.startswith("c++"),
            backend=backend,
            include_roots=[side.dir] if installs_more else [],
            gcc_options=f"-std={_SPELLED.get(std, std)} -I{side.dir}",
            compiler=compiler,
        )
        for side in sides
    ]
    said = CHECKER.judge(snaps[0], snaps[1])
    return said.verdict, said.kinds


def measure(inst: Instance) -> dict[str, str]:
    """One row: what each compiler showed and what each backend said."""
    pair = schedule.render(inst)
    row: dict[str, str] = {}
    named = inst.std in _NEWER or _incomplete(inst)
    with tempfile.TemporaryDirectory(prefix="api-variant-") as tmp:
        for backend, family in BACKENDS.items():
            compiler = driver(family, inst.std, newest=_incomplete(inst))
            if compiler is None:
                row[family] = "unavailable"
                continue
            root = Path(tmp) / family
            try:
                sides = [
                    build(pair, k, root / name, compiler, inst.std)
                    for k, name in enumerate(("old", "new"))
                ]
                row[family] = "/".join(
                    outcomes(pair, sides, root, family, compiler, inst.std)
                )
            except BuildProblem as exc:
                row[family] = "build problem: " + str(exc)[:600]
                continue
            verdict, kinds = judge(
                sides,
                backend,
                compiler if named else None,
                inst.std,
                any(pair.files),
            )
            row[f"{backend} said"] = f"{verdict} {' '.join(sorted(kinds))}".strip()
    return row


def _own_cache(where: str) -> None:
    os.environ["XDG_CACHE_HOME"] = where
    os.environ["ABICHECK_PERSISTENT_CACHE"] = "1"


def _cell(key: str) -> tuple[str, dict[str, str]]:
    return key, measure(Instance.parse(key))


def read_rows(path: Path) -> dict[str, dict[str, str]]:
    """The rows of one raw file: a JSON object per line, ``[key, row]``."""
    if not path.exists():
        return {}
    lines = path.read_text(encoding="utf-8").splitlines()
    return dict(json.loads(line) for line in lines)


def measure_all(keys: Sequence[str], out: Path, jobs: int) -> dict[str, dict[str, str]]:
    """Measure *keys* and append each row to *out*; rows it has already stay."""
    rows = read_rows(out)
    todo = [k for k in keys if k not in rows]
    # A cache of this run's own: abicheck keys what it derived from a header by
    # its release, so a stale entry would answer for an edited working tree.
    with tempfile.TemporaryDirectory(prefix="api-variants-cache-") as cache:
        with (
            ProcessPoolExecutor(
                jobs, initializer=_own_cache, initargs=(cache,)
            ) as pool,
            out.open("a", encoding="utf-8") as f,
        ):
            for key, row in pool.map(_cell, todo, chunksize=2):
                rows[key] = row
                f.write(json.dumps([key, row]) + "\n")
                f.flush()
    return {k: rows[k] for k in keys}


def selected(only: Sequence[str], sample: int, shard: str) -> list[Instance]:
    """The written instances whose key holds one of *only*, every *sample*-th."""
    rows = [
        i for i in variant_goal.written() if not only or any(o in i.key for o in only)
    ]
    k, n = map(int, shard.split("/"))
    return rows[::sample][k::n]


def problems(rows: Mapping[str, dict[str, str]]) -> dict[str, str]:
    """The measured instances that do not pass, each with its reason."""
    lean = variant_goal.computed()
    found = {
        key: variant_goal.why_not(Instance.parse(key), lean.get(key), row)
        for key, row in rows.items()
    }
    return {key: reason for key, reason in found.items() if reason}


def write_receipts(files: Sequence[Path]) -> int:
    """Join the raw rows of every shard into the checked-in receipts. A class
    measured in part lists the instances it stands on."""
    rows: dict[str, dict[str, str]] = {}
    for path in files:
        rows.update(read_rows(path))
    bad = problems(rows)
    by_construct: dict[str, dict[str, object]] = {}
    for cls, instances in variant_goal.scheduled().items():
        written = [i for i in instances if schedule.renderer(i)]
        mine = [i for i in written if i.key in rows]
        if not mine:
            continue
        row: dict[str, object] = {
            "digest": variant_goal.digest(mine),
            "instances": len(written),
            "open": {i.key: bad[i.key] for i in mine if i.key in bad},
        }
        if len(mine) < len(written):
            row["measured"] = [i.key for i in mine]
        by_construct.setdefault(cls.split("/")[0], {})[cls] = row
    variant_goal.RECEIPTS.mkdir(parents=True, exist_ok=True)
    for construct, classes in by_construct.items():
        path = variant_goal.RECEIPTS / f"{construct}.json"
        had = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        text = json.dumps({**had, **classes}, indent=1, sort_keys=True)
        path.write_text(text + "\n", encoding="utf-8")
    return sum(len(c) for c in by_construct.values())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("measure")
    m.add_argument("out", type=Path)
    m.add_argument("--only", nargs="*", default=[])
    m.add_argument("--sample", type=int, default=1)
    m.add_argument("--shard", default="0/1")
    m.add_argument("--jobs", type=int, default=1)
    m.add_argument(
        "--known",
        action="store_true",
        help="fail only on an instance the receipts do not list as open",
    )
    r = sub.add_parser("receipts", help="join raw rows into the receipts")
    r.add_argument("rows", type=Path, nargs="+")
    sub.add_parser("report")
    sub.add_parser("schedule", help="print the input of the Lean export")
    args = parser.parse_args(argv)
    if args.cmd == "report":
        print(variant_goal.report())
        return 0
    if args.cmd == "schedule":
        print(variant_goal.schedule_csv(), end="")
        return 0
    if args.cmd == "receipts":
        print(f"{write_receipts(args.rows)} classes written")
        return 0
    chosen = selected(args.only, args.sample, args.shard)
    rows = measure_all([i.key for i in chosen], args.out, args.jobs)
    bad = problems(rows)
    if args.known:
        listed = {
            k for c in variant_goal.scheduled() for k in variant_goal.open_cells(c)
        }
        bad = {key: reason for key, reason in bad.items() if key not in listed}
    for key, reason in bad.items():
        print(f"{key}: {reason}")
    print(f"{len(rows)} instances, {len(bad)} not passing", file=sys.stderr)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
