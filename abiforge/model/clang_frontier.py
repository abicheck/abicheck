# SPDX-License-Identifier: Apache-2.0
"""Bounded Clang 19 Linux interventions left by the two x86-64 campaigns."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product

from abiforge.model.clang_abi import HISTORIES

I386 = "--target=i386-linux-gnu"
AMD64 = "--target=x86_64-linux-gnu"
GRID = tuple(product(range(4), range(4), range(2)))
Cell = tuple[int, int, int]


def cell_id(cell: Cell) -> str:
    return "".join(map(str, cell))


def representative(cell: Cell) -> Cell:
    ret, stack, align = cell
    return int(HISTORIES[ret][-1]), int(HISTORIES[stack][-1]), align


def schedule(full: bool) -> tuple[Cell, ...]:
    return tuple(c for c in GRID if full or representative(c) == c)


def options(cell: Cell) -> tuple[str, ...]:
    ret, stack, align = cell
    return (
        I386,
        *(
            "-freg-struct-return" if b else "-fpcc-struct-return"
            for b in HISTORIES[ret]
        ),
        *("-mrtd" if b else "-mno-rtd" for b in HISTORIES[stack]),
        *(("-malign-double",) if align else ()),
    )


def expected(cell: Cell) -> list[str]:
    ret, stack, align = representative(cell)
    cc = "stdcall" if stack else "cdecl"
    return [cc + (" i32" if ret else " sret"), cc + " i32", str(16 if align else 12)]


@dataclass(frozen=True)
class Trial:
    name: str
    flags: tuple[str, str]
    header: str
    body: str
    values: tuple[str, str]
    cpp: bool = True


_CALLBACK = 'extern "C" int run(void (*cb)());'
_CATCH = "int run(void (*cb)()){try{cb();return 0;}catch(...){return 1;}}"
_EXCEPTIONS = (
    "-fdwarf-exceptions",
    "-fignore-exceptions",
    "-fseh-exceptions",
    "-fsjlj-exceptions",
)
TRIALS = (
    Trial(
        "platform",
        ("-fno-define-target-os-macros", "-fdefine-target-os-macros"),
        """#if defined(TARGET_OS_LINUX) && TARGET_OS_LINUX
typedef long Count;
#else
typedef int Count;
#endif
struct Packet {Count n;};
int measure(struct Packet *);""",
        "int measure(struct Packet *p){return sizeof(*p);}",
        ("4", "8"),
        False,
    ),
    Trial(
        "target",
        (AMD64, I386),
        "struct Packet {long n;}; int measure(struct Packet *);",
        "int measure(struct Packet *p){return sizeof(*p);}",
        ("8", "4"),
        False,
    ),
    Trial(
        "language",
        ("-x c", "-x c++"),
        "int f(int);",
        "int f(int x){return x;}",
        ("f", "_Z1fi"),
    ),
    Trial(
        "flex",
        ("-fstrict-flex-arrays=0", "-fstrict-flex-arrays=3"),
        "struct Packet {unsigned n;int a[1];}; long bound(struct Packet*);",
        "long bound(struct Packet*p){return __builtin_object_size(p->a,1);}",
        ("-1", "4"),
        False,
    ),
    Trial(
        "microsoft-version",
        ("-fms-compatibility-version=19.28", "-fmsc-version=1928"),
        "int f(int);",
        "int f(int x){return x;}",
        ("19.28", "19.28"),
    ),
    Trial(
        "itanium",
        ("", "-fc++-abi=itanium"),
        "int f(int);",
        "int f(int x){return x;}",
        ("_Z1fi", "_Z1fi"),
    ),
    Trial(
        "lto",
        ("-flto=auto", "-flto=jobserver"),
        "int f(int);",
        "int f(int x){return x;}",
        ("full", "full"),
    ),
    Trial(
        "destructor",
        ("-fuse-cxa-atexit", "-fno-use-cxa-atexit"),
        'extern "C" int revision();',
        "static volatile int n; namespace {struct X{~X(){n=1;}}; X value;} int revision(){return n;}",
        ("__cxa_atexit", "atexit"),
    ),
    Trial(
        "legacy-delete",
        (
            "-fvisibility-global-new-delete=force-default",
            "-fvisibility-global-new-delete-hidden",
        ),
        "void operator delete(void*) noexcept;",
        "void operator delete(void*) noexcept {}",
        ("present", "absent"),
    ),
    *(
        Trial(name, (_EXCEPTIONS[0], flag), _CALLBACK, _CATCH, ("v0", value))
        for name, flag, value in zip(
            ("ignore", "seh", "sjlj"),
            _EXCEPTIONS[1:],
            ("none", "seh0", "sj0"),
            strict=True,
        )
    ),
)

# Strict Clang 19 diagnostic checks. Never convert rejection into detection.
LIMITS = {
    "-mcpu=x86-64": "target",
    "-regcall4": "unused",
    "-fasync-exceptions": "unused",
    "-fno-rtti-data": "unused",
    "-fxl-pragma-pack": "unused",
}
