# SPDX-License-Identifier: Apache-2.0
# Copyright The abicheck Authors

"""Why an entity's ``[abi:cxx11]`` tag appeared or vanished.

GCC adds the tag to a function whose return type, or a variable whose type,
uses a tagged libstdc++ type that its mangled name does not otherwise mention
([Itanium C++ ABI], "ABI tags"). Two edits produce the same pair of names,
``name()`` and ``name[abi:cxx11]()``: the same ``std::string`` declaration
rebuilt under the other ``_GLIBCXX_USE_CXX11_ABI`` value, and a declaration
whose type became (or stopped being) ``std::string``. The declared type of the
*untagged* side separates them. Under the first it is a dual-ABI type too.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from ..model.fundamental_type import is_fundamental_type_spelling
from ..model.glibcxx_dual_abi import spells_dual_abi_type

if TYPE_CHECKING:
    from ..model import AbiSnapshot

__all__ = ["CXX11_TAG", "declared_type_of", "tag_follows_type_change"]

CXX11_TAG = "[abi:cxx11]"

_NAME = re.compile(r"(?<![\w:])(?:::)?[A-Za-z_]\w*(?:::\w+)*")
_NOT_A_TYPE_NAME = frozenset(
    {"const", "volatile", "struct", "class", "union", "enum", "typename", "noexcept"}
    | {"true", "false", "nullptr"}
)
#: A longer alias chain than any real header writes; also stops a cycle.
_MAX_ALIAS_STEPS = 32


def declared_type_of(snapshot: AbiSnapshot, mangled: str) -> str | None:
    """The return type of the function, or the type of the variable, that
    *mangled* names in *snapshot*; ``None`` when no declaration says."""
    function = snapshot.function_map.get(mangled)
    if function is not None:
        return function.return_type or None
    variable = snapshot.variable_map.get(mangled)
    return (variable.type or None) if variable is not None else None


def tag_follows_type_change(
    tagged: tuple[AbiSnapshot, str | None], untagged: tuple[AbiSnapshot, str | None]
) -> bool:
    """Whether the declared types explain the tag, so no ABI flip does.

    Each side is its snapshot and declared type. The tagged one must use a
    dual-ABI type and the untagged one provably none; anything less leaves both
    causes open.
    """
    return spells_dual_abi_type(tagged[1]) and excludes_dual_abi_type(*untagged)


def excludes_dual_abi_type(snapshot: AbiSnapshot, spelling: str | None) -> bool:
    """Whether *spelling* provably uses no type the dual ABI changes.

    Aliases are followed through the snapshot's own typedefs. A name nothing in
    the snapshot explains could hide a string, so it proves nothing. A
    ``std::`` class template is spelled with its arguments, and a record the
    snapshot describes is not itself tagged by what its fields hold.
    """
    if not spelling or "?" in spelling or "auto" in spelling.split():
        return False
    declarations = snapshot.declarations
    records = {t.qualified_name or t.name for t in declarations.types}
    records |= {e.qualified_name or e.name for e in declarations.enums}
    # A front end may leave enclosing scopes out of a spelling (``optional<int>``,
    # or ``a::S`` of an ``a::v1::S``); every type it can name has to be excluded.
    leaves: dict[str, set[str]] = {}
    for record in records:
        stem = record.partition("<")[0]
        leaves.setdefault(stem.rpartition("::")[2], set()).add(stem)
    pending, seen = [spelling], set()
    while pending:
        text = pending.pop()
        if spells_dual_abi_type(text):
            return False
        for name in _NAME.findall(text):
            name = name.removeprefix("::")
            if name in seen or name in _NOT_A_TYPE_NAME:
                continue
            seen.add(name)
            if len(seen) > _MAX_ALIAS_STEPS:
                return False
            target = declarations.typedefs_qualified.get(
                name
            ) or declarations.typedefs.get(name)
            if target is not None:
                pending.append(target)
                continue
            stems = [
                stem
                for stem in leaves.get(name.rpartition("::")[2], ())
                if _leaves_scopes_out(name, stem)
            ]
            if any(spells_dual_abi_type(f"{stem}<int>") for stem in stems) or not (
                is_fundamental_type_spelling(name)
                or name in {"long", "short", "signed", "unsigned"}
                or stems
                or name.startswith("std::")
            ):
                return False
    return True


def _leaves_scopes_out(name: str, full: str) -> bool:
    """Whether *name* is *full*, or *full* without some of its scopes."""
    scopes = iter(full.split("::"))
    return all(part in scopes for part in name.split("::"))
