# SPDX-License-Identifier: Apache-2.0
"""Finite Linux x86-64 C++17 probes for individual build-option transitions.

The oracle is a single exported object's byte size or one name's presence.
It says nothing about unmeasured types, callers, or checker verdicts.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Probe:
    name: str
    spellings: tuple[str, ...]  # Exact help tokens, including vendor alternatives.
    source: str
    new: tuple[str, ...]
    old: tuple[str, ...] = ()
    # None measures the size of "sample". Function code size is never an ABI oracle.
    export: str | None = None


_DEFINE = ("-D<macro>[=<val>]", "-D")
_LINK = ("-Wl,<options>", "-Wl,<arg>")
_API = 'extern "C" int route() {return 7;} extern "C" int keep() {return 1;}'
_WIDTH = """
#ifdef ABI_WIDE
using Width = long long;
#else
using Width = int;
#endif
extern "C" { Width sample; }
"""
_ISA = """
#ifdef __AVX2__
using Block = float __attribute__((vector_size(32)));
#else
using Block = float __attribute__((vector_size(16)));
#endif
extern "C" { Block sample; }
"""
PROBES = (
    Probe(
        "packing",
        ("-fpack-struct=<number>", "-fpack-struct=<value>"),
        'struct Row {char tag; long long value;}; extern "C" { Row sample; }',
        ("-fpack-struct=2",),
    ),
    Probe(
        "enum",
        ("-fshort-enums",),
        'enum E {a,b}; extern "C" { E sample; }',
        ("-fshort-enums",),
    ),
    Probe(
        "wchar",
        ("-fshort-wchar",),
        'extern "C" { wchar_t sample; }',
        ("-fshort-wchar",),
    ),
    Probe(
        "long-double",
        ("-mlong-double-64",),
        'extern "C" { long double sample; }',
        ("-mlong-double-64",),
    ),
    Probe(
        "bitfields",
        ("-mms-bitfields",),
        'struct Bits {unsigned char a:4; unsigned b:4; unsigned char c:4;}; extern "C" { Bits sample; }',
        ("-mms-bitfields",),
    ),
    Probe("feature-macro", _DEFINE, _WIDTH, ("-DABI_WIDE=1",)),
    Probe(
        "undefine-feature",
        ("-U<macro>", "-U"),
        _WIDTH,
        ("-DABI_WIDE=1", "-UABI_WIDE"),
        ("-DABI_WIDE=1",),
    ),
    Probe(
        "libstdcxx-string",
        _DEFINE,
        '#include <string>\nextern "C" { std::string sample; }',
        ("-D_GLIBCXX_USE_CXX11_ABI=0",),
        ("-D_GLIBCXX_USE_CXX11_ABI=1",),
    ),
    Probe(
        "libstdcxx-debug-vector",
        _DEFINE,
        '#include <vector>\nextern "C" { std::vector<int> sample; }',
        ("-D_GLIBCXX_DEBUG",),
    ),
    Probe(
        "visibility",
        ("-fvisibility=[default|internal|hidden|protected]", "-fvisibility=<value>"),
        _API,
        ("-fvisibility=hidden",),
        export="route",
    ),
    Probe(
        "version-script",
        _LINK,
        _API,
        ("-Wl,--version-script=exports.map",),
        export="route",
    ),
    Probe(
        "rtti",
        ("-fno-rtti", "-frtti"),
        "struct I {virtual int f();}; int I::f(){return 1;}",
        ("-fno-rtti",),
        export="_ZTI1I",
    ),
    Probe(
        "throw",
        ("-fno-exceptions", "-fexceptions"),
        'extern "C" int route(){throw 1;}',
        ("-fno-exceptions",),
        export="route",
    ),
    # ISA-dependent public declarations, never run instructions on the host.
    Probe("avx2-macro", ("-mavx2",), _ISA, ("-mavx2",)),
    Probe(
        "architecture-macro", ("-march=", "-march=<value>"), _ISA, ("-march=x86-64-v3",)
    ),
    Probe("tuning-control", ("-mtune=", "-mtune=<value>"), _ISA, ("-mtune=generic",)),
    Probe("lto-export-control", ("-flto",), _API, ("-flto",), export="route"),
)


def effect(probe: Probe, before: int | bool, after: int | bool) -> str:
    if probe.export:
        if before is not True or type(after) is not bool:
            raise ValueError(
                f"{probe.name}: missing baseline export or invalid presence"
            )
        return "same-observation" if after else "export-lost"
    if any(type(value) is not int or value <= 0 for value in (before, after)):
        raise ValueError(f"{probe.name}: expected positive object sizes")
    return "size-changed" if before != after else "same-observation"
