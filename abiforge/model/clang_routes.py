# SPDX-License-Identifier: Apache-2.0
"""Directed upgrades across equivalent deliveries of one Clang setting."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product


@dataclass(frozen=True)
class Route:
    name: str
    choices: tuple[str, str, str, str]
    header: str
    body: str
    subject: str = "Packet"
    cxx: bool = False
    probe: str = "size"
    values: tuple[str, str] = ("4", "8")


def overrides(a: str, b: str) -> tuple[str, str, str, str]:
    return a, b, b + " " + a, a + " " + b


def width(
    name: str, choices: tuple[str, str, str, str], condition: str, *, cxx: bool = False
) -> Route:
    return Route(
        name,
        choices,
        f"""#if {condition}
typedef long Word;
#else
typedef int Word;
#endif
struct Packet {{ Word count; }};
int read_packet(struct Packet *);""",
        "int read_packet(struct Packet *p){ return (int)p->count; }",
        cxx=cxx,
    )


def path_choices(
    first: str, second: str, suffix: str = ""
) -> tuple[str, str, str, str]:
    return (
        f"{first} @/small{suffix}",
        f"{first} @/large{suffix}",
        f"{second} @/small{suffix}",
        f"{second} @/large{suffix}",
    )


def private(name: str, choices: tuple[str, str, str, str]) -> Route:
    return Route(
        name,
        choices,
        'extern "C" int square(int);',
        "int square(int a){return a*a;}",
        "square",
        True,
        "private",
        ("off", "on"),
    )


def lto(name: str, first: str, second: str) -> Route:
    return exported(
        name,
        (
            f"{first} -fvisibility=default",
            f"{first} -fvisibility=hidden",
            f"{second} -fvisibility=default",
            f"{second} -fvisibility=hidden",
        ),
    )


def exported(name: str, choices: tuple[str, str, str, str]) -> Route:
    return Route(
        name,
        choices,
        'extern "C" int plugin(void);',
        "int plugin(void){return 5;}",
        "plugin",
        True,
        "export",
        ("present", "absent"),
    )


ROUTES = (
    Route(
        "shuffle",
        (
            "-frandomize-layout-seed=a",
            "-frandomize-layout-seed=d",
            "-frandomize-layout-seed-file=@/small/seed",
            "-frandomize-layout-seed-file=@/large/seed",
        ),
        """struct __attribute__((randomize_layout)) Packet {int a,b,c,d,e,f,g,h,i,j;};
int read_packet(struct Packet *);""",
        "int read_packet(struct Packet *p){return p->a;}",
        probe="offset",
        values=("0", "36"),
    ),
    Route(
        "pragma",
        overrides("-fno-apple-pragma-pack", "-fapple-pragma-pack"),
        """#pragma pack(2)
#pragma pack(4)
#pragma pack()
struct Packet {char c; long d;};
#pragma pack()
int read_packet(struct Packet *);""",
        "int read_packet(struct Packet *p){return p->c;}",
        values=("16", "10"),
    ),
    width(
        "ms-extensions",
        ("-fno-declspec", "-fdeclspec", "-fno-ms-extensions", "-fms-extensions"),
        "__has_declspec_attribute(deprecated)",
        cxx=True,
    ),
    width(
        "gnu-version",
        (
            "-fgnuc-version=4.2.1",
            "-fgnuc-version=0",
            "-fno-ms-compatibility",
            "-fms-compatibility",
        ),
        "!defined(__GNUC__)",
        cxx=True,
    ),
    width(
        "reentrant",
        ("", "-pthread", "-Xpreprocessor -U_REENTRANT", "-Xpreprocessor -D_REENTRANT"),
        "defined(_REENTRANT)",
    ),
    Route(
        "search",
        path_choices("-I", "-iquote"),
        """#if __has_include("driver_shape.h")
#include "driver_shape.h"
#else
typedef int Word;
#endif
struct Packet {Word count;};
int read_packet(struct Packet *);""",
        "int read_packet(struct Packet *p){return (int)p->count;}",
    ),
    width(
        "forced",
        path_choices("-imacros", "-include", "/config.h"),
        "defined(LARGE_PACKET)",
    ),
    Route(
        "system",
        path_choices("-isystem", "-idirafter"),
        """#if __has_include(<driver_shape.h>)
#include <driver_shape.h>
#else
typedef int Word;
#endif
struct Packet {Word count;};
int read_packet(struct Packet *);""",
        "int read_packet(struct Packet *p){return (int)p->count;}",
    ),
    exported(
        "link-map",
        (
            "-Wl,--version-script=@/small/map",
            "-Wl,--version-script=@/large/map",
            "-Xlinker --version-script=@/small/map",
            "-Xlinker --version-script=@/large/map",
        ),
    ),
    exported(
        "visibility",
        ("-fvisibility=default", "-fvisibility=hidden", "", "-fvisibility-ms-compat"),
    ),
    Route(
        "delete",
        overrides(
            "-fvisibility-global-new-delete=force-default",
            "-fvisibility-global-new-delete=force-hidden",
        ),
        "void operator delete(void*) noexcept;",
        "void operator delete(void*) noexcept {}",
        "_ZdlPv",
        True,
        "export",
        ("present", "absent"),
    ),
    Route(
        "stdlib",
        overrides("-stdlib=libstdc++", "-stdlib=libc++"),
        "#include <iosfwd>\nint accept(const std::string *);",
        "int accept(const std::string *){return 0;}",
        "_Z6acceptPKNSt7__cxx1112basic_stringIcSt11char_traitsIcESaIcEEE",
        True,
        "stdlib",
        ("gnu", "llvm"),
    ),
    Route(
        "sdk",
        path_choices("-stdlib++-isystem", "-nostdinc++ -isystem"),
        """#if __has_include(<driver_shape.h>)
#include <driver_shape.h>
#else
typedef int Word;
#endif
struct Packet {Word count;};
int read_packet(struct Packet *);""",
        "int read_packet(struct Packet *p){return (int)p->count;}",
        cxx=True,
    ),
    lto("full-lto", "-flto", "-flto=full"),
    lto("thin-lto", "-flto=thin", "-fno-lto -flto=thin"),
    private(
        "vfe",
        overrides(
            "-flto=full -fno-virtual-function-elimination",
            "-flto=full -fvirtual-function-elimination",
        ),
    ),
    private("stack-align", overrides("-mstack-alignment=16", "-mstack-alignment=32")),
    private("realign", overrides("-mno-stackrealign", "-mstackrealign")),
    private("tune", overrides("-mtune=generic", "-mtune=haswell")),
    private("split", overrides("-fno-split-stack", "-fsplit-stack")),
)
CELLS = tuple(product(range(4), repeat=2))


def mode(route: Route) -> str:
    if route.name == "sdk":
        return "group"
    if route.name in {"forced", "reentrant"}:
        return "distinct"
    return "plain"


def refusal(route: Route, cell: tuple[int, int]) -> bool:
    old, new = cell
    if mode(route) == "group":
        return (old >= 2) != (new >= 2)
    return mode(route) == "distinct" and old != new and max(old, new) >= 2


def representative(route: Route, cell: tuple[int, int]) -> tuple[int, int]:
    old, new = cell
    refused = refusal(route, cell)
    return old % 2, new % 2 + (2 if refused else 0)


def schedule(route: Route, full: bool) -> tuple[tuple[int, int], ...]:
    if full:
        return CELLS
    return tuple(cell for cell in CELLS if cell == representative(route, cell))
