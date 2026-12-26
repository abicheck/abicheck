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

"""Calling-convention attribute vocabulary (ADR-061 D1).

Split out of ``diff_symbols.py`` (a whole-file ``compare``-classified module)
because :func:`is_cc_attribute` (and its backing ``CC_ATTRIBUTE_BASES`` set)
is a pure membership test with no I/O and no other dependency, needed by
``extract``'s ``tu_merge.py`` (deciding which contract-attribute token to keep
when merging translation-unit fragments) as well as by ``compare``'s own
``diff_symbols.py`` (routing a calling-convention flip to the dedicated
``CALLING_CONVENTION_CHANGED`` kind instead of a generic contract-attribute
change) -- the same shared-leaf shape ``qualified_name_segments.py`` and
``model/binary_naming.py`` already have, since ``extract`` may not import
``compare``.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .snapshot import AbiSnapshot


GCC_C_CALL_ABI_PREFIX = "gcc_x86_64_c_calling_abi:"

#: Calling-convention attribute base names. When one of these flips inside
#: ``contract_attributes`` it is a parameter-passing change, not a semantic
#: contract change, so ``diff_symbols.py`` routes it to the existing
#: BREAKING ``CALLING_CONVENTION_CHANGED`` kind instead.
CLANG_X86_CALLING_CONVENTIONS = frozenset({"preserve_most", "preserve_all", "regcall"})
CC_ATTRIBUTE_BASES = CLANG_X86_CALLING_CONVENTIONS | frozenset(
    {
        "cdecl",
        "stdcall",
        "fastcall",
        "thiscall",
        "regparm",
        "ms_abi",
        "sysv_abi",
        "vectorcall",
    }
)

#: The contract token of a declaration that no longer accepts a call from
#: source: ``unavailable``, or GNU ``error``. Built callers are unaffected.
UNAVAILABLE_ATTRIBUTE = "unavailable"


def is_cc_attribute(token: str) -> bool:
    return token.split("(", 1)[0] in CC_ATTRIBUTE_BASES


def function_type_suffix(
    param_names: list[str],
    *,
    varargs: bool,
    convention: str | None,
    qualifiers: tuple[str, ...] = (),
) -> str:
    """Spell the parameter list and trailing parts of a function declarator."""
    params = [*param_names, "..."] if varargs else param_names
    result = f"({', '.join(params) if params else 'void'})"
    if qualifiers:
        result += " " + " ".join(qualifiers)
    if convention:
        result += f" __attribute__(({convention}))"
    return result


def function_type_text(
    return_name: str,
    param_names: list[str],
    *,
    varargs: bool,
    pointer: bool,
    convention: str | None,
    member_owner: str | None = None,
    qualifiers: tuple[str, ...] = (),
) -> str:
    """Spell a function type the way the header backends spell one.

    ``int (*)(int, void *)`` for a pointer to one, ``int (int)`` for the bare
    type, a variadic ``...`` last, ``void`` for an empty list, and a trailing
    ``__attribute__((ms_abi))`` for a non-default *convention*. Every reader
    (castxml, clang, DWARF, PDB) spells a function type through this one shape,
    so a signature change reads the same whichever backend found it.
    """
    suffix = function_type_suffix(
        param_names, varargs=varargs, convention=convention, qualifiers=qualifiers
    )
    if member_owner:
        return f"{return_name} ({member_owner}::*){suffix}"
    if pointer:
        return f"{return_name} (*){suffix}"
    return f"{return_name} {suffix}"


def header_default_callback_abi(snap: AbiSnapshot) -> str | None:
    """Use the header compiler's effective target and explicit ABI options."""
    if snap.ast_producer not in {"castxml", "clang"}:
        return None
    target = (snap.ast_toolchain or {}).get("target_triple_effective", "").split("-")
    if target[0] not in {"x86_64", "amd64"} or "linux" not in target:
        return None
    # An explicit C ABI override or an indirect compiler configuration may
    # select another default even when the architecture stays the same.
    overrides = (
        "-mabi",
        "-fdefault-calling-conv",
        "-Xclang",
        "-Xarch",
        "--config",
        "@",
        "-specs",
        "--specs",
    )
    if any(arg.startswith(overrides) for arg in snap.ast_compile_args):
        return None
    return "sysv_abi"


def without_default_callback_abi(spelling: str, convention: str) -> str:
    """A trailing explicit default on a function pointer preserves its ABI."""
    if re.search(r"\(\s*\*", spelling):
        return spelling.removesuffix(f" __attribute__(({convention}))")
    return spelling
