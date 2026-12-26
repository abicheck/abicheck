# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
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

"""A castxml variable's alignment, and whether it is the declared one.

CastXML 0.7 (``--castxml-output=1``) writes the compiler's computed ``align``
on a record or a fundamental type, but nothing for an alignment specifier on a
``<Variable>`` or a ``<Typedef>``: ``extern int v __attribute__((aligned(64)))``
and ``extern int v`` produce the same element. The alignment this module reads
for a variable is therefore its type's *natural* alignment, a lower bound.

The clang join (``castxml/clang_semantics_join``) reads each variable
declaration's own specifier from the clang AST, so a specifier the header
spells is the declared alignment (``PRESENT``) whatever castxml wrote. For
a direct builtin variable a unique matching Clang declaration with no
alignment attribute confirms the natural alignment even if a neighbour in
the same file spells an attribute. Otherwise the file-level rule applies.

The natural alignment is the declared one exactly when no alignment specifier can apply:
neither the variable's own file nor the file of a typedef its type names spells
one in its preprocessed code (macros expanded, the castxml run's own ``-E -dD``
sibling; ``preprocessed_text.alignment_files``). Then the value is recorded
``PRESENT``, and the address-placement veto in
``compare/declared_alignment`` may trust it. Otherwise it is recorded
``PARTIAL`` (a lower bound): ``VAR_ALIGNMENT_CHANGED`` still compares it, but
it never stands in for a declared alignment, so a real reduction is judged by
the DWARF or address evidence instead of vetoed by a value castxml could not
read. A document without the recorded file set (one cached before extractor
generation 51) knows no file to be free of a specifier: ``PARTIAL``.
"""

from __future__ import annotations

from collections.abc import Container
from typing import Any
from xml.etree.ElementTree import Element

from ....model.fact import Fact
from ..clang.var_alignment import NaturalAlignment
from .context import CastxmlParserContext
from .cxx_header_evidence import is_itanium_global_variable_guess
from .declaration_links import ASM_LABEL_ATTR
from .location import optional_int_attr

__all__ = ["natural_alignment_candidates", "variable_alignment_fact"]

#: Type nodes a variable's alignment passes through to its natural one.
_THROUGH = ("CvQualifiedType", "Typedef", "ElaboratedType", "ArrayType")
_MAX_DEPTH = 10

_LOWER_BOUND = (
    "castxml records no alignment specifier on a variable or typedef, and "
    "this declaration's file (or a typedef's) spells one: the type's natural "
    "alignment is a lower bound"
)


def _object_name(var: Element) -> str:
    """The name of the object the linker sees. CastXML writes ``_Z4lane`` on an
    ``extern "C"`` variable ``lane``: a C++ variable at global scope gets no
    mangled name, so that spelling only ever stands for the plain one."""
    name, mangled = var.get("name") or "", var.get("mangled") or ""
    if mangled and not is_itanium_global_variable_guess(mangled, name):
        return mangled
    return name


def natural_alignment_candidates(
    root: Element,
    local_ids: Container[str | None],
) -> dict[str, NaturalAlignment]:
    """File-scope variables whose only type wrapper can be a cv qualifier.

    Typedefs can carry alignment attributes that CastXML drops. Never
    descend through one to infer a natural alignment for its user.
    """
    nodes = {
        el.get("id"): el
        for el in root
        if el.tag in {"File", "Namespace", "FundamentalType", "CvQualifiedType"}
        and el.get("id")
    }
    found: dict[str, NaturalAlignment] = {}
    seen: set[str] = set()
    for var in root.iter("Variable"):
        name = _object_name(var)
        if not name:
            continue
        if name in seen:
            found.pop(name, None)
            continue
        seen.add(name)
        scope = nodes.get(var.get("context"))
        if (
            scope is None
            or scope.get("name") != "::"
            or var.get("name") != name
            or var.get("file") not in local_ids
        ):
            continue
        file = nodes.get(var.get("file"))
        line = optional_int_attr(var, "line")
        typ = nodes.get(var.get("type"))
        if file is None or not file.get("name") or not line or typ is None:
            continue
        qualifiers = ""
        if typ.tag == "CvQualifiedType":
            qualifiers = "".join(
                f"{q} " for q in ("const", "volatile") if typ.get(q) == "1"
            )
            typ = nodes.get(typ.get("type"))
        if typ is None or typ.tag != "FundamentalType" or not typ.get("name"):
            continue
        if bits := optional_int_attr(typ, "align"):
            found[name] = NaturalAlignment(
                file.attrib["name"], line, qualifiers + typ.attrib["name"], bits
            )
    return found


def _file_name(ctx: CastxmlParserContext, el: Any) -> str:
    file_id = el.get("file", "")
    if not file_id:
        loc = ctx.resolve(el.get("location", ""))
        file_id = loc.get("file", "") if loc is not None else ""
    file_el = ctx.resolve(file_id) if file_id else None
    return file_el.get("name", "") if file_el is not None else ""


def _declaring_files(ctx: CastxmlParserContext, var_el: Any) -> list[str]:
    """The variable's file and the file of every typedef its type chain names."""
    files = [_file_name(ctx, var_el)]
    id_ = var_el.get("type", "")
    for _ in range(_MAX_DEPTH):
        el = ctx.resolve(id_) if id_ else None
        if el is None or el.tag not in _THROUGH:
            break
        if el.tag == "Typedef":
            files.append(_file_name(ctx, el))
        id_ = el.get("type", "")
    return files


def _join_keys(ctx: CastxmlParserContext, var_el: Any) -> tuple[str, ...]:
    """The clang join keys of a castxml variable, mirroring the clang side.

    A namespace or class member carries castxml's mangled name, which is the key,
    and an ``extern "C"`` object is keyed by its plain name in every scope.
    A file-scope variable carries none: its plain name is the key, and only when
    its context is the global namespace (a plain name in another scope could be a
    different variable). Anything else has no key, so the join states nothing.
    """
    if var_el.get("mangled") and not var_el.get(ASM_LABEL_ATTR):
        return (_object_name(var_el),)
    scope = ctx.resolve(var_el.get("context", "")) if var_el.get("context") else None
    if scope is not None and scope.get("name") == "::" and var_el.get("name"):
        return (var_el.get("name", ""),)
    return ()


def variable_alignment_fact(
    ctx: CastxmlParserContext, var_el: Any, natural_bits: int | None
) -> Fact[int | None]:
    """The alignment fact of castxml variable *var_el*.

    An ``align`` castxml wrote on the variable itself is declared. Otherwise
    *natural_bits* (the type's natural alignment) is declared only when no
    specifier can apply (module docstring), else a lower bound.
    """
    explicit = optional_int_attr(var_el, "align")
    if explicit is not None:
        return Fact.present(explicit)
    # castxml writes no specifier on a Variable; the clang join reads the
    # declaration's own AlignedAttr, which is the declared value.
    # The mangled name alone when castxml has one: a plain-name fallback could
    # read a global's value for a namespace-scope variable of the same name.
    spelled = ctx.clang_semantics.declared_variable_alignment(_join_keys(ctx, var_el))
    if spelled is not None:
        return Fact.present(spelled)
    if natural_bits is None:
        return Fact.present(None)
    table = ctx.preprocessed
    # A declaring file castxml did not name cannot be ruled out either.
    if table is not None and not any(
        not name or table.spells_alignment(name)
        for name in _declaring_files(ctx, var_el)
    ):
        return Fact.present(natural_bits)
    return Fact.partial(natural_bits, _LOWER_BOUND, producer="castxml")
