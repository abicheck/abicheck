# Copyright 2026 Nikolay Petrov
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""ABI-affecting ``cl``/``clang-cl`` options, read into the shared mode options.

Every one of these takes a ``/`` or ``-`` prefix, and CMake writes both. ``-MD``
means something else to GCC (write a dependency file) and ``/MD`` could be a
path there, so callers ask only about a command they know is MSVC-style.
"""

from __future__ import annotations

import re

#: Option body to ``(mode key, value)``, see ``abi_flags.ABI_MODE_FLAGS``.
_MODES: dict[str, tuple[str, str]] = {
    # The CRT flavor decides which heap, FILE* and STL iterator layout a
    # consumer shares with the library.
    "MD": ("msvc_runtime", "dynamic"),
    "MDd": ("msvc_runtime", "dynamic-debug"),
    "MT": ("msvc_runtime", "static"),
    "MTd": ("msvc_runtime", "static-debug"),
    "GR": ("rtti", "on"),
    "GR-": ("rtti", "off"),
    "GL": ("lto", "on"),
    "GL-": ("lto", "off"),
    "J": ("char_signedness", "unsigned"),
    "Gd": ("calling_convention", "cdecl"),
    "Gr": ("calling_convention", "fastcall"),
    "Gz": ("calling_convention", "stdcall"),
    "Gv": ("calling_convention", "vectorcall"),
    "vmb": ("member_pointers", "best-case"),
    "vmg": ("member_pointers", "general"),
    "Zc:wchar_t": ("wchar_t_type", "native"),
    "Zc:wchar_t-": ("wchar_t_type", "unsigned-short"),
    "Zc:threadSafeInit": ("threadsafe_statics", "on"),
    "Zc:threadSafeInit-": ("threadsafe_statics", "off"),
    "Zc:char8_t": ("char8_t", "on"),
    "Zc:char8_t-": ("char8_t", "off"),
    "Zc:alignedNew": ("aligned_new", "on"),
    "Zc:alignedNew-": ("aligned_new", "off"),
    "Zc:sizedDealloc": ("sized_deallocation", "on"),
    "Zc:sizedDealloc-": ("sized_deallocation", "off"),
}

_EXCEPTIONS_RE = re.compile(r"EH(?:[asc]-?)+")


def msvc_mode_option(arg: str) -> tuple[str, str] | None:
    """The ``(mode key, value)`` an MSVC option sets, or ``None``."""
    if len(arg) < 2 or arg[0] not in "/-":
        return None
    body = arg[1:]
    if _EXCEPTIONS_RE.fullmatch(body):
        # /EHsc, /EHa enable C++ unwinding; a trailing '-' turns a model off.
        enabled = {m[0] for m in re.findall(r"[asc](?!-)", body[2:])}
        return "exceptions", "on" if enabled & {"a", "s"} else "off"
    return _MODES.get(body)


def canonical_msvc_flag(arg: str) -> str:
    """*arg* in the ``/`` spelling evidence records it under, or ``""``."""
    return f"/{arg[1:]}" if msvc_mode_option(arg) else ""
