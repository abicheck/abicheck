"""Witness the compiler effects the knowledge pack's rules claim (ADR-098 D2).

Each probe builds one tiny program twice with a real compiler, once with the
default configuration and once with the option under test, and records what
it observed: a ``sizeof`` from running the program, or the exported symbol
names from ``nm``. The receipt this writes is what
``abiforge/run/knowledge_export.py`` resolves a rule's witnesses against, so
a rule ships only for an effect a compiler was actually seen to have.

    python -m abiforge.run.knowledge_witness abiforge/receipts/knowledge

A probe whose option made no difference is recorded with ``changed: false``;
the exporter refuses such a witness. That is the point: ``-malign-double`` has
no effect on x86-64 and is recorded as such.
"""

from __future__ import annotations

import argparse
import json
import platform
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from shutil import which

FAMILIES = {"gcc": ("gcc", "g++"), "clang": ("clang", "clang++")}

_SIZEOF_MAIN = '#include <stdio.h>\n{decl}\nint main(void) {{ printf("%zu", sizeof({expr})); return 0; }}\n'


@dataclass(frozen=True)
class SizeProbe:
    """``sizeof(expr)`` with and without *flags*."""

    id: str
    flags: tuple[str, ...]
    decl: str
    expr: str


@dataclass(frozen=True)
class MangleProbe:
    """The C++ symbols a translation unit exports with and without *flags*."""

    id: str
    flags: tuple[str, ...]
    source: str
    marker: str


PROBES: tuple[SizeProbe | MangleProbe, ...] = (
    SizeProbe(
        "fpack-struct", ("-fpack-struct",), "struct S { char c; int i; };", "struct S"
    ),
    SizeProbe("fshort-enums", ("-fshort-enums",), "enum E { A, B };", "enum E"),
    SizeProbe(
        "mms-bitfields",
        ("-mms-bitfields",),
        "struct S { char a : 4; int b : 4; };",
        "struct S",
    ),
    SizeProbe(
        "malign-double",
        ("-malign-double",),
        "struct S { char c; double d; };",
        "struct S",
    ),
    MangleProbe(
        "glibcxx-dual-abi",
        ("-D_GLIBCXX_USE_CXX11_ABI=0",),
        "#include <string>\nvoid probe(std::string) {}\n",
        "__cxx11",
    ),
)


def _run(cmd: list[str], cwd: Path) -> str:
    return subprocess.run(
        cmd, cwd=cwd, check=True, capture_output=True, text=True, timeout=120
    ).stdout


def _sizeof(cc: str, probe: SizeProbe, flags: tuple[str, ...], work: Path) -> int:
    src = work / "probe.c"
    src.write_text(
        _SIZEOF_MAIN.format(decl=probe.decl, expr=probe.expr), encoding="utf-8"
    )
    exe = work / "probe"
    _run([cc, *flags, "-o", str(exe), str(src)], work)
    return int(_run([str(exe)], work))


def _symbols(
    cxx: str, probe: MangleProbe, flags: tuple[str, ...], work: Path
) -> list[str]:
    src = work / "probe.cc"
    src.write_text(probe.source, encoding="utf-8")
    obj = work / "probe.o"
    _run([cxx, *flags, "-c", "-o", str(obj), str(src)], work)
    out = _run(["nm", "--defined-only", "-g", str(obj)], work)
    return sorted(line.split()[-1] for line in out.splitlines() if " T " in line)


def observe(family: str, probe: SizeProbe | MangleProbe) -> dict[str, object]:
    cc, cxx = FAMILIES[family]
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        if isinstance(probe, SizeProbe):
            base, with_flags = (_sizeof(cc, probe, f, work) for f in ((), probe.flags))
            changed = base != with_flags
        else:
            base, with_flags = (
                _symbols(cxx, probe, f, work) for f in ((), probe.flags)
            )
            changed = any(probe.marker in s for s in base) != any(
                probe.marker in s for s in with_flags
            )
    return {
        "probe": probe.id,
        "family": family,
        "flags": list(probe.flags),
        "default": base,
        "with_flags": with_flags,
        "changed": changed,
    }


def toolchain_key(family: str) -> tuple[str, str] | None:
    """``("gcc13", "<version banner>")`` for an installed *family*, else ``None``."""
    cc = FAMILIES[family][0]
    if which(cc) is None:
        return None
    banner = _run([cc, "--version"], Path.cwd()).splitlines()[0]
    match = re.search(r"(\d+)\.\d+(?:\.\d+)?", banner)
    return (f"{family}{match.group(1)}", banner) if match else None


def campaign(families: list[str]) -> dict[str, object]:
    toolchains: dict[str, str] = {}
    observations: list[dict[str, object]] = []
    for family in families:
        key = toolchain_key(family)
        if key is None:
            continue
        toolchains[key[0]] = key[1]
        for probe in PROBES:
            observations.append({"toolchain": key[0], **observe(family, probe)})
    return {
        "command": "python -m abiforge.run.knowledge_witness " + " ".join(sys.argv[1:]),
        "host": {"system": platform.system(), "machine": platform.machine()},
        "toolchains": toolchains,
        "observations": observations,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out", type=Path, help="receipt directory")
    parser.add_argument("--family", default="gcc,clang")
    args = parser.parse_args(argv)
    receipt = campaign(args.family.split(","))
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "receipt.json").write_text(
        json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
