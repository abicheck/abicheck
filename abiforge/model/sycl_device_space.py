# SPDX-License-Identifier: Apache-2.0
"""The closed space of SYCL device-interface edits: every state of a device
entity, and every ordered pair of states of one family.

A library built with a SYCL compiler carries a second interface besides its host
symbols: kernels that a client finds by name and launches with its own arguments,
specialization constants and device globals that it sets, device functions that its
kernels call, and one image per kind of device. ``formal/lean/AbiLean/
SyclDeviceInterface.lean`` states the same families and proves which old client
each pair breaks. ``run/sycl_device_cells.py`` builds the states.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from functools import cache
from itertools import combinations, permutations, product

#: Argument type -> how the kernel reads it. A ``dead`` argument is one that the
#: kernel takes and never reads: DPC++ removes it from the device code.
ARGUMENTS = {
    "i32": "int",
    "f32": "float",
    "i64": "long",
    "ptr": "int *",
    "record": "pair",
    "accessor": "sycl::accessor<int, 1>",
    "local": "sycl::local_accessor<int, 1>",
    "dead": "int",
}
TARGETS = ("spir64", "spir64_x86_64", "spir64_gen", "nvptx64")
#: The named members of the constant's struct. ``d`` has the type of ``a``.
MEMBERS = {"a": "int", "b": "float", "c": "long", "d": "int"}
GLOBALS = {"i32": "int", "f32": "float", "i64": "long", "i32x4": "int[4]"}
PARAMETERS = {
    "i32": ("int",),
    "f32": ("float",),
    "i64": ("long",),
    "i32,i32": ("int", "int"),
    "ptr": ("int *",),
}


def _argument_states() -> tuple[str, ...]:
    return tuple(
        "+".join(names) or "none"
        for length in range(3)
        for names in product(ARGUMENTS, repeat=length)
    )


def _image_states() -> tuple[str, ...]:
    sets = [
        "+".join(names)
        for length in range(1, len(TARGETS) + 1)
        for names in combinations(TARGETS, length)
    ]
    return tuple(f"{names}/{pack}" for pack in ("plain", "zstd") for names in sets)


def _constant_states() -> tuple[str, ...]:
    lists = [
        "+".join(names) for length in (1, 2) for names in permutations(MEMBERS, length)
    ]
    return ("absent", *(f"{names}/{value}" for value in "01" for names in lists))


def _global_states() -> tuple[str, ...]:
    return (
        "absent",
        *(f"{name}/{scope}" for scope in ("shared", "image") for name in GLOBALS),
    )


def _function_states() -> tuple[str, ...]:
    return (
        "absent",
        *(
            f"{linkage}/{returned}/{parameters}"
            for linkage in ("cxx", "c")
            for returned in ("i32", "f32")
            for parameters in PARAMETERS
        ),
    )


def _launch_states() -> tuple[str, ...]:
    return tuple(
        "/".join(choice)
        for choice in product(
            ("i32", "i64"),
            ("any", "fp64"),
            ("any", "8", "16"),
            ("any", "8", "16"),
            ("i32", "i64"),
        )
    )


def _name_states() -> tuple[str, ...]:
    return tuple(
        f"{names}/{unnamed}"
        for unnamed in ("none", "first", "second")
        for names in ("none", "one", "two", "one+two")
    )


#: Most used first: every kernel takes arguments, and every library has a name
#: and an image. The published libraries export few device functions and globals.
FAMILIES: dict[str, tuple[str, ...]] = {
    "arguments": _argument_states(),
    "names": _name_states(),
    "images": _image_states(),
    "launch": _launch_states(),
    "constant": _constant_states(),
    "function": _function_states(),
    "global": _global_states(),
}


@dataclass(frozen=True)
class Cell:
    family: str
    old: str
    new: str

    @property
    def name(self) -> str:
        return f"{self.family}:{self.old}->{self.new}"


def cells(families: Iterable[str] = tuple(FAMILIES)) -> Iterator[Cell]:
    for family in families:
        for old, new in product(FAMILIES[family], repeat=2):
            if old != new:
                yield Cell(family, old, new)


@cache
def cell_count(family: str) -> int:
    states = len(FAMILIES[family])
    return states * (states - 1)


@dataclass(frozen=True)
class Library:
    """One state as SYCL source, and the flags beyond ``-fsycl`` it needs."""

    header: str
    source: str
    flags: tuple[str, ...] = ()


_HEADER = """#pragma once
#include <sycl/sycl.hpp>
#ifndef SYCL_EXTERNAL
#define SYCL_EXTERNAL
#endif
{declarations}
void run(sycl::queue &q, int *out);
"""
#: Each family's library answers through ``out``: a client reads what the kernel
#: saw. ``sy_kernel`` is the kernel that a client can name.
_KERNEL = """{{
  int seen = 0;
{body}
  out[0] = seen;
}}
"""


def _functor(fields: str, attributes: str, body: str, handler: bool) -> tuple[str, str]:
    parameters = "sycl::nd_item<1> it" + (
        ", sycl::kernel_handler kh" if handler else ""
    )
    return (
        f"struct sy_kernel {{\n  int *out;\n{fields}"
        f"  void operator()({parameters}) const;\n}};\n",
        f"{attributes}void sy_kernel::operator()({parameters}) const "
        + _KERNEL.format(body=body),
    )


_SUBMIT = """
void run(sycl::queue &q, int *out) {{
{before}
  q.submit([&](sycl::handler &h) {{
    sy_kernel kernel{{out{values}}};
    h.parallel_for(sycl::nd_range<1>({size}, {size}), kernel);
  }}).wait_and_throw();
}}
"""

#: What the kernel adds to ``seen`` for a live argument, and the host value.
_READS = {
    "i32": ("{0}", "1"),
    "f32": ("static_cast<int>({0})", "2.0f"),
    "i64": ("static_cast<int>({0})", "3L"),
    "ptr": ("*{0}", "out + 1"),
    "record": ("{0}.x + {0}.y", "pair{5, 6}"),
    "accessor": ("{0}[0]", "sycl::accessor<int, 1>(data, h)"),
    "local": ("({0}[0] = 7)", "sycl::local_accessor<int, 1>(4, h)"),
    "dead": ("", "4"),
}


def _arguments(state: str) -> Library:
    names = [] if state == "none" else state.split("+")
    fields = "".join(f"  {ARGUMENTS[t]} a{i};\n" for i, t in enumerate(names))
    body = "\n".join(
        f"  seen += {10**i} * ({_READS[t][0].format(f'a{i}')});"
        for i, t in enumerate(names)
        if t != "dead"
    )
    declared, defined = _functor(fields, "", body, False)
    values = "".join(f", {_READS[t][1]}" for t in names)
    return Library(
        _HEADER.format(declarations="struct pair { int x; int y; };\n" + declared),
        '#include "api.h"\n'
        + defined
        + _SUBMIT.format(
            before="  int four[1] = {4};\n  sycl::buffer<int, 1> data(four, 1);",
            values=values,
            size=4,
        ),
    )


def _launch(state: str) -> Library:
    argument, aspect, group, sub_group, constant = state.split("/")
    attributes = "".join(
        (
            "[[sycl::device_has(sycl::aspect::fp64)]] " if aspect != "any" else "",
            f"[[sycl::reqd_work_group_size({group})]] " if group != "any" else "",
            f"[[sycl::reqd_sub_group_size({sub_group})]] "
            if sub_group != "any"
            else "",
        )
    )
    declared, defined = _functor(
        f"  {ARGUMENTS[argument]} a0;\n",
        attributes,
        "  seen = static_cast<int>(a0) + "
        "static_cast<int>(kh.get_specialization_constant<cfg>());",
        True,
    )
    return Library(
        _HEADER.format(
            declarations=f"inline constexpr sycl::specialization_id<{ARGUMENTS[constant]}>"
            f" cfg{{9}};\n{declared}"
        ),
        '#include "api.h"\n'
        + defined
        + _SUBMIT.format(
            before="", values=", 1", size=group if group != "any" else "16"
        ),
    )


def _constant(state: str) -> Library:
    declared, body = "", ""
    if state != "absent":
        names, value = state.split("/")
        members = names.split("+")
        declared = (
            "struct config { "
            + " ".join(f"{MEMBERS[name]} {name};" for name in members)
            + " };\ninline constexpr sycl::specialization_id<config> "
            + f"cfg{{config{{{', '.join([value] * len(members))}}}}};\n"
        )
        body = "  auto value = kh.get_specialization_constant<cfg>();\n" + "\n".join(
            f"  seen += static_cast<int>(value.{name}) * {10**i};"
            for i, name in enumerate(members)
        )
    kernel, defined = _functor(
        "",
        "",
        "  seen += 1000 * kh.get_specialization_constant<keep>();\n" + body,
        True,
    )
    return Library(
        _HEADER.format(
            declarations="inline constexpr sycl::specialization_id<int> keep{7};\n"
            + declared
            + kernel
        ),
        '#include "api.h"\n' + defined + _SUBMIT.format(before="", values="", size=4),
    )


_EXPERIMENTAL = "sycl::ext::oneapi::experimental"


def _global(state: str) -> Library:
    declared, body, defined = "", "", ""
    if state != "absent":
        name, scope = state.split("/")
        properties = (
            f", decltype({_EXPERIMENTAL}::properties("
            f"{_EXPERIMENTAL}::device_image_scope))"
            if scope == "image"
            else ""
        )
        spelled = f"{_EXPERIMENTAL}::device_global<{GLOBALS[name]}{properties}> dg"
        declared, defined = f"extern {spelled};\n", f"{spelled};\n"
        element = "dg[0]" if name == "i32x4" else "dg.get()"
        body = f"  seen = static_cast<int>({element});"
    kernel, operator = _functor("", "", body, False)
    return Library(
        _HEADER.format(declarations=declared + kernel),
        '#include "api.h"\n'
        + defined
        + operator
        + _SUBMIT.format(before="", values="", size=4),
    )


def _function(state: str) -> Library:
    declared = defined = ""
    if state != "absent":
        linkage, returned, parameters = state.split("/")
        types = PARAMETERS[parameters]
        prefix = 'extern "C" ' if linkage == "c" else ""
        result = GLOBALS[returned]
        body = " + ".join(
            f"static_cast<{result}>({'*' if '*' in t else ''}p{i})"
            for i, t in enumerate(types)
        )
        declared = f"{prefix}SYCL_EXTERNAL {result} dfun({', '.join(types)});\n"
        listed = ", ".join(f"{t} p{i}" for i, t in enumerate(types))
        defined = (
            f"{prefix}SYCL_EXTERNAL {result} dfun({listed}) {{ return {body}; }}\n"
        )
    kernel, operator = _functor("", "", "  seen = 1;", False)
    return Library(
        _HEADER.format(declarations=declared + kernel),
        '#include "api.h"\n'
        + defined
        + operator
        + _SUBMIT.format(before="", values="", size=4),
        ("-fsycl-allow-device-image-dependencies",),
    )


def _names(state: str) -> Library:
    named, unnamed = state.split("/")
    kernels = [] if named == "none" else named.split("+")
    submits = ["  q.single_task<class sy_base>([=] { out[0] = 1; }).wait_and_throw();"]
    submits += [
        f"  q.single_task<class sy_{name}>([=] {{ out[0] = 2; }}).wait_and_throw();"
        for name in kernels
    ]
    helper = ""
    if unnamed != "none":
        helper = (
            f"static void {unnamed}(sycl::queue &q, int *out) {{\n"
            "  q.single_task([=] { out[0] = 3; }).wait_and_throw();\n}\n"
        )
        submits.append(f"  {unnamed}(q, out);")
    return Library(
        _HEADER.format(
            declarations="class sy_base;\n"
            + "".join(f"class sy_{name};\n" for name in kernels)
        ),
        '#include "api.h"\n'
        + helper
        + "void run(sycl::queue &q, int *out) {\n"
        + "\n".join(submits)
        + "\n}\n",
    )


def _images(state: str) -> Library:
    targets, pack = state.split("/")
    # DPC++ leaves an image below 512 bytes uncompressed.
    work = "\n".join(f"  seen = seen * {n} + out[{n % 4}];" for n in range(3, 40))
    kernel, operator = _functor("", "", work, False)
    return Library(
        _HEADER.format(declarations=kernel),
        '#include "api.h"\n' + operator + _SUBMIT.format(before="", values="", size=4),
        (
            f"-fsycl-targets={targets.replace('+', ',')}",
            *(("--offload-compress",) if pack == "zstd" else ()),
        ),
    )


_LIBRARIES = {
    "arguments": _arguments,
    "names": _names,
    "images": _images,
    "launch": _launch,
    "constant": _constant,
    "function": _function,
    "global": _global,
}


def library(family: str, state: str) -> Library:
    return _LIBRARIES[family](state)


def has_sdk_build(family: str, state: str) -> bool:
    """The open DPC++ package builds it: the GPU targets need their vendors'
    device compilers."""
    return family != "images" or not {"spir64_gen", "nvptx64"} & set(
        state.split("/")[0].split("+")
    )
