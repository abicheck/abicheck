# SPDX-License-Identifier: Apache-2.0
"""What each state of ``model/sycl_device_space.py`` puts in a library.

:func:`device` states the facts that the SYCL runtime reads, with the argument and
member layouts from the Lean export. :func:`host_source` gives the host side a body,
so that a plain C++ compiler builds the state's header.
"""

from __future__ import annotations

import re
import struct

from abiforge.model.sycl_device_image import Constant, Device
from abiforge.model.sycl_device_predictions import predictions
from abiforge.model.sycl_device_space import library

#: The kernel that a client can name. Its first argument is the result pointer.
KERNEL = "_ZTS9sy_kernel"
_FP64 = 6
_SIZES = {"i32": 4, "f32": 4, "i64": 8, "i32x4": 16}
_MANGLED = {"i32": "i", "f32": "f", "i64": "l", "i32,i32": "ii", "ptr": "Pi"}
#: Native arguments of the kernels that read a constant: the runtime passes the
#: constants of a native image in a buffer, which SPIR-V does not need.
_WITH_CONSTANTS = "unread"


def _scalar(kind: str, value: int) -> Constant:
    size = _SIZES[kind]
    return Constant(((size, 0),), size, value.to_bytes(size, "little"))


def _constant(names: str, value: str) -> Constant:
    placed, _, size = (
        predictions().records["constant", f"{names}/{value}"].partition(" of ")
    )
    default = bytearray(int(size))
    members = []
    for name, text in zip(names.split("+"), placed.split()):
        width, offset = (int(number) for number in text.split("@"))
        members.append((width, offset))
        struct.pack_into(
            {"b": "<f", "c": "<q"}.get(name, "<i"), default, offset, int(value)
        )
    return Constant(tuple(members), int(size), bytes(default))


def _arguments(state: str) -> Device:
    recorded = predictions().records["arguments", state].split()
    return Device({KERNEL: ("global", *recorded)})


def _names(state: str) -> Device:
    named, unnamed = state.split("/")
    names = ["_ZTS7sy_base"]
    if named != "none":
        names += [f"_ZTS6sy_{name}" for name in named.split("+")]
    if unnamed != "none":
        names.append(f"_ZTSZL{len(unnamed)}{unnamed}RN4sycl3_V15queueEPiEUlvE_")
    return Device({name: ("global",) for name in names})


def _images(state: str) -> Device:
    targets, pack = state.split("/")
    return Device(
        {KERNEL: ("global",)},
        targets=tuple(targets.split("+")),
        compressed=pack == "zstd",
    )


def _launch(state: str) -> Device:
    argument, aspect, group, sub_group, constant = state.split("/")
    return Device(
        {KERNEL: ("global", argument, _WITH_CONSTANTS)},
        aspects=(_FP64,) if aspect == "fp64" else (),
        work_group=(int(group),) if group != "any" else (),
        sub_group=int(sub_group) if sub_group != "any" else 0,
        constants={"_Z3cfg": _scalar(constant, 9)},
    )


def _constants(state: str) -> Device:
    constants = {"_Z4keep": _scalar("i32", 7)}
    if state != "absent":
        constants["_Z3cfg"] = _constant(*state.split("/"))
    return Device({KERNEL: ("global", _WITH_CONSTANTS)}, constants=constants)


def _function(state: str) -> Device:
    functions = {}
    if state != "absent":
        linkage, result, parameters = state.split("/")
        symbol = "dfun" if linkage == "c" else f"_Z4dfun{_MANGLED[parameters]}"
        functions[symbol] = (result, tuple(parameters.split(",")))
    return Device({KERNEL: ("global",)}, functions=functions)


def _global(state: str) -> Device:
    variables = {}
    if state != "absent":
        kind, scope = state.split("/")
        variables["dg"] = (kind, _SIZES[kind], scope)
    return Device({KERNEL: ("global",)}, globals=variables)


_DEVICES = {
    "arguments": _arguments,
    "names": _names,
    "images": _images,
    "launch": _launch,
    "constant": _constants,
    "function": _function,
    "global": _global,
}


def device(family: str, state: str) -> Device:
    return _DEVICES[family](state)


_BODIES = (
    (re.compile(r"^  void operator\(\)\((.*)\) const;$", re.M), None),
    (re.compile(r"^extern (sycl::.*> dg;)$", re.M), r"\1"),
    (
        re.compile(r'^((?:extern "C" )?)SYCL_EXTERNAL (.*\));$', re.M),
        r"\1\2 { return 0; }",
    ),
    (re.compile(r"^(void run\(.*\));$", re.M), r"\1 {}"),
)


def host_source(family: str, state: str) -> str:
    """``api.h``'s own functions and variables, defined with empty bodies."""
    header = library(family, state).header
    lines = ['#include "api.h"']
    for pattern, replacement in _BODIES:
        for match in pattern.finditer(header):
            lines.append(
                f"void sy_kernel::operator()({match[1]}) const {{}}"
                if replacement is None
                else match.expand(replacement)
            )
    return "\n".join(lines) + "\n"
