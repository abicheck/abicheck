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

"""Name a castxml record the way the clang backend names it.

castxml writes two record names differently from clang, so the same record
had a different identity per header backend (a castxml baseline compared with
a clang dump read it removed and added):

* **Defaulted template arguments are left out.** castxml names
  ``descriptor<double, minkowski_distance<double>>`` ``descriptor<double>``,
  and ``knn_descriptor<task::classification>`` ``knn_descriptor<>``.
  :func:`complete_specialization_leaf` appends each omitted argument from the
  template's own default, read from the clang join's template-default table
  (``clang_semantics.template_defaults``), with the template's parameters
  substituted and each name qualified the way clang writes it. A default the
  table does not spell, or a name that cannot be resolved to exactly one
  public template, leaves castxml's name unchanged.
* **Inline namespaces are dropped.** castxml attributes a record in
  ``inline namespace v1`` to the enclosing namespace and emits no element for
  ``v1``. A member function's mangled name still spells the full scope
  (``_ZN6crypto2v17ContextaSERKS1_``), so :func:`inline_namespace_segments`
  reads the record's real namespace path from it. Only namespace components
  are inserted; the record's own name and its enclosing classes keep
  castxml's spelling.

Both read facts castxml already gives (the join table, member manglings);
neither guesses. Without them the name stays as castxml wrote it.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from ....model.mangled_name import itanium_scope_components
from ....model.specialization_spelling import split_top_level
from ....model.template_default_table import split_template_default_key

if TYPE_CHECKING:
    from .context import CastxmlParserContext

__all__ = [
    "clang_record_spelling",
    "complete_specialization_leaf",
    "inline_namespace_segments",
]

_PARAM = re.compile(r"\btype-param-(\d+)\b")
#: A default the clang backend compares as text and so leaves out.
_COLLAPSED = re.compile(
    r"type-param-\d+|-?\d+[uUlL]*|true|false|nullptr"
    r"|(?:(?:const|volatile|unsigned|signed|short|long|int|char|bool|float|double"
    r"|void|wchar_t|char8_t|char16_t|char32_t)\s*)+"
)
_IDENT = re.compile(
    r"(?<![\w:])([A-Za-z_]\w*(?:::[A-Za-z_]\w*)*)(?=\s*(?:<|$|[,>*&\s]))"
)
_KEYWORDS = frozenset(
    {
        "const",
        "volatile",
        "unsigned",
        "signed",
        "short",
        "long",
        "int",
        "char",
        "bool",
        "float",
        "double",
        "void",
        "wchar_t",
        "char8_t",
        "char16_t",
        "char32_t",
        "true",
        "false",
        "nullptr",
        "sizeof",
        "typename",
        "struct",
        "class",
        "enum",
        "union",
    }
)


def _template_tables(
    ctx: CastxmlParserContext,
) -> tuple[dict[str, tuple[str | None, ...] | None], frozenset[str]]:
    """``({class template qualified name: defaults}, every name a default
    may resolve to: the templates and castxml's own records and enums)``."""
    cached: tuple[dict[str, tuple[str | None, ...] | None], frozenset[str]] | None = (
        getattr(ctx, "_specialization_name_tables", None)
    )
    if cached is not None:
        return cached
    defaults: dict[str, tuple[str | None, ...] | None] = {}
    names: set[str] = set()
    for key, row, _header in ctx.clang_semantics.template_defaults or ():
        family, name = split_template_default_key(key)
        if family is None:
            continue
        bare = name.split("(", 1)[0]
        names.add(bare)
        if family == "class":
            defaults[bare] = None if bare in defaults else row
    names |= _declared_type_names(ctx)
    tables = (defaults, frozenset(names))
    ctx._specialization_name_tables = tables  # type: ignore[attr-defined]
    return tables


def _declared_type_names(ctx: CastxmlParserContext) -> set[str]:
    """Qualified names of the non-template records and enums castxml emits
    (a default such as ``task::classification`` names one)."""
    from .location import qualified_name

    return {
        qualified_name(ctx, el)
        for el in ctx.id_map.values()
        if el.tag in ("Struct", "Class", "Union", "Enumeration", "Typedef")
        and "<" not in el.get("name", "<")
    }


def _qualify(spelling: str, scope: list[str], templates: frozenset[str]) -> str | None:
    """*spelling* with each unqualified name resolved, innermost scope first,
    to the one public template it names; ``None`` when a name does not
    resolve."""

    def resolve(match: re.Match[str]) -> str:
        name = match.group(1)
        if name in _KEYWORDS:
            return name
        for depth in range(len(scope), 0, -1):
            candidate = "::".join([*scope[:depth], name])
            if candidate in templates:
                return candidate
        if name in templates:
            return name
        raise LookupError(name)

    try:
        return _IDENT.sub(resolve, spelling)
    except LookupError:
        return None


def complete_specialization_leaf(
    ctx: CastxmlParserContext, scope: list[str], leaf: str
) -> str:
    """*leaf* (``descriptor<double>``) with the defaulted arguments castxml
    left out appended, or *leaf* unchanged when they cannot be read."""
    if not leaf.endswith(">") or "<" not in leaf:
        return leaf
    head, _, body = leaf.partition("<")
    qualified = "::".join([*scope, head])
    defaults_by_name, templates = _template_tables(ctx)
    defaults = defaults_by_name.get(qualified)
    if not defaults:
        return leaf
    inner = body[:-1].strip()
    given = [a.strip() for a in split_top_level(inner, ",")] if inner else []
    if len(given) >= len(defaults):
        return leaf
    args = list(given)
    for spelled in defaults[len(given) :]:
        if spelled is None:
            return leaf
        if any(int(m.group(1)) >= len(args) for m in _PARAM.finditer(spelled)):
            return leaf
        if re.search(r"\btype-param-\d+-\d+\b", spelled):
            return leaf  # an enclosing template's parameter: not modelled
        qualified_default = _qualify(spelled, scope, templates)
        if qualified_default is None:
            return leaf
        args.append(_PARAM.sub(lambda m: args[int(m.group(1))], qualified_default))
    # The clang backend drops a trailing argument that equals a default it
    # can compare as text: a bare earlier parameter (``U = T``) or a
    # non-dependent builtin or literal (``U = int``, ``N = 8``). It keeps a
    # default that names a template (``minkowski_distance<T>``). Match it.
    while len(args) > len(given) and _COLLAPSED.fullmatch(
        defaults[len(args) - 1] or ""
    ):
        args.pop()
    return f"{head}<{', '.join(args)}>" if len(args) > len(given) else leaf


def _member_mangled_scope(ctx: CastxmlParserContext, el: Any) -> list[str] | None:
    """The scope path of the first member whose enclosing scope is *el* itself.

    A template argument list the parser ends too early (an ``enable_if``
    expression over a dependent name, as in libc++'s ``vector::assign``) leaves
    components that follow the member's own name, and its path is one too deep.
    """
    own = el.get("name") or ""
    for member_id in el.get("members", "").split():
        member = ctx.resolve(member_id)
        mangled = member.get("mangled") if member is not None else None
        if not mangled:
            continue
        components = itanium_scope_components(mangled)
        if (
            components
            and len(components) >= 2
            and (not own or _same_component(components[-2], own))
        ):
            return components[:-1]
    return None


def _same_component(mangled: str, castxml: str) -> bool:
    """Whether a mangled scope component (template arguments kept raw,
    ``BoxIiE``) names castxml's segment (``Box<int>``)."""
    bare = castxml.split("<", 1)[0]
    mangled = re.sub(r"\[abi:[^\]]*\]", "", mangled)
    return mangled == bare or mangled.startswith(bare + "I")


def inline_namespace_segments(
    ctx: CastxmlParserContext, el: Any, segments: list[str]
) -> list[str]:
    """*segments* (castxml's enclosing scope names of record *el*) with the
    inline namespaces a member's mangled name proves inserted."""
    mangled_scope = _member_mangled_scope(ctx, el)
    if mangled_scope is None or len(mangled_scope) <= len(segments) + 1:
        return segments
    leaf_scope = mangled_scope[:-1]
    out: list[str] = []
    i = 0
    for component in leaf_scope:
        if i < len(segments) and _same_component(component, segments[i]):
            out.append(segments[i])
            i += 1
        elif any(c in component for c in "<{") or component[:1].isdigit():
            return segments  # not a plain namespace name: no claim
        else:
            out.append(component)
    return out if i == len(segments) else segments


def clang_record_spelling(
    ctx: CastxmlParserContext,
    el: Any,
    reversed_segments: list[str],
    record_indices: set[int],
    leaf: str,
) -> str:
    """The qualified name of record/enum *el* spelled as clang spells it.

    *reversed_segments* are castxml's enclosing scope names innermost first,
    as ``qualified_type_name``'s context walk collects them;
    *record_indices* marks which of them are records.
    """
    n = len(reversed_segments)
    segments = list(reversed(reversed_segments))
    record_positions = {n - 1 - i for i in record_indices}
    for pos in sorted(record_positions):
        segments[pos] = complete_specialization_leaf(ctx, segments[:pos], segments[pos])
    if el.tag in ("Struct", "Class", "Union"):
        segments = inline_namespace_segments(ctx, el, segments)
        leaf = complete_specialization_leaf(ctx, segments, leaf)
    return "::".join([*segments, leaf])
