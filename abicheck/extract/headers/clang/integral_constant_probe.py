# SPDX-License-Identifier: Apache-2.0
"""Ask the compiler for the value of each integral or enumeration constant.

``4``, ``2 * 2``, ``kA * 2`` and ``size()`` can be one value, and one spelling
can be two values when something it names changed. Only the evaluated value
answers whether a constant changed. Each constant gets two probe enumerators:
its bits widened to 64, and a state saying whether the compiler can evaluate it
at all and whether it is negative. ``__builtin_constant_p`` keeps a constant
with a run-time initializer (``const int k = f();``) out of an error.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterator
from typing import Any

from .ast_inner import ast_inner

Node = dict[str, Any]
Path = tuple[str, ...]

_IDENT = re.compile(r"[A-Za-z_][A-Za-z_0-9]*")
_INTEGRAL_TYPES = frozenset(
    {
        "bool",
        "_Bool",
        "char",
        "signed char",
        "unsigned char",
        "wchar_t",
        "char8_t",
        "char16_t",
        "char32_t",
        "short",
        "unsigned short",
        "int",
        "unsigned int",
        "long",
        "unsigned long",
        "long long",
        "unsigned long long",
    }
)
_FLOATING_TYPES = frozenset({"_Float16", "float", "double", "long double"})
#: The library's own constants: never this header's API, and present in almost
#: every C++ translation unit.
_LIBRARY_SCOPES = frozenset({"std", "__gnu_cxx", "__cxxabiv1", "__gnu_debug"})
_RECORDS = frozenset({"CXXRecordDecl", "RecordDecl"})
_TRANSPARENT = frozenset({"TranslationUnitDecl", "LinkageSpecDecl", "ExportDecl"})
_NAMED_TYPES = frozenset({"TypedefDecl", "TypeAliasDecl", "ClassTemplateDecl"})

NOT_CONSTANT, NON_NEGATIVE, NEGATIVE = 0, 1, 3


def _children(node: Node) -> Iterator[Node]:
    return (child for child in ast_inner(node) if isinstance(child, dict))


def _identifier(node: Node) -> str | None:
    name = node.get("name")
    return name if isinstance(name, str) and _IDENT.fullmatch(name) else None


class _Walk:
    def __init__(self) -> None:
        self.constants: list[tuple[Path, str]] = []
        self.paths: Counter[Path] = Counter()
        self.enums: set[str] = set()
        self.other_types: set[str] = set()

    def scope(self, node: Node, path: Path, in_record: bool) -> None:
        # A class starts private, a struct public; AccessSpecDecl switches.
        public = not in_record or node.get("tagUsed") != "class"
        for child in _children(node):
            kind = child.get("kind")
            if kind == "AccessSpecDecl":
                public = child.get("access") == "public"
            elif public:
                self.declaration(child, kind, path, in_record)

    def declaration(self, node: Node, kind: object, path: Path, member: bool) -> None:
        name = _identifier(node)
        if kind in _TRANSPARENT:
            self.scope(node, path, member)
        elif name is None:
            return
        elif kind == "NamespaceDecl":
            if path or name not in _LIBRARY_SCOPES:
                self.scope(node, (*path, name), False)
        elif kind == "EnumDecl":
            self.enums.add(name)
        elif kind in _NAMED_TYPES:
            self.other_types.add(name)
        elif kind in _RECORDS:
            self.other_types.add(name)
            self.scope(node, (*path, name), True)
        elif kind == "VarDecl" and "parentDeclContextId" not in node:
            self.paths[(*path, name)] += 1
            declared = node.get("type")
            if node.get("init") is not None and isinstance(declared, dict):
                spelling = declared.get("desugaredQualType", declared.get("qualType"))
                self.constants.append(((*path, name), str(spelling)))


def probed_constants(root: Node) -> tuple[list[Path], list[Path]]:
    """The nameable constants of *root* whose type is integral or an
    enumeration, and those whose type is a floating one. A type name also used
    by a class or an alias is left out: the probe of an object that does not
    convert to an integer cannot compile."""
    walk = _Walk()
    walk.scope(root, (), False)
    enums = walk.enums - walk.other_types

    integral: list[Path] = []
    floating: list[Path] = []
    for path, spelling in walk.constants:
        base = spelling.removeprefix("const ")
        if base == spelling or walk.paths[path] != 1:
            continue
        if base in _INTEGRAL_TYPES or base.rpartition("::")[2] in enums:
            integral.append(path)
        elif base in _FLOATING_TYPES:
            floating.append(path)
    return integral, floating


def integral_probe_declaration(name: str, state: str, path: Path, *, cxx: bool) -> str:
    """The two enumerators of one constant, in any C++ or C dialect."""
    expr = ("::" if cxx else "") + "::".join(path)
    wide = "unsigned long long"
    guard = " && ".join(f"!defined({part})" for part in path)
    known = f"__builtin_constant_p({expr})"
    return (
        f"#if {guard}\n"
        f"enum : {wide} {{ {name} = {known} ? ({wide})({expr}) : 0ULL }};\n"
        f"enum : {wide} {{ {state} = !{known} ? {NOT_CONSTANT}ULL"
        f" : (double)({expr}) < 0 ? {NEGATIVE}ULL : {NON_NEGATIVE}ULL }};\n"
        "#endif\n"
    )


def integral_value(bits: int | None, state: int) -> int | None:
    """The constant's value from its probes; ``None`` when not established."""
    if bits is None or not 0 <= bits < 1 << 64:
        return None
    if state == NON_NEGATIVE:
        return bits
    return bits - (1 << 64) if state == NEGATIVE else None
