"""Witness the compiler effects the knowledge pack's rules claim (ADR-098 D2).

Each probe builds one tiny program twice with a real compiler, once with the
default configuration and once with the option under test, and records what
it observed: a ``sizeof`` from running the program, or the exported symbol
names from ``nm``. The receipt this writes is what
``abiforge/run/knowledge_export.py`` resolves a rule's witnesses against, so
a rule ships only for an effect a compiler was actually seen to have.

    python -m abiforge.run.knowledge_witness abiforge/receipts/knowledge --matrix

``--matrix`` runs every versioned driver installed (``gcc-10`` … ``clang-19``),
so a rule's witnessed span covers each compiler version it was seen on (D8).

A probe whose option made no difference is recorded with ``changed: false``;
the exporter refuses such a witness. That is the point: ``-malign-double`` has
no effect on x86-64 and is recorded as such.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from shutil import which

FAMILIES = {"gcc": ("gcc", "g++"), "clang": ("clang", "clang++")}


@dataclass(frozen=True)
class Compiler:
    """One compiler a campaign runs: its family and C/C++ drivers."""

    family: str
    cc: str
    cxx: str


def default_compilers(families: list[str]) -> list[Compiler]:
    """Each family's unversioned drivers (``gcc``/``g++``, ``clang``/``clang++``)."""
    return [Compiler(f, *FAMILIES[f]) for f in families]


def matrix_compilers(families: list[str], search: list[Path]) -> list[Compiler]:
    """Every versioned driver pair installed on *search* (``gcc-12``/``g++-12``,
    ``clang-17``/``clang++-17``), oldest major first.

    Drivers are kept as absolute paths, so a campaign runs the compiler that
    was discovered even when *search* is not on ``PATH``."""
    found: dict[tuple[str, int], Compiler] = {}
    for d in (p.resolve() for p in search):
        for f in families:
            cc_name, cxx_name = FAMILIES[f]
            for path in d.glob(f"{cc_name}-[0-9]*"):
                major = path.name[len(cc_name) + 1 :]
                if not major.isdigit():
                    continue
                cxx = d / f"{cxx_name}-{major}"
                if cxx.exists():
                    found.setdefault((f, int(major)), Compiler(f, str(path), str(cxx)))
    return [found[k] for k in sorted(found)]


_SIZEOF_MAIN = '#include <stdio.h>\n{decl}\nint main(void) {{ printf("%zu", sizeof({expr})); return 0; }}\n'


@dataclass(frozen=True)
class SizeProbe:
    """``sizeof(expr)`` with and without *flags*, compiled as C or C++."""

    id: str
    flags: tuple[str, ...]
    decl: str
    expr: str
    cxx: bool = False


_VALUE_MAIN = '#include <stdio.h>\n{decl}\nint main(void) {{ printf("%d", (int)({expr})); return 0; }}\n'


@dataclass(frozen=True)
class ValueProbe:
    """The integer value of *expr* at run time, with and without *flags*.

    For effects that keep every size but change a value, such as the
    signedness of plain ``char``."""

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


@dataclass(frozen=True)
class ExportProbe:
    """Whether a shared library exports *marker* with and without *flags*,
    compiled as C or C++."""

    id: str
    flags: tuple[str, ...]
    source: str
    marker: str
    cxx: bool = False


@dataclass(frozen=True)
class ConsumerProbe:
    """A consumer built against the default library, then run against the
    library rebuilt with *flags*.

    The library (``libprobe.so``, C) builds *source* with ``probe.h``
    (*header*) on the include path; the consumer includes only ``probe.h``
    and calls what it declares. The observation records whether the library
    exports *marker* and whether the consumer, linked against the default
    build, still loads and prints *expect* when run against the rebuilt one."""

    id: str
    flags: tuple[str, ...]
    header: str
    source: str
    consumer: str
    marker: str
    expect: str


Probe = SizeProbe | ValueProbe | MangleProbe | ExportProbe | ConsumerProbe

#: libstdc++ templates probed under ``-D_GLIBCXX_DEBUG``, with the header
#: and a spelling of one specialization. ``string`` and ``array`` are probed
#: as negative controls: debug mode leaves their layout alone.
GLIBCXX_DEBUG_TEMPLATES: tuple[tuple[str, str, str], ...] = (
    ("list", "list", "std::list<int>"),
    ("forward_list", "forward_list", "std::forward_list<int>"),
    ("deque", "deque", "std::deque<int>"),
    ("map", "map", "std::map<int, int>"),
    ("multimap", "map", "std::multimap<int, int>"),
    ("set", "set", "std::set<int>"),
    ("multiset", "set", "std::multiset<int>"),
    ("unordered_map", "unordered_map", "std::unordered_map<int, int>"),
    ("unordered_multimap", "unordered_map", "std::unordered_multimap<int, int>"),
    ("unordered_set", "unordered_set", "std::unordered_set<int>"),
    ("unordered_multiset", "unordered_set", "std::unordered_multiset<int>"),
    ("string", "string", "std::string"),
    ("array", "array", "std::array<int, 2>"),
)

PROBES: tuple[Probe, ...] = (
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
    SizeProbe(
        "fshort-wchar",
        ("-fshort-wchar",),
        "#include <stddef.h>\nstruct S { wchar_t w; };",
        "struct S",
    ),
    SizeProbe(
        "mlong-double-64",
        ("-mlong-double-64",),
        "struct S { long double d; };",
        "struct S",
    ),
    SizeProbe(
        "glibcxx-debug",
        ("-D_GLIBCXX_DEBUG",),
        "#include <vector>\nstruct S { std::vector<int> v; };",
        "S",
        cxx=True,
    ),
    ExportProbe(
        "fvisibility-hidden",
        ("-fvisibility=hidden",),
        "int probe_api(void) { return 1; }\n",
        "probe_api",
    ),
    ExportProbe(
        "fno-rtti",
        ("-fno-rtti",),
        "struct Shape { virtual ~Shape(); virtual int area() const; };\n"
        "Shape::~Shape() {}\nint Shape::area() const { return 0; }\n",
        "_ZTI5Shape",
        cxx=True,
    ),
    MangleProbe(
        "fabi-version-vector",
        ("-fabi-version=2",),
        "typedef int v4si __attribute__((vector_size(16)));\nvoid probe(v4si) {}\n",
        "U8__vector",
    ),
    ConsumerProbe(
        "hide-undeclared-exports",
        ("-fvisibility=hidden",),
        '#define PROBE_API __attribute__((visibility("default")))\n'
        "PROBE_API int probe_api(void);\n",
        '#include "probe.h"\n'
        "int probe_detail(void) { return 41; }\n"
        "int probe_api(void) { return probe_detail() + 1; }\n",
        '#include <stdio.h>\n#include "probe.h"\n'
        'int main(void) { printf("%d", probe_api()); return 0; }\n',
        "probe_detail",
        "42",
    ),
    ValueProbe(
        "funsigned-char",
        ("-funsigned-char",),
        "",
        "(char)-1 < 0",
    ),
    *(
        SizeProbe(
            f"glibcxx-debug-{name}",
            ("-D_GLIBCXX_DEBUG",),
            f"#include <{header}>\nstruct S {{ {spelling} v; }};",
            "S",
            cxx=True,
        )
        for name, header, spelling in GLIBCXX_DEBUG_TEMPLATES
    ),
)


def _run(cmd: list[str], cwd: Path) -> str:
    return subprocess.run(
        cmd, cwd=cwd, check=True, capture_output=True, text=True, timeout=120
    ).stdout


def _sizeof(cc: str, probe: SizeProbe, flags: tuple[str, ...], work: Path) -> int:
    src = work / ("probe.cc" if probe.cxx else "probe.c")
    src.write_text(
        _SIZEOF_MAIN.format(decl=probe.decl, expr=probe.expr), encoding="utf-8"
    )
    exe = work / "probe"
    _run([cc, *flags, "-o", str(exe), str(src)], work)
    return int(_run([str(exe)], work))


def _value(cc: str, probe: ValueProbe, flags: tuple[str, ...], work: Path) -> int:
    src = work / "probe.c"
    src.write_text(
        _VALUE_MAIN.format(decl=probe.decl, expr=probe.expr), encoding="utf-8"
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


def _exports(cc: str, probe: ExportProbe, flags: tuple[str, ...], work: Path) -> bool:
    src = work / ("probe.cc" if probe.cxx else "probe.c")
    src.write_text(probe.source, encoding="utf-8")
    lib = work / "libprobe.so"
    _run([cc, *flags, "-shared", "-fPIC", "-o", str(lib), str(src)], work)
    out = _run(["nm", "-D", "--defined-only", str(lib)], work)
    return any(line.split()[-1] == probe.marker for line in out.splitlines())


def _consumer(
    cc: str, probe: ConsumerProbe, flags: tuple[str, ...], work: Path
) -> dict[str, bool]:
    (work / "probe.h").write_text(probe.header, encoding="utf-8")
    (work / "probe.c").write_text(probe.source, encoding="utf-8")
    (work / "consumer.c").write_text(probe.consumer, encoding="utf-8")
    built = {}
    for name, extra in (("base", ()), ("new", flags)):
        (work / name).mkdir(exist_ok=True)
        lib = work / name / "libprobe.so"
        soname = "-Wl,-soname,libprobe.so"
        _run(
            [cc, *extra, "-shared", "-fPIC", soname, "-I.", "-o", str(lib), "probe.c"],
            work,
        )
        built[name] = lib
    exe = work / "consumer"
    _run([cc, "-I.", "-o", str(exe), "consumer.c", "-Lbase", "-lprobe"], work)
    out = _run(["nm", "-D", "--defined-only", str(built["new"])], work)
    run = subprocess.run(
        [str(exe)],
        cwd=work,
        capture_output=True,
        text=True,
        timeout=120,
        env={**os.environ, "LD_LIBRARY_PATH": str(work / "new")},
    )
    return {
        "exports_marker": any(
            line.split()[-1] == probe.marker for line in out.splitlines()
        ),
        "consumer_runs": run.returncode == 0 and run.stdout == probe.expect,
    }


def _measure(
    compiler: Compiler, probe: Probe, flags: tuple[str, ...], work: Path
) -> object:
    cc, cxx = compiler.cc, compiler.cxx
    if isinstance(probe, SizeProbe):
        return _sizeof(cxx if probe.cxx else cc, probe, flags, work)
    if isinstance(probe, ValueProbe):
        return _value(cc, probe, flags, work)
    if isinstance(probe, ExportProbe):
        return _exports(cxx if probe.cxx else cc, probe, flags, work)
    if isinstance(probe, ConsumerProbe):
        return _consumer(cc, probe, flags, work)
    return _symbols(cxx, probe, flags, work)


def _changed(probe: Probe, base: object, with_flags: object) -> bool:
    if isinstance(probe, MangleProbe):
        assert isinstance(base, list) and isinstance(with_flags, list)
        return any(probe.marker in s for s in base) != any(
            probe.marker in s for s in with_flags
        )
    return base != with_flags


#: Driver diagnostics that mean "this compiler does not take the option", the
#: only failure recorded as an observation rather than raised.
_UNSUPPORTED_OPTION_MARKERS = (
    "unknown argument",  # clang
    "unrecognized command-line option",  # gcc
    "unrecognized command line option",  # older gcc
    "unsupported option",
)


def _rejects_option(stderr: str) -> bool:
    return any(m in stderr for m in _UNSUPPORTED_OPTION_MARKERS)


def observe(compiler: Compiler, probe: Probe) -> dict[str, object]:
    """One probe on one compiler. A compiler that rejects the option is recorded
    with its error and ``changed: false``, so no rule can cite it as a witness;
    any other failure (probe build, run or ``nm``) raises and writes no receipt."""
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        base = _measure(compiler, probe, (), work)
        try:
            with_flags = _measure(compiler, probe, probe.flags, work)
        except subprocess.CalledProcessError as exc:
            if not _rejects_option(exc.stderr or ""):
                raise  # a probe or nm failure is not an observation
            return {
                "probe": probe.id,
                "family": compiler.family,
                "flags": list(probe.flags),
                "default": base,
                "error": (exc.stderr or "").strip().splitlines()[-1:],
                "changed": False,
            }
        changed = _changed(probe, base, with_flags)
    return {
        "probe": probe.id,
        "family": compiler.family,
        "flags": list(probe.flags),
        "default": base,
        "with_flags": with_flags,
        "changed": changed,
    }


def toolchain_key(compiler: Compiler) -> tuple[str, str] | None:
    """``("gcc13", "<version banner>")`` for an installed *compiler*, else ``None``."""
    if which(compiler.cc) is None:
        return None
    banner = _run([compiler.cc, "--version"], Path.cwd()).splitlines()[0]
    match = re.search(r"(\d+)\.\d+(?:\.\d+)?", banner)
    return (f"{compiler.family}{match.group(1)}", banner) if match else None


def campaign(compilers: list[Compiler]) -> dict[str, object]:
    """Every probe on every compiler; two drivers of one major version (the
    unversioned ``gcc`` and ``gcc-13``) are run once."""
    toolchains: dict[str, str] = {}
    observations: list[dict[str, object]] = []
    for compiler in compilers:
        key = toolchain_key(compiler)
        if key is None or key[0] in toolchains:
            continue
        toolchains[key[0]] = key[1]
        for probe in PROBES:
            observations.append({"toolchain": key[0], **observe(compiler, probe)})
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
    parser.add_argument(
        "--matrix",
        action="store_true",
        help="run every versioned driver installed on PATH (gcc-N, clang-N)",
    )
    args = parser.parse_args(argv)
    families = args.family.split(",")
    compilers = (
        matrix_compilers(families, [Path(p) for p in os.get_exec_path()])
        if args.matrix
        else default_compilers(families)
    )
    receipt = campaign(compilers)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "receipt.json").write_text(
        json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
