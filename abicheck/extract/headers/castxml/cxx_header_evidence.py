# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""Which castxml source files are provably C++ headers.

castxml parses every header in C++ mode, so a declaration in a C header
without an ``extern "C"`` guard gets a guessed C++ mangling. The extern-C
recovery (``functions.parse_function`` and the variable sibling in
``dumper.py``) rewrites such a declaration onto its bare-name export when the
guessed mangling is not exported but the bare name is. That recovery is right
only for a header that could be a C header: in a header that declares
something C cannot express, an unguarded declaration genuinely has C++
linkage, and "the mangled export is gone while a bare C namesake exists" is a
lost export, not proof of C linkage.

A file is provably C++ when it declares (non-artificially) a class with the
``class`` key, a member function, constructor, destructor, operator or
conversion function, an entity inside a named namespace, or a global
function or variable whose guessed C++ mangling *is* exported -- the library
compiled that header's declarations with C++ linkage.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ....model.header_surface_inputs import CxxFileEvidence
from ...header_binding import exported_cxx_files

if TYPE_CHECKING:
    from .context import CastxmlParserContext

__all__ = [
    "cxx_file_evidence",
    "cxx_only_files",
    "is_itanium_global_variable_guess",
]

_CXX_ONLY_TAGS = frozenset(
    {
        "Class",
        "Method",
        "Constructor",
        "Destructor",
        "OperatorMethod",
        "OperatorFunction",
        "Converter",
    }
)
_NAMESPACE_MEMBER_TAGS = frozenset(
    {"Function", "Variable", "Struct", "Union", "Enumeration", "Typedef"}
)


def cxx_file_evidence(ctx: CastxmlParserContext) -> CxxFileEvidence:
    """What the header AST alone says about which files are C++ (memoized):
    the files it proves C++, and per other file the guessed manglings that
    differ from the declared name (ADR-097 step 3)."""
    cached = ctx.cxx_file_evidence
    if cached is not None:
        return cached
    header_cxx: set[str] = set()
    guesses: dict[str, set[str]] = {}
    for el in ctx.root:
        file = el.get("file")
        if not file or el.get("artificial") == "1":
            continue
        tag = el.tag
        if tag in _CXX_ONLY_TAGS:
            header_cxx.add(file)
            continue
        if tag not in _NAMESPACE_MEMBER_TAGS:
            continue
        owner = ctx.id_map.get(el.get("context", ""))
        if owner is not None and owner.tag == "Namespace":
            if owner.get("name") not in ("::", None, ""):
                header_cxx.add(file)
                continue
        mangled = el.get("mangled", "")
        if mangled and mangled != el.get("name"):
            guesses.setdefault(file, set()).add(mangled)
    ctx.cxx_file_evidence = CxxFileEvidence(
        frozenset(header_cxx),
        tuple(
            (file, frozenset(names))
            for file, names in sorted(guesses.items())
            if file not in header_cxx
        ),
    )
    return ctx.cxx_file_evidence


def cxx_only_files(ctx: CastxmlParserContext) -> frozenset[str]:
    """The castxml ``File`` ids that are provably C++ for this parse's
    exports (memoized): a file whose guessed C++ mangling is exported is C++
    (the binding rule ``exported_cxx_files``)."""
    cached = ctx.cxx_only_files
    if cached is None:
        cached = ctx.cxx_only_files = exported_cxx_files(
            cxx_file_evidence(ctx), ctx.exports
        )
    return cached


def is_itanium_global_variable_guess(mangled: str, name: str) -> bool:
    """Whether *mangled* is castxml's ``_Z<len><name>`` guess for a variable
    declared at global scope.

    The Itanium ABI never mangles a variable in the global namespace: its
    symbol is the bare name whether it has C or C++ language linkage. castxml
    nevertheless writes ``_Z5c_var`` even for an explicit ``extern "C" int
    c_var;``, so on an Itanium target this guess is never a real symbol, in a
    C header or a C++ one, and the C-header gate above does not apply to it.
    (MSVC decorates a C++-linkage global, ``?c_var@@3HA``, so its guess stays
    behind the gate.)
    """
    return bool(name) and mangled == f"_Z{len(name)}{name}"
